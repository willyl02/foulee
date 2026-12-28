// Accès à l'API locale de Foulée. Les requêtes qui modifient quelque chose
// portent l'en-tête X-Foulee, exigé par le serveur.

import { listen } from "./logos-marques.js";

const cache = new Map();
const CACHE_MS = 20000;
let profileId = null;  // profil pour lequel la page est ouverte (vérifié par le serveur à chaque requête)

/** Le serveur refuse ensuite toute requête si ce navigateur est passé sur un autre profil (autre onglet). */
export function setProfile(id) { profileId = id || null; }

// Depuis combien de secondes n'a-t-on plus rien touché ? Avant de se mettre à jour, le serveur regarde qui se sert de Foulée : une
// page ouverte puis oubliée ne compte pas, quelqu'un qui écrit depuis dix minutes, si (relais/presence.py).
let touchedAt = Date.now();
const touched = () => { touchedAt = Date.now(); };
for (const type of ["pointerdown", "touchstart", "keydown", "wheel"]) globalThis.addEventListener?.(type, touched, { capture: true, passive: true });
globalThis.document?.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") touched(); });
const headers = (more = {}) => ({ "X-Foulee-Geste": String(Math.max(0, Math.round((Date.now() - touchedAt) / 1000))),
  ...(profileId ? { "X-Foulee-Profil": profileId } : {}), ...more });

function url(path, params) {
  const query = new URLSearchParams();
  for (const [key, val] of Object.entries(params || {})) {
    if (val !== undefined && val !== null && val !== "") query.set(key, val);
  }
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

/** Une panne qui ne vient pas de ce qu'on a demandé (réseau coupé, serveur qui redémarre, maintenance) : la page le dit
 *  une fois, avec « Réessayer », au lieu de le répéter dans chaque tuile (app.js). */
function outage(text) { return Object.assign(new Error(text), { panne: true }); }

async function reach(path, options) {
  try { return await fetch(path, options); }
  catch (err) { throw outage(navigator.onLine === false ? "Pas de connexion à Internet." : "Foulée est injoignable : vérifie ta connexion à Internet."); }
}

/** La phrase à montrer quand le serveur dit non : la sienne si c'en est une, jamais son erreur brute. */
async function failure(response) {
  let data = null;
  try { data = await response.json(); } catch (e) { /* réponse non JSON */ }
  // Le profil de ce navigateur n'est plus valable (code changé ailleurs…) : retour à « Qui es-tu ? »
  if (response.status === 409 && data?.profil_requis) setTimeout(() => location.reload(), 30);
  // Foulée en ligne : session expirée ou fermée, retour à la page de connexion
  if (response.status === 401 && data?.connexion) location.href = data.connexion;
  const detail = typeof data?.detail === "string" && !/^(Not Found|Method Not Allowed)$/.test(data.detail) ? data.detail : "";
  if (response.status === 503 && data?.maintenance) return outage(detail);
  if ([502, 503, 504].includes(response.status) && !detail) return outage("Foulée redémarre ou ne répond pas : réessaie dans une minute.");
  if (detail) return new Error(detail);
  if (response.status === 422 || Array.isArray(data?.detail)) return new Error("Il manque une information, ou une valeur n'est pas valable.");
  if (response.status === 413) return new Error("Ce fichier est trop lourd.");
  if (response.status === 429) return new Error("Trop de demandes à la fois : attends une minute.");
  return new Error(response.status >= 500 ? "Foulée a rencontré une erreur : réessaie dans un moment." : `Foulée n'a pas pu répondre (erreur ${response.status}).`);
}

async function request(method, path, body) {
  const options = { method, headers: headers({ Accept: "application/json" }) };
  if (method !== "GET") {
    options.headers["X-Foulee"] = "1";
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
  }
  const response = await reach(path, options);
  if (!response.ok) throw await failure(response);
  return response.status === 204 ? null : listen(await response.json());
}

export function get(path, params, { fresh = false } = {}) {
  const key = url(path, params);
  const hit = cache.get(key);
  if (!fresh && hit && Date.now() - hit.at < CACHE_MS) return hit.promise;
  const promise = request("GET", key).catch((error) => { cache.delete(key); throw error; });
  cache.set(key, { at: Date.now(), promise });
  return promise;
}

export function clearCache() { cache.clear(); }
/** Un double-clic envoyait tout en double : deux codes d'invitation, deux séances types du même nom. La même demande,
 *  encore en route ou partie il y a moins d'une seconde, rend la réponse de la première. Refusée, elle se refait. */
const TWICE_MS = 900;
const sent = new Map();
export function post(path, body) {
  clearCache();
  const key = `${path} ${JSON.stringify(body ?? {})}`;
  if (sent.has(key)) return sent.get(key);
  const at = Date.now();
  const forget = () => { if (sent.get(key) === promise) sent.delete(key); };
  const promise = request("POST", path, body ?? {});
  sent.set(key, promise);
  promise.then(() => setTimeout(forget, Math.max(0, at + TWICE_MS - Date.now())), forget);
  return promise;
}
export const put = (path, body) => { clearCache(); return request("PUT", path, body ?? {}); };
export const del = (path) => { clearCache(); return request("DELETE", path); };

/** Envoi d'un fichier tel quel (photo de profil). */
export async function putBlob(path, blob) {
  clearCache();
  const response = await reach(path, { method: "PUT", body: blob,
    headers: headers({ "X-Foulee": "1", "Content-Type": blob.type || "application/octet-stream", Accept: "application/json" }) });
  if (!response.ok) throw await failure(response);
  return response.json();
}

/** Un fichier fabriqué par le serveur à partir d'un envoi JSON (séance de renfo en .fit) : {blob, name}. */
export async function postForFile(path, body) {
  const response = await reach(path, { method: "POST", headers: headers({ "X-Foulee": "1", "Content-Type": "application/json" }), body: JSON.stringify(body ?? {}) });
  if (!response.ok) throw await failure(response);
  const match = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "");
  return { blob: await response.blob(), name: match ? match[1] : "seance.fit" };
}
