// Les espaces du français qui ne se coupent pas : « un mot », Pourquoi ? 80 %, 12 km. Écrits comme des espaces
// ordinaires dans tout le code, ils laissaient un « ? » seul au début d'une ligne, ou « 12 » d'un côté et « km » de
// l'autre. On les remplace dans ce qui s'affiche, une fois pour toutes, à mesure que la page se dessine. Au même passage, « Garmin »
// et « COROS » reçoivent leur petit logo (logos-marques.js).
import { markBrands, written } from "./logos-marques.js";

const NB = "\u00a0";
const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "CODE", "PRE", "OPTION"]);
const UNITS = "km\\/h|km|m|cm|min|h|s|ms|bpm|kg|g|kcal|ko|Mo|Go|W|j|ans?|mois|sem\\.|%|€|°"
  + "|janv\\.|févr\\.|mars|avr\\.|mai|juin|juil\\.|août|sept\\.|oct\\.|nov\\.|déc\\."   // 10 déc.
  + "|janvier|février|avril|juillet|septembre|octobre|novembre|décembre";
const AFTER_NUMBER = new RegExp(`(\\d) (?=(?:${UNITS})(?![\\p{L}\\d]))`, "gu");

export function fix(text) {
  if (!text.includes(" ")) return text;
  return text
    .replace(/« /g, `«${NB}`).replace(/ (?=[»?!;:%])/g, NB)   // guillemets, ponctuation double
    .replace(AFTER_NUMBER, `$1${NB}`)
    .replace(/(\d\u00a0h) (?=\d\d(?!\d))/g, `$1${NB}`)         // 18 h 10
    .replace(/(\d:\d\d) (?=\/km)/g, `$1${NB}`);               // 5:02 /km
}

function tidy(node) {
  const parent = node.parentNode;
  if (!parent || SKIP.has(parent.nodeName) || parent.namespaceURI === "http://www.w3.org/2000/svg" || parent.isContentEditable) return;
  const next = fix(node.data);
  if (next !== node.data) node.data = next;
  markBrands(node);
}

function sweep(root) {
  if (root.nodeType === Node.TEXT_NODE) { tidy(root); return; }
  if (root.nodeType !== Node.ELEMENT_NODE || SKIP.has(root.nodeName)) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) tidy(walker.currentNode);
}

/** Un texte trop long finit par « … » : au survol, il se lit en entier. L'infobulle n'est posée que s'il est coupé, et
 *  que rien autour n'en a déjà une. */
function tellCut(e) {
  const el = e.target;
  if (!(el instanceof HTMLElement) || el.scrollWidth <= el.clientWidth) return;
  if (!el.dataset.cut && el.closest("[title]")) return;
  if (getComputedStyle(el).textOverflow !== "ellipsis") return;
  el.dataset.cut = "1";
  el.title = el.textContent.trim();
}

/** À poser une fois, sur la page : ce qui y est, puis tout ce qui s'y ajoute (avant même d'être peint). */
export function watchTypography(root = document.body) {
  // ce qu'on tape se relit aussitôt ailleurs (le nom d'une séance, dans son aperçu) : avant que la page se redessine
  document.addEventListener("input", (e) => { if (typeof e.target.value === "string") written(e.target.value); }, true);
  sweep(root);
  root.addEventListener("mouseover", tellCut, { passive: true });
  new MutationObserver((changes) => {
    for (const change of changes) {
      if (change.type === "characterData") tidy(change.target);
      else change.addedNodes.forEach(sweep);
    }
  }).observe(root, { childList: true, characterData: true, subtree: true });
}
