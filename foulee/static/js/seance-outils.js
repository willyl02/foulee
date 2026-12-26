// La boîte à outils de l'éditeur de séance (Atelier, « Proposer une séance ») : un bloc tout fait d'un clic, posé à sa place.
// Échauffement, gammes, lignes droites et retour au calme sont des bascules : une séance n'en a qu'un, le même bouton
// l'enlève. Le reste s'ajoute au cœur de la séance, avec trois minutes de récup entre deux efforts différents.
import { B, clone } from "./bloc-editor.js";
import { blockIntensity, blockRest, blockSize, GENRES } from "./coach-ui.js";
import { escape } from "./format.js";
import { icon } from "./icons.js";
import { hard, kindOf } from "./seance-titre.js";

const trot = "trot";
/** Les briques d'une séance, à une dose courante : elle s'ajuste ensuite dans le bloc. */
export const BRIQUES = {
  echauffement: B("echauffement", "Échauffement", { duree_min: 20, pct_vma: 65 }),
  gammes: B("echauffement", "Gammes", { duree_min: 5, note: "Montées de genoux, talons-fesses, pas chassés, foulées bondissantes" }),
  ld: B("echauffement", "Lignes droites", { repetitions: 3, duree_min: 0.33, pct_vma: 90, recup_min: 1, recup_texte: "retour en marchant", note: "Accélérations progressives sur 80 m" }),
  calme: B("calme", "Retour au calme", { duree_min: 10, pct_vma: 60 }),
  footing: B("corps", "Footing", { duree_min: 30, pct_vma: 65 }),
  "vma-30": B("corps", "30/30", { repetitions: 8, duree_min: 0.5, pct_vma: 100, recup_min: 0.5, recup_texte: trot }),
  "vma-1min": B("corps", "1 min", { repetitions: 10, duree_min: 1, pct_vma: 100, recup_min: 1, recup_texte: trot }),
  "vma-200": B("corps", "200 m", { repetitions: 10, distance_m: 200, pct_vma: 105, recup_min: 1, recup_texte: trot }),
  "vma-400": B("corps", "400 m", { repetitions: 10, distance_m: 400, pct_vma: 100, recup_min: 1.5, recup_texte: trot }),
  "vma-3min": B("corps", "3 min", { repetitions: 6, duree_min: 3, pct_vma: 95, recup_min: 2, recup_texte: trot }),
  "vma-1000": B("corps", "1000 m", { repetitions: 5, distance_m: 1000, pct_vma: 92, recup_min: 2, recup_texte: trot }),
  // en côte et au feeling, une allure visée n'aurait pas de sens : la montre n'en donne pas
  cotes: B("corps", "Côtes", { repetitions: 10, duree_min: 0.75, recup_min: 1.5, recup_texte: "descente en trottinant", note: "Pente de 5 à 8 %, foulée dynamique" }),
  fartlek: B("corps", "Fartlek", { duree_min: 25, note: "Des accélérations de 30 s à 2 min, quand tu en as envie" }),
  seuil: B("corps", "Seuil", { repetitions: 3, duree_min: 10, pct_vma: 88, recup_min: 2, recup_texte: trot }),
  "allure-10": B("corps", "Allure 10 km", { repetitions: 3, distance_m: 2000, pct_vma: 90, recup_min: 2, recup_texte: trot }),
  "allure-semi": B("corps", "Allure semi", { repetitions: 3, distance_m: 3000, pct_vma: 84, recup_min: 2, recup_texte: trot }),
  "allure-marathon": B("corps", "Allure marathon", { repetitions: 2, duree_min: 20, pct_vma: 78, recup_min: 3, recup_texte: trot }),
  pause: B("libre", "Récup entre les séries", { duree_min: 3, pct_vma: 55, note: "En trottinant ou en marchant" }),
  ppg: B("libre", "PPG", { duree_min: 10, note: "Gainage, squats, fentes, montées sur pointes" }),
  vide: B("corps", "", { duree_min: 10, pct_vma: 75 }),
};
/** En fin de footing, elles se font plus nombreuses et plus vives. */
const LD_FOOTING = { ...BRIQUES.ld, genre: "corps", repetitions: 6, pct_vma: 100 };

export const BOITE = [
  { nom: "Avant et après", outils: [["echauffement", "Échauffement"], ["gammes", "Gammes"], ["ld", "Lignes droites"], ["calme", "Retour au calme"]] },
  { nom: "Corps de séance", outils: [["footing", "Footing"], ["vma-30", "30/30"], ["vma-1min", "1 min / 1 min"], ["vma-200", "200 m"], ["vma-400", "400 m"], ["vma-3min", "3 min"], ["vma-1000", "1000 m"],
    ["cotes", "Côtes"], ["fartlek", "Fartlek"], ["seuil", "Seuil"], ["allure-10", "Allure 10 km"], ["allure-semi", "Allure semi"], ["allure-marathon", "Allure marathon"]] },
  { nom: "En plus", outils: [["series", "Une série de plus"], ["pause", "Récup 3 min"], ["ppg", "PPG"], ["vide", "Bloc vide"]] },
].map((g) => ({ ...g, outils: g.outils.map(([cle, nom]) => ({ cle, nom })) }));
const ONLY_ONE = ["echauffement", "gammes", "ld", "calme"];

