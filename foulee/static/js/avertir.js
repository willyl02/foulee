// « M'avertir sur ce téléphone » (Réglages → Notifications, Foulée en ligne) : ce que fait le navigateur. Il s'abonne chez celui
// qui le fait (Google, Apple, Mozilla…), donne l'adresse à Foulée, et sw.js montre ce qui arrive. Un téléphone perd parfois cet
// abonnement sans le dire, un iPhone surtout : on le vérifie à chaque ouverture, et on le reprend si c'est ici qu'on l'avait voulu.
import * as api from "./api.js";
import * as F from "./format.js";
import { ask } from "./fenetres.js";
import { icon } from "./icons.js";
import { installed, platform } from "./installer.js";

const PATH = "/api/en-ligne/push";

// ------------------------------------------------------------------ ce que cet appareil sait faire
/** Où en est cet appareil : « ask » (le bouton), « on », « lost » (à reprendre), « blocked » (refusé dans ses réglages),
 *  « install » (un iPhone, d'abord l'écran d'accueil) ou « unsupported ». */
export function stateOf({ secure, worker, push, permission, ios, installed: home, here, wanted }) {
  if (!secure || !worker) return "unsupported";
  if (ios && !home) return "install";
  if (!push) return "unsupported";
  if (permission === "denied") return "blocked";
  if (permission === "granted") return here ? "on" : wanted ? "lost" : "ask";
  return "ask";
}

export function keyBytes(text) {
  const raw = atob(text.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (text.length % 4)) % 4));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** L'abonnement a-t-il été pris avec cette clé de Foulée ? Sinon le navigateur refuserait ses messages. */
export function sameKey(buffer, text) {
  if (!buffer) return false;
  const mine = new Uint8Array(buffer);
  const theirs = keyBytes(text);
  return mine.length === theirs.length && mine.every((b, i) => b === theirs[i]);
}

/** La notification touchée était pour un compte (``pour=compte-7``) ; ce téléphone peut en avoir plusieurs d'ouverts. */
export function forWhom(hash, users) {
  const [path, query = ""] = hash.split("?");
  const params = new URLSearchParams(query);
  const who = params.get("pour");
  if (!who) return null;
  params.delete("pour");
  const rest = params.toString();
  const account = users.find((u) => u.id === who);
  return { hash: rest ? `${path}?${rest}` : path, switchTo: account && !account.courant ? who : null, unknown: !account };
}

const flag = (boot) => `foulee-avertir:${boot.utilisateur?.id}`;
function wanted(boot, value) {
  try {
    if (value === undefined) return localStorage.getItem(flag(boot)) === "1";
    if (value) localStorage.setItem(flag(boot), "1"); else localStorage.removeItem(flag(boot));
  } catch (e) { /* navigation privée : à redemander au besoin */ }
  return false;
}

function here(boot, known) {
  return stateOf({ secure: window.isSecureContext, worker: "serviceWorker" in navigator, push: "PushManager" in window && "Notification" in window,
    permission: window.Notification?.permission || "default", ios: platform() === "ios", installed: installed(), here: known, wanted: wanted(boot) });
}

function thisDevice() {
  const ua = navigator.userAgent || "";
  if (/iPad/.test(ua) || (platform() === "ios" && !/iPhone/.test(ua)) || (/Android/.test(ua) && !/Mobile/.test(ua))) return "cette tablette";
  return /iPhone|Android/.test(ua) ? "ce téléphone" : "cet ordinateur";
}

// ------------------------------------------------------------------ s'abonner, arrêter
/** Le service worker est posé à l'ouverture (app.js) ; s'il n'a pas pu l'être, « ready » n'arrive jamais. */
function worker() {
  return Promise.race([navigator.serviceWorker.ready, new Promise((_, no) => {
    setTimeout(() => no(new Error("Ce navigateur n'a pas pu se préparer : recharge la page, puis réessaie.")), 8000);
  })]);
}

