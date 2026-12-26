// La boîte à outils de l'éditeur de séance (Atelier, « Proposer une séance ») : un bloc tout fait d'un clic, posé à sa place.
// Échauffement, gammes, lignes droites et retour au calme sont des bascules : une séance n'en a qu'un, le même bouton
// l'enlève. Les efforts s'ajoutent au cœur de la séance, avec trois minutes de récup entre deux ; une transition se glisse entre
// deux blocs. Chaque outil s'explique dans une bulle, et tous à la fois derrière le « ? ».
import { B, clone } from "./bloc-editor.js";
import { installBulles } from "./bulles.js";
import { blockIntensity, blockRest, blockSize, GENRES } from "./coach-ui.js";
import { openDialog } from "./fenetres.js";
import { escape } from "./format.js";
import { icon } from "./icons.js";
import { fleches } from "./seance-historique.js";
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
  // ni l'une ni l'autre n'a d'allure à tenir : la montre vibrerait dès qu'on marche
  pause: B("transition", "Récup entre les séries", { duree_min: 3, note: "En trottinant ou en marchant" }),
  temps: B("transition", "Transition", { duree_min: 3 }),
  lap: B("transition", "Transition", { libre: true }),
  ppg: B("libre", "PPG", { duree_min: 10, note: "Gainage, squats, fentes, montées sur pointes" }),
  vide: B("corps", "", { duree_min: 10, pct_vma: 75 }),
};
/** En fin de footing, elles se font plus nombreuses et plus vives. */
const LD_FOOTING = { ...BRIQUES.ld, genre: "corps", repetitions: 6, pct_vma: 100 };

/** Les outils, rangée par rangée : [clé, nom, ce que c'est et à quoi ça sert, nom complet si le premier est une abréviation]. */
export const BOITE = [
  { nom: "Avant et après", outils: [
    ["echauffement", "Échauffement", "Un footing tranquille pour monter en température. Indispensable avant de courir vite."],
    ["gammes", "Gammes", "Des exercices de foulée : montées de genoux, talons-fesses, pas chassés. Ils réveillent les pieds et la foulée avant d'aller vite."],
    ["ld", "Lignes droites", "Des accélérations progressives sur 80 m environ, sans sprinter, retour en marchant. À la fin de l'échauffement, ou d'un footing pour garder de la vitesse."],
    ["calme", "Retour au calme", "Un footing très lent après l'effort, le temps que le cœur et le souffle redescendent."]] },
  { nom: "Corps de séance", outils: [
    ["footing", "Footing", "De l'endurance : tu dois pouvoir parler en courant. C'est l'essentiel d'un entraînement."],
    ["vma-30", "30/30", "30 secondes vite, 30 secondes en trottinant. Le plus simple pour travailler ta VMA, la vitesse que tu tiens 5 à 7 minutes."],
    ["vma-1min", "1 min / 1 min", "Une minute vite, une minute en trottinant : la VMA, un cran plus dur que le 30/30."],
    ["vma-200", "200 m", "Un demi-tour de piste, un peu plus vite que ta VMA, la foulée ample."],
    ["vma-400", "400 m", "Un tour de piste à ta VMA. Régulier : le dernier ressemble au premier."],
    ["vma-3min", "3 min", "Des efforts longs, un peu sous ta VMA : le cœur travaille presque à fond, plus longtemps."],
    ["vma-1000", "1000 m", "Deux tours et demi de piste, un peu sous ta VMA. Un classique pour préparer un 5 ou un 10 km."],
    ["cotes", "Côtes", "Tu montes avec tonus, tu redescends en trottinant. De la force et de la vitesse, sans regarder l'allure."],
    ["fartlek", "Fartlek", "« Jeu de vitesse », en suédois : tu accélères quand tu veux, jusqu'à un arbre ou une bosse, sans regarder ta montre."],
    ["seuil", "Seuil", "Soutenu, mais contrôlé : l'allure la plus rapide que tu tiens environ une heure."],
    ["allure-10", "Allure 10 km", "L'allure de ton prochain 10 km, pour l'apprendre. Remplace le pourcentage par celui de ton objectif."],
    ["allure-semi", "Allure semi", "L'allure de ton prochain semi-marathon, pour l'apprendre. Remplace le pourcentage par celui de ton objectif."],
    ["allure-marathon", "Allure marathon", "L'allure de ton prochain marathon : elle doit te sembler facile. Remplace le pourcentage par celui de ton objectif."]] },
  { nom: "Transition", outils: [
    ["temps", "Temps", "Une pause minutée entre deux blocs, pour souffler, boire ou marcher. La montre repart toute seule.", "Transition au temps"],
    ["lap", "Appui sur Lap", "La montre attend que tu appuies sur Lap pour passer à la suite. Pratique au stade : rejoindre la piste, changer de chaussures, te placer au départ.", "Transition à la touche Lap"]] },
  { nom: "En plus", outils: [
    ["series", "Une série de plus", "Refait le dernier effort, avec une récup entre les deux : « 8 × 30/30 » devient « 2 × (8 × 30/30) »."],
    ["ppg", "PPG", "Du renfo sans matériel : gainage, squats, fentes, montées sur pointes. Des muscles plus solides, pour mieux courir.", "PPG : préparation physique générale"],
    ["vide", "Bloc vide", "Un bloc à remplir toi-même, pour tout ce qui n'est pas dans la boîte."]] },
].map((g) => ({ ...g, outils: g.outils.map(([cle, nom, texte, titre = nom]) => ({ cle, nom, texte, titre })) }));
const outil = (key) => BOITE.flatMap((g) => g.outils).find((o) => o.cle === key);
const ONLY_ONE = ["echauffement", "gammes", "ld", "calme"];

