'use strict';

// Both hosts expose the same data interface. GitHub Pages reads a static export;
// the local Flask viewer keeps its JSON API and indexed media routes.
window.camchoreoSource = (() => {
  const isStatic = document.documentElement.dataset.mode === 'static';
  const files = new Map();
  const mediaURLs = new Map();
  let exported;
  let downloadURL;

  async function fetchJSON(url) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`Request failed (${response.status}).`);
    return response.json();
  }

  async function data() {
    if (!exported) exported = fetchJSON('data.json');
    return exported;
  }

  function available(item) {
    return {...item, available: files.has(item.video_id)};
  }

  async function request(path) {
    if (!isStatic) return fetchJSON(path);
    const source = await data();
    const url = new URL(path, location.origin);
    if (url.pathname === '/api/summary') {
      return {...source.summary, available_video_count: files.size};
    }
    if (url.pathname === '/api/videos') {
      const query = (url.searchParams.get('q') || '').trim().toLowerCase();
      const scope = url.searchParams.get('scope') || 'all';
      const label = url.searchParams.get('label') || '';
      const availability = url.searchParams.get('availability') || '';
      const videos = source.videos.filter(item => {
        const hasFile = files.has(item.video_id);
        if (availability && hasFile !== (availability === 'local')) return false;
        return source.details[item.video_id].segment_labels.some(labels => {
          if (scope === 'single' && labels.length !== 1) return false;
          if (scope === 'compound' && labels.length < 2) return false;
          if (label && !labels.includes(label)) return false;
          return !query || item.video_id.toLowerCase().includes(query) || labels.join(' ').toLowerCase().includes(query);
        });
      }).map(available);
      return {total: videos.length, videos};
    }
    const id = decodeURIComponent(url.pathname.slice('/api/videos/'.length));
    const detail = source.details[id];
    if (!detail) throw new Error('This video ID is absent from the annotation release.');
    if (files.has(id) && !mediaURLs.has(id)) mediaURLs.set(id, URL.createObjectURL(files.get(id)));
    return {...detail, available: files.has(id), media_url: mediaURLs.get(id) || null};
  }

  async function openFiles(selectedFiles) {
    const source = await data();
    for (const url of mediaURLs.values()) URL.revokeObjectURL(url);
    mediaURLs.clear();
    files.clear();
    let ignored = 0;
    for (const file of selectedFiles) {
      const id = file.name.replace(/\.mp4$/i, '');
      if (!/\.mp4$/i.test(file.name) || !Object.hasOwn(source.details, id) || files.has(id)) {
        ignored++;
        continue;
      }
      files.set(id, file);
    }
    return {matched: files.size, ignored};
  }

  function originalURL(id, record) {
    if (!isStatic) return `/api/videos/${encodeURIComponent(id)}?download=1`;
    if (downloadURL) URL.revokeObjectURL(downloadURL);
    downloadURL = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)], {type: 'application/json'}));
    return downloadURL;
  }

  return {isStatic, request, openFiles, originalURL,
    get defaultAvailability() { return !isStatic || files.size ? 'local' : ''; }};
})();
