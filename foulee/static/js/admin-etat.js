// Page d'administration, rubrique « Serveur » : ce que disent les mesures (relais/supervision.py). Que des calculs et des
// textes, sans toucher à la page : tests/test_admin_js.py les essaie, et admin-serveur.js les dessine.
import * as F from "./format.js";

const UNITS = ["o", "ko", "Mo", "Go", "To"];
/** « 40,2 Go », « 832 Mo » : en puissances de mille, comme les disques et les offres d'hébergement. */
export function bytes(n) {
  if (!F.isNum(n)) return "—";
  let v = n, u = 0;
  while (v >= 999.5 && u < UNITS.length - 1) { v /= 1000; u += 1; }
  return `${v.toLocaleString("fr-FR", { maximumFractionDigits: u && v < 99.95 ? 1 : 0 })} ${UNITS[u]}`;
}
export const rate = (n) => (F.isNum(n) ? `${bytes(n)}/s` : "—");
export const percent = (part, whole) => (F.isNum(part) && whole ? (100 * part) / whole : null);

/** « 42 jours », « 3 h 05 », « 1 h », « 2 min ». */
export function duration(s) {
  if (!F.isNum(s)) return "—";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return d > 1 ? `${d} jours` : `1 jour et ${h} h`;
  return h ? `${h} h${m ? ` ${String(m).padStart(2, "0")}` : ""}` : m ? `${m} min` : "moins d'une minute";
}

const dateOf = (t) => new Date(typeof t === "number" ? t * 1000 : String(t).replace(" ", "T"));
/** « cette nuit à 4 h 31 », « hier à 18 h 05 », « le 23 décembre à 4 h 31 » (une date, ou des secondes). */
export function moment(t, now = new Date()) {
  const at = dateOf(t), midnight = (d) => new Date(d).setHours(0, 0, 0, 0);
  const days = Math.round((midnight(now) - midnight(at)) / 864e5);
  const day = days === 0 ? (at.getHours() < 6 ? "cette nuit" : "aujourd'hui") : days === 1 ? "hier"
    : `le ${at.toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}`;
  return `${day} à ${at.getHours()} h ${String(at.getMinutes()).padStart(2, "0")}`;
}

// ------------------------------------------------------------------ ce qui va, ce qui ne va pas
// Les montres n'envoient qu'en se synchronisant : une nuit de silence est normale, deux jours non.
const QUIET = 12 * 3600, LOST = 48 * 3600;

function relay({ voisins: v, machine: m }) {
  if (v.relais === "active") return ["ok", `en marche depuis ${duration(m.processus?.depuis_s)}`];
  return v.relais ? ["bad", `arrêté (${v.relais})`] : ["unknown", "état inconnu"];
}

function outside({ cloudflare: cf }) {
  const seen = cf.exterieur || [], down = seen.filter((c) => !c.joignable);
  if (cf.service && cf.service !== "active") return ["bad", "le tunnel est arrêté"];
  if (down.length) return ["bad", down.length > 1 ? `${down.length} adresses ne répondent pas` : `${down[0].adresse} ne répond pas`];
  if (cf.tunnel && !cf.tunnel.pret) return ["warn", "le tunnel n'a plus de connexion"];
  if (seen.length) return ["ok", seen.length > 1 ? `les ${seen.length} adresses répondent` : "l'adresse répond"];
  return cf.service === "active" ? ["ok", "le tunnel est en marche"] : ["unknown", "pas encore vérifié"];
}

/** Le processeur se juge sur la charge des cinq dernières minutes : une pointe de quelques secondes n'a rien d'inquiétant. */
function machine({ machine: m }) {
  const memory = percent(m.memoire?.utilisee, m.memoire?.total), said = [];
  let level = "ok";
  const say = (at, text) => { said.push(text); if (level !== "bad") level = at; };
  for (const disk of m.disques || []) {
    const full = percent(disk.utilise, disk.utilise + disk.libre);
    if (full >= 85) say(full >= 95 ? "bad" : "warn", `disque ${m.disques.length > 1 ? `${disk.chemin} ` : ""}plein à ${Math.round(full)} %`);
  }
  if (memory >= 92) say("warn", `mémoire occupée à ${Math.round(memory)} %`);
  if (m.charge && m.charge[1] > 1.5 * (m.coeurs || 1)) say("warn", "processeur débordé");
  if (said.length) return [level, said.join(", ")];
  return memory == null && !m.charge ? ["unknown", "pas de mesure ici"] : ["ok", "de la marge partout"];
}

