// Briques communes des pages coach et élève : appels au relais (par la passerelle de Foulée), avatars, séances,
// fils de messages, tracé GPS, sous-navigation.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { brandOf } from "./marques.js";
import { SPORT_ICON } from "./tiles-agenda.js";
import { thumbHTML } from "./renfo-anim.js";
import { deCote, morceaux, titreBloc } from "./renfo-blocs.js";
import { derouler } from "./sketch.js";
import { ask } from "./fenetres.js";

// La double casquette (coach, et élève d'un autre coach) : ses pages « Mon coach » passent par la
// passerelle côté élève (/api/coach/re/), ses pages « Mes élèves » par la passerelle habituelle.
let R = "/api/coach/r/";
let doubleHat = false;
export function setSide(student, double = false) {
  doubleHat = Boolean(double);
  R = student && doubleHat ? "/api/coach/re/" : "/api/coach/r/";
}
/** L'accueil de « Mon coach » : #/coach pour un élève, #/moncoach pour la double casquette. */
export const myCoachHome = () => (doubleHat ? "#/moncoach" : "#/coach");
export const rget = (path, params) => api.get(R + path, params, { fresh: true });
export const rpost = (path, body) => api.post(R + path, body);
export const rput = (path, body) => api.put(R + path, body);

/** L'étoile « En prépa spécifique » d'un élève : la même sur sa carte et sur sa fiche. */
export function prepButton(s, { label = false } = {}) {
  const hint = s.prepa ? "En prépa spécifique : clique pour le remettre avec les autres" : "Mettre en prépa spécifique : un suivi de plus près, en haut de « Mes élèves ». L'élève le verra dans « Mon coach »";
  return `<button type="button" class="${label ? "btn" : "co-star"}${s.prepa ? " is-on" : ""}" data-prep="${s.id}" aria-pressed="${Boolean(s.prepa)}"
      title="${hint}" ${label ? "" : `aria-label="${F.escape(`${s.nom} : en prépa spécifique`)}"`}>${icon("star")}${label ? "Prépa spécifique" : ""}</button>`;
}
export const rdel = (path) => api.del(R + path);

export const fail = (text) => `<p class="computed warn">${icon("warning")}<span>${F.escape(text)}</span></p>`;
export const loading = (text = "Chargement…") => `<p class="computed co-wait">${F.escape(text)}</p>`;

// --------------------------------------------------------------- avatars
const COLORS = ["#2670c8", "#d3263a", "#0d7f55", "#c94f1c", "#8b5cd6", "#946500", "#0d7b8a", "#c2417a"];  // les initiales blanches se lisent sur chacune

export function initials(name) {
  const parts = String(name || "?").replace(/[^\p{L}\p{N} .-]/gu, "").split(/[\s.-]+/).filter(Boolean);
  return ((parts[0]?.[0] || "?") + (parts.length > 1 ? parts[parts.length - 1][0] : parts[0]?.[1] || "")).toUpperCase();
}

export function avatar(name, { size = "", group = false } = {}) {
  if (group) return `<span class="co-av ${size}" style="background:#3987e5">${icon("club")}</span>`;
  let hash = 0;
  for (const ch of String(name || "")) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
  return `<span class="co-av ${size}" style="background:${COLORS[hash % COLORS.length]}" aria-hidden="true">${F.escape(initials(name))}</span>`;
}

// --------------------------------------------------------------- séances
export const sportIcon = (sport) => icon(SPORT_ICON[sport] || "activity");

export function km(meters) {
  if (!F.isNum(meters) || meters <= 0) return "";
  return meters >= 1000 ? `${F.dec1(meters / 1000)} km` : `${F.int(meters)} m`;
}

export const dur = (seconds) => (F.isNum(seconds) && seconds > 0 ? F.duration(seconds, { short: true }) : "");

/** Le ressenti d'une séance, de 1 à 10 : le mot qui va avec la note. */
export const RPE = ["", "Très facile", "Facile", "Facile", "Modéré", "Modéré", "Soutenu", "Difficile", "Difficile", "Très difficile", "Maximal"];

/** « 9/10, très difficile · « Vidé après le 6e » » : ce que l'élève en a dit, s'il le partage. */
export const feeling = (s) => [s.effort ? `${s.effort}/10, ${RPE[s.effort].toLowerCase()}` : "", s.ressenti ? `« ${s.ressenti} »` : ""].filter(Boolean).join(" · ");

