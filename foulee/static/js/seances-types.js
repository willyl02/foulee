// Les séances toutes faites, dans les deux familles d'un entraînement polarisé : l'endurance et ses variantes, le gros de la
// semaine ; et la qualité, une ou deux fois. Ce que les coachs donnent couramment : marathons.com, The Running
// Collective, Campus Coach et Decathlon pour les doses en % de VMA ; 4 × 8 min, Seiler et al. (2013) ; 4 × 4 min, Stöggl et
// Sperlich (2014). Un nom qui donne des chiffres est celui que Foulée écrirait (seance-titre.js) : il suit la séance qu'on ajuste.
import { B, SPORTS } from "./bloc-editor.js";
import { totalMinutes } from "./coach-ui.js";
import { duration, escape } from "./format.js";
import { BRIQUES } from "./seance-outils.js";
import { sketchSVG } from "./sketch.js";

const { echauffement, gammes, ld, calme, pause } = BRIQUES;
const brique = (key, extra = {}) => ({ ...BRIQUES[key], ...extra });
const seance = (titre, consigne, blocs, sport = "course") => ({ titre, sport, consigne, blocs });
/** Une séance de qualité : l'échauffement au complet, son cœur, le retour au calme. */
const qualite = (titre, consigne, ...coeur) => seance(titre, consigne, [echauffement, gammes, ld, ...coeur, calme]);
/** Au seuil et à l'allure de course, le footing d'échauffement suffit. */
const allure = (titre, consigne, ...coeur) => seance(titre, consigne, [echauffement, ...coeur, calme]);
const foot = (duree_min, pct_vma = 65, nom = "Footing", extra = {}) => B("corps", nom, { duree_min, pct_vma, ...extra });
const vite = (n) => ({ ...ld, genre: "corps", repetitions: n, pct_vma: 100 });
const pas = (minutes) => B("libre", "Récup", { duree_min: minutes, pct_vma: 55 });

export const FAMILLES = [
  { cle: "endurance", nom: "Endurance", mot: "En polarisé, environ 8 séances sur 10. Tu dois pouvoir parler en courant.", groupes: [
    { nom: "", seances: [
      seance("Footing en endurance fondamentale", "Aisance respiratoire : tu dois pouvoir parler en courant.", [foot(45)]),
      seance("Footing de récupération", "Le lendemain d'une séance dure : très lent, sur du plat. Si les jambes tirent, marche ou repose-toi.", [foot(30, 60)]),
      seance("Footing et lignes droites", "Les lignes droites : vite mais relâché, sans sprinter. Pas le lendemain d'une séance dure.", [foot(45), vite(6)]),
      seance("Footing et gammes", "Pour la foulée : des gammes appliquées plutôt que rapides, puis quelques lignes droites.",
        [foot(30), brique("gammes", { genre: "corps", duree_min: 10 }), vite(4), foot(10)]),
      seance("Footing progressif", "Chaque quart d'heure un peu plus vite, sans jamais forcer : tu peux encore parler à la fin.",
        [foot(15, 62, "Tout doux"), foot(15, 68, "Endurance"), foot(15, 75, "Endurance active")]),
      seance("Footing vallonné", "Dans les montées, ralentis : c'est l'effort qui reste facile, pas l'allure.", [B("corps", "Footing vallonné", { duree_min: 50, note: "À l'effort, sans regarder l'allure" })]),
      seance("Sortie longue", "Lentement et longtemps. Emporte à boire.", [foot(90, 65, "Endurance")]),
      seance("Sortie longue vallonnée", "Pour le trail : marche dans les raides, déroule dans les descentes. Emporte à boire et à manger.",
        [B("corps", "Endurance vallonnée", { duree_min: 120, note: "À l'effort, sans regarder l'allure" })], "trail"),
      seance("Veille de course", "Juste pour te dégourdir : finis avec l'envie d'en faire plus.", [foot(20, 62), vite(3)]),
      seance("Course et marche", "Pour débuter, ou reprendre après une coupure : la marche fait partie de la séance.",
        [B("corps", "Course", { repetitions: 8, duree_min: 3, pct_vma: 62, recup_min: 1, recup_texte: "marche" })]),
    ] },
  ] },
  { cle: "qualite", nom: "Qualité", mot: "En polarisé, une ou deux par semaine, jamais deux jours de suite.", groupes: [
    { nom: "VMA courte", seances: [
      qualite("VMA courte 2 × (8 × 30/30)", "Vite, mais relâché : la dernière ressemble à la première.", BRIQUES["vma-30"], pause, BRIQUES["vma-30"]),
      qualite("VMA courte 10 × 1 min", "Une minute vite, une minute en trottinant : régulier du premier au dernier.", BRIQUES["vma-1min"]),
      qualite("VMA courte 2 × (10 × 200 m)", "La foulée ample, sans te crisper.", BRIQUES["vma-200"], pause, BRIQUES["vma-200"]),
      qualite("VMA courte 10 × 400 m", "Départs maîtrisés, la dernière doit ressembler à la première.", BRIQUES["vma-400"]),
    ] },
    { nom: "VMA longue", seances: [
      qualite("VMA longue 6 × 3 min", "Une allure que tu tiens jusqu'au bout : le dernier comme le premier.", BRIQUES["vma-3min"]),
      qualite("VMA longue 5 × 1000 m", "Régulier : garde de la marge sur les deux premiers.", BRIQUES["vma-1000"]),
      qualite("VMA longue 4 × 4 min", "Intense, et trois vraies minutes pour souffler entre chaque.", brique("vma-3min", { nom: "4 min", repetitions: 4, duree_min: 4, pct_vma: 93, recup_min: 3 })),
      qualite("VMA longue 4 × 8 min", "Le plus vite que tu puisses tenir sur les quatre, ni plus ni moins.", brique("vma-3min", { nom: "8 min", repetitions: 4, duree_min: 8, pct_vma: 90, recup_min: 2 })),
      qualite("Pyramide 1-2-3-3-2-1 min", "Tu montes, tu redescends, à la même allure du début à la fin.",
        ...[[1, 1], [2, 1], [3, 1.5], [3, 1.5], [2, 1], [1, 0]].flatMap(([m, r]) => [B("corps", `${m} min`, { duree_min: m, pct_vma: 95 }), ...(r ? [pas(r)] : [])])),
    ] },
    { nom: "Côtes et fartlek", seances: [
      qualite("Côtes 10 × 45 s", "À l'effort, pas à l'allure : tonique en montant, tranquille en descendant.", BRIQUES.cotes),
      qualite("Côtes 6 × 2 min", "Une pente plus douce, un effort long et régulier.", brique("cotes", { repetitions: 6, duree_min: 2, recup_min: 2.5, note: "Pente de 4 à 6 %, buste droit" })),
      allure("Fartlek 25 min", "Joue avec le terrain : relance sur une bosse, jusqu'à un arbre, sans regarder ta montre.", BRIQUES.fartlek),
    ] },
    { nom: "Seuil", seances: [
      allure("Seuil 3 × 10 min", "Blocs réguliers plutôt que rapides : le 3e ne doit pas être plus lent que le 1er.", BRIQUES.seuil),
      allure("Seuil 2 × 15 min", "Soutenu mais contrôlé : tu pourrais dire quelques mots.", brique("seuil", { repetitions: 2, duree_min: 15, pct_vma: 85, recup_min: 3 })),
    ] },
    { nom: "Allure de course", seances: [
      allure("Allure 10 km 3 × 2000 m", "Ni plus vite, ni moins vite : apprends ton allure de course.", BRIQUES["allure-10"]),
      allure("Allure semi 3 × 3000 m", "Ni plus vite, ni moins vite : apprends ton allure de course.", BRIQUES["allure-semi"]),
      allure("Allure marathon 2 × 20 min", "Elle doit te sembler facile : c'est le but.", BRIQUES["allure-marathon"]),
      seance("Sortie longue, fin à l'allure semi", "Hydrate-toi, et garde de la marge sur la première heure.",
        [foot(70, 65, "Endurance"), foot(20, 84, "Allure semi"), calme]),
    ] },
  ] },
];

