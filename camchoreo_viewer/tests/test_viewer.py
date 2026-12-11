"""Exercise temporal clip counts, original annotations, preparation, and HTTP."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from camchoreo_viewer.app import create_app
from camchoreo_viewer.data import Dataset, intervals, read_records, statistics
from camchoreo_viewer.export import export_site
from camchoreo_viewer.prepare import extract_samples, sample_ids


def segment(start: float, end: float, *labels: tuple[str, str | None, str]) -> dict:
    """Build a source-format interval from seconds and type/direction/speed tuples."""
    return {'start_time': start, 'end_time': end,
            'basic_movement': [{'type': t, 'direction': d, 'speed': s} for t, d, s in labels],
            'special_movement': ['Handheld']}


def record(video_id: str, segments: list[dict]) -> dict:
    """Build an original source record for a safe ID and ordered intervals."""
    return {'video_id': video_id, 'local_path': f'./videos/{video_id}.mp4',
            'is_doubt': False, 'segments': segments}


class ViewerTests(unittest.TestCase):
    """Test counts and APIs with real temporary JSONL and byte-range media."""

    def setUp(self):
        """Create eight intervals with speed changes, compound labels, and a gap."""
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        pan = ('Pan', 'left', 'slow')
        self.rows = [
            record('alpha', [segment(0, 1, pan), segment(1, 2, ('Pan', 'left', 'fast')),
                             segment(2, 3, pan, ('Tilt', 'up', 'medium')),
                             segment(3, 4, ('Static', None, 'zero')),
                             segment(4, 5, ('Static', None, 'zero'))]),
            record('beta', [segment(0, .1, ('Free Fly', None, 'fast')),
                            segment(.2, .3, ('Free Fly', None, 'fast'))]),
            record('missing', [segment(0, 1, ('Truck', 'right', 'medium'), ('Follow', None, 'slow'))]),
        ]
        self.write_rows(self.rows)
        (self.root / 'videos').mkdir()
        self.media = bytes(range(128))
        (self.root / 'videos/alpha.mp4').write_bytes(self.media)
        (self.root / 'videos/beta.mp4').write_bytes(self.media)
        (self.root / 'videos/unindexed.mp4').write_bytes(self.media)
        self.app = create_app(self.root)
        self.client = self.app.test_client()

    def write_rows(self, rows: list[dict]):
        """Replace fixture annotations with the supplied source records as JSONL."""
        (self.root / 'annotations.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))

    def test_counts_separate_single_compound_and_merged_intervals(self):
        """Count all annotations, ignoring media availability and production tags."""
        result = self.client.get('/api/summary').get_json()
        for key, value in {'video_count': 3, 'segment_count': 8, 'single_label_count': 6,
                           'compound_count': 2, 'movement_instance_count': 10,
                           'merged_label_count': 6, 'merged_single_label_count': 4,
                           'available_video_count': 2}.items():
            self.assertEqual(result[key], value, key)
        self.assertAlmostEqual(result['annotated_seconds'], 6.2)
        self.assertAlmostEqual(result['single_label_seconds'], 4.2)
        self.assertEqual(result['labels_per_segment'], {'1': 6, '2': 2})

    def test_merge_ignores_speed_but_preserves_source_references_and_gaps(self):
        """Merge touching equal labels without joining gaps or changing source JSON."""
        original = copy.deepcopy(self.rows)
        merged = list(intervals(self.rows, merge_labels=True))
        self.assertEqual(merged[0]['segment_numbers'], [1, 2])
        self.assertEqual((merged[0]['start_time'], merged[0]['end_time']), (0, 2))
        self.assertEqual(merged[0]['labels'], ['Pan left'])
        self.assertEqual(len([r for r in merged if r['video_id'] == 'beta']), 2)
        self.assertEqual(self.rows, original)

    def test_duplicate_movement_entries_do_not_create_new_labels(self):
        """Count distinct type/direction labels while retaining source instances."""
        source = [record('repeat', [segment(0, 1, ('Pan', 'left', 'slow'), ('Pan', 'left', 'fast'))])]
        result = statistics(source)
        self.assertEqual(result['single_label_count'], 1)
        self.assertEqual(result['movement_instance_count'], 2)

    def test_combined_filters_match_one_segment(self):
        """A single-label Pan interval cannot supply a single-label Tilt match."""
        result = self.client.get('/api/videos?scope=single&label=Tilt+up').get_json()
        self.assertEqual(result['total'], 0)
        result = self.client.get('/api/videos?scope=compound&label=Tilt+up&q=PAN+LEFT').get_json()
        self.assertEqual([r['video_id'] for r in result['videos']], ['alpha'])
        self.assertEqual(self.client.get('/api/videos?availability=missing').get_json()['total'], 1)
        self.assertEqual(self.client.get('/api/videos?q=FREE+FLY').get_json()['videos'][0]['video_id'], 'beta')

    def test_original_export_and_missing_media(self):
        """Preserve all original fields, source order, speed, and production tags."""
        response = self.client.get('/api/videos/alpha?download=1')
        self.assertEqual(response.get_json(), self.rows[0])
        self.assertIn('attachment', response.headers['Content-Disposition'])
        detail = self.client.get('/api/videos/missing').get_json()
        self.assertEqual(detail['record'], self.rows[-1])
        self.assertIsNone(detail['media_url'])
        self.assertEqual(self.client.get('/media/missing.mp4').status_code, 404)

    def test_ranges_head_and_unindexed_media(self):
        """Serve byte ranges and HEAD while restricting media to indexed paths."""
        with self.client.get('/media/alpha.mp4', headers={'Range': 'bytes=10-19'}) as response:
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.data, self.media[10:20])
            self.assertEqual(response.headers['Content-Range'], 'bytes 10-19/128')
        with self.client.head('/media/alpha.mp4') as response:
            self.assertEqual(response.content_length, 128)
            self.assertEqual(response.data, b'')
        self.assertEqual(self.client.get('/media/alpha.mp4', headers={'Range': 'bytes=999-'}).status_code, 416)
        for path in ('/media/unindexed.mp4', '/media/annotations.jsonl', '/media/../annotations.jsonl', '/api/videos/unknown'):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_external_media_symlink_is_not_served(self):
        """Keep an indexed ID from exposing a file outside the dataset root."""
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / 'private.mp4'
            external.write_bytes(self.media)
            (self.root / 'videos/alpha.mp4').unlink()
            (self.root / 'videos/alpha.mp4').symlink_to(external)
            app = create_app(self.root)
            self.assertEqual(app.test_client().get('/media/alpha.mp4').status_code, 404)

    def test_bad_filters_and_assets(self):
        """Reject unsupported filters and serve the HTML, JavaScript, and CSS."""
        for query in ('scope=wrong', 'label=wrong', 'availability=wrong'):
            self.assertEqual(self.client.get('/api/videos?' + query).status_code, 400)
        self.assertIn(b'CamChoreo', self.client.get('/').data)
        for name in ('app.js', 'style.css'):
            with self.client.get('/static/' + name) as response:
                self.assertEqual(response.status_code, 200)

    def test_invalid_records_fail_explicitly(self):
        """Reject duplicate IDs, unsafe paths, empty labels, and invalid intervals."""
        variants = []
        for start, end in ((-1, 1), (1, 1), (0, float('nan')), (0, float('inf')), (0, '1')):
            variants.append([record('alpha', [segment(start, end, ('Static', None, 'zero'))])])
        variants.extend([
            [self.rows[0], self.rows[0]],
            [dict(self.rows[0], local_path='../private.mp4')],
            [dict(self.rows[0], video_id='../alpha')],
            [record('empty', [])], [record('empty', [segment(0, 1)])],
            [record('bad', [segment(0, 2, ('Pan', 'left', 'slow')), segment(1, 3, ('Static', None, 'zero'))])],
        ])
        for rows in variants:
            with self.subTest(rows=rows):
                self.write_rows(rows)
                with self.assertRaises(ValueError):
                    read_records(self.root / 'annotations.jsonl')

    def test_empty_annotations_have_zero_counts(self):
        """Keep a metadata-only empty release usable without inventing labels."""
        self.write_rows([])
        dataset = Dataset(self.root)
        self.assertEqual(dataset.summary()['segment_count'], 0)
        self.assertEqual(dataset.search(), [])

    def test_manifest_cli_uses_all_annotations(self):
        """Export six pure source intervals, or four merged runs, from real JSONL."""
        manifest = self.root / 'clips.jsonl'
        command = [sys.executable, '-m', 'camchoreo_viewer.analyze', '--data-dir', str(self.root),
                   '--manifest', str(manifest), '--single-label-only']
        for extra, expected in (([], 6), (['--merge-labels'], 4)):
            result = subprocess.run(command + extra, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout)['manifest_count'], expected)
            clips = [json.loads(line) for line in manifest.read_text().splitlines()]
            self.assertEqual(len(clips), expected)
            self.assertTrue(all(len(c['labels']) == 1 for c in clips))

    def test_sample_selection_is_deterministic_and_bounded(self):
        """Use source labels for sample coverage while respecting the file limit."""
        records = {r['video_id']: r for r in self.rows}
        self.assertEqual(sample_ids(records, 2), ['alpha', 'beta'])
        self.assertEqual(sample_ids(records, 100), ['alpha', 'beta', 'missing'])

    def test_static_export_has_annotations_and_no_local_media_or_private_metadata(self):
        """Export relative URLs and source annotations without videos or secrets."""
        (self.root / 'provenance.json').write_text(json.dumps({
            'repository': 'ddz16/CamChoreo', 'revision': 'test-revision',
            'annotation_sha256': 'test-digest', 'private_field': 'do-not-export',
        }))
        output = self.root / 'site'
        counts = export_site(self.root, output)
        self.assertEqual(counts, {'video_count': 3, 'segment_count': 8})
        data = json.loads((output / 'data.json').read_text())
        self.assertEqual(data['summary']['available_video_count'], 0)
        self.assertEqual(data['details']['alpha']['record'], self.rows[0])
        self.assertTrue(all(not row['available'] for row in data['videos']))
        self.assertNotIn('private_field', data['summary']['provenance'])
        html = (output / 'index.html').read_text()
        self.assertIn('data-mode="static"', html)
        self.assertIn('src="static/data-source.js"', html)
        self.assertNotIn('="/static/', html)
        self.assertEqual({p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()},
                         {'index.html', 'data.json', '.nojekyll', 'static/app.js',
                          'static/data-source.js', 'static/style.css'})

    def test_extract_reuses_verified_files_and_replaces_bad_content(self):
        """Extract selected ZIP members, retain other files, and repair corruption."""
        archive = self.root / 'videos.zip'
        with ZipFile(archive, 'w') as handle:
            handle.writestr('videos/alpha.mp4', self.media)
            handle.writestr('videos/beta.mp4', self.media)
        (self.root / 'videos/alpha.mp4').write_bytes(b'bad content')
        self.assertEqual(extract_samples(archive, self.root, ['alpha']), 1)
        path = self.root / 'videos/alpha.mp4'
        self.assertEqual(path.read_bytes(), self.media)
        timestamp = path.stat().st_mtime_ns
        extract_samples(archive, self.root, ['alpha'])
        self.assertEqual(path.stat().st_mtime_ns, timestamp)
        self.assertEqual((self.root / 'videos/beta.mp4').read_bytes(), self.media)

    def test_corrupt_zip_does_not_replace_existing_media(self):
        """Fail on CRC mismatch and remove partial data before replacing a sample."""
        archive = self.root / 'broken.zip'
        with ZipFile(archive, 'w') as handle:
            handle.writestr('videos/alpha.mp4', b'new video content')
        data = bytearray(archive.read_bytes())
        data[30 + len('videos/alpha.mp4')] ^= 1
        archive.write_bytes(data)
        with self.assertRaises(BadZipFile):
            extract_samples(archive, self.root, ['alpha'])
        self.assertEqual((self.root / 'videos/alpha.mp4').read_bytes(), self.media)
        self.assertFalse((self.root / 'videos/alpha.mp4.part').exists())


if __name__ == '__main__':
    unittest.main()