/** « 12,4 km · 57 min · 4:38 /km · FC 158 » */
export function sessionFigures(s, { te = true } = {}) {
  return [km(s.distance_m), dur(s.duree_s), s.allure || (s.vitesse_kmh && !["course", "trail"].includes(s.sport) ? `${F.dec1(s.vitesse_kmh)} km/h` : ""),
    s.fc_moy ? `FC ${F.int(s.fc_moy)}` : "", te && s.effet_aerobie ? `effet aérobie ${F.dec1(s.effet_aerobie)}` : ""].filter(Boolean).join(" · ");
}

export function dayLabel(iso, { year = false } = {}) {
  const today = F.isoDate(new Date());
  if (iso === today) return "aujourd'hui";
  if (iso === F.isoDate(F.addDays(new Date(), -1))) return "hier";
  if (iso === F.isoDate(F.addDays(new Date(), 1))) return "demain";
  return F.dateLong(iso, { year }).replace(/^./, (c) => c.toLowerCase());
}

/** « pour demain », « pour le jeudi 31 décembre ». */
export const forDay = (iso) => { const day = dayLabel(iso); return /\d/.test(day) ? `pour le ${day}` : `pour ${day}`; };

export const PROP_STATUS = {
  fait: { label: "Faite", cls: "good", icon: "check" },
  manque: { label: "Manquée", cls: "red", icon: "close" },
  aujourdhui: { label: "Aujourd'hui", cls: "blue", icon: "clock" },
  a_venir: { label: "À venir", cls: "", icon: "calendar" },
};

export function statusChip(statut) {
  const s = PROP_STATUS[statut];
  return s ? `<span class="co-chip ${s.cls}">${icon(s.icon)}${s.label}</span>` : "";
}

/** Pourquoi les zones de la montre manquent : Garmin ne les donne qu'avec la clé API personnelle, jamais à la synchro
 *  d'une montre reliée. « Lance une synchro » ne les aurait jamais fait venir. */
export function watchZonesMissing(boot, { inSettings = false } = {}) {
  if (boot.en_ligne?.montre === "coros" && !boot.en_ligne.garmin?.relie) {
    return `COROS ne donne pas à Foulée les zones réglées sur ta montre. ${inSettings ? "Choisis « Réglées dans Foulée » ; pour avoir les mêmes, recopie tes bornes à la main."
      : `Foulée calcule les siennes ; pour avoir les mêmes, recopie tes bornes dans <a href="#/reglages?section=zones-fc">les Réglages</a>.`}`;
  }
  if (boot.cle) return "Garmin n'a pas encore donné tes zones : lance une synchro.";
  const key = boot.en_ligne?.fonctions?.cle_garmin === false ? "" : ` (<a href="#/reglages?section=cle">Réglages → Connexions</a>)`;
  return `Foulée ne connaît pas les zones réglées sur ta montre : Garmin ne les donne qu'avec ta clé d'API personnelle${key}. ${inSettings
    ? "Sans elle, choisis « Réglées dans Foulée » ; pour avoir les mêmes, recopie tes bornes à la main."
    : `Sans elle, Foulée calcule les siennes ; pour avoir les mêmes, recopie tes bornes dans <a href="#/reglages?section=zones-fc">les Réglages</a>.`}`;
}

/** La montre de l'élève, vue du coach (fiche) : reliée ou non, et s'il le laisse envoyer. */
export function watchLine(montre, name) {
  if (!montre?.disponible) return "";
  const first = F.escape(name ? name.split(" ")[0] : "ton élève");
  const { cle, nom: brand } = brandOf(montre);
  const coros = cle === "coros";
  if (!montre.relie) return `<p class="hint" style="margin:8px 0 0">${icon("watch")} ${coros ? `La montre COROS ${F.de(first)}${first} ne donne plus accès à Foulée : à relier de nouveau de son côté (Réglages → Connexions).`
    : `La montre Garmin ${F.de(first)}${first} n'est pas reliée : ça se fait de son côté, dans « Mon coach » (bouton « Envoyer sur ma montre »). D'ici là, il reste le fichier .fit.`}</p>`;
  if (!montre.coach_peut_envoyer) return `<p class="hint" style="margin:8px 0 0">${icon("watch")} Montre ${brand} reliée, mais ${first} préfère que tu ne lui envoies rien directement.</p>`;
  return `<p class="hint" style="margin:8px 0 0">${icon("watch")} Montre ${brand} reliée : le bouton montre envoie la séance dans son calendrier ${brand}, avec ses allures.${coros ? " COROS ne prend pas encore le renfo, et une séance supprimée ici y reste, marquée « Annulée »." : ""}</p>`;
}

