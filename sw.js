/* 豬髀 多空雷達 — service worker
   只做 network passthrough（唔 cache），避免顯示舊數據；
   存在目的 = 令 Chrome 判定為可安裝 PWA。 */
self.addEventListener("install", (e) => { self.skipWaiting(); });
self.addEventListener("activate", (e) => { e.waitUntil(self.clients.claim()); });
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  e.respondWith(fetch(e.request));
});
