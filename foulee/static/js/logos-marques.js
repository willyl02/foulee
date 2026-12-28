// Un petit logo devant « Garmin » et « COROS », partout où Foulée les nomme. Posé à mesure que la page se dessine, avec les espaces
// insécables (typographie.js) : aucun texte n'a à y penser. Une fois par paragraphe, par titre ou par bouton : répété à chaque mot,
// il ne serait plus discret. C'est un style qui le montre (marques.css) : il n'est ni lu à voix haute, ni copié avec le texte.
// Seulement dans les textes de Foulée : ce que quelqu'un a écrit lui-même (son nom, un titre, un message) reste tel qu'il l'a écrit.
const NAMES = /\b(Garmin|COROS)\b/g;
const HAS = /\b(?:Garmin|COROS)\b/;
const TAG = "f-marque";   // une balise à nous : un style écrit pour les « span » d'une page ne la déforme pas

// Ce que les gens ont écrit, reconnu à la clé sous laquelle le serveur le renvoie. Pas « Garmin » tout seul (le nom d'une source), ni
// le nom d'un calendrier relié : ceux-là viennent de Foulée.
const WRITTEN = new Set(["nom", "prenom", "prenom_affiche", "titre", "title", "name", "consigne", "texte", "note", "commentaire", "extrait"]);
const OURS = /^(?:Garmin|COROS|Calendrier .*)$/;
const MOST = 400;
const theirs = new Set();
const plain = (text) => text.replaceAll("\u00a0", " ");

/** Quelqu'un a écrit ce texte : une marque dedans n'est pas à décorer. */
export function written(text) {
  if (!HAS.test(text)) return;
  for (const line of plain(text).split("\n")) {                             // un message s'affiche ligne par ligne
    const said = line.trim();
    if (!HAS.test(said) || OURS.test(said)) continue;
    if (theirs.size >= MOST) theirs.delete(theirs.values().next().value);   // le plus ancien : on tape, lettre après lettre
    theirs.add(said);
  }
}
/** … et tous ceux d'une réponse du serveur. */
export function listen(data) {
  if (Array.isArray(data)) data.forEach(listen);
  else if (data && typeof data === "object") for (const [key, value] of Object.entries(data)) {
    if (typeof value === "string") { if (WRITTEN.has(key)) written(value); } else listen(value);
  }
  return data;
}

/** Où couper ce texte : [position, nom] de chaque marque pas encore montrée dans son paragraphe, sauf dans ce que quelqu'un a écrit. */
export function cuts(text, shown = () => false) {
  const seen = new Set(), flat = plain(text), kept = [];
  if (HAS.test(flat)) for (const said of theirs) {
    for (let at = flat.indexOf(said); at >= 0; at = flat.indexOf(said, at + said.length)) kept.push([at, at + said.length]);
  }
  return [...text.matchAll(NAMES)].filter(({ index }) => !kept.some(([from, to]) => index >= from && index < to))
    .filter(([, name]) => !seen.has(name) && seen.add(name) && !shown(name)).map((m) => [m.index, m[1]]);
}

/** Le paragraphe, le titre, le bouton qui porte ce texte : pas le mot en gras au milieu. */
function blockOf(el) {
  let block = el;
  while (block.parentElement && getComputedStyle(block).display === "inline") block = block.parentElement;
  return block;
}

export function markBrands(node) {
  const text = node.data;
  if (!text.includes("Garmin") && !text.includes("COROS")) return;
  const parent = node.parentElement;
  if (!parent || parent.closest(`${TAG}, [data-sans-logo]`)) return;
  const block = blockOf(parent);
  const found = cuts(text, (name) => block.querySelector(`${TAG}[data-marque="${name.toLowerCase()}"]`));
  if (!found.length) return;
  if (/flex|grid/.test(getComputedStyle(parent).display)) {  // un bouton range ses morceaux côte à côte : le texte coupé s'y écarterait
    const whole = document.createElement(`${TAG}-texte`);
    node.replaceWith(whole);
    whole.append(node);
  }
  for (const [at, name] of found.reverse()) {  // de la fin vers le début : les positions d'avant restent justes
    const word = node.splitText(at);
    if (word.length > name.length) word.splitText(name.length);
    const mark = document.createElement(TAG);
    mark.dataset.marque = name.toLowerCase();
    word.replaceWith(mark);
    mark.append(word);
  }
}
