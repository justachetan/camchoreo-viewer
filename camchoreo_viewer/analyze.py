"""Count CamChoreo temporal clips and optionally write a clip manifest."""

import argparse
import hashlib
import json
from pathlib import Path

from camchoreo_viewer.data import DEFAULT_DATA_DIR, intervals, read_records, statistics


def main() -> None:
    """Print counts and optionally export interval specifications as JSONL.

    --data-dir selects annotations.jsonl. --manifest writes one row per stored
    interval, or per label run with --merge-labels. --single-label-only excludes
    compound rows from the manifest. The summary always counts the entire file.
    No video files are cut. Original annotations and video files stay unchanged.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--merge-labels', action='store_true')
    parser.add_argument('--single-label-only', action='store_true')
    args = parser.parse_args()
    path = args.data_dir / 'annotations.jsonl'
    records = read_records(path)
    result = statistics(records.values())
    result['annotation_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    if args.manifest:
        with args.manifest.open('w') as handle:
            count = 0
            for clip in intervals(records.values(), args.merge_labels):
                if args.single_label_only and len(clip['labels']) != 1:
                    continue
                handle.write(json.dumps(clip) + '\n')
                count += 1
        result['manifest_count'] = count
        result['manifest'] = str(args.manifest)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
