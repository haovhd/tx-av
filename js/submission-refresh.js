(() => {
  'use strict';
  const cacheKey = 'ltx.libraryLinks.v1';
  const originalFetch = window.fetch.bind(window);

  function readCache() {
    try {
      const value = JSON.parse(localStorage.getItem(cacheKey) || 'null');
      return Array.isArray(value?.items) ? value.items : [];
    } catch {
      return [];
    }
  }

  function mergeLinks(...groups) {
    const all = groups.flatMap((rows) => Array.isArray(rows) ? rows : []);
    const seen = new Set();
    const items = [];
    for (let i = all.length - 1; i >= 0; i--) {
      const row = all[i];
      const key = String(row?.id || row?.link || '');
      if (!key || seen.has(key)) continue;
      seen.add(key);
      items.unshift(row);
    }
    return items;
  }

  function remember(rows) {
    const items = mergeLinks(readCache(), rows);
    try {
      localStorage.setItem(cacheKey, JSON.stringify({saved_at: Date.now(), items}));
    } catch {}
    return items;
  }

  window.fetch = async (...args) => {
    const response = await originalFetch(...args);
    let url;
    try {
      const input = args[0];
      url = new URL(typeof input === 'string' ? input : input.url, location.href);
    } catch {
      return response;
    }
    if (url.origin !== location.origin || !response.ok) return response;

    if (url.pathname === '/api/library-links') {
      try {
        const payload = await response.clone().json();
        const remote = payload?.data?.items;
        if (Array.isArray(remote)) {
          payload.data.items = remember(remote);
          const headers = new Headers(response.headers);
          headers.delete('content-length');
          return new Response(JSON.stringify(payload), {
            status: response.status,
            statusText: response.statusText,
            headers,
          });
        }
      } catch {}
    }

    if (url.pathname === '/api/submissions') {
      try {
        const payload = await response.clone().json();
        const submitted = payload?.data?.items;
        if (Array.isArray(submitted) && submitted.length) {
          remember(submitted);
          setTimeout(() => location.reload(), 1200);
        }
      } catch {}
    }
    return response;
  };
})();
