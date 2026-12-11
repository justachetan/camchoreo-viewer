"""Validate local sample playback, temporal controls, exports, and mobile layout."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main() -> None:
    """Check a running viewer with real samples and save screenshots and results.

    --url selects the server, default http://127.0.0.1:8767. --output is required
    and receives PNG screenshots plus results.json. Optional Playwright and its
    Chromium browser must be installed. Checks include actual decoding, seeking,
    interval stop/loop, filter combinations, original export, missing files, URL
    navigation, and a 390-pixel layout. Assertion failures exit nonzero. Dataset
    files stay unchanged. Only selected samples establish playback evidence.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8767')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1600, 'height': 1060})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        summary = page.request.get(args.url + '/api/summary').json()
        local = page.request.get(args.url + '/api/videos?availability=local').json()['videos']
        chosen = next(item for item in local if item['segment_count'] > 1)
        detail = page.request.get(args.url + '/api/videos/' + chosen['video_id']).json()
        page.goto(args.url)
        expect(page.locator('#detail')).to_be_visible(timeout=60000)
        expect(page.locator('#matches')).to_have_text(f'{len(local):,} videos')
        expect(page.locator('#single-count')).to_have_text(f"{summary['single_label_count']:,}")
        page.evaluate('(id) => {location.hash = id;}', chosen['video_id'])
        expect(page.locator('#title')).to_have_text(chosen['video_id'])
        page.wait_for_function('document.getElementById("video").readyState >= 2')
        media = page.locator('#video').evaluate('v => ({duration:v.duration,width:v.videoWidth,height:v.videoHeight})')
        assert media['duration'] > 0 and media['width'] > 0, media
        page.screenshot(path=str(args.output / 'desktop.png'), full_page=True)
        page.locator('#play').click()
        page.wait_for_function('document.getElementById("video").currentTime > 0.2')
        page.locator('#play').click()
        assert page.locator('#video').evaluate('v => v.paused')
        page.select_option('#speed', '0.5')
        assert page.locator('#video').evaluate('v => v.playbackRate === 0.5')
        page.select_option('#speed', '1')

        # Exercise the last boundary before the video ends, using its real times.
        index = 0
        segment = detail['record']['segments'][index]
        page.uncheck('#loop')
        page.locator('#segments .segment').nth(index).get_by_role('button', name='Play interval').click()
        page.locator('#video').evaluate('(v, end) => {v.currentTime = end - 0.1;}', segment['end_time'])
        page.wait_for_function('document.getElementById("video").paused', timeout=10000)
        stopped = page.locator('#video').evaluate('v => v.currentTime')
        assert abs(stopped - segment['end_time']) < .2, stopped
        page.evaluate('window.seekCount = 0; document.getElementById("video").addEventListener("seeked", () => window.seekCount++);')
        page.wait_for_timeout(600)
        assert page.evaluate('window.seekCount') <= 2, 'Stopped interval keeps seeking'
        assert page.locator('#video').evaluate('v => !v.seeking')
        page.check('#loop')
        page.locator('#segments .segment').nth(index).get_by_role('button', name='Play interval').click()
        page.locator('#video').evaluate('(v, end) => {v.currentTime = end - 0.1;}', segment['end_time'])
        page.wait_for_function('(start) => {const v=document.getElementById("video"); return !v.paused && v.currentTime >= start && v.currentTime < start + 0.3;}', arg=segment['start_time'], timeout=10000)
        page.locator('#play').click()
        page.locator('#whole').click()
        assert page.locator('#video').evaluate('v => v.loop')
        target = detail['record']['segments'][1]['start_time'] + .05
        page.locator('#video').evaluate('(v, t) => {v.currentTime = t;}', target)
        page.wait_for_function('(t) => {const v=document.getElementById("video"); return !v.seeking && Math.abs(v.currentTime-t)<.05;}', arg=target)
        expect(page.locator('#active-labels')).to_contain_text('Interval 2:')
        with page.expect_download() as event:
            page.locator('#download').click()
        exported = json.loads(Path(event.value.path()).read_text())
        assert exported == detail['record']

        page.select_option('#scope', 'single')
        page.select_option('#label', 'Pan left')
        expected = page.request.get(args.url + '/api/videos?availability=local&scope=single&label=Pan+left').json()
        expect(page.locator('#matches')).to_have_text(f"{expected['total']:,} videos")
        page.fill('#search', 'this-cannot-match-any-video-987654')
        expect(page.locator('#matches')).to_have_text('0 videos')
        expect(page.locator('#detail')).to_be_hidden()
        page.locator('#reset').click()
        expect(page.locator('#matches')).to_have_text(f'{len(local):,} videos')
        expect(page.locator('#detail')).to_be_visible()
        page.select_option('#availability', 'missing')
        expect(page.locator('#media-error')).to_be_visible()
        expect(page.locator('#play')).to_be_disabled()
        expect(page.locator('#segments .segment').first).to_be_visible()
        page.screenshot(path=str(args.output / 'missing-media.png'), full_page=True)
        page.locator('#reset').click()
        expect(page.locator('#matches')).to_have_text(f'{len(local):,} videos')
        expect(page.locator('#title')).to_have_text(local[0]['video_id'])
        expect(page.locator('#detail')).to_be_visible()
        first = page.locator('#title').inner_text()
        page.locator('#next').click()
        expect(page.locator('#title')).not_to_have_text(first)
        page.locator('h1').click()
        page.keyboard.press('ArrowLeft')
        expect(page.locator('#title')).to_have_text(first)
        page.set_viewport_size({'width': 390, 'height': 844})
        page.screenshot(path=str(args.output / 'mobile.png'), full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile layout overflows'
        assert not errors, errors
        result = {'video_id': chosen['video_id'], 'media': media, 'stopped_time': stopped,
                  'javascript_errors': errors, 'summary': summary,
                  'checks': ['decoding', 'play/pause', 'speed', 'interval stop', 'stable stopped seek',
                             'interval loop', 'whole-video mode', 'seek and active labels',
                             'unchanged JSON export', 'combined filters', 'empty results',
                             'reset', 'missing media', 'navigation', 'URL hash', 'mobile layout']}
        (args.output / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps({key: value for key, value in result.items() if key != 'summary'}, indent=2))
        browser.close()


if __name__ == '__main__':
    main()