/** Les séances proposées : celles à venir d'abord, la plus proche en tête ; les passées, ou déjà faites, à part. */
export function splitProposals(list, today) {
  const ahead = (p) => p.date >= today && p.statut !== "fait";
  return { ahead: (list || []).filter(ahead), behind: (list || []).filter((p) => !ahead(p)).reverse() };
}

/** Une seule colonne (même seuil que .co-grid2) : l'ordre des cartes compte, et les longues se replient. */
export const oneColumn = () => matchMedia("(max-width: 1100px)").matches;

/** Une carte. Repliée, son titre l'ouvre. */
export function card(title, body, { cls = "", folded = false } = {}) {
  if (!folded) return `<section class="coach-card ${cls}"><h2>${title}</h2>${body}</section>`;
  return `<details class="coach-card co-foldcard ${cls}"><summary><h2>${title}</h2><span class="co-fold" aria-hidden="true">${icon("chevron")}</span></summary>${body}</details>`;
}

/** Une séance proposée à un jour passé arrive « manquée » chez l'élève : on prévient avant. Vrai si on peut envoyer. */
export async function dayStillAhead(iso) {
  if (!iso || iso >= F.isoDate(new Date())) return true;
  return ask(`Proposer une séance pour le ${F.dateIn(iso)} ? Ce jour est passé : elle arrivera déjà « Manquée ».`, "Proposer quand même");
}

/** Le résultat d'un envoi sur les montres, en une phrase. */
export function watchSummary(res) {
  // un même élève pour plusieurs séances (une semaine de plan) : nommé une fois
  const list = (all) => { const names = [...new Set(all)]; return names.length > 2 ? `${names.length} élèves` : names.map((n) => n.split(" ")[0]).join(" et "); };
  const parts = [];
  if (res.envoyees?.length) { const who = list(res.envoyees); parts.push(`Sur la montre ${F.de(who)}${who}.`); }
  if (res.non_reliees?.length) parts.push(`${list(res.non_reliees)} : montre non reliée.`);
  if (res.refusees?.length) parts.push(`${list(res.refusees)} préfère${res.refusees.length > 1 ? "nt" : ""} l'envoyer lui-même.`);
  if (res.passees?.length) parts.push(res.passees.length > 1 ? `${res.passees.length} séances à une date passée : pas sur la montre.` : "Date passée : pas sur la montre.");
  if (res.erreurs?.length) parts.push(res.erreurs.join(" · "));
  return parts.join(" ") || "Rien à envoyer.";
}

/** Allure pour un % de VMA : « 4:01 /km ». */
/** La VMA qui donne des allures à cette séance. Une allure au kilomètre n'a de sens qu'à pied : à vélo ou à la nage, la montre
 *  n'en affiche pas (workout_fit.PACE_SPORTS), Foulée non plus. */
const ON_FOOT = ["course", "trail", "marche"];
export const vmaFor = (sport, vma) => (ON_FOOT.includes(sport || "course") ? vma : null);
export function paceFor(vma, pct) {
  if (!vma || !pct) return "";
  const secs = Math.round(3600 / (vma * pct / 100));
  return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")} /km`;
}

export const GENRES = {
  echauffement: { label: "Échauffement", color: "#6fa8dc" },
  corps: { label: "Corps de séance", color: "#e69138" },
  calme: { label: "Retour au calme", color: "#93c47d" },
  transition: { label: "Transition", color: "#a7b1ac" },
  libre: { label: "Libre", color: "#a08bc9" },
};

