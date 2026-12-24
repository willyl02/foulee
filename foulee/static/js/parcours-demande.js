// Ce que je demande à « Parcours » : les réglages de la page, tels qu'on les garde (dernière recherche, recettes) et tels
// qu'on les envoie (foulee/parcours/page.py) ; et ce qu'un parcours en tient, en quelques mots.
import * as F from "./format.js";
import { pct } from "./parcours-outils.js";

export const TERRAINS = { route: ["Route", 0.1], mixte: ["Mixte", 0.5], trail: ["Trail", 0.8] };
export const CRANS = ["Le plus plat", "Plutôt plat", "Peu importe", "Vallonné", "Le plus vallonné"];
export const NOUVEAU = ["Mes classiques", "Plutôt mes classiques", "Équilibré", "Plutôt du neuf", "Que du neuf"];
export const CHEMINS = [["roulants", "Roulants"], ["tous", "Peu importe"], ["sentiers", "Sentiers"]];
export const CAPS = [[null, "Peu importe"], [0, "Nord"], [90, "Est"], [180, "Sud"], [270, "Ouest"]];
// Les puces : leur nom, leur icône, et ce qu'elles veulent dire quand on s'y arrête
export const ENVIES = [
  ["nuit", "De nuit", "moon", "Les rues éclairées d'abord, ni bois ni chemins"],
  ["pluie", "Après la pluie", "rain", "Des chemins stabilisés, pas de boue"],
  ["calme", "Au calme", "calm", "Loin des routes passantes"],
  ["foret", "En forêt", "tree", "Le plus possible sous les arbres"],
  ["sans_bois", "Sans les bois", "notree", "La chasse, la nuit, le grand vent"],
  ["eau", "Bord de l'eau", "water", "Le long des rivières et des étangs"],
];

export const formOf = (x = {}) => ({
  depart: x.depart || null, depart_nom: x.depart_nom || "", arrivee: x.arrivee || null, arrivee_nom: x.arrivee_nom || "",
  ab: Boolean(x.arrivee), temps: Boolean(x.minutes), distance_m: x.distance_m || 10000, minutes: x.minutes || 60,
  terrain: x.terrain || "mixte", allure_s: x.allure_s || null, part_chemin: x.part_chemin ?? 0.5, cran_dplus: x.cran_dplus || 3,
  dplus_m: x.dplus_m ?? null, passages: (x.passages || []).map((p) => [...p]), direction: x.direction ?? null,
  eviter_grands_axes: x.eviter_grands_axes !== false, accepter_doubles: x.accepter_doubles === true,
  nuit: x.nuit === true, pluie: x.pluie === true, ambiance: [...(x.ambiance || [])], nouveaute: x.nouveaute || 3,
  chemins: x.chemins || "tous", pente_max: x.pente_max ?? null, rayon_m: x.rayon_m ?? null,
});

/** Les réglages, comme le serveur les attend et comme une recette les garde. */
export const request = (f, zone, distance) => ({
  zone_id: zone?.id || null, depart: f.depart, depart_nom: f.depart_nom, arrivee: f.ab ? f.arrivee : null, arrivee_nom: f.ab ? f.arrivee_nom : null,
  distance_m: distance, minutes: f.temps ? f.minutes : null, allure_s: f.allure_s, terrain: f.terrain, part_chemin: f.part_chemin,
  cran_dplus: f.cran_dplus, dplus_m: f.dplus_m, passages: f.passages, direction: f.direction, eviter_grands_axes: f.eviter_grands_axes,
  accepter_doubles: f.accepter_doubles, nuit: f.nuit, pluie: f.pluie, ambiance: f.ambiance, nouveaute: f.nouveaute, chemins: f.chemins,
  pente_max: f.pente_max, rayon_m: f.rayon_m,
});

export const wants = (f, key) => (key === "nuit" || key === "pluie" ? f[key] : f.ambiance.includes(key));
/** Coche ou décoche une envie. Celles qui se contredisent se remplacent : la forêt n'est ni « sans les bois », ni éclairée. */
export function toggle(f, key, on = !wants(f, key)) {
  const against = { foret: ["sans_bois", "nuit"], sans_bois: ["foret"], nuit: ["foret"] }[key] || [];
  if (on) { f.ambiance = f.ambiance.filter((x) => !against.includes(x)); if (against.includes("nuit")) f.nuit = false; }
  if (key === "nuit" || key === "pluie") { f[key] = on; return; }
  f.ambiance = f.ambiance.filter((x) => x !== key);
  if (on) f.ambiance.push(key);
}

/** Combien de réglages de « Plus d'options » ne sont pas à leur place de départ. */
export const extras = (f) => [f.chemins !== "tous", f.nouveaute !== 3, f.pente_max != null, f.rayon_m != null, f.dplus_m != null,
  f.direction != null, f.passages.length > 0, !f.eviter_grands_axes, f.accepter_doubles].filter(Boolean).length;

/** Ce qu'un parcours tient des envies cochées : « Éclairé 62 % ». */
export function kept(f, m) {
  if (!F.isNum(m.eclaire)) return [];
  const all = { nuit: () => `Éclairé ${pct(m.eclaire)}`, pluie: () => `Boueux ${pct(m.boue)}`, calme: () => `Au calme ${pct(1 - m.bruit)}`,
    foret: () => `Forêt ${pct(m.bois)}`, sans_bois: () => `Forêt ${pct(m.bois)}`, eau: () => `Bord de l'eau ${pct(m.eau)}` };
  return [...ENVIES.filter(([k]) => wants(f, k)).map(([k]) => all[k]()), ...(f.chemins !== "tous" ? [`Sentier ${pct(m.sentier)}`] : []),
    ...(f.pente_max != null && F.isNum(m.pente_max) ? [`Pente ${Math.round(m.pente_max)} %`] : [])];
}