async function subscription(key) {
  const reg = await worker();
  let sub = await reg.pushManager.getSubscription();
  const taken = sub?.options?.applicationServerKey;   // un navigateur qui ne le dit pas : on garde son abonnement
  if (taken && !sameKey(taken, key)) { await sub.unsubscribe(); sub = null; }
  return sub || reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
}

async function turnOn(boot, key) {
  // d'abord l'autorisation, dans le geste même : un iPhone ne la demande que là
  const answer = await Notification.requestPermission();
  if (answer !== "granted") throw new Error(answer === "denied" ? "Tu as refusé les notifications : rien ne t'arrivera ici." : "Rien n'est changé : l'autorisation n'a pas été donnée.");
  const state = await api.post(PATH, (await subscription(key)).toJSON());
  wanted(boot, true);
  return state;
}

async function turnOff(boot) {
  const state = await api.del(PATH);
  wanted(boot, false);
  // un autre compte de ce téléphone s'en sert encore : le navigateur reste abonné, Foulée ne lui parle plus que de l'autre
  if (!state.reste) await (await (await worker()).pushManager.getSubscription())?.unsubscribe();
  return state;
}

/** À l'ouverture de Foulée, sans rien dire : l'abonnement voulu ici est-il toujours là ? */
export async function keepAlerts(boot) {
  const known = boot.en_ligne?.push;
  if (!known || !["on", "lost"].includes(here(boot, known.ici))) return;
  wanted(boot, true);                                 // Foulée s'en souvient, ce navigateur l'avait peut-être oublié
  try {
    const sub = await subscription(known.cle);
    if (known.ici && sub.endpoint.endsWith(known.ici)) return;
    boot.en_ligne.push.ici = (await api.post(PATH, sub.toJSON())).ici;
  } catch (e) { /* les réglages le diront, avec de quoi réactiver */ }
}

// ------------------------------------------------------------------ la carte des Réglages
const ALLOW = {
  ios: "Sur l'iPhone : <b>Réglages → Notifications → Foulée</b>, puis « Autoriser les notifications ».",
  android: "Touche l'icône à gauche de l'adresse, puis <b>Autorisations → Notifications</b>. Foulée est installé comme une appli ? Garde le doigt sur son icône, puis « Infos sur l'appli → Notifications ».",
  autre: "Clique sur l'icône à gauche de l'adresse, puis <b>Notifications → Autoriser</b>.",
};

/** ``data`` : l'état lu sur le serveur (GET /api/en-ligne/push). */
export function alertsCard(boot, data, last = "") {
  const device = thisDevice();
  const state = here(boot, data.ici);
  const others = data.appareils.filter((a) => !a.ici);
  const head = (sub) => `<div class="nf-head">${icon("bell")}<div><b>Sur ${device}</b><span>${sub}</span></div></div>`;
  const body = {
    ask: `${head("Sans rien installer. Toucher la notification ouvre la séance ou le message.")}
      <div class="inline-actions nf-push-go"><button class="btn btn-primary" type="button" data-push-on>${icon("bell")}M'avertir sur ${device}</button></div>`,
    lost: `${head("L'abonnement s'est perdu : ça arrive, surtout sur iPhone.")}
      <div class="inline-actions nf-push-go"><button class="btn btn-primary" type="button" data-push-on>${icon("reset")}Le reprendre</button></div>`,
    on: `${head("Toucher la notification ouvre la séance ou le message.")}
      <div class="nf-mail">${icon("check")}<span><b>${device.charAt(0).toUpperCase()}${device.slice(1)} est averti${device === "cette tablette" ? "e" : ""}</b></span></div>
      <div class="inline-actions nf-mail-actions"><button class="btn btn-small" type="button" data-push-test>${icon("bell")}Envoyer un essai</button>
        <button class="btn btn-ghost btn-small" type="button" data-push-off>${icon("close")}Arrêter ici</button>${last}</div>`,
    install: `${head("Sur iPhone et iPad, Apple demande d'abord que Foulée soit sur l'écran d'accueil.")}
      <ol class="nf-steps"><li>Ouvre cette page dans <b>Safari</b>, touche <b>Partager</b> (le carré avec une flèche), puis <b>« Sur l'écran d'accueil »</b>.</li>
        <li>Ouvre Foulée depuis sa <b>nouvelle icône</b>.</li><li>Reviens ici : <b>Menu → Réglages → Club et coach → Notifications</b>. Le bouton t'attend.</li></ol>`,
    blocked: `${head(`Les notifications de Foulée sont bloquées sur ${device}.`)}
      <p class="hint nf-note">${ALLOW[platform() === "ios" || platform() === "android" ? platform() : "autre"]} Puis recharge cette page.</p>`,
    unsupported: `${head("Ce navigateur ne sait pas recevoir de notifications.")}
      <p class="hint nf-note">Essaie avec Chrome, Edge, Firefox ou Safari, à jour ; ou garde l'e-mail, plus bas.</p>`,
  }[state];
  return `<div class="nf-card" data-alerts="${state}">${body}
    ${others.length ? `<div class="nf-devices"><b>${others.length > 1 ? "Avertis aussi" : "Averti aussi"}</b>${others.map((a) => `<div>${icon("bell")}<span>${F.escape(a.nom)}<small>depuis le ${F.escape(F.dateLong(a.cree_le.slice(0, 10)))}</small></span>
      <button class="btn btn-ghost btn-small" type="button" data-push-drop="${a.id}">Retirer</button></div>`).join("")}</div>` : ""}</div>`;
}

