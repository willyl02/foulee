// Un petit logo devant « Garmin » et « COROS », partout où Foulée les nomme. Posé à mesure que la page se dessine, avec les espaces
// insécables (typographie.js) : aucun texte n'a à y penser. Une fois par paragraphe, par titre ou par bouton : répété à chaque mot,
// il ne serait plus discret. C'est un style qui le montre (marques.css) : il n'est ni lu à voix haute, ni copié avec le texte.
const NAMES = /\b(Garmin|COROS)\b/g;
const TAG = "f-marque";   // une balise à nous : un style écrit pour les « span » d'une page ne la déforme pas

/** Où couper ce texte : [position, nom] de chaque marque pas encore montrée dans son paragraphe. */
export function cuts(text, shown = () => false) {
  const seen = new Set();
  return [...text.matchAll(NAMES)].filter(([, name]) => !seen.has(name) && seen.add(name) && !shown(name)).map((m) => [m.index, m[1]]);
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
