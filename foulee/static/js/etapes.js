// Une séance faite, étape par étape : l'allure visée et celles qui ont été courues (foulee/etapes.py). Sur l'Accueil (« Ma séance
// du jour ») et en haut de la page d'une séance.
import * as F from "./format.js";
import { tint } from "./sketch.js";

const MANY = 6;    // au-delà, la moyenne et l'écart : vingt allures à la suite ne se lisent pas
const WALK = 1.4;  // m/s, 12 min au km : en dessous, on marche (fractions.js)

/** 45 s · 1 min 30 · 10 min · 400 m · 2,5 km */
export function size(s) {
  if (s.distance_m) return s.distance_m >= 1000 ? `${String(s.distance_m / 1000).replace(".", ",")} km` : `${s.distance_m} m`;
  if (!s.duree_s) return "";
  const m = Math.floor(s.duree_s / 60), rest = s.duree_s % 60;
  const text = !m ? `${rest} s` : m >= 60 ? F.duration(s.duree_s) : `${m} min${rest ? ` ${String(rest).padStart(2, "0")}` : ""}`;
  return s.environ ? `≈ ${text}` : text;
}

const middle = ([slow, fast]) => 2 / (1 / slow + 1 / fast);   // le milieu de 3:02 et 3:32 est 3:17, comme sur la montre

/** « 3:17 » pour un effort, « 5:08 à 5:38 » en aisance : là, c'est une fourchette qu'on vise. */
export function aim(s) {
  if (s.vise) return s.fourchette && F.pace(s.vise[0]) !== F.pace(s.vise[1]) ? `${F.pace(s.vise[1])} à ${F.pace(s.vise[0])}` : F.pace(middle(s.vise));
  return s.zone_fc ? `zone FC ${s.zone_fc}` : "";
}

/** Ce que veut dire le vert : « à 15 s près de l'allure visée », quand la fourchette est la même pour tous les efforts. */
function margin(all) {
  const near = all.filter((s) => s.vise && !s.fourchette).map((s) => Math.round((1000 / s.vise[0] - 1000 / s.vise[1]) / 2));
  return near.length && Math.max(...near) - Math.min(...near) <= 1 ? `à ${Math.max(...near)} s près de l'allure visée` : "dans la fourchette visée";
}

/** Une étape en mots : « Échauffement » et sa taille, « 1 min » et son nom (« Allure VMA »), « 5 min de récup ». */
export function label(s) {
  const much = size(s);
  if (s.genre === "echauffement") return ["Échauffement", much || "jusqu'à la touche Lap"];
  if (s.genre === "calme") return ["Retour au calme", much || "jusqu'à la touche Lap"];
  if (s.genre === "recup") return [much ? `${much} de récup` : "Récup", much ? "" : "jusqu'à la touche Lap"];
  return [much || s.nom || "Effort", much ? s.nom || "" : "jusqu'à la touche Lap"];
}

/** Ce qui a été fait, répétition par répétition : [{ texte, tenu, detail }]. */
export function done(s) {
  return s.faits.map((f) => {
    const text = s.zone_fc ? (f.fc ? `${f.fc} bpm` : "–") : s.genre === "recup" && s.libre ? size({ duree_s: f.duree_s })
      : !F.isNum(f.vitesse) || f.vitesse < WALK ? "marche" : F.pace(f.vitesse);
    return { texte: text, tenu: f.tenu === true, detail: [size({ duree_s: f.duree_s }), f.distance_m ? `${F.int(f.distance_m)} m` : "", f.fc ? `${f.fc} bpm` : "",
      f.tenu ? "dans l'allure visée" : ""].filter(Boolean).join(" · ") };
  });
}

/** Beaucoup de répétitions : « 3:34 en moyenne », « de 3:25 à 3:43 », « 5 sur 8 dans l'allure ». */
export function summary(s) {
  const runs = s.faits.filter((f) => f.vitesse >= WALK), speeds = runs.map((f) => f.vitesse);
  if (!speeds.length) return null;
  const mean = runs.reduce((t, f) => t + f.distance_m, 0) / runs.reduce((t, f) => t + f.duree_s, 0);
  const held = s.faits.filter((f) => f.tenu).length;
  return [`${F.pace(mean)} en moyenne`, `de ${F.pace(Math.max(...speeds))} à ${F.pace(Math.min(...speeds))}`,
    s.vise ? `${held} sur ${s.faits.length} dans l'allure` : ""].filter(Boolean);
}