/** ``after(state)`` : ce que la page redessine ; ``stopNtfy()`` : quand ntfy marche déjà, pour ne pas sonner deux fois. */
export function wireAlerts(box, boot, data, { toast, after, ntfy = false, stopNtfy }) {
  const act = (selector, job) => box.querySelectorAll(selector).forEach((button) => button.addEventListener("click", async () => {
    button.disabled = true;
    try { await job(button); } catch (err) { toast(err.message, { error: true }); if (button.isConnected) button.disabled = false; }
  }));
  act("[data-push-on]", async () => {
    let state;
    try { state = await turnOn(boot, data.cle); } catch (err) { after(data); throw err; }
    boot.en_ligne.push = { cle: state.cle, ici: state.ici };
    after(state);
    await api.post(`${PATH}/essai`, {});
    toast("C'est fait : un essai arrive dans quelques secondes.");
    if (ntfy && await ask("Tu es déjà averti par ntfy. L'arrêter, pour ne pas recevoir chaque notification deux fois ?", "Arrêter ntfy")) stopNtfy();
  });
  act("[data-push-test]", async (button) => {
    await api.post(`${PATH}/essai`, {});
    toast("Essai envoyé : il arrive dans quelques secondes.");
    button.disabled = false;
    setTimeout(async () => { try { after(await api.get(PATH, null, { fresh: true })); } catch (e) { /* plus tard */ } }, 4000);
  });
  act("[data-push-off]", async () => {
    const state = await turnOff(boot);
    boot.en_ligne.push = { cle: state.cle, ici: null };
    after(state);
    toast("C'est arrêté : plus de notification ici.");
  });
  act("[data-push-drop]", async (button) => { after(await api.del(`${PATH}/${button.dataset.pushDrop}`)); toast("Cet appareil n'est plus averti."); });
}

export const readAlerts = () => api.get(PATH, null, { fresh: true });

/** À la fin de la mise en route : le même bouton, si cet appareil peut s'en servir tout de suite. */
export async function alertsPanel(box, boot, { toast }) {
  let data;
  try { data = await readAlerts(); } catch (e) { return; }
  const draw = (state) => { data = state; box.innerHTML = alertsCard(boot, data); wireAlerts(box, boot, data, { toast, after: draw }); };
  const state = here(boot, data.ici);
  if (state === "ask") draw(data);
  else if (state === "install") {
    box.innerHTML = `<p class="hint">Ouvre-le ensuite depuis son icône : <b>« M'avertir sur ${thisDevice()} »</b>, dans Réglages → Notifications, te préviendra d'une séance ou d'un message.</p>`;
  }
}
