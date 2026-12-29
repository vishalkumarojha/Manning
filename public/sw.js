// Cache only public, non-personal interface assets. Never cache API responses.
const VERSION='manning-shell-v041-integration';
const SHELL=['/style.css','/app.js','/manifest.webmanifest','/icon-192.png','/icon-512.png'];
self.addEventListener('install',event=>event.waitUntil(caches.open(VERSION).then(c=>c.addAll(SHELL))));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('manning-shell-')&&k!==VERSION).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',event=>{let u=new URL(event.request.url);if(event.request.method!=='GET'||u.origin!==self.location.origin||!SHELL.includes(u.pathname))return;event.respondWith(fetch(event.request).catch(()=>caches.match(event.request)))});

self.addEventListener('message',event=>{if(event.data==='SKIP_WAITING')self.skipWaiting()});
