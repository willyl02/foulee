// Le déroulé d'une séance en blocs (échauffement, corps de séance répété avec sa récup, retour au calme), en % de
// VMA ou en zone de FC : le formulaire d'un bloc et sa lecture. Partagé par « Proposer une séance » (coach) et l'Atelier (mes
// séances à moi) ; les séances toutes faites sont dans seances-types.js, la boîte à outils dans seance-outils.js.
import * as F from "./format.js";
import { icon } from "./icons.js";
import { amount, GENRES } from "./coach-ui.js";

export const SPORTS = [["course", "Course à pied"], ["trail", "Trail"], ["velo", "Vélo"], ["natation", "Natation"], ["renfo", "Renforcement"],
  ["cardio", "Cardio / HIIT"], ["souplesse", "Souplesse / yoga"], ["marche", "Marche"], ["autre", "Autre"]];

export const B = (genre, nom, extra) => ({ genre, nom, repetitions: 1, ...extra });
export const clone = (x) => JSON.parse(JSON.stringify(x));
// « libre » : la montre passe à l'étape suivante à la touche Lap (sur piste, de ligne à ligne)
const UNITS = [["min", "min"], ["s", "s"], ["m", "m"], ["km", "km"], ["lap", "libre (Lap)"]];
const REST_UNITS = [["min", "min"], ["s", "s"], ["lap", "libre (Lap)"]];
// Les limites du serveur (relais/club.py) : au-delà, il refusait la séance en parlant d'une durée manquante
const MOST = { min: 600, s: 36000, km: 200, m: 200000 };
const REST_MOST = { min: 60, s: 3600 };
function capped(el, most) {
  const n = num(el?.value ?? "");
  if (!n || !most || n <= most) return n;
  el.value = show(most);
  return most;
}
const num = (v) => { const n = Number(String(v).replace(",", ".")); return Number.isFinite(n) && n > 0 ? n : null; };
const show = (n) => (n == null ? "" : String(Math.round(n * 100) / 100).replace(".", ","));

/** « 200 m », « 3 min », « 30/30 » : le nom qu'un bloc tire de sa dose. La montre l'affiche : quand la dose change, il la suit. */
const seconds = (min) => Math.round((min || 0) * 60);
const doseName = (b, like) => (/^\d+\/\d+$/.test(like) && b.duree_min < 1 && b.recup_min < 1 ? `${seconds(b.duree_min)}/${seconds(b.recup_min)}`
  : b.distance_m ? `${b.distance_m} m` : b.duree_min ? amount(b.duree_min) : "");

export function blockForm(b, i, n) {
  const genre = GENRES[b.genre] || GENRES.corps;
  const qtyUnit = b.libre ? "lap" : b.distance_m ? (b.distance_m >= 1000 && b.distance_m % 100 === 0 ? "km" : "m") : (b.duree_min && b.duree_min < 1 ? "s" : "min");
  const qty = qtyUnit === "km" ? b.distance_m / 1000 : qtyUnit === "m" ? b.distance_m : qtyUnit === "s" ? Math.round((b.duree_min || 0) * 60) : b.duree_min;
  const effort = b.pct_vma ? "vma" : b.zone_fc ? "fc" : "aucune";
  const restUnit = b.recup_libre ? "lap" : b.recup_min && b.recup_min < 1 ? "s" : "min";
  const rest = restUnit === "s" ? Math.round(b.recup_min * 60) : b.recup_min;
  const suit = b.nom && doseName(b, b.nom) === b.nom ? b.nom : "";
  return `<div class="co-bform" data-block="${i}" data-suit="${F.escape(suit)}" style="--genre:${genre.color}">
    <div class="co-brow">
      <select data-k="genre" aria-label="Type de bloc">${Object.entries(GENRES).map(([k, g]) => `<option value="${k}" ${k === (b.genre || "corps") ? "selected" : ""}>${g.label}</option>`).join("")}</select>
      <input data-k="nom" type="text" maxlength="60" value="${F.escape(b.nom || "")}" placeholder="Nom du bloc" aria-label="Nom du bloc">
      <span class="co-dose"><span class="co-reps"><input data-k="repetitions" type="number" min="1" max="50" value="${b.repetitions || 1}" aria-label="Répétitions"><span>×</span></span>
      <span class="co-qty${qtyUnit === "lap" ? " is-lap" : ""}"><input data-k="qty" type="text" inputmode="decimal" value="${F.escape(qtyUnit === "lap" ? "" : show(qty))}" placeholder="${qtyUnit === "lap" ? "touche Lap" : "durée"}" aria-label="Durée ou distance" ${qtyUnit === "lap" ? "disabled" : ""}>
        <select data-k="unit" aria-label="Unité">${UNITS.map(([u, label]) => `<option value="${u}" ${u === qtyUnit ? "selected" : ""}>${label}</option>`).join("")}</select></span></span>
    </div>
    <div class="co-brow sub">
      <span class="co-effort"><select data-k="effort" aria-label="Intensité"><option value="vma" ${effort === "vma" ? "selected" : ""}>% VMA</option><option value="fc" ${effort === "fc" ? "selected" : ""}>Zone FC</option><option value="aucune" ${effort === "aucune" ? "selected" : ""}>Sans intensité</option></select>
        ${effort === "vma" ? `<input data-k="pct_vma" type="number" min="30" max="140" value="${b.pct_vma ?? ""}" aria-label="Pourcentage de VMA"><span>%</span>`
          : effort === "fc" ? `<input data-k="zone_fc" type="number" min="1" max="5" value="${b.zone_fc ?? ""}" aria-label="Zone de FC">` : ""}</span>
      <span class="co-rest${restUnit === "lap" ? " is-lap" : ""}" ${(b.repetitions || 1) > 1 ? "" : "hidden"}><span>récup</span><input data-k="rest" type="text" inputmode="decimal" value="${F.escape(restUnit === "lap" ? "" : show(rest))}" placeholder="${restUnit === "lap" ? "Lap" : ""}" aria-label="Récupération" ${restUnit === "lap" ? "disabled" : ""}>
        <select data-k="restunit" aria-label="Unité de récupération">${REST_UNITS.map(([u, label]) => `<option value="${u}" ${u === restUnit ? "selected" : ""}>${label}</option>`).join("")}</select>
        <input data-k="recup_texte" type="text" maxlength="40" value="${F.escape(b.recup_texte || "")}" placeholder="trot, marche…" aria-label="Façon de récupérer"></span>
      <input data-k="note" class="co-note" type="text" maxlength="200" value="${F.escape(b.note || "")}" placeholder="Précision (facultatif)" aria-label="Précision">
    </div>
    <span class="co-bside">
      <button type="button" class="co-mini co-flip" data-move="-1" ${i === 0 ? "disabled" : ""} title="Monter">${icon("chevron")}</button>
      <button type="button" class="co-mini" data-dup title="Dupliquer">${icon("copy")}</button>
      <button type="button" class="co-mini" data-move="1" ${i === n - 1 ? "disabled" : ""} title="Descendre">${icon("chevron")}</button>
      <button type="button" class="co-mini" data-del ${n === 1 ? "disabled" : ""} title="Supprimer">${icon("trash")}</button></span></div>`;
}

