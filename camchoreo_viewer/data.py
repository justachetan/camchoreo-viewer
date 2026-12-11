"""Load original CamChoreo records and count temporal camera-motion clips."""

import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

DEFAULT_DATA_DIR = Path('/share/hariharan/ac2538/cinenal-ssl/camchoreo-data')
REPOSITORY = 'ddz16/CamChoreo'
SCOPES = ('all', 'single', 'compound')


def movement_label(movement: Mapping) -> str:
    """Return a direction-aware label for one original movement mapping.

    The viewer and counts use type and direction, but exclude speed. Original
    type names, including Crane and Free Fly, remain unchanged. No input changes.
    """
    return ' '.join(str(movement[key]) for key in ('type', 'direction') if movement.get(key))


def segment_labels(segment: Mapping) -> tuple[str, ...]:
    """Return sorted distinct type/direction labels from a source segment.

    Only basic_movement defines the evaluated labels. special_movement contains
    separate production tags and does not determine single-label eligibility.
    """
    return tuple(sorted({movement_label(m) for m in segment['basic_movement']}))


def read_records(path: Path) -> dict[str, dict]:
    """Read and validate annotations.jsonl for counting and media indexing.

    Args:
        path: Local JSONL file with one original record per video.

    Returns:
        Records keyed by unique video_id. Original fields and list order remain
        unchanged. Times are finite seconds and segments cannot overlap.

    Raises:
        OSError: The annotation file cannot be read.
        ValueError: JSON, IDs, paths, movements, times, or ordering are invalid.
    """
    records = {}
    for row_number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        video_id = record['video_id']
        if not isinstance(video_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', video_id):
            raise ValueError(f'Invalid video ID at row {row_number}')
        if video_id in records:
            raise ValueError(f'Duplicate video ID: {video_id}')
        if record['local_path'] not in (f'./videos/{video_id}.mp4', f'videos/{video_id}.mp4'):
            raise ValueError(f'Unexpected video path: {record["local_path"]}')
        previous_end = 0
        if not record['segments']:
            raise ValueError(f'No segments: {video_id}')
        for segment in record['segments']:
            start, end = segment['start_time'], segment['end_time']
            if not all(isinstance(t, (int, float)) and math.isfinite(t) for t in (start, end)):
                raise ValueError(f'Non-finite or non-numeric time: {video_id}')
            if not 0 <= start < end or start < previous_end:
                raise ValueError(f'Invalid or overlapping interval: {video_id}')
            previous_end = end
            movements = segment['basic_movement']
            if not movements or any(not isinstance(m.get('type'), str) or not m['type'] for m in movements):
                raise ValueError(f'Empty movement label: {video_id}')
        records[video_id] = record
    return records


def intervals(records: Iterable[Mapping], merge_labels: bool = False) -> Iterable[dict]:
    """Yield clip specifications in source order without cutting video files.

    Args:
        records: Original per-video records; inputs are not changed.
        merge_labels: Join touching intervals with equal type/direction sets,
            regardless of speed or special tags. Never join across source videos
            or across a time gap. False keeps every source annotation boundary.

    Yields:
        Mappings with video_id, local_path, start/end seconds, labels, and 1-based
        source segment numbers. Intervals use [start, end) time semantics.
    """
    for record in records:
        pending = None
        for number, segment in enumerate(record['segments'], 1):
            labels = list(segment_labels(segment))
            if (merge_labels and pending and pending['end_time'] == segment['start_time']
                    and pending['labels'] == labels):
                pending['end_time'] = segment['end_time']
                pending['segment_numbers'].append(number)
                continue
            if pending is not None:
                yield pending
            pending = {
                'video_id': record['video_id'], 'local_path': record['local_path'],
                'start_time': segment['start_time'], 'end_time': segment['end_time'],
                'labels': labels, 'segment_numbers': [number],
            }
        if pending is not None:
            yield pending


def statistics(records: Iterable[Mapping]) -> dict:
    """Return counts and durations for stored intervals and merged label runs.

    Args:
        records: Original per-video mappings, consumed once and kept locally.

    Returns:
        JSON-ready counts, seconds, movement histogram, and per-label counts.
        Single-label means one distinct type/direction label, including Static.
        Movement instances count original basic_movement entries. Special tags
        are excluded. No duration threshold or boundary padding is applied.
    """
    records = list(records)
    clips = list(intervals(records))
    merged = list(intervals(records, merge_labels=True))
    singles = [clip for clip in clips if len(clip['labels']) == 1]
    histogram = Counter(len(clip['labels']) for clip in clips)
    label_counts = Counter(label for clip in clips for label in clip['labels'])
    single_counts = Counter(clip['labels'][0] for clip in singles)
    return {
        'video_count': len(records), 'segment_count': len(clips),
        'single_label_count': len(singles), 'compound_count': len(clips) - len(singles),
        'movement_instance_count': sum(len(s['basic_movement']) for r in records for s in r['segments']),
        'merged_label_count': len(merged),
        'merged_single_label_count': sum(len(c['labels']) == 1 for c in merged),
        'annotated_seconds': sum(c['end_time'] - c['start_time'] for c in clips),
        'single_label_seconds': sum(c['end_time'] - c['start_time'] for c in singles),
        'labels_per_segment': dict(sorted(histogram.items())),
        'labels': [{'label': label, 'segments': count, 'single_label_segments': single_counts[label]}
                   for label, count in sorted(label_counts.items())],
    }


class Dataset:
    """Keep source annotations and an allowlist of local videos for the viewer."""

    def __init__(self, root: str | Path):
        """Read root/annotations.jsonl and optional provenance once at startup.

        Args:
            root: Dataset directory with optional videos/<video_id>.mp4 files.

        The index preserves missing videos. It excludes symlinks that resolve
        outside the dataset root. Invalid annotations raise ValueError; missing
        annotations raise FileNotFoundError. Construction does not write files.
        """
        self.root = Path(root).resolve()
        self.records = read_records(self.root / 'annotations.jsonl')
        self.paths = {}
        self.items = {}
        for video_id, record in sorted(self.records.items()):
            path = (self.root / 'videos' / f'{video_id}.mp4').resolve()
            if path.is_relative_to(self.root) and path.is_file():
                self.paths[video_id] = path
            labels = [segment_labels(s) for s in record['segments']]
            self.items[video_id] = {
                'video_id': video_id, 'segment_count': len(labels),
                'single_label_count': sum(len(s) == 1 for s in labels),
                'labels': sorted({label for s in labels for label in s}),
                'duration': record['segments'][-1]['end_time'],
                'is_doubt': record.get('is_doubt', False), 'available': video_id in self.paths,
            }
        provenance = self.root / 'provenance.json'
        self.provenance = json.loads(provenance.read_text()) if provenance.exists() else {}
        self.counts = statistics(self.records.values())

    def summary(self) -> dict:
        """Return complete annotation counts, local media counts, and provenance."""
        return dict(self.counts, available_video_count=len(self.paths), provenance=self.provenance)

    def search(self, query: str = '', scope: str = 'all', label: str = '', availability: str = '') -> list[dict]:
        """Return video summaries with at least one segment matching all filters.

        Args:
            query: Case-insensitive substring of ID or matching segment labels.
            scope: all, single (one active label), or compound (several labels).
            label: Exact type/direction label, or empty for any label.
            availability: Empty for all, local for downloaded, missing otherwise.

        Results remain sorted by ID. A matching video returns its complete
        annotation timeline in detail(); filters never remove original labels.
        """
        query = query.strip().casefold()
        matches = []
        for video_id, item in self.items.items():
            if availability and item['available'] != (availability == 'local'):
                continue
            for segment in self.records[video_id]['segments']:
                labels = segment_labels(segment)
                if scope == 'single' and len(labels) != 1 or scope == 'compound' and len(labels) < 2:
                    continue
                if label and label not in labels:
                    continue
                if query and query not in video_id.casefold() and query not in ' '.join(labels).casefold():
                    continue
                matches.append(item)
                break
        return matches

    def detail(self, video_id: str) -> dict:
        """Return a selected video summary, unchanged source record, and labels.

        video_id must exist in records; an absent ID raises KeyError. Media URLs
        refer only to local allowlisted files. The original record is not changed.
        """
        return dict(self.items[video_id], record=self.records[video_id],
                    segment_labels=[list(segment_labels(s)) for s in self.records[video_id]['segments']],
                    media_url=f'/media/{video_id}.mp4' if video_id in self.paths else None)
