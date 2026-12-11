"""Serve local CamChoreo videos with temporal camera-motion annotations."""

import argparse
import os
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_file

from camchoreo_viewer.data import DEFAULT_DATA_DIR, SCOPES, Dataset


def create_app(data_dir: str | Path = DEFAULT_DATA_DIR) -> Flask:
    """Build the read-only viewer from a local release directory.

    Args:
        data_dir: Root containing annotations.jsonl and optional videos/ files.

    Returns:
        Flask app with counts, filtered video lists, original JSON exports, and
        local MP4 byte ranges. Files load once; restart after preparing new data.

    Raises:
        FileNotFoundError: Annotations are missing; run camchoreo_viewer.prepare.
        ValueError: Source annotations violate the data index contract.
    """
    app = Flask(__name__)
    dataset = Dataset(data_dir)
    app.config['DATASET'] = dataset
    labels = {row['label'] for row in dataset.counts['labels']}

    @app.get('/')
    def index():
        """Return the viewer shell; the browser loads annotations through JSON."""
        return render_template('index.html')

    @app.get('/api/summary')
    def summary():
        """Return complete clip counts, local availability, and source revision."""
        return jsonify(dataset.summary())

    @app.get('/api/videos')
    def videos():
        """Return videos matching query, scope, label, and media availability.

        Invalid filters return HTTP 400. Filters apply together to one source
        segment. Matching videos retain their complete annotation timeline.
        """
        scope = request.args.get('scope', 'all')
        label = request.args.get('label', '')
        availability = request.args.get('availability', '')
        if scope not in SCOPES or label and label not in labels or availability not in ('', 'local', 'missing'):
            abort(400, description='Unknown annotation or media filter')
        matches = dataset.search(request.args.get('q', ''), scope, label, availability)
        return jsonify(total=len(matches), videos=matches)

    @app.get('/api/videos/<video_id>')
    def detail(video_id: str):
        """Return a video with original annotations, or download its source JSON."""
        if video_id not in dataset.records:
            abort(404)
        if request.args.get('download') == '1':
            response = jsonify(dataset.records[video_id])
            response.headers.set('Content-Disposition', 'attachment', filename=f'camchoreo-{video_id}.json')
            return response
        return jsonify(dataset.detail(video_id))

    @app.get('/media/<video_id>.mp4')
    def media(video_id: str):
        """Serve an indexed local MP4 with HTTP range support, or return 404."""
        path = dataset.paths.get(video_id)
        if path is None:
            abort(404)
        return send_file(path, mimetype='video/mp4', conditional=True)

    return app


def main() -> None:
    """Run the local viewer using CLI arguments and CAMCHOREO_DATA_DIR.

    --host defaults to loopback and --port to 8767. Debug and reload are off.
    Startup prints source interval counts and the browser URL. No network access
    or dataset writes occur while the viewer runs.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=Path(os.environ.get('CAMCHOREO_DATA_DIR', DEFAULT_DATA_DIR)))
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8767)
    args = parser.parse_args()
    app = create_app(args.data_dir)
    counts = app.config['DATASET'].summary()
    print(f"Loaded {counts['video_count']} videos, {counts['segment_count']} intervals, "
          f"{counts['single_label_count']} single-label intervals; "
          f"{counts['available_video_count']} local videos.", flush=True)
    print(f'Viewer: http://{args.host}:{args.port}', flush=True)
    app.run(host=args.host, port=args.port, threaded=True, debug=False)


if __name__ == '__main__':
    main()
