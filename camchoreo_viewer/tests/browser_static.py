"""Check GitHub Pages behavior and local-only video playback in Chromium."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main() -> None:
    """Validate a served static export, including a GitHub project URL prefix.

    --url selects its deployed or local URL. --data-dir supplies authorized local
    MP4 samples for the file picker. --output receives screenshots and results.
    The test checks full annotation access, local playback, interval controls,
    filter agreement, original exports, file replacement, no video uploads, and
    mobile layout. It requires optional Playwright and Chromium. Assertions or
    browser errors exit nonzero. Dataset files remain unchanged.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1600, 'height': 1060})
        errors, requests = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda request: requests.append((request.method, request.url)))
        page.goto(args.url)
        expect(page.locator('#detail')).to_be_visible(timeout=60000)
        expect(page.locator('#matches')).to_have_text('4,229 videos')
        expect(page.locator('#local-media')).to_be_visible()
        expect(page.locator('#media-error')).to_be_visible()
        expect(page.locator('#play')).to_be_disabled()
        expect(page.locator('#single-count')).to_have_text('4,794')
        exported = page.request.get(args.url.rstrip('/') + '/data.json').json()
        local_ids = {path.stem for path in (args.data_dir / 'videos').glob('*.mp4')}
        chosen = next(detail for video_id, detail in exported['details'].items()
                      if video_id in local_ids and detail['segment_count'] > 1
                      and any(len(labels) > 1 for labels in detail['segment_labels']))
        video_id = chosen['video_id']
        page.locator('#local-folder').set_input_files(str(args.data_dir / 'videos'))
        expect(page.locator('#matches')).to_have_text(f'{len(local_ids):,} videos')
        expect(page.locator('#local-status')).to_contain_text(f'Opened {len(local_ids)} matching videos')
        page.evaluate('(id) => {location.hash = id;}', video_id)
        expect(page.locator('#title')).to_have_text(video_id)
        page.wait_for_function('document.getElementById("video").readyState >= 2')
        assert page.locator('#video').evaluate('v => v.currentSrc.startsWith("blob:")')
        media = page.locator('#video').evaluate('v => ({duration:v.duration,width:v.videoWidth,height:v.videoHeight})')
        assert media['width'] > 0 and media['duration'] > 0, media
        page.locator('#play').click()
        page.wait_for_function('document.getElementById("video").currentTime > .2')
        page.locator('#play').click()
        page.select_option('#speed', '0.5')
        assert page.locator('#video').evaluate('v => v.playbackRate === .5')
        page.select_option('#speed', '1')
        page.uncheck('#loop')
        first = chosen['record']['segments'][0]
        page.locator('#segments .segment').first.get_by_role('button', name='Play interval').click()
        page.locator('#video').evaluate('(v, end) => {v.currentTime = end-.1;}', first['end_time'])
        page.wait_for_function('document.getElementById("video").paused', timeout=10000)
        assert abs(page.locator('#video').evaluate('v => v.currentTime') - first['end_time']) < .2
        page.check('#loop')
        page.locator('#segments .segment').first.get_by_role('button', name='Play interval').click()
        page.locator('#video').evaluate('(v, end) => {v.currentTime = end-.1;}', first['end_time'])
        page.wait_for_function('(start) => {const v=document.getElementById("video"); return !v.paused && v.currentTime>=start && v.currentTime<start+.3;}', arg=first['start_time'], timeout=10000)
        page.locator('#play').click()
        page.locator('#whole').click()
        second_time = chosen['record']['segments'][1]['start_time'] + .05
        page.locator('#video').evaluate('(v,t) => {v.currentTime=t;}', second_time)
        expect(page.locator('#active-labels')).to_contain_text('Interval 2:')
        with page.expect_download() as event:
            page.locator('#download').click()
        original = json.loads(Path(event.value.path()).read_text())
        assert original == chosen['record']
        page.screenshot(path=str(args.output / 'desktop.png'), full_page=True)

        page.select_option('#scope', 'single')
        page.select_option('#label', 'Pan left')
        expected_ids = {video_id for video_id, detail in exported['details'].items()
                        if video_id in local_ids and any(labels == ['Pan left'] for labels in detail['segment_labels'])}
        expect(page.locator('#matches')).to_have_text(f'{len(expected_ids):,} videos')
        page.fill('#search', 'impossible-video-987654')
        expect(page.locator('#matches')).to_have_text('0 videos')
        page.locator('#reset').click()
        expect(page.locator('#matches')).to_have_text(f'{len(local_ids):,} videos')
        page.select_option('#availability', 'missing')
        expect(page.locator('#media-error')).to_be_visible()
        expect(page.locator('#play')).to_be_disabled()
        page.select_option('#availability', '')
        expect(page.locator('#matches')).to_have_text('4,229 videos')
        page.fill('#search', video_id)
        expect(page.locator('#title')).to_have_text(video_id)
        page.fill('#search', '')
        page.select_option('#availability', 'local')
        expect(page.locator('#matches')).to_have_text(f'{len(local_ids):,} videos')
        # Replace folder access with one selected file, then confirm old URLs are gone.
        page.locator('#local-files').set_input_files(str(args.data_dir / 'videos' / f'{video_id}.mp4'))
        expect(page.locator('#matches')).to_have_text('1 videos')
        expect(page.locator('#title')).to_have_text(video_id)
        page.wait_for_function('document.getElementById("video").readyState >= 2')
        page.set_viewport_size({'width': 390, 'height': 844})
        page.screenshot(path=str(args.output / 'mobile.png'), full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        network = [(method, url) for method, url in requests if not url.startswith('blob:')]
        assert all(method == 'GET' for method, url in network), network
        assert not any('/api/' in url or '/media/' in url for method, url in network), network
        assert not any(url.lower().split('?')[0].endswith('.mp4') for method, url in network), network
        assert not errors, errors
        result = {'url': args.url, 'video_id': video_id, 'media': media,
                  'javascript_errors': errors, 'network_requests': network,
                  'checks': ['all annotations', 'no-media state', 'folder picker', 'file picker',
                             'local-only decoding', 'play/pause', 'speed', 'interval stop/loop',
                             'seek and active labels', 'original JSON export', 'combined filters',
                             'empty results and reset', 'missing files', 'file replacement',
                             'no API/server dependency', 'no video upload', 'project URL prefix', 'mobile layout']}
        (args.output / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps(result, indent=2))
        browser.close()


if __name__ == '__main__':
    main()