export const has = (blocs, key) => ONLY_ONE.includes(key) && blocs.some((b) => kindOf(b) === key);
const TRANSITIONS = ["temps", "lap"];

/** Où finit le cœur de la séance : avant le retour au calme et la PPG. ``[fin du cœur, fin du retour au calme]`` */
function ends(list) {
  let close = list.length;
  while (close && kindOf(list[close - 1]) === "ppg") close -= 1;
  let end = close;
  while (end && kindOf(list[end - 1]) === "calme") end -= 1;
  return [end, close];
}
/** Les places où une transition servirait, la plus utile d'abord : avant le corps de séance, entre deux efforts, avant le retour
 *  au calme, dans l'échauffement, avant la PPG. Jamais deux de suite, jamais au début ni à la fin. */
function seams(list) {
  const [end, close] = ends(list);
  let warm = 0;
  while (warm < end && list[warm].genre !== "corps" && list[warm].genre !== "libre") warm += 1;
  while (warm > 0 && list[warm - 1].genre === "transition") warm -= 1;
  const from = (a, b) => Array.from({ length: Math.max(0, b - a) }, (_, i) => a + i);
  const free = (i) => i > 0 && kindOf(list[i - 1]) !== "pause" && (i === list.length || kindOf(list[i]) !== "pause");
  return [warm, ...from(warm + 1, end), end, ...from(1, warm), ...from(close, list.length)].filter(free);
}
/** L'outil a-t-il de quoi agir ? « Une série de plus » répète un effort, une transition sépare deux blocs. */
export const ready = (blocs, key) => (key === "series" ? blocs.some(hard) : !TRANSITIONS.includes(key) || seams(blocs).length > 0);

/** ``{ blocs, at }`` : la séance avec cet outil (ou sans lui, au second clic), et la place du bloc ajouté (-1 : retiré).
 *  ``ici`` : le bloc où l'on est ; une transition se pose juste après lui. */
