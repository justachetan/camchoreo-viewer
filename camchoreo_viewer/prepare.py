"""Prepare pinned CamChoreo annotations and a small local video sample."""

import argparse
import hashlib
import json
import shutil
import zlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from huggingface_hub import HfApi, hf_hub_download

from camchoreo_viewer.data import DEFAULT_DATA_DIR, REPOSITORY, read_records, segment_labels, statistics


def sample_ids(records: Mapping[str, Mapping], limit: int) -> list[str]:
    """Select up to limit IDs with label coverage, then fill in sorted order.

    Args:
        records: Original records indexed by video_id.
        limit: Positive maximum number of local sample videos.

    Returns:
        Deterministic IDs. The first pass adds a video only when it introduces a
        type/direction label. This sample supports browsing, not class balance
        or a statistical estimate. The complete annotation file supplies counts.
    """
    selected, seen = [], set()
    for video_id, record in sorted(records.items()):
        labels = {label for s in record['segments'] for label in segment_labels(s)}
        if labels - seen:
            selected.append(video_id)
            seen.update(labels)
        if len(selected) >= limit:
            return selected
    for video_id in sorted(records):
        if video_id not in selected:
            selected.append(video_id)
        if len(selected) >= limit:
            break
    return selected


def matches_member(path: Path, member: ZipInfo) -> bool:
    """Return whether a local sample matches a ZIP member's size and CRC32.

    path is read in chunks and remains unchanged. A missing file returns False.
    CRC32 checks extracted content; archive SHA-256 establishes source integrity.
    """
    if not path.is_file() or path.stat().st_size != member.file_size:
        return False
    crc = 0
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            crc = zlib.crc32(block, crc)
    return crc == member.CRC


def extract_samples(archive_path: Path, root: Path, video_ids: Iterable[str]) -> int:
    """Extract or verify selected indexed MP4s and return the verified count.

    Args:
        archive_path: Previously SHA-256-verified release ZIP.
        root: Destination dataset directory; creates videos/ if needed.
        video_ids: Safe IDs from read_records(), each mapping to videos/ID.mp4.

    Writes use .part files followed by atomic replacement. ZIP streaming checks
    CRC before replacement. Raises ValueError for a destination outside root;
    missing members raise KeyError. Failed partial writes are removed.
    """
    root = root.resolve()
    count = 0
    with ZipFile(archive_path) as archive:
        for video_id in video_ids:
            relative = f'videos/{video_id}.mp4'
            path = (root / relative).resolve()
            if not path.is_relative_to(root):
                raise ValueError(f'Video destination outside dataset: {video_id}')
            member = archive.getinfo(relative)
            if not matches_member(path, member):
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix('.mp4.part')
                try:
                    with archive.open(member) as source, temporary.open('wb') as destination:
                        shutil.copyfileobj(source, destination)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            count += 1
    return count


def prepare(root: Path, sample_size: int = 32, metadata_only: bool = False,
            all_videos: bool = False, revision: str = '') -> dict:
    """Download a pinned release and extract samples for the local viewer.

    Args:
        root: Dataset directory to create or update. Existing videos remain.
        sample_size: Positive sample limit; the default extracts 32 videos.
        metadata_only: Download annotations without downloading the video ZIP.
        all_videos: Extract every annotated video rather than a sample.
        revision: Hub revision to pin; otherwise reuse provenance or pin main.

    Returns:
        Source revision, annotation digest, counts, and selected sample IDs, also
        written to provenance.json, preparation.json, and clip-counts.json.

    The official Hub client uses an existing login or HF_TOKEN. Annotations are
    checked against the Hub Git blob hash. The single 6.1 GB ZIP must download
    even for a sample; it is checked against the published LFS SHA-256. Raises
    ValueError on invalid sample size or file digest, and propagates Hub access,
    network, filesystem, and ZIP errors. Credentials are never written here.
    """
    if sample_size < 1:
        raise ValueError('sample_size must be positive')
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    provenance_path = root / 'provenance.json'
    if provenance_path.exists() and not revision:
        revision = json.loads(provenance_path.read_text())['revision']
    info = HfApi().dataset_info(REPOSITORY, revision=revision or None, files_metadata=True)
    files = {entry.rfilename: entry for entry in info.siblings}
    print(f'Revision: {info.sha}', flush=True)
    annotation = Path(hf_hub_download(REPOSITORY, 'annotations.jsonl', repo_type='dataset',
                                      revision=info.sha, local_dir=root))
    content = annotation.read_bytes()
    git_digest = hashlib.sha1(f'blob {len(content)}\0'.encode() + content).hexdigest()
    if git_digest != files['annotations.jsonl'].blob_id:
        raise ValueError('Annotation Git blob digest differs from the pinned release')
    provenance = {
        'repository': REPOSITORY, 'revision': info.sha,
        'annotation_sha256': hashlib.sha256(content).hexdigest(),
        'archive_sha256': files['videos.zip'].lfs.sha256,
        'annotation_license': 'CC BY 4.0',
        'video_terms': 'Non-commercial research; original owners retain copyright.',
    }
    provenance_path.write_text(json.dumps(provenance, indent=2) + '\n')
    records = read_records(annotation)
    counts = dict(statistics(records.values()), annotation_sha256=provenance['annotation_sha256'],
                  revision=info.sha)
    (root / 'clip-counts.json').write_text(json.dumps(counts, indent=2) + '\n')
    selected = [] if metadata_only else sorted(records) if all_videos else sample_ids(records, sample_size)
    if selected:
        archive = Path(hf_hub_download(REPOSITORY, 'videos.zip', repo_type='dataset',
                                       revision=info.sha, local_dir=root))
        with archive.open('rb') as handle:
            if hashlib.file_digest(handle, 'sha256').hexdigest() != provenance['archive_sha256']:
                raise ValueError('Video archive SHA-256 differs from the pinned release')
        extract_samples(archive, root, selected)
    result = {'provenance': provenance, 'selected_ids': selected, 'verified_sample_count': len(selected),
              'counts': counts}
    (root / 'preparation.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def main() -> None:
    """Parse storage and sample options, prepare files, and print sample counts.

    --metadata-only avoids the archive download. --all extracts every video.
    --sample-size sets a positive maximum, default 32. --revision pins a release.
    Errors exit nonzero; later runs reuse the recorded revision and Hub cache.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DEFAULT_DATA_DIR)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--metadata-only', action='store_true')
    group.add_argument('--all', action='store_true', dest='all_videos')
    parser.add_argument('--sample-size', type=int, default=32)
    parser.add_argument('--revision', default='')
    args = parser.parse_args()
    if args.sample_size < 1:
        parser.error('--sample-size must be positive')
    result = prepare(args.data_dir, args.sample_size, args.metadata_only, args.all_videos, args.revision)
    print(f"Prepared {result['verified_sample_count']} local display videos.", flush=True)


if __name__ == '__main__':
    main()
