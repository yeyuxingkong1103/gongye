const CACHE = 'weixu-static-v1';
const STATIC = ['./', './index.html', './styles.css', './app.js', './manifest.webmanifest', './icon.svg'];
const URLS = new Set(STATIC.map(path => new URL(path, self.registration.scope).href));
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(STATIC)));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith('weixu-static-') && key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  // 只拦截明确列出的静态文件，所有 API、鉴权及其他请求直达网络。
  if (request.method !== 'GET' || url.origin !== self.location.origin || request.headers.has('Authorization') || !URLS.has(url.href)) return;
  event.respondWith(fetch(request).then(response => {
    if (response.ok && response.type === 'basic') {
      const copy = response.clone();
      event.waitUntil(caches.open(CACHE).then(cache => cache.put(request, copy)));
    }
    return response;
  }).catch(async () => (await caches.match(request)) || Response.error()));
});
