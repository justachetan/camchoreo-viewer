"""Export an annotation viewer for GitHub Pages without redistributing videos."""

import argparse
import json
import shutil
from pathlib import Path

from flask import render_template

from camchoreo_viewer.app import create_app
from camchoreo_viewer.data import DEFAULT_DATA_DIR


def export_site(data_dir: Path, output: Path) -> dict:
    """Write static HTML, browser assets, and attributed annotation data.

    Args:
        data_dir: Root with the complete original annotations.jsonl and optional
            provenance.json. Local videos are never copied to the export.
        output: Site directory to create or update. Use a dedicated directory.

    Returns:
        Exported video and interval counts. The output uses relative asset paths
        so GitHub Pages project URLs work. Playback uses user-selected local MP4
        files through browser object URLs, without an upload or a server.

    Raises:
        OSError: Required source files cannot be read or output cannot be written.
        ValueError: Annotations violate the dataset contract.
    """
    app = create_app(data_dir)
    dataset = app.config['DATASET']
    output.mkdir(parents=True, exist_ok=True)
    with app.test_request_context('/'):
        html = render_template('index.html', static_mode=True)
    (output / 'index.html').write_text(html.replace('="/static/', '="static/'))
    assets = Path(__file__).parent / 'static'
    (output / 'static').mkdir(exist_ok=True)
    for name in ('app.js', 'data-source.js', 'style.css'):
        shutil.copyfile(assets / name, output / 'static' / name)
    summary = dataset.summary()
    summary['available_video_count'] = 0
    # Export only public attribution fields, rather than arbitrary local metadata.
    summary['provenance'] = {key: dataset.provenance[key] for key in
                             ('repository', 'revision', 'annotation_sha256') if key in dataset.provenance}
    details = {video_id: dict(dataset.detail(video_id), available=False, media_url=None)
               for video_id in dataset.records}
    videos = [dict(item, available=False) for item in dataset.items.values()]
    data = {'summary': summary, 'videos': videos, 'details': details}
    (output / 'data.json').write_text(json.dumps(data, separators=(',', ':')) + '\n')
    (output / '.nojekyll').touch()
    return {'video_count': summary['video_count'], 'segment_count': summary['segment_count']}


def main() -> None:
    """Export --data-dir to required --output and print the exported counts.

    Only static annotation files are written. The command does not publish a
    site, authenticate visitors, upload videos, or copy local credentials.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export_site(args.data_dir, args.output), indent=2))


if __name__ == '__main__':
    main()
