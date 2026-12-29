// Combien de répétitions, ou combien de temps, et de quel côté. La séance le garde en un seul texte (« 15 par jambe », « 8 à 12 »,
// « 30 s par côté », « 10, tenir 3 s »), que la montre, la fiche et le coach relisent ; à l'écran, c'est un nombre et un menu.
// La même lecture que read_reps (renfo_seances.py). Sans page ni réseau.

/** Le menu : la valeur dit l'unité, puis le côté. Pied et main, plus rares, ne s'y ajoutent que si l'exercice en vient. */
export const MODES = [
  ["Répétitions", [["reps", "répétitions"], ["reps jambe", "par jambe"], ["reps bras", "par bras"], ["reps côté", "par côté"], ["reps pied", "par pied"], ["reps main", "par main"]]],
  ["Durée", [["s", "secondes"], ["s jambe", "s par jambe"], ["s bras", "s par bras"], ["s côté", "s par côté"], ["s pied", "s par pied"], ["s main", "s par main"]]],
];
const RARES = /pied|main/;

const FORME = new RegExp("^\\s*([1-9]\\d{0,2})(?:\\s*(?:à|a|-|–|/)\\s*([1-9]\\d{0,2}))?"
  + "\\s*(secondes?|sec|s|''|\"|minutes?|min|mn|'|répétitions?|repetitions?|r[ée]ps?\\.?|fois|x)?"
  + "\\s*(?:(?:par|/|pour|sur|à|de)?\\s*(?:chaque|la|le)?\\s*(côtés?|cotés?|cotes?|jambes?|bras|pieds?|mains?))?"
  + "\\s*([,;(].*)?$", "i");

/** « 15 jambe » → { bas: 15, haut: null, unite: null, cote: "jambe", reste: "" } ; illisible (« max ») → null. ``unite`` : « s »,
 *  « reps », ou rien si elle n'est pas écrite. */
export function lire(texte) {
  const m = FORME.exec(texte || "");
  if (!m) return null;
  const [, a, b, mot = "", cote = "", reste = ""] = m;
  const minutes = /^(min|mn|')/i.test(mot) && mot !== "''";
  const [bas, haut] = [a, b].filter(Boolean).map((n) => Number(n) * (minutes ? 60 : 1)).sort((x, y) => x - y);
  return { bas, haut: haut && haut !== bas ? haut : null, reste: reste.trim(),
    unite: !mot ? null : minutes || /^(s|'|")/i.test(mot) ? "s" : "reps",
    cote: !cote ? null : /^c/i.test(cote) ? "côté" : /^bras$/i.test(cote) ? "bras" : cote.toLowerCase().replace(/s$/, "") };
}

export const nombre = ({ bas, haut }) => (haut ? `${bas} à ${haut}` : String(bas));

/** Le texte gardé, écrit toujours de la même façon. */
export function ecrire(x) {
  return `${nombre(x)}${x.unite === "s" ? " s" : ""}${x.cote ? ` par ${x.cote}` : ""}${x.reste ? `${x.reste.startsWith("(") ? " " : ""}${x.reste}` : ""}`.slice(0, 40);
}

/** Ce qui est écrit dans la case, avec le choix du menu : ce que dit la case passe d'abord (« 15 par jambe » tapé d'un trait).
 *  Pas de nombre : le texte, tel quel. */
export function assembler(texte, mode, reste = "") {
  const x = lire(texte);
  if (!x) return texte.trim().slice(0, 40);
  const [unite, cote = null] = mode.split(" ");
  return ecrire({ ...x, unite: x.unite || unite, cote: x.cote || cote, reste: x.reste || reste });
}

export const modeDe = (reps) => { const x = lire(reps); return x ? `${x.unite || "reps"}${x.cote ? ` ${x.cote}` : ""}` : "reps"; };

/** Les choix du menu, celui de l'exercice en place. */
export const options = (reps) => {
  const now = modeDe(reps);
  return MODES.map(([nom, choix]) => `<optgroup label="${nom}">${choix.filter(([v]) => !RARES.test(v) || v === now).map(([v, dit]) => `<option value="${v}" ${v === now ? "selected" : ""}>${dit}</option>`).join("")}</optgroup>`).join("");
};

/** Ce que ça veut dire, quand ce n'est pas évident : { texte, attention }. Une série « par jambe », ce sont les deux jambes. */
export function dire(reps) {
  const x = lire(reps);
  if (!reps) return { texte: "Combien ? Sans nombre, ta montre attend la touche Lap.", attention: true };
  if (!x) return { texte: "Pas compris : ta montre l'écrit tel quel, sans compter.", attention: true };
  const n = `${nombre(x)}${x.unite === "s" ? " s" : ""}`;
  return { texte: x.cote ? `${n} à gauche, puis ${n} à droite` : "", attention: false };
}
