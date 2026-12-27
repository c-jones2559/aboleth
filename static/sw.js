"use strict";
// Keeps the page itself on the device so it opens with no signal. The diary's contents are
// app.js's job. The server puts two lines above this: VERSION, which changes with any file here,
// and PAGE, the addresses to keep, each with the version in it.

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const files = await Promise.all(PAGE.map(async (address) => {
      const response = await fetch(address, { cache: "reload" });
      if (!response.ok || response.redirected) throw new Error(`Couldn't fetch ${address}`);
      return [address, response];
    }));
    // The page has to be the one that goes with the other files. If not, keep what we have
    // and try again next time.
    const html = await files.find(([address]) => address === "/")[1].clone().text();
    if (!html.includes(`/app.js?v=${VERSION}"`)) throw new Error("The page is from another version.");
    const cache = await caches.open(VERSION);
    for (const [address, response] of files) await cache.put(address, response);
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
  const address = url.pathname === "/" ? "/" : url.pathname + url.search;
  if (event.request.method !== "GET" || url.origin !== location.origin || !PAGE.includes(address)) return;
  event.respondWith(caches.match(address).then((kept) => kept || fetch(event.request)));
});