function engine({ voisins: v }) {
  if (v.parcours == null) return ["unknown", "pas installé"];
  return v.parcours ? ["ok", "il répond"] : ["bad", "il ne répond plus"];
}

function garmin({ voisins: v }, now) {
  const last = v.garmin_dernier_envoi?.le;
  if (!last) return ["unknown", "aucune pour l'instant"];
  const since = (now - dateOf(last)) / 1000;
  return since < QUIET ? ["ok", `reçues ${moment(last, now)}`] : [since < LOST ? "warn" : "bad", `plus rien depuis ${moment(last, now)}`];
}

const mail = ({ voisins: v }) => (v.courriel ? ["ok", "service d'envoi relié"] : ["unknown", "pas de service d'envoi"]);

function copy({ voisins: v }, now) {
  const d = v.drive;
  if (!d?.pret) return ["unknown", "pas encore en place"];
  if (d.nuits_ratees) return [d.nuits_ratees > 1 ? "bad" : "warn", d.dernier ? `la dernière est partie ${moment(d.dernier, now)}` : "la première n'est pas partie"];
  return ["ok", d.dernier ? `partie ${moment(d.dernier, now)}` : "la première part cette nuit"];
}

function update({ voisins: v, version }, now) {
  const u = v.mise_a_jour, name = version ? `${version}, ` : "";
  if (!u) return ["unknown", version ? `version ${version}` : "pas encore notée"];
  if (u.statut === "erreur") return ["bad", `elle a échoué ${moment(u.horodatage, now)}`];
  if (u.statut === "en_cours") return ["unknown", "en cours…"];
  if (u.statut === "reportee") return ["ok", `${name}reportée à la nuit prochaine`];     // quelqu'un s'en servait
  if (u.retard) return ["ok", `la version ${u.disponible} est sortie`];
  return ["ok", `${name}${u.precedente ? "installée" : "vérifiée"} ${moment(u.horodatage, now)}`];   // chaque nuit, même sans rien de neuf
}

/** Qui se sert de Foulée en ce moment, une ligne par personne : « Camille Roux, à l'instant » (relais/presence.py). */
export const whoLines = (list) => (!list?.length ? ["personne d'autre que toi"]
  : list.map((p) => `${p.nom}, ${p.depuis_s < 60 ? "à l'instant" : `il y a ${Math.round(p.depuis_s / 60)} min`}`));

const CHECKS = [
  ["relais", "Relais Foulée", relay], ["exterieur", "Cloudflare", outside], ["machine", "Machine", machine],
  ["garmin", "Données Garmin", garmin], ["copie", "Copie sur Google Drive", copy, "sauvegardes"], ["maj", "Mise à jour", update, "beta"],
  ["parcours", "Moteur des parcours", engine, "commandes"], ["courriel", "E-mails", mail, "commandes"],
];

/** Les vérifications du serveur, dans l'ordre de la page : { id, name, level (ok, warn, bad, unknown), text, go (la rubrique où agir), more }. */
export function checks(d, now = new Date()) {
  const more = { maj: d.voisins.mise_a_jour?.message, garmin: (d.voisins.garmin_dernier_envoi?.types || []).join(", "),
    exterieur: (d.cloudflare.exterieur || []).filter((c) => c.erreur).map((c) => `${c.adresse} : ${c.erreur}`).join("\n") };
  return CHECKS.map(([id, name, test, go]) => { const [level, text] = test(d, now); return { id, name, level, text, go, more: more[id] || "" }; });
}