/** 45 s · 1 min 30 · 10 min : « 1,5 min » ne se lit pas sur une montre. */
export function amount(minutes) {
  const s = Math.round(minutes * 60);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min${s % 60 ? ` ${String(s % 60).padStart(2, "0")}` : ""}`;
}
/** Un bloc, lisible : « 3 × 10 min · 88 % VMA · récup 2 min ». */
export function blockSize(b) {
  const size = [];
  if (b.duree_min) size.push(amount(b.duree_min));
  if (b.distance_m) size.push(b.distance_m >= 1000 ? `${String(b.distance_m / 1000).replace(".", ",")} km` : `${b.distance_m} m`);
  if (b.libre && !size.length) return (b.repetitions || 1) > 1 ? `${b.repetitions} fois, à la touche Lap` : "jusqu'à la touche Lap";
  return `${(b.repetitions || 1) > 1 ? `${b.repetitions} × ` : ""}${size.join(" / ")}`;
}

export function blockIntensity(b) {
  if (b.pct_vma) return `${b.pct_vma} % VMA`;
  if (b.zone_fc) return `zone FC ${b.zone_fc}`;
  return "";
}

export function blockRest(b) {
  if ((b.repetitions || 1) < 2 || !(b.recup_min || b.recup_texte || b.recup_libre)) return "";
  const rest = b.recup_min ? amount(b.recup_min) : b.recup_libre ? "à la touche Lap" : "";
  return `récup ${[rest, b.recup_texte].filter(Boolean).join(" ")}`;
}

/** Le déroulé d'une séance proposée, bloc par bloc, avec l'allure de cet élève si on connaît sa VMA. */
export function blocksHtml(blocs, vma) {
  let number = 0, inside = null;
  const loopLine = (b) => {                                    // un bloc de renfo s'annonce avec ses tours
    const enters = b.boucle && b.boucle.no !== inside;
    inside = b.boucle ? b.boucle.no : null;
    return enters ? `<p class="co-rf-circuit">${icon("sync")}${titreBloc(number += 1, { tours: b.boucle.tours, repos_s: Math.round((b.boucle.repos_min || 0) * 60), cote_s: blocs.find((x) => x.cote_s && x.boucle?.no === b.boucle.no)?.cote_s })}</p>` : "";
  };
  return `<div class="co-blocks">${(blocs || []).map((b) => {
    const genre = GENRES[b.genre] || GENRES.corps;
    const pace = b.pct_vma ? paceFor(vma, b.pct_vma) : "";
    const sub = [blockIntensity(b), blockRest(b), b.note].filter(Boolean).join(" · ");
    return `${loopLine(b)}<div class="co-blk"><i style="background:${genre.color}"></i>
      <div><b>${F.escape(b.nom || genre.label)}</b><span>${F.escape([blockSize(b), sub].filter(Boolean).join(" · "))}</span></div>
      <span class="co-val">${F.escape(pace || blockIntensity(b) || "")}</span></div>`;
  }).join("")}</div>`;
}

/**
 * Une séance de renfo proposée par le coach, comme l'élève la voit : chaque exercice avec son dessin, son dosage
 * (séries × répétitions, charge, récup) ; l'échauffement, les blocs et les étirements. anim(e) : le dessin d'un
 * exercice (le relais le donne ; l'Atelier du coach le prend dans son catalogue).
 */
export function renfoHtml(r, { anim = (e) => e.anim, muscles = (e) => e.muscles } = {}) {
  if (!r) return "";
  const kg = (v) => String(v).replace(".", ",");
  let number = 0;
  const line = (cls, label, sub) => `<div class="co-blk ${cls}"><i></i><div><b>${F.escape(label)}</b><span>${F.escape(sub)}</span></div></div>`;
  return `<div class="co-blocks co-renfo">
    ${r.echauffement !== false ? line("co-rf-warm", "Échauffement", "5 min : mobilité des hanches, montées de genoux, gainage léger") : ""}
    ${morceaux(r).filter((p) => p.exercices.length).map((p) => `${p.tours ? `<p class="co-rf-circuit">${icon("sync")}${titreBloc(number += 1, p)}</p>` : number ? `<p class="co-rf-circuit">${icon("dumbbell")}Puis, en séries</p>` : ""}${p.exercices.map((e, k) => `<div class="co-rf-ex">${thumbHTML(anim(e) ? { anim: anim(e), nom: e.nom, muscles: muscles(e) || {} } : null, { still: true, nom: e.nom })}
      <div><b>${F.escape(e.nom)}</b><span>${F.escape([p.tours ? e.reps || "" : `${e.series} × ${e.reps || "—"}`, e.charge_kg ? `${kg(e.charge_kg)} kg` : "", !p.tours && r.cote_s && deCote(e) ? `${r.cote_s} s pour changer de côté` : "", (e.recup_libre || e.recup_s) && !(p.tours && k === p.exercices.length - 1) ? `${p.tours ? "transition" : "récup"} ${e.recup_libre ? "libre (Lap)" : `${e.recup_s} s`}` : ""].filter(Boolean).join(" · "))}</span></div></div>`).join("")}`).join("")}
    ${r.etirements !== false ? line("co-rf-calm", "Étirements", "5 min, doux, sans forcer") : ""}
  </div>`;
}

/** Durée totale estimée d'une séance (minutes) ; les blocs à la distance comptent avec l'allure si elle est connue. Jusqu'à la
 *  touche Lap : 1 min 30, comme sur le dessin et dans le calendrier. Une transition ne fait pas de kilomètres. */
export function totalMinutes(blocs, vma) {
  let total = 0;
  let meters = 0;
  for (const b of derouler(blocs)) {
    const reps = b.repetitions || 1;
    let one = (b.duree_min || 0) * (b.cote ? 2 : 1);  // « 30 s par côté » : les deux côtés
    if (!one && b.distance_m) {
      meters += reps * b.distance_m;
      const speed = vma && b.pct_vma ? vma * b.pct_vma / 100 : vma ? vma * 0.7 : 10;
      one = (b.distance_m / 1000) / speed * 60;
    } else if (!one && b.libre) {
      one = b.cote ? 3 : 1.5;
    } else if (one && vma && b.genre !== "transition") {
      meters += reps * one / 60 * (vma * (b.pct_vma || 65) / 100) * 1000;
    }
    if (b.cote) one += (b.cote_s || 0) / 60;
    total += reps * one + (reps - 1) * (b.recup_min || (b.recup_libre || b.recup_texte ? 1.5 : 0));
  }
  return { minutes: Math.round(total), km: meters ? Math.round(meters / 100) / 10 : null };
}

// ---------------------------------------------------------- tracé GPS
/** Le tracé, dessiné sans fond de carte (rien ne part vers un service de cartes). */
export function traceSvg(points, { width = 520, height = 300 } = {}) {
  if (!points || points.length < 2) return "";
  const lat0 = points.reduce((a, p) => a + p[0], 0) / points.length;
  const k = Math.cos(lat0 * Math.PI / 180);
  const xy = points.map(([la, lo]) => [lo * k, -la]);
  const xs = xy.map((p) => p[0]);
  const ys = xy.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const pad = 16;
  const scale = Math.min((width - 2 * pad) / (x1 - x0 || 1e-9), (height - 2 * pad) / (y1 - y0 || 1e-9));
  const ox = (width - (x1 - x0) * scale) / 2;
  const oy = (height - (y1 - y0) * scale) / 2;
  const path = xy.map(([x, y], i) => `${i ? "L" : "M"}${((x - x0) * scale + ox).toFixed(1)} ${((y - y0) * scale + oy).toFixed(1)}`).join("");
  const [sx, sy] = [(xy[0][0] - x0) * scale + ox, (xy[0][1] - y0) * scale + oy];
  const [ex, ey] = [(xy.at(-1)[0] - x0) * scale + ox, (xy.at(-1)[1] - y0) * scale + oy];
  return `<svg class="co-trace" viewBox="0 0 ${width} ${height}" role="img" aria-label="Tracé GPS de la séance">
    <path d="${path}" class="co-trace-halo"/><path d="${path}" class="co-trace-line"/>
    <circle cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="5" class="co-trace-start"/><circle cx="${ex.toFixed(1)}" cy="${ey.toFixed(1)}" r="5" class="co-trace-end"/></svg>`;
}

// --------------------------------------------------- sous-navigation
export function tabs(role, active, { unread = 0 } = {}) {
  const items = role === "coach"
    ? [["eleves", "#/coach", "club", "Mes élèves"], ["messages", "#/coach/messages", "chat", "Messages"], ["proposer", "#/coach/proposer", "plus", "Proposer une séance"],
      ["reglages", "#/coach/reglages", "settings", "Groupes et séances types"], ["organigramme", "#/coach/organigramme", "orgchart", "Organigramme"],
      ["plans", "#/coach/plans", "flag", "Plans"]]
    : [["coach", myCoachHome(), "user", "Mon coach"], ["messages", "#/coach/messages", "chat", "Messages"], ["partage", "#/coach/partage", "lock", "Mon partage"],
      ["zones", "#/coach/zones", "heart", "Mes zones FC"]];
  return `<nav class="co-tabs" aria-label="Coach et élèves">${items.map(([id, href, ic, label]) => `<a href="${href}" class="co-tab" ${id === active ? 'aria-current="page"' : ""}>
    ${icon(ic)}<span>${label}</span>${id === "messages" && unread ? `<span class="co-badge" ${role !== "coach" && doubleHat ? "data-mycoach-unread" : "data-coach-unread"}>${unread}</span>` : ""}</a>`).join("")}</nav>`;
}

// ------------------------------------------------------------ messages
function clockOf(stamp) { return String(stamp).slice(11, 16).replace(":", " h "); }

export function msgTime(stamp) {
  const day = String(stamp).slice(0, 10);
  return day === F.isoDate(new Date()) ? clockOf(stamp) : `${F.dateShort(day)} · ${clockOf(stamp)}`;
}

function linkify(text) {
  return F.escape(text).replace(/(https?:\/\/[^\s<]+[^\s<.,;:!?)])/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>').replace(/\n/g, "<br>");
}

function bubble(m, { role, fil, style }) {
  const canPin = role === "coach" && fil === "groupe";
  const canErase = m.moi || role === "coach";
  const tools = `<span class="co-msg-tools">
      ${canPin ? `<button type="button" class="co-mini" data-pin="${m.id}" data-on="${m.epingle ? 0 : 1}" title="${m.epingle ? "Ne plus épingler" : "Épingler en haut du fil"}">${icon("star")}</button>` : ""}
      ${canErase ? `<button type="button" class="co-mini" data-erase="${m.id}" title="Effacer ce message">${icon("trash")}</button>` : ""}</span>`;
  if (style === "comments") {
    return `<div class="co-comment${m.epingle ? " pin" : ""}" data-msg="${m.id}">${avatar(m.auteur.nom)}<div>
      <div class="co-comment-head"><b>${F.escape(m.auteur.nom)}</b>${m.auteur.role === "coach" ? '<span class="co-chip blue">coach</span>' : ""}
      ${m.epingle ? `<span class="co-chip blue">${icon("star")}Épinglé</span>` : ""}<time>${F.escape(msgTime(m.cree_le))}</time>${tools}</div>
      <p>${linkify(m.texte)}</p></div></div>`;
  }
  return `<div class="co-msg ${m.moi ? "me" : "them"}" data-msg="${m.id}">
    ${m.moi ? "" : `<span class="co-msg-who">${F.escape(m.auteur.nom)}</span>`}${linkify(m.texte)}
    <small>${F.escape(clockOf(m.cree_le))}${tools}</small></div>`;
}

const MESSAGE_MAX = 4000;  // comme le serveur (relais/club.py, MAX_TEXT)

/**
 * Un fil (conversation, fil du groupe ou fil d'une séance) : la liste et la zone d'écriture.
 * style « bubbles » (messagerie) ou « comments » (sous une séance, fil du groupe).
 */
export function mountThread(box, { fil, role, style = "bubbles", placeholder = "Écrire un message…", toast, onRead, empty = "Pas encore de message.", draft = "" }) {
  let messages = [];
  let alive = true;
  let loaded = false;  // un fil vide doit aussi remplacer « Chargement… »
  box.innerHTML = `<div class="co-thread ${style}"><div class="co-msgs" data-msgs>${loading()}</div>
    <form class="co-compose" data-compose><textarea rows="1" placeholder="${F.escape(placeholder)}" aria-label="${F.escape(placeholder)}"></textarea>
      <button class="btn btn-primary co-send" type="submit" title="Envoyer (Entrée)">${icon("up")}<span class="sr-only">Envoyer</span></button>
      <p class="co-long" data-long role="status" hidden></p></form></div>`;
  const list = box.querySelector("[data-msgs]");
  const form = box.querySelector("[data-compose]");
  const area = form.querySelector("textarea");

  const draw = () => {
    if (!messages.length) { list.innerHTML = `<p class="co-empty">${F.escape(empty)}</p>`; return; }
    const pinned = style === "comments" ? messages.filter((m) => m.epingle) : [];
    let html = pinned.length ? `<div class="co-pinned">${pinned.map((m) => bubble(m, { role, fil, style })).join("")}</div>` : "";
    let lastDay = "";
    for (const m of messages) {
      if (style === "comments" && m.epingle) continue;
      const day = m.cree_le.slice(0, 10);
      if (style === "bubbles" && day !== lastDay) {
        html += `<span class="co-day-sep">${F.escape(dayLabel(day))}</span>`;
        lastDay = day;
      }
      html += bubble(m, { role, fil, style });
    }
    const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
    list.innerHTML = html;
    if (style === "bubbles" && atBottom) list.scrollTop = list.scrollHeight;
    list.querySelectorAll("[data-pin]").forEach((b) => b.addEventListener("click", async () => {
      try { await rpost(`messages/${b.dataset.pin}/epingle`, { epingle: b.dataset.on === "1" }); await load(); } catch (err) { toast?.(err.message, { error: true }); }
    }));
    list.querySelectorAll("[data-erase]").forEach((b) => b.addEventListener("click", async () => {
      if (!(await ask("Effacer ce message ? Il disparaît pour tout le monde.", "Effacer"))) return;
      try { await rdel(`messages/${b.dataset.erase}`); messages = messages.filter((m) => String(m.id) !== b.dataset.erase); draw(); } catch (err) { toast?.(err.message, { error: true }); }
    }));
  };

  const load = async () => {
    try {
      const data = await rget(`fils/${encodeURIComponent(fil)}`);
      if (!alive) return null;
      const changed = !loaded || data.messages.length !== messages.length || data.messages.at(-1)?.id !== messages.at(-1)?.id
        || data.messages.some((m, i) => m.epingle !== messages[i]?.epingle);
      loaded = true;
      messages = data.messages;
      if (changed) draw();
      if (style === "bubbles" && changed) list.scrollTop = list.scrollHeight;
      onRead?.(data);
      return data;
    } catch (err) {
      if (alive) list.innerHTML = fail(err.message);
      return null;
    }
  };

  const long = form.querySelector("[data-long]");
  const grow = () => {
    area.style.height = "auto"; area.style.height = `${Math.min(area.scrollHeight, 180)}px`;
    // au-delà de la limite du serveur : on le dit. Le navigateur, lui, coupait la fin d'un texte collé sans prévenir
    const over = area.value.trim().length - MESSAGE_MAX;
    long.hidden = over <= 0;
    long.textContent = over > 0 ? `Trop long de ${F.count(over, "caractère")} (${F.int(MESSAGE_MAX)} au plus) : envoie-le en deux fois.` : "";
  };
  area.addEventListener("input", grow);
  if (draft) { area.value = draft; requestAnimationFrame(grow); }  // un brouillon proposé (fiche élève) : à relire, puis Envoyer
  area.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = area.value.trim();
    if (!text || text.length > MESSAGE_MAX) return;
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      const res = await rpost(`fils/${encodeURIComponent(fil)}`, { texte: text });
      messages.push(res.message);
      area.value = "";
      grow();
      draw();
      list.scrollTop = style === "bubbles" ? list.scrollHeight : list.scrollTop;
      window.dispatchEvent(new CustomEvent("coach:sent"));
    } catch (err) { toast?.(err.message, { error: true }); }
    button.disabled = false;
    area.focus();
  });

  const refresh = () => load();
  const onNews = () => { if (alive && document.body.contains(box)) load(); else stop(); };
  const timer = setInterval(() => { if (!document.hidden) onNews(); }, 15000);
  window.addEventListener("coach:news", onNews);
  function stop() { alive = false; clearInterval(timer); window.removeEventListener("coach:news", onNews); }
  const ready = load();
  return { refresh, stop, ready, focus: () => area.focus() };
}

// ------------------------------------------------------------------ zones cardio (réglages Garmin)
// Le même tableau chez le coach (fiche de l'élève), chez l'élève (« Mes zones FC ») et dans les Réglages
export const ZONE_SPORTS = { DEFAULT: "Général", RUNNING: "Course à pied", TRAIL_RUNNING: "Trail", CYCLING: "Vélo", SWIMMING: "Natation" };
export const ZONE_METHODS = {
  HR_MAX_BASED: ["% de la FC max", "fc_max", "FC max"],
  HRR_BASED: ["% de la FC de réserve", "reserve", "FC de réserve"],
  LACTATE_THRESHOLD: ["% de la FC au seuil", "fc_seuil", "Seuil lactique"],
};
export const zoneSport = (sport) => ZONE_SPORTS[sport] || String(sport || "").toLowerCase().replace(/_/g, " ");

export function zonePct(bpm, z) {
  const [, ref] = ZONE_METHODS[z.methode] || [];
  if (ref === "fc_max" && z.fc_max) return Math.round((bpm / z.fc_max) * 100);
  if (ref === "fc_seuil" && z.fc_seuil) return Math.round((bpm / z.fc_seuil) * 100);
  if (ref === "reserve" && z.fc_max && z.fc_repos) return Math.round(((bpm - z.fc_repos) / (z.fc_max - z.fc_repos)) * 100);
  return null;
}

/** Les profils dans l'ordre utile : course à pied, trail, général, puis les autres. */
export function orderZoneProfiles(list) {
  const order = ["RUNNING", "TRAIL_RUNNING", "DEFAULT"];
  return [...(list || [])].sort((a, b) => ((order.indexOf(a.sport) + 1) || 9) - ((order.indexOf(b.sport) + 1) || 9));
}

/** Ce qui saute aux yeux : pas de zones propres à la course, les mêmes partout, un écart avec Foulée. */
export function zoneNotes(list, { fcMax = null } = {}) {
  const notes = [];
  const run = list.find((z) => z.sport === "RUNNING");
  const base = list.find((z) => z.sport === "DEFAULT");
  const same = (a, b) => a && b && a.methode === b.methode && a.bornes.join() === b.bornes.join();
  if (!run) notes.push("Pas de zones propres à la course : la montre prend les zones générales en course à pied.");
  else if (same(run, base)) notes.push("La course utilise exactement les mêmes zones que le profil général.");
  const ref = run || base;
  if (ref && fcMax && ref.fc_max && Math.abs(fcMax - ref.fc_max) >= 3) {
    notes.push(`FC max dans Foulée : ${F.int(fcMax)}, dans Garmin : ${F.int(ref.fc_max)}.`);
  }
  if (ref && !ref.repos_auto && ref.methode === "HRR_BASED") notes.push("FC au repos fixée à la main (pas mise à jour par la montre).");
  return notes;
}

export function zoneRange(z, i) {
  const low = z.bornes[i];
  const high = i < 4 ? z.bornes[i + 1] - 1 : z.fc_max;
  return `${F.int(low)}${high ? `–${F.int(high)}` : "+"}`;
}

/** Le tableau des profils de zones (une colonne par profil) et les remarques. */
export function zoneProfilesHTML(list, { fcMax = null } = {}) {
  const profiles = orderZoneProfiles(list);
  const cols = profiles.map((z) => `<th>${F.escape(zoneSport(z.sport))}</th>`).join("");
  const cell = (z, i) => {
    const pct = zonePct(z.bornes[i], z);
    return `<td><b>${zoneRange(z, i)}</b>${pct != null ? `<small>${pct} %</small>` : ""}</td>`;
  };
  const row = (label, fn) => `<tr><th scope="row">${label}</th>${profiles.map((z) => `<td>${fn(z)}</td>`).join("")}</tr>`;
  const notes = zoneNotes(list, { fcMax });
  return `<div class="co-zones-scroll"><table class="co-zones-table"><thead><tr><th></th>${cols}</tr></thead><tbody>
      ${row("Méthode", (z) => (ZONE_METHODS[z.methode] ? `<span title="Les % des zones : ${F.escape(ZONE_METHODS[z.methode][0])}">${F.escape(ZONE_METHODS[z.methode][2])}</span>` : "–"))}
      ${row("FC max", (z) => (z.fc_max ? F.int(z.fc_max) : "–"))}
      ${row("FC au repos", (z) => (z.fc_repos ? `${F.int(z.fc_repos)}${z.repos_auto ? " <small>auto</small>" : ""}` : "–"))}
      ${row("FC au seuil", (z) => (z.fc_seuil ? F.int(z.fc_seuil) : "–"))}
      ${[0, 1, 2, 3, 4].map((i) => `<tr class="co-zone-row"><th scope="row"><span class="co-zone-dot z${i + 1}"></span>Zone ${i + 1}</th>${profiles.map((z) => cell(z, i)).join("")}</tr>`).join("")}
    </tbody></table></div>
    ${notes.length ? `<ul class="co-zone-notes">${notes.map((n) => `<li>${icon("info")}<span>${F.escape(n)}</span></li>`).join("")}</ul>` : ""}`;
}
