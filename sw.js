/* DRJ Stock service worker.
 *
 * Caches only the app shell: the manifest and the icons. Nothing else.
 *
 * The page itself and the stock data are always fetched from the network, so an
 * installed icon can never show a stale figure. The figures on this page are the
 * whole point of it, and a cached copy of yesterday's numbers would be worse than
 * a slow open. A navigation that cannot reach the network fails rather than
 * falling back to a cached page.
 */

var SHELL_CACHE = 'drj-stock-shell-v1';

var SHELL_ASSETS = [
  'manifest.webmanifest',
  'icon-192.png',
  'icon-512.png',
  'icon-maskable-512.png',
  'apple-touch-icon.png'
];

/* Data and document paths that must never be served from a cache. */
var ALWAYS_NETWORK = ['stock-data.json'];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then(function (cache) { return cache.addAll(SHELL_ASSETS); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys()
      .then(function (keys) {
        return Promise.all(keys.map(function (key) {
          if (key !== SHELL_CACHE) return caches.delete(key);
        }));
      })
      .then(function () { return self.clients.claim(); })
  );
});

function shellAssetFor(requestUrl) {
  for (var i = 0; i < SHELL_ASSETS.length; i++) {
    if (requestUrl.pathname.slice(-SHELL_ASSETS[i].length) === SHELL_ASSETS[i]) {
      return SHELL_ASSETS[i];
    }
  }
  return null;
}

function isAlwaysNetwork(requestUrl) {
  for (var i = 0; i < ALWAYS_NETWORK.length; i++) {
    if (requestUrl.pathname.slice(-ALWAYS_NETWORK[i].length) === ALWAYS_NETWORK[i]) {
      return true;
    }
  }
  return false;
}

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET') return;

  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  /* The document and the data are network-only, always. */
  if (request.mode === 'navigate' || isAlwaysNetwork(url)) {
    event.respondWith(fetch(request, { cache: 'no-store' }));
    return;
  }

  /* The shell is cache-first, with the network filling any gap. */
  var asset = shellAssetFor(url);
  if (asset) {
    event.respondWith(
      caches.match(asset).then(function (hit) {
        return hit || fetch(request).then(function (response) {
          if (response && response.ok) {
            var copy = response.clone();
            caches.open(SHELL_CACHE).then(function (cache) { cache.put(asset, copy); });
          }
          return response;
        });
      })
    );
  }
});
