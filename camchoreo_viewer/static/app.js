'use strict';

const $ = id => document.getElementById(id);
const video = $('video');
let matches = [], selected = null, current = null, selectedSegment = null;
let listVersion = 0, detailVersion = 0, visibleLimit = 100, lastActive = -2;
let searchTimer;

function element(tag, text, className = '') {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

async function json(url) {
  return window.camchoreoSource.request(url);
}

function showError(error) {
  $('status').hidden = false;
  $('status').textContent = error.message;
}

function scopeMatches(labels) {
  return ($('scope').value !== 'single' || labels.length === 1)
    && ($('scope').value !== 'compound' || labels.length > 1)
    && (!$('label').value || labels.includes($('label').value));
}

function renderList() {
  $('video-list').replaceChildren();
  for (const item of matches.slice(0, visibleLimit)) {
    const button = element('button', '', `video-item${item.video_id === selected ? ' selected' : ''}`);
    button.type = 'button';
    button.dataset.id = item.video_id;
    button.append(element('strong', item.video_id),
      element('span', `${item.segment_count} intervals · ${item.single_label_count} single-label · ${Number(item.duration).toFixed(2)} s`),
      element('span', item.labels.join(' · ')));
    button.onclick = () => selectVideo(item.video_id).catch(showError);
    $('video-list').append(button);
  }
  if (matches.length > visibleLimit) {
    const more = element('button', 'Load more videos', 'load-more');
    more.onclick = () => { visibleLimit += 100; renderList(); };
    $('video-list').append(more);
  }
  if (!matches.length) $('video-list').append(element('p', 'No matching videos.', 'empty'));
  const position = matches.findIndex(item => item.video_id === selected);
  $('previous').disabled = position <= 0;
  $('next').disabled = position < 0 || position >= matches.length - 1;
}

async function refresh(preferred = selected) {
  const version = ++listVersion;
  const params = new URLSearchParams({q: $('search').value, scope: $('scope').value,
    label: $('label').value, availability: $('availability').value});
  const result = await json(`/api/videos?${params}`);
  if (version !== listVersion) return;
  matches = result.videos;
  visibleLimit = 100;
  $('matches').textContent = `${result.total.toLocaleString()} videos`;
  if (!matches.length) {
    ++detailVersion;
    video.pause();
    video.removeAttribute('src');
    video.load();
    current = null;
    selected = null;
    $('detail').hidden = true;
    $('status').hidden = false;
    $('status').textContent = 'No videos match these filters. Change a filter or select Reset.';
    renderList();
    return;
  }
  const target = matches.some(item => item.video_id === preferred) ? preferred : matches[0].video_id;
  await selectVideo(target);
}

async function selectVideo(id) {
  const version = ++detailVersion;
  video.pause();
  const result = await json(`/api/videos/${encodeURIComponent(id)}`);
  if (version !== detailVersion) return;
  current = result;
  selected = id;
  selectedSegment = null;
  lastActive = -2;
  history.replaceState(null, '', `#${encodeURIComponent(id)}`);
  $('title').textContent = id;
  $('meta').textContent = `${result.segment_count} intervals · ${Number(result.duration).toFixed(3)} s · ${result.is_doubt ? 'Hard sample (is_doubt=true)' : 'Normal sample'}`;
  $('original').textContent = JSON.stringify(result.record, null, 2);
  $('download').href = window.camchoreoSource.originalURL(id, result.record);
  $('download').download = `camchoreo-${id}.json`;
  $('segments').replaceChildren();
  $('timeline').replaceChildren();
  result.record.segments.forEach((segment, index) => {
    const labels = result.segment_labels[index];
    const compound = labels.length > 1;
    const card = element('article', '', `segment${compound ? ' compound' : ''}`);
    card.dataset.segment = index;
    const heading = element('div', '', 'segment-heading');
    const button = element('button', 'Play interval');
    button.type = 'button';
    button.disabled = !result.available;
    button.onclick = () => selectInterval(index);
    heading.append(element('strong', `${index + 1} · ${Number(segment.start_time).toFixed(3)}–${Number(segment.end_time).toFixed(3)} s`), button);
    card.append(heading, element('p', compound ? `${labels.length} simultaneous labels` : 'Exactly one movement label', 'kind'));
    for (const movement of segment.basic_movement) {
      const row = element('div', '', 'movement');
      row.append(element('span', [movement.type, movement.direction].filter(Boolean).join(' ')), element('small', `Speed: ${movement.speed ?? 'unspecified'}`));
      card.append(row);
    }
    if (scopeMatches(labels)) card.dataset.matches = 'true';
    const source = element('details', '');
    source.append(element('summary', 'Original interval JSON'), element('pre', JSON.stringify(segment, null, 2)));
    card.append(source);
    $('segments').append(card);
    const timeline = element('button', String(index + 1), compound ? 'compound' : '');
    timeline.type = 'button';
    timeline.dataset.segment = index;
    timeline.style.flexGrow = segment.end_time - segment.start_time;
    timeline.style.flexBasis = '0';
    timeline.title = `${Number(segment.start_time).toFixed(3)}–${Number(segment.end_time).toFixed(3)} s: ${labels.join(' + ')}`;
    timeline.setAttribute('aria-label', `Interval ${index + 1}: ${timeline.title}`);
    timeline.disabled = !result.available;
    timeline.onclick = () => selectInterval(index);
    $('timeline').append(timeline);
  });
  $('status').hidden = true;
  $('detail').hidden = false;
  $('media-error').hidden = result.available;
  $('media-error').textContent = result.available ? '' : window.camchoreoSource.isStatic
    ? 'Open this video with Choose video folder or Choose MP4 files above. Its annotations are available below.'
    : 'This video is not downloaded. Its complete annotations remain available. Prepare more samples or select Downloaded samples.';
  $('play').disabled = !result.available;
  $('whole').disabled = !result.available;
  if (result.media_url) video.src = result.media_url;
  else video.removeAttribute('src');
  video.load();
  video.playbackRate = Number($('speed').value);
  video.loop = $('loop').checked;
  $('playback').textContent = 'Whole video. Select an interval to play only that part.';
  renderList();
  updateActive();
}

function selectInterval(index) {
  if (!current?.available) return;
  selectedSegment = index;
  video.loop = false;
  const segment = current.record.segments[index];
  video.currentTime = segment.start_time;
  document.querySelectorAll('#segments .segment').forEach((card, i) => card.classList.toggle('selected', i === index));
  $('playback').textContent = `Interval ${index + 1}: ${Number(segment.start_time).toFixed(3)}–${Number(segment.end_time).toFixed(3)} s. ${$('loop').checked ? 'Loop is on.' : 'Playback stops at the interval end.'}`;
  video.play().catch(error => { $('playback').textContent = error.message; });
  updateActive();
}

function updateActive() {
  if (!current) return;
  const time = video.currentTime;
  const active = current.record.segments.findIndex(s => s.start_time <= time && time < s.end_time);
  if (active === lastActive) return;
  lastActive = active;
  document.querySelectorAll('[data-segment]').forEach(node => node.classList.toggle('active', Number(node.dataset.segment) === active));
  $('active-labels').textContent = active < 0 ? 'No annotation at this time.' : `Interval ${active + 1}: ${current.segment_labels[active].join(' + ')}`;
}

function enforceInterval() {
  if (current && selectedSegment !== null) {
    const segment = current.record.segments[selectedSegment];
    if (!video.paused && !video.seeking && video.currentTime < segment.start_time) {
      video.currentTime = segment.start_time;
    }
    if (video.currentTime >= segment.end_time || video.ended) {
      if ($('loop').checked) {
        video.currentTime = segment.start_time;
        if (video.paused) video.play().catch(error => { $('playback').textContent = error.message; });
      } else {
        video.pause();
        // Reassigning the same time causes another seek event in Chromium.
        const boundary = Math.min(segment.end_time, video.duration);
        if (Math.abs(video.currentTime - boundary) > 0.001) video.currentTime = boundary;
      }
    }
  }
  updateActive();
}

function togglePlay() {
  if (!current?.available) return;
  if (!video.paused) { video.pause(); return; }
  if (selectedSegment !== null) {
    const segment = current.record.segments[selectedSegment];
    if (video.currentTime < segment.start_time || video.currentTime >= segment.end_time) video.currentTime = segment.start_time;
  }
  video.play().catch(error => { $('playback').textContent = error.message; });
}

function navigate(offset) {
  const index = matches.findIndex(item => item.video_id === selected) + offset;
  if (matches[index]) selectVideo(matches[index].video_id).catch(showError);
}

$('play').onclick = togglePlay;
$('previous').onclick = () => navigate(-1);
$('next').onclick = () => navigate(1);
$('shuffle').onclick = () => {
  const candidates = matches.filter(item => item.video_id !== selected);
  if (candidates.length) selectVideo(candidates[Math.floor(Math.random() * candidates.length)].video_id).catch(showError);
};
$('whole').onclick = () => {
  selectedSegment = null;
  video.loop = $('loop').checked;
  document.querySelectorAll('.segment.selected').forEach(node => node.classList.remove('selected'));
  $('playback').textContent = 'Whole video. Select an interval to play only that part.';
};
$('speed').onchange = () => { video.playbackRate = Number($('speed').value); };
$('loop').onchange = () => { video.loop = selectedSegment === null && $('loop').checked; };
video.addEventListener('play', () => { $('play').textContent = 'Pause'; });
video.addEventListener('pause', () => { $('play').textContent = 'Play'; });
video.addEventListener('timeupdate', enforceInterval);
video.addEventListener('ended', enforceInterval);
video.addEventListener('seeked', updateActive);
video.addEventListener('error', () => {
  if (!current?.media_url) return;
  $('media-error').hidden = false;
  $('media-error').textContent = 'The browser could not decode this video. Try another downloaded sample.';
});
// Animation frames keep interval stopping closer to the boundary while visible.
function tick() { if (!video.paused) enforceInterval(); requestAnimationFrame(tick); }
requestAnimationFrame(tick);
for (const id of ['scope', 'label', 'availability']) $(id).onchange = () => refresh().catch(showError);
$('search').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => refresh().catch(showError), 180); };
$('reset').onclick = () => {
  clearTimeout(searchTimer);
  $('search').value = ''; $('scope').value = 'all'; $('label').value = ''; $('availability').value = window.camchoreoSource.defaultAvailability;
  refresh().catch(showError);
};
window.addEventListener('hashchange', () => {
  const id = decodeURIComponent(location.hash.slice(1));
  if (matches.some(item => item.video_id === id)) selectVideo(id).catch(showError);
});
document.addEventListener('keydown', event => {
  if (event.target.closest('input,select,button,a,summary,video,textarea,[contenteditable]')) return;
  if (event.code === 'Space') { event.preventDefault(); togglePlay(); }
  if (event.key === 'ArrowLeft') navigate(-1);
  if (event.key === 'ArrowRight') navigate(1);
});