function doneHTML(s) {
  if (!s.faits.length) return `<span class="et-none">pas faite</span>`;
  const many = s.faits.length > MANY && !s.zone_fc && !(s.genre === "recup" && s.libre) ? summary(s) : null;
  if (many) return `<b>${many[0]}</b><small>${many.slice(1).join(" · ")}</small>`;
  return done(s).map((d) => `<span class="et-run${d.tenu ? " is-held" : ""}" title="${F.escape(d.detail)}">${d.texte}</span>`).join(" ");
}

const steps = (e) => (e?.groupes || []).flatMap((g) => g.etapes);

/** Une seule étape (un footing) : une ligne suffit, « Allure ». [quoi, prévu, fait] */
export function alone(e) {
  const all = steps(e);
  if (all.length !== 1 || e.groupes[0].fois !== 1 || !aim(all[0]) || !all[0].faits.length) return null;
  const heart = Boolean(all[0].zone_fc);
  return [heart ? "FC" : "Allure", `${aim(all[0])}${heart ? "" : " /km"}`, `${done(all[0])[0].texte}${heart ? "" : " /km"}`];
}

/** La clé Garmin de ce membre : « la », « refusee », « a-donner » (l'administrateur la propose), ou rien. C'est elle qui ramène les
 *  allures visées que Garmin retire du fichier d'une séance créée dans une autre appli. */
export const keyState = (boot) => (boot.cle ? (boot.cle_refusee ? "refusee" : "la") : boot.en_ligne?.fonctions?.cle_garmin === true ? "a-donner" : "");
const KEY = {
  la: "Foulée les reprend avec ta clé Garmin, à la prochaine synchro.",
  refusee: `Garmin refuse ta clé : <a href="#/reglages?section=cle">remplace-la</a>, et Foulée les retrouvera.`,
  "a-donner": `<a href="#/reglages?section=cle">Avec ta clé Garmin</a>, Foulée les retrouve.`,
};

/** Le tableau : une ligne par étape, les répétitions d'une boucle à la suite. Vide pour une séance d'une seule étape. */
export function stepsHTML(e, { vma = null, cle = "" } = {}) {
  const all = steps(e);
  if (all.length < 2) return "";
  const aims = all.some(aim), held = all.some((s) => s.faits.some((f) => f.tenu));
  const row = (s, first) => {
    const [name, more] = label(s), speed = s.vise ? middle(s.vise) : s.faits[0]?.vitesse;
    const colour = tint(s.genre === "recup" ? null : speed && vma ? (speed * 360) / vma : { echauffement: 65, calme: 60 }[s.genre] || 88);
    return `<tr${s.genre === "recup" ? ' class="is-rest"' : ""}>${first}<th scope="row"><i class="et-bar" style="background:${colour}"></i><span>${F.escape(name)}${more ? `<small>${F.escape(more)}</small>` : ""}</span></th>
      ${aims ? `<td class="et-aim"${s.vise ? ` title="De ${F.pace(s.vise[1])} à ${F.pace(s.vise[0])} /km"` : ""}>${F.escape(aim(s)) || "–"}</td>` : ""}<td class="et-done">${doneHTML(s)}</td></tr>`;
  };
  const body = e.groupes.map((g) => `<tbody${g.fois > 1 ? ' class="is-loop"' : ""}>${g.etapes.map((s, i) => row(s, g.fois === 1 ? `<td class="et-x"></td>`
    : i ? "" : `<th class="et-x" scope="rowgroup" rowspan="${g.etapes.length}"><b>${g.fois}</b><span aria-hidden="true">×</span><span class="sr-only"> fois</span></th>`)).join("")}</tbody>`).join("");
  return `<div class="et"><table><caption class="sr-only">La séance étape par étape</caption>
    <thead><tr><td class="et-x"></td><th scope="col">Étape</th>${aims ? `<th scope="col">Visé <small>/km</small></th>` : ""}<th scope="col">Couru <small>/km</small></th></tr></thead>${body}</table>
    ${held ? `<p class="et-key"><span class="is-held">En vert</span>, ${margin(all)}.</p>` : ""}
    ${e.incomplet ? `<p class="et-key">Garmin ne transmet pas les allures visées d'une séance créée dans une autre appli.${KEY[cle] ? ` ${KEY[cle]}` : ""}</p>` : ""}</div>`;
}