export function add(blocs, key, ici = -1) {
  const list = clone(blocs);
  if (has(list, key)) {
    const rest = list.filter((b) => kindOf(b) !== key);
    return { blocs: rest.length ? rest : list, at: -1 };      // une séance n'est jamais vide
  }
  const put = (i, ...pieces) => { list.splice(i, 0, ...clone(pieces)); return { blocs: list, at: i + pieces.length - 1 }; };
  const past = (...kinds) => list.reduce((at, b, i) => (kinds.includes(kindOf(b)) ? i + 1 : at), 0);
  const [end, close] = ends(list);
  if (TRANSITIONS.includes(key)) {
    const places = seams(list);
    if (!places.length) return { blocs: list, at: -1 };
    return put(ici >= 0 && places.includes(ici + 1) ? ici + 1 : places[0], BRIQUES[key]);
  }
  const after = (...kinds) => { let i = past(...kinds); while (i < end && kindOf(list[i]) === "pause") i += 1; return i; };
  const jog = list.some((b) => kindOf(b) === "corps") && !list.some(hard);   // rien qu'un footing, pour l'instant
  if (key === "echauffement") return put(0, BRIQUES[key]);
  if (key === "calme") return put(close, BRIQUES[key]);
  if (key === "ppg") return put(list.length, BRIQUES[key]);
  if (key === "gammes") return jog ? put(after("echauffement", "corps"), { ...BRIQUES[key], genre: "corps" }) : put(past("echauffement"), BRIQUES[key]);
  if (key === "ld") return jog ? put(after("echauffement", "corps", "gammes"), LD_FOOTING) : put(past("echauffement", "gammes"), BRIQUES[key]);
  if (key === "series") {
    if (!ready(list, key)) return { blocs: list, at: -1 };
    let stop = end;                                            // une transition attend déjà la suite : elle sépare les deux séries
    while (stop && kindOf(list[stop - 1]) === "pause") stop -= 1;
    const start = list.slice(0, stop).reduce((at, b, i) => (kindOf(b) === "pause" ? i + 1 : at), 0);
    const first = list.findIndex((b, i) => i >= start && i < stop && hard(b));
    return first < 0 ? { blocs: list, at: -1 } : put(end, ...(stop < end ? [] : [BRIQUES.pause]), ...list.slice(first, stop));
  }
  const piece = BRIQUES[key];
  return end && hard(piece) && hard(list[end - 1]) ? put(end, BRIQUES.pause, piece) : put(end, piece);
}

/** « 8 × 30 s · 100 % VMA · récup 30 s trot » : ce que l'outil ajoute. */
const dose = (key) => (key === "series" ? "le même effort, après 3 min de récup" : key === "lap" ? "une étape sans durée, jusqu'à la touche Lap"
  : [blockSize(BRIQUES[key]), blockIntensity(BRIQUES[key]), blockRest(BRIQUES[key])].filter(Boolean).join(" · "));

/** L'info-bulle d'un outil : son nom complet, ce qu'il est, et ce que fera le clic dans cette séance. */
export function explique(key, blocs) {
  const { titre, texte } = outil(key);
  const note = has(blocs, key) ? "Il est dans ta séance : un clic l'enlève." : ready(blocs, key) ? `Ajoute ${dose(key)}`
    : key === "series" ? "Ajoute d'abord un effort." : "Il y en a déjà une à chaque endroit utile.";
  return { titre, texte, note };
}

/** Tous les outils à lire d'un coup : au téléphone, une bulle ne s'ouvre pas toute seule. */
function toutExpliquer() {
  openDialog(`<form class="dlg so-lexique" method="dialog">
    <div class="dlg-head"><h2>La boîte à outils</h2><p>Un clic pose le bloc à sa place. Tu ajustes ensuite ses chiffres.</p></div>
    <div class="dlg-body">${BOITE.map((g) => `<h3>${g.nom}</h3><dl>${g.outils.map((o) => `<div style="--genre:${teinte(o.cle)}"><dt>${escape(o.titre)}</dt><dd>${escape(o.texte)}<small>${escape(dose(o.cle))}</small></dd></div>`).join("")}</dl>`).join("")}</div>
    <div class="dlg-foot"><button class="btn btn-primary" type="submit">Fermer</button></div></form>`);
}