async function start() {
  const summary = await json('/api/summary');
  $('inventory').textContent = `${summary.video_count.toLocaleString()} videos · ${summary.available_video_count.toLocaleString()} ${window.camchoreoSource.isStatic ? 'opened locally' : 'downloaded'}`;
  $('total-count').textContent = summary.segment_count.toLocaleString();
  $('single-count').textContent = summary.single_label_count.toLocaleString();
  $('compound-count').textContent = summary.compound_count.toLocaleString();
  $('merged-counts').textContent = `If adjacent intervals with identical movement labels are joined, there are ${summary.merged_label_count.toLocaleString()} clips in total and ${summary.merged_single_label_count.toLocaleString()} single-label clips. This ignores speed changes.`;
  $('provenance').replaceChildren(document.createTextNode(`Annotations: Dazhao Du et al., ddz16/CamChoreo · Revision: ${summary.provenance.revision || 'local files'} · `));
  const license = element('a', 'CC BY 4.0');
  license.href = 'https://creativecommons.org/licenses/by/4.0/';
  license.rel = 'noreferrer';
  license.target = '_blank';
  $('provenance').append(license, document.createTextNode(' · Display labels and counts are derived from the original annotations. Videos: non-commercial research.'));
  for (const row of summary.labels) {
    const option = element('option', `${row.label} (${row.segments})`);
    option.value = row.label;
    $('label').append(option);
  }
  const preferred = decodeURIComponent(location.hash.slice(1));
  // A direct link to a video outside the sample should still show its annotations.
  if (preferred) $('availability').value = '';
  await refresh(preferred);
}
if (window.camchoreoSource.isStatic) {
  $('choose-folder').onclick = () => $('local-folder').click();
  $('choose-files').onclick = () => $('local-files').click();
  for (const id of ['local-folder', 'local-files']) $(id).onchange = async event => {
    if (!event.target.files.length) return;
    try {
      video.pause();
      video.removeAttribute('src');
      video.load();
      const result = await window.camchoreoSource.openFiles(event.target.files);
      event.target.value = '';
      $('local-status').textContent = `Opened ${result.matched.toLocaleString()} matching videos. ${result.ignored.toLocaleString()} unrelated or duplicate files were skipped. Videos stay on your computer.`;
      const summary = await json('/api/summary');
      $('inventory').textContent = `${summary.video_count.toLocaleString()} videos · ${summary.available_video_count.toLocaleString()} opened locally`;
      $('availability').value = result.matched ? 'local' : '';
      await refresh();
    } catch (error) { showError(error); }
  };
}
start().catch(showError);
