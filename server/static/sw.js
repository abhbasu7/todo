// TodoWiz (V4) service worker — caches the app shell so it works
// offline on the phone, plus the last good GET /api/projects and
// /api/tasks responses as a read-only snapshot (DES-22 Phase A).
// Bump CACHE when you ship a new version, or the phone will keep
// serving the old one. The snapshot cache is NOT bumped with the
// shell, so shipping a new version does not wipe the offline data.
const CACHE = 'todo-v4-3';
const SNAP_CACHE = 'todo-v4-snap-1';
const ASSETS = ['./', './index.html', './app.css', './app.js', './manifest.json', './icon-180.png', './icon-192.png', './icon-512.png', './privacy.html', './terms.html'];

// GET endpoints whose last good response is snapshotted: the
// projects list, the tasks list (any query string), and single
// tasks (the app refetches those individually for subtasks).
function isSnapshotPath(pathname){
  return pathname === '/api/projects' || pathname === '/api/tasks' || /^\/api\/tasks\/[^/]+$/.test(pathname);
}

// Network-first snapshot: a live ok response refreshes the
// cached copy and is returned as-is; a non-ok response (401,
// 500, ...) is returned untouched, so a signed-out user never
// sees the snapshot. Only when the network itself fails is the
// cached copy served, rebuilt with an X-Todowiz-Snapshot header
// so the app knows it is rendering stale, read-only data.
async function snapshotFetch(request){
  const cache = await caches.open(SNAP_CACHE);
  let res;
  try{ res = await fetch(request); }
  catch(err){
    const hit = await cache.match(request);
    if(!hit) throw err;
    const headers = new Headers(hit.headers);
    headers.set('X-Todowiz-Snapshot', '1');
    return new Response(await hit.blob(), { status: hit.status, statusText: hit.statusText, headers });
  }
  if(res.ok){ try{ await cache.put(request, res.clone()); }catch(e){} }
  return res;
}

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE && k !== SNAP_CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method === 'GET' && url.origin === self.location.origin && isSnapshotPath(url.pathname)) {
    e.respondWith(snapshotFetch(e.request));
    return;
  }
  if (e.request.method !== 'GET') return;
  // All other API traffic is never cached; it goes to the network.
  if (url.pathname.startsWith('/api/')) return;
  e.respondWith(
    caches.match(e.request).then(hit => hit || fetch(e.request).then(res => {
      if (res.ok && new URL(e.request.url).origin === self.location.origin) {
        const copy = res.clone();
        caches.open(CACHE).then(c => c.put(e.request, copy));
      }
      return res;
    }).catch(() => caches.match('./index.html')))
  );
});
