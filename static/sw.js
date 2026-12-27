"use strict";
// Keeps the page itself on the device so it opens with no signal. The diary's contents are
// app.js's job. The server puts `const VERSION` above this line, and it changes with any file here.

const PAGE = ["/", "/app.js", "/merge.js", "/style.css", "/icon.png", "/manifest.json"];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(VERSION);
    await Promise.all(PAGE.map(async (path) => {
      const response = await fetch(path, { cache: "reload" });
      if (!response.ok || response.redirected) throw new Error(`Couldn't fetch ${path}`);
      await cache.put(path, response);
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) if (name !== VERSION) await caches.delete(name);
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin || !PAGE.includes(url.pathname)) return;
  event.respondWith(caches.match(url.pathname).then((kept) => kept || fetch(event.request)));
});
