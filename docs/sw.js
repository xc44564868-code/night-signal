/**
 * NightSignal Service Worker
 * - Strict relative ./ paths for GitHub Pages subpath hosting
 * - Network-First (with timeout fallback) for ./issues/index.json
 * - Stale-While-Revalidate for shell assets & issue JSONs
 * - LRU pruning keeping the latest 30 issue files in cache
 */

const SHELL_VERSION = 'ns-shell-2026-12-25-f78501a0';
const ISSUE_CACHE = 'ns-issues-v1';
const MAX_CACHED_ISSUES = 30;

const SHELL_ASSETS = [
  './',
  './index.html',
  './styles.css',
  './app.js',
  './db.js',
  './manifest.webmanifest',
  './icons/icon.svg',
  './icons/icon-192.png',
  './icons/icon-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(SHELL_VERSION)
      .then((cache) => cache.addAll(SHELL_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith('ns-shell-') && k !== SHELL_VERSION)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

async function fetchWithTimeout(request, ms = 4500) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  try {
    return await fetch(request, { signal: ctrl.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function pruneIssueCache(cache) {
  const keys = await cache.keys();
  const issueRequests = keys.filter((req) => /\/issues\/\d{4}-\d{2}-\d{2}\.json$/.test(req.url));
  if (issueRequests.length <= MAX_CACHED_ISSUES) return;
  const toDelete = issueRequests.slice(0, issueRequests.length - MAX_CACHED_ISSUES);
  await Promise.all(toDelete.map((req) => cache.delete(req)));
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Pass through EPUB downloads directly to network (never fall back to index.html)
  if (/\/epub\/[^/]+\.epub$/i.test(url.pathname)) return;

  // Network-First for ./issues/index.json so new issues appear promptly
  if (/\/issues\/index\.json$/.test(url.pathname)) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(ISSUE_CACHE);
        try {
          const fresh = await fetchWithTimeout(req, 4500);
          if (fresh && fresh.ok) {
            cache.put(req, fresh.clone());
          }
          return fresh;
        } catch {
          const cached = await cache.match(req);
          if (cached) return cached;
          return new Response(JSON.stringify({ issues: [] }), {
            status: 503,
            headers: { 'Content-Type': 'application/json; charset=utf-8' },
          });
        }
      })()
    );
    return;
  }

  // Stale-While-Revalidate + 30-issue LRU for individual issue JSONs
  if (/\/issues\/\d{4}-\d{2}-\d{2}\.json$/.test(url.pathname)) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(ISSUE_CACHE);
        const cached = await cache.match(req);
        const networkPromise = fetch(req)
          .then(async (resp) => {
            if (resp && resp.ok) {
              await cache.put(req, resp.clone());
              await pruneIssueCache(cache);
            }
            return resp;
          })
          .catch(() => null);
        return cached || (await networkPromise) || new Response('{}', { status: 503 });
      })()
    );
    return;
  }

  // Stale-While-Revalidate for app shell assets
  event.respondWith(
    (async () => {
      const cache = await caches.open(SHELL_VERSION);
      const cached = await cache.match(req);
      const networkPromise = fetch(req)
        .then((resp) => {
          if (resp && resp.ok) {
            cache.put(req, resp.clone());
          }
          return resp;
        })
        .catch(() => null);
      return cached || (await networkPromise) || caches.match('./index.html');
    })()
  );
});
