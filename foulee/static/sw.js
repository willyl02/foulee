// Foulée : service worker minimal, pour installer l'interface comme une appli sur le téléphone et recevoir ses
// notifications. Il ne garde rien en cache : tes données restent sur le serveur. Quand il est injoignable (réseau coupé,
// mise à jour), il affiche une explication au lieu de la page d'erreur du navigateur.

const OFFLINE_PAGE = `<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Foulée</title>
<style>
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px;
         font: 16px/1.5 system-ui, sans-serif; background: #f2f5f3; color: #1b2420; }
  @media (prefers-color-scheme: dark) { body { background: #101614; color: #e4ebe7; } }
  main { max-width: 340px; }
  .logo { display: block; margin-bottom: 18px; }
  button { margin-top: 12px; font: inherit; padding: 8px 16px; border-radius: 8px; border: 0;
           background: #182020; color: #fff; }
  @media (prefers-color-scheme: dark) { button { background: #e4ebe7; color: #101614; } }
</style></head>
<body><main>
  <svg viewBox="0 0 32 32" width="48" height="48" class="logo" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#182020"/><rect x="8" y="6" width="5.5" height="20" rx="1.2" fill="#fff"/><rect x="8" y="6" width="16.5" height="5.5" rx="1.2" fill="#fff"/><rect x="8" y="14.5" width="12.5" height="5.5" rx="1.2" fill="#d3263a"/></svg>
  <h1 style="font-size:20px;margin:0 0 8px">Foulée est injoignable</h1>
  <p style="margin:0">Vérifie ta connexion à Internet, puis réessaie. Si elle marche, Foulée redémarre peut-être :
  attends une minute.</p>
  <button onclick="location.reload()">Réessayer</button>
</main></body></html>`;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return;
  event.respondWith(
    fetch(event.request).catch(() => new Response(OFFLINE_PAGE, {
      headers: { "Content-Type": "text/html; charset=utf-8" },
    })),
  );
});

// ------------------------------------------------------------------ « M'avertir sur ce téléphone » (js/avertir.js)
/** L'adresse à ouvrir, toujours chez Foulée. */
function inside(address) {
  const to = new URL(address || "/", self.location.origin);
  return new URL(to.pathname + to.search + to.hash, self.location.origin).href;
}

// Un iPhone récent montre la notification de lui-même ; ailleurs, c'est ici. Toujours montrer quelque chose, même illisible :
// un navigateur retire l'autorisation à qui reçoit sans rien afficher.
self.addEventListener("push", (event) => {
  let said = {};
  try { said = event.data.json().notification || {}; } catch (e) { /* on dit au moins qu'il y a du nouveau */ }
  event.waitUntil(self.registration.showNotification(said.title || "Foulée", {
    body: said.body || "Du nouveau dans Foulée.", lang: "fr", icon: "/static/icons/icon-192.png", badge: "/static/icons/badge-96.png",
    ...(said.tag ? { tag: said.tag, renotify: true } : {}), data: { url: inside(said.navigate) },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = inside(event.notification.data?.url);
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = windows.find((w) => new URL(w.url).pathname === new URL(url).pathname);
    if (!open) { await self.clients.openWindow(url); return; }
    try { await open.focus(); } catch (e) { /* le navigateur garde sa fenêtre où elle est : la page change quand même */ }
    try { await open.navigate(url); } catch (e) { await self.clients.openWindow(url); }
  })());
});

// Le navigateur a changé l'abonnement de lui-même : le dire à Foulée. Manqué ? Foulée le reprend en s'ouvrant.
self.addEventListener("pushsubscriptionchange", (event) => {
  event.waitUntil((async () => {
    const address = "/api/en-ligne/push";
    const known = await (await fetch(address, { credentials: "same-origin" })).json();
    const sub = event.newSubscription || await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: known.cle });
    await fetch(address, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Foulee": "1" }, body: JSON.stringify(sub) });
  })().catch(() => {}));
});