/** La séance que désigne « qualite:1:3 » (sa famille, son genre, sa place). */
export function trouver(ref) {
  const [cle, i, j] = ref.split(":");
  return FAMILLES.find((f) => f.cle === cle).groupes[i].seances[j];
}

/** Une séance en blocs dans une liste : son nom entier, sa durée, son dessin (les noms techniques commencent tous pareil), et
 *  son sport si ce n'est pas la course à pied. */
export function ligne(attrs, s, vma, { active = false, sub = "" } = {}) {
  const more = [sub, s.sport === "course" ? "" : SPORTS.find(([k]) => k === s.sport)?.[1]].filter(Boolean).join(" · ");
  return `<button type="button" class="at-item at-type${active ? " active" : ""}" ${attrs}>
  <span class="at-type-h"><b>${escape(s.titre)}</b><small>≈ ${duration(totalMinutes(s.blocs, vma).minutes * 60, { short: true })}</small></span>${more ? `<small>${escape(more)}</small>` : ""}${sketchSVG(s.blocs, { vma, height: 14 })}</button>`;
}

/** Les séances toutes faites, une famille à la fois. ``court`` : quelques-unes, et le reste à la demande (au téléphone, l'éditeur
 *  est dessous). */
export function liste({ famille, vma, choisie = null, court = false }) {
  const shown = FAMILLES.find((f) => f.cle === famille) || FAMILLES[0];
  const all = (f) => f.groupes.reduce((n, g) => n + g.seances.length, 0);
  let left = court ? 4 : all(shown);
  const few = (seances) => { const some = seances.slice(0, left); left -= some.length; return some; };
  return `<div class="segmented at-familles" role="tablist" aria-label="Sorte de séance">${FAMILLES.map((f) => `<button type="button" role="tab" data-famille="${f.cle}" aria-selected="${f === shown}">${f.nom}<small>${all(f)}</small></button>`).join("")}</div>
    <p class="hint at-mot">${shown.mot}</p>
    ${shown.groupes.map((g, i) => [few(g.seances), g.nom, i]).filter(([list]) => list.length).map(([list, nom, i]) => `${nom ? `<h3 class="at-genre">${nom}</h3>` : ""}${list.map((s, j) => ligne(`data-example="${shown.cle}:${i}:${j}"`, s, vma, { active: choisie === s.titre })).join("")}`).join("")}
    ${court ? `<button type="button" class="btn btn-ghost at-toutes" data-toutes>Voir les ${all(shown)}</button>` : ""}`;
}