export const has = (blocs, key) => ONLY_ONE.includes(key) && blocs.some((b) => kindOf(b) === key);
/** L'outil a-t-il de quoi agir ? « Une série de plus » répète un effort : il en faut un. */
export const ready = (blocs, key) => key !== "series" || blocs.some(hard);

/** ``{ blocs, at }`` : la séance avec cet outil (ou sans lui, au second clic), et la place du bloc ajouté (-1 : retiré). */
export function add(blocs, key) {
  const list = clone(blocs);
  if (has(list, key)) {
    const rest = list.filter((b) => kindOf(b) !== key);
    return { blocs: rest.length ? rest : list, at: -1 };      // une séance n'est jamais vide
  }
  const put = (i, ...pieces) => { list.splice(i, 0, ...clone(pieces)); return { blocs: list, at: i + pieces.length - 1 }; };
  const past = (...kinds) => list.reduce((at, b, i) => (kinds.includes(kindOf(b)) ? i + 1 : at), 0);
  let end = list.length;                                       // la fin du cœur : avant la PPG et le retour au calme
  while (end && kindOf(list[end - 1]) === "ppg") end -= 1;
  const close = end;
  while (end && kindOf(list[end - 1]) === "calme") end -= 1;
  const jog = list.some((b) => kindOf(b) === "corps") && !list.some(hard);   // rien qu'un footing, pour l'instant
  if (key === "echauffement") return put(0, BRIQUES[key]);
  if (key === "calme") return put(close, BRIQUES[key]);
  if (key === "ppg") return put(list.length, BRIQUES[key]);
  if (key === "gammes") return jog ? put(past("echauffement", "corps"), { ...BRIQUES[key], genre: "corps" }) : put(past("echauffement"), BRIQUES[key]);
  if (key === "ld") return jog ? put(past("echauffement", "corps", "gammes"), LD_FOOTING) : put(past("echauffement", "gammes"), BRIQUES[key]);
  if (key === "series") {
    if (!ready(list, key)) return { blocs: list, at: -1 };
    const start = list.slice(0, end).reduce((at, b, i) => (kindOf(b) === "pause" ? i + 1 : at), 0);
    const first = list.findIndex((b, i) => i >= start && hard(b));
    return first < 0 ? { blocs: list, at: -1 } : put(end, BRIQUES.pause, ...list.slice(first, end));
  }
  const piece = BRIQUES[key];
  return end && hard(piece) && hard(list[end - 1]) ? put(end, BRIQUES.pause, piece) : put(end, piece);
}

/** « 8 × 30 s · 100 % VMA · récup 30 s trot » : ce que l'outil ajoute, à lire avant de cliquer. */
const dose = (key) => (BRIQUES[key] ? [blockSize(BRIQUES[key]), blockIntensity(BRIQUES[key]), blockRest(BRIQUES[key])].filter(Boolean).join(" · ") : "Le dernier effort, encore une fois, après 3 min de récup");

const drawn = new WeakMap();
const markup = (blocs) => `<div class="so" role="group" aria-label="Boîte à outils">${BOITE.map((g) => `<div class="so-rang"><span class="so-nom">${g.nom}</span><span class="so-outils">${g.outils.map(({ cle, nom }) => {
    const only = ONLY_ONE.includes(cle); const on = has(blocs, cle);
    return `<button type="button" class="so-outil" data-outil="${cle}" ${only ? `aria-pressed="${on}"` : ""} ${ready(blocs, cle) ? "" : "disabled"} title="${escape(on ? `Enlever : ${nom.toLowerCase()}` : dose(cle))}"
      style="--genre:${GENRES[BRIQUES[cle]?.genre || "corps"].color}">${icon(on ? "check" : cle === "series" ? "copy" : "plus")}${nom}</button>`;
  }).join("")}</span></div>`).join("")}</div>`;

/** Dessine la boîte pour cette séance. Rien de neuf : on n'y touche pas ; sinon, au téléphone, chaque rangée reste où le doigt
 *  l'a fait défiler. */
export function boite(box, blocs) {
  const html = markup(blocs);
  if (drawn.get(box) === html) return;
  const rows = () => [...box.querySelectorAll(".so-outils")];
  const scrolled = rows().map((r) => r.scrollLeft);
  const held = box.contains(document.activeElement) && document.activeElement.dataset.outil;
  box.innerHTML = html;
  drawn.set(box, html);
  rows().forEach((r, i) => { r.scrollLeft = scrolled[i] || 0; });
  if (held) box.querySelector(`[data-outil="${held}"]`)?.focus({ preventScroll: true });
}

/** Les clics de la boîte, dans la page ``root``. ``blocs()`` : la séance telle qu'elle est à l'écran ; ``poser(blocs)`` la
 *  redessine. Le bloc ajouté se montre d'un éclat. */
export function ecouter(root, { blocs, poser }) {
  root.querySelector("[data-boite]").addEventListener("click", (e) => {
    const tool = e.target.closest("[data-outil]");
    if (!tool) return;
    const { blocs: next, at } = add(blocs(), tool.dataset.outil);
    poser(next);
    if (at >= 0) root.querySelector(`[data-block="${at}"]`)?.classList.add("is-new");
  });
}