/** Une seconde répétition, et la récup apparaît : sans redessiner le bloc, où l'on est en train d'écrire. */
export function showRest(el) {
  el.querySelector(".co-rest").hidden = !(Number(el.querySelector('[data-k="repetitions"]').value) > 1);
}

export function readBlock(el, old) {
  const v = (k) => el.querySelector(`[data-k="${k}"]`)?.value ?? "";
  const unit = v("unit");
  const qty = capped(el.querySelector('[data-k="qty"]'), MOST[unit]);
  const effort = v("effort");
  const b = { genre: v("genre"), nom: v("nom").trim(), repetitions: Math.max(1, Math.min(50, Math.round(Number(v("repetitions")) || 1))) };
  if (unit === "lap") b.libre = true;  // jusqu'à la touche Lap : ni durée ni distance
  else if (qty) {
    if (unit === "km") b.distance_m = Math.round(qty * 1000);
    else if (unit === "m") b.distance_m = Math.round(qty);
    else b.duree_min = unit === "s" ? Math.round(qty) / 60 : qty;
  }
  if (effort === "vma") { const p = num(v("pct_vma")); if (p) b.pct_vma = Math.round(p); else if (old?.pct_vma && !el.querySelector('[data-k="pct_vma"]')) b.pct_vma = old.pct_vma; }
  if (effort === "fc") { const z = num(v("zone_fc")); if (z) b.zone_fc = Math.round(z); else if (!el.querySelector('[data-k="zone_fc"]')) b.zone_fc = old?.zone_fc || 2; }
  if (effort === "vma" && !b.pct_vma && !el.querySelector('[data-k="pct_vma"]')) b.pct_vma = 70;
  const rest = capped(el.querySelector('[data-k="rest"]'), REST_MOST[v("restunit")]);
  if (b.repetitions > 1 && v("restunit") === "lap") b.recup_libre = true;
  else if (b.repetitions > 1 && rest) b.recup_min = v("restunit") === "s" ? Math.round(rest) / 60 : rest;
  else if (b.repetitions > 1 && !el.querySelector('[data-k="rest"]') && old?.recup_min) b.recup_min = old.recup_min;
  if (b.repetitions > 1 && (v("recup_texte").trim() || (!el.querySelector('[data-k="recup_texte"]') && old?.recup_texte))) b.recup_texte = v("recup_texte").trim() || old.recup_texte;
  if (v("note").trim()) b.note = v("note").trim();
  const next = el.dataset.suit && el.dataset.suit === b.nom && doseName(b, b.nom);
  if (next) b.nom = el.dataset.suit = el.querySelector('[data-k="nom"]').value = next;
  return b;
}