/** L'état d'ensemble, en une phrase : ce qui est en panne d'abord, puis ce qui est à surveiller. */
export function verdict(list) {
  const named = (level) => list.filter((c) => c.level === level).map((c) => c.name);
  const bad = named("bad"), warn = named("warn");
  if (bad.length) return { level: "bad", title: bad.length > 1 ? `${bad.length} problèmes à régler` : "Un problème à régler", text: bad.join(", ") + (warn.length ? `. À surveiller aussi : ${warn.join(", ")}` : "") };
  if (warn.length) return { level: "warn", title: warn.length > 1 ? `${warn.length} choses à surveiller` : "Une chose à surveiller", text: warn.join(", ") };
  if (!named("ok").length) return { level: "unknown", title: "Pas encore de mesure", text: "" };
  return { level: "ok", title: "Tout fonctionne", text: "" };
}

export const worst = (...levels) => ["bad", "warn", "ok"].find((l) => levels.includes(l)) || "unknown";

// ------------------------------------------------------------------ les courbes des dernières 24 heures
export const DAY = 24 * 3600;

/** Les mesures gardées par le serveur et celles lues depuis que la page est ouverte, dans l'ordre. */
export const merge = (kept, live) => [...kept, ...live].sort((a, b) => a[0] - b[0]);

/** La fenêtre : 24 heures, ou depuis la première mesure quand le serveur n'en a pas encore autant (deux minutes au moins). */
export const windowOf = (points, now) => [Math.max(now - DAY, Math.min(points[0]?.[0] ?? now, now - 120)), now];

/** La plus haute mesure d'une colonne : [heure, valeur], ou null. */
export function peak(points, col, from = -Infinity) {
  return points.reduce((best, p) => (p[0] >= from && F.isNum(p[col]) && (!best || p[col] > best[1]) ? [p[0], p[col]] : best), null);
}

/** La moyenne d'une colonne, ou null. */
export function mean(points, col) {
  const known = points.map((p) => p[col]).filter(F.isNum);
  return known.length ? known.reduce((a, b) => a + b, 0) / known.length : null;
}

/** Le haut de l'échelle : 1, 2 ou 5 suivi de zéros. */
export function ceiling(max) {
  if (!(max > 0)) return 1000;
  const ten = 10 ** Math.floor(Math.log10(max));
  return [1, 2, 5, 10].find((k) => k * ten >= max) * ten;
}

/** Le tracé d'une colonne, dans un carré de 100 : là où des mesures manquent (serveur arrêté), un trou, pas un trait qui les invente. */
export function trace(points, col, { from, to, top, hole = 900 }) {
  const x = (t) => (((t - from) / (to - from)) * 100).toFixed(2), y = (v) => (100 - (Math.min(v, top) / top) * 100).toFixed(2);
  let line = "", area = "", run = [];
  const close = () => {
    if (run.length > 1) {
      const path = run.map(([t, v]) => `${x(t)},${y(v)}`).join("L");
      line += `M${path}`;
      area += `M${x(run[0][0])},100L${path}L${x(run.at(-1)[0])},100Z`;
    }
    run = [];
  };
  for (const p of points) {
    if (p[0] < from || !F.isNum(p[col])) { close(); continue; }
    if (run.length && p[0] - run.at(-1)[0] > hole) close();
    run.push([p[0], p[col]]);
  }
  close();
  return { line, area };
}

/** Les heures sous la courbe : { at (en % de la largeur), text }, rondes, et jamais collées aux bords. */
export function hours(from, to) {
  const span = to - from, step = [1, 2, 3, 6].find((h) => span / (h * 3600) <= 5) || 6, out = [];
  const first = new Date(from * 1000);
  first.setMinutes(0, 0, 0);
  for (let d = first; d.getTime() / 1000 < to; d = new Date(d.getTime() + 3600e3)) {
    const at = ((d.getTime() / 1000 - from) / span) * 100;
    if (d.getHours() % step === 0 && at > 6 && at < 82) out.push({ at, text: `${d.getHours()} h` });
  }
  return out;
}

/** La mesure la plus proche d'un instant, si elle en est assez près. */
export function nearest(points, t, reach = 600) {
  const best = points.reduce((b, p) => (!b || Math.abs(p[0] - t) < Math.abs(b[0] - t) ? p : b), null);
  return best && Math.abs(best[0] - t) <= reach ? best : null;
}
