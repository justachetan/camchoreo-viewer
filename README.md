# CamChoreo scene viewer

Browse temporal camera-motion annotations from
[CamChoreo](https://huggingface.co/datasets/ddz16/CamChoreo), the benchmark in
[CamChoreo: Understanding Compositional Camera Motion over Time](https://arxiv.org/abs/2608.10932).

**Open the viewer: https://justachetan.github.io/camchoreo-viewer/**

The site includes annotations for all 4,229 benchmark videos. To play video,
select **Choose video folder** and open your extracted CamChoreo `videos/`
directory. You can also select individual MP4 files. The browser reads these
files on your computer. It does not upload them. Refreshing the page clears file
access, so select the files again after a refresh.

## Get videos

Request access at the [official dataset page](https://huggingface.co/datasets/ddz16/CamChoreo).
After approval, download `videos.zip` and extract it. This repository and its
GitHub Pages site do not redistribute videos. The dataset card does not grant
video redistribution rights.

## Inspect annotations

- Search video IDs and movement labels.
- Filter intervals with one label or several labels at the same time.
- Select an interval to play only that part of an opened video.
- Change speed, loop the interval, or return to whole-video playback.
- Inspect original interval JSON or download the complete source video record.
- Use the arrow buttons or keyboard arrows to change videos.

The selected video always shows its full annotation timeline. Filters find a
video with a matching interval; they do not remove other intervals or labels.
Playback uses browser time seeking, so interval stops are not exact frame cuts.

## What do the clip counts mean?

An **interval** is a continuous part of a video with one annotation record.
An interval can have several movement labels.

For example:

| Time | Labels |
| --- | --- |
| 0–2 seconds | Pan left |
| 2–4 seconds | Pan left and Tilt up |
| 4–6 seconds | Static |

Cutting this video at each boundary gives **three clips in total**. **Two clips
have exactly one label**. The middle clip has two movements at the same time.
Cutting it into shorter time pieces cannot separate those movements.

The complete benchmark gives:

| Cut rule | All clips | Clips with exactly one label |
| --- | ---: | ---: |
| Keep every source interval | 8,591 | 4,794 |
| Join touching intervals with identical movement labels, ignoring speed changes | 7,939 | 4,247 |

The 4,794 single-label intervals include 1,944 Static intervals. Removing Static
leaves 2,850 moving-camera intervals. A label uses type and direction from
`basic_movement`. Speed and production tags remain visible as separate attributes.
No minimum duration or boundary trimming is applied. These counts describe
possible cuts; the viewer does not create new video files.

The release contains 21 type/direction labels, including Free Fly. Crane means
Pedestal. The viewer preserves original names and fields. The separate training
corpus is [not publicly released](https://github.com/ddz16/CamDistill#4-prepare-training-data),
so these counts cover the benchmark only.

## Run the local Flask version

Use Python 3.11 or later:

```bash
python -m pip install -r camchoreo_viewer/requirements.txt
python -m camchoreo_viewer.prepare --data-dir /path/to/camchoreo-data
python -m camchoreo_viewer.app --data-dir /path/to/camchoreo-data
```

Open `http://127.0.0.1:8767`. Preparation uses an existing Hugging Face login or
`HF_TOKEN`. It downloads the complete 6.09 GB archive because the source provides
one ZIP, then extracts 32 samples by default. Use `--sample-size N`, `--all`, or
`--metadata-only` to change preparation. Revisions and hashes are recorded in the
data directory. The Flask app serves local indexed videos with byte ranges.

## Reproduce counts or rebuild Pages

```bash
python -m camchoreo_viewer.analyze --data-dir /path/to/camchoreo-data
python -m camchoreo_viewer.analyze --data-dir /path/to/camchoreo-data \
  --single-label-only --manifest /path/to/single-label-clips.jsonl
python -m camchoreo_viewer.export --data-dir /path/to/camchoreo-data --output docs
```

Commit and push the rebuilt `docs/` directory to `main`. GitHub Pages serves
`main:/docs`. All asset paths work under a project URL. No Python server, access
token, or video file is needed by the hosted page.

## Validation

```bash
python -m unittest discover -s camchoreo_viewer/tests -v
```

All 15 tests passed. Optional `browser_smoke.py` validates the local Flask app.
Optional `browser_static.py` validates static hosting and actual local-file
playback. Both browser checks require Playwright and Chromium; they take an
output directory for screenshots and results. Static checks cover folder and
file selection, real decoding, interval stop/loop, filters, source export,
replacement of opened files, a project URL prefix, mobile layout, and absence of
video uploads. Playback checks cover selected samples, not every released video.

## Annotation source and attribution

Original annotations: **Dazhao Du et al., CamChoreo**,
[ddz16/CamChoreo](https://huggingface.co/datasets/ddz16/CamChoreo), under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The original source records retain their fields. The exported index, movement
display labels, and counts are derived from those records.

- Source revision: `1345a31a9652e9c494cf17d10103348c508af4be`.
- Annotation SHA-256: `7174c2cbac4c322036cecbb2edfac9c4af587d64a6dd675044d6deaaf16331d5`.
- Paper: https://arxiv.org/abs/2608.10932.
- Project: https://ddz16.github.io/cammotion.github.io/.

Source video owners retain copyright. Obtain videos through the official
approved download and follow its non-commercial research terms. Videos are not
included in this repository or in its Pages site.