const drawn = new WeakMap();
const teinte = (key) => GENRES[BRIQUES[key]?.genre || "corps"].color;
const markup = (blocs) => `<div class="so-tete"><p class="co-lbl">Boîte à outils</p><button type="button" class="so-aide" data-lexique title="À quoi sert chaque outil ?" aria-label="À quoi sert chaque outil ?">${icon("help")}</button>${fleches()}</div>
  <div class="so" role="group" aria-label="Boîte à outils">${BOITE.map((g) => `<div class="so-rang"><span class="so-nom">${g.nom}</span><span class="so-outils">${g.outils.map(({ cle, nom }) => {
    const on = has(blocs, cle); const { titre, texte, note } = explique(cle, blocs);
    // éteint, un bouton « disabled » ne s'expliquerait plus : on le dit autrement
    return `<button type="button" class="so-outil" data-outil="${cle}" ${ONLY_ONE.includes(cle) ? `aria-pressed="${on}"` : ""} ${ready(blocs, cle) ? "" : `aria-disabled="true"`}
      data-bulle="${escape(texte)}" data-bulle-titre="${escape(titre)}" data-bulle-note="${escape(note)}"
      style="--genre:${teinte(cle)}">${icon(on ? "check" : cle === "series" ? "copy" : "plus")}${nom}</button>`;
  }).join("")}</span></div>`).join("")}</div>`;

/** Dessine la boîte pour cette séance. Rien de neuf : on n'y touche pas ; sinon, au téléphone, chaque rangée reste où le doigt
 *  l'a fait défiler. */
export function boite(box, blocs) {
  const html = markup(blocs);
  if (drawn.get(box) === html) return;
  const rows = () => [...box.querySelectorAll(".so-outils")];
  const scrolled = rows().map((r) => r.scrollLeft);
  const held = box.contains(document.activeElement) && document.activeElement.dataset.outil;
  const ring = Boolean(held) && document.activeElement.matches(":focus-visible");   // au clavier seulement
  box.innerHTML = html;
  drawn.set(box, html);
  rows().forEach((r, i) => { r.scrollLeft = scrolled[i] || 0; });
  if (held) box.querySelector(`[data-outil="${held}"]`)?.focus({ preventScroll: true, focusVisible: ring });
}

/** Les clics de la boîte et de « Ajouter un bloc », dans l'éditeur ``root``. ``blocs()`` : la séance telle qu'elle est à l'écran ;
 *  ``poser(blocs)`` la redessine. Le bloc ajouté se montre d'un éclat. */
export function ecouter(root, { blocs, poser }) {
  installBulles();
  const list = root.querySelector("[data-blocks]");
  // le bloc où l'on est : celui qu'on vient d'ajouter ou de toucher
  const settle = (el) => { list.querySelector(".is-ici")?.classList.remove("is-ici"); el?.classList.add("is-ici"); };
  for (const kind of ["focusin", "click"]) list.addEventListener(kind, (e) => { const el = e.target.closest("[data-block]"); if (el) settle(el); });
  const use = (key) => {
    const now = blocs();
    if (!ready(now, key)) return;
    const { blocs: next, at } = add(now, key, Number(list.querySelector(".is-ici")?.dataset.block ?? -1));
    poser(next);
    const fresh = at < 0 ? null : list.querySelector(`[data-block="${at}"]`);
    fresh?.classList.add("is-new");
    settle(fresh);
  };
  root.querySelector("[data-boite]").addEventListener("click", (e) => {
    if (e.target.closest("[data-lexique]")) { toutExpliquer(); return; }
    const tool = e.target.closest("[data-outil]");
    if (tool) use(tool.dataset.outil);
  });
  root.querySelector("[data-ajouter]").addEventListener("click", () => use("vide"));
}
