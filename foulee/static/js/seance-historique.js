// « Annuler » et « Rétablir » pendant qu'on compose une séance. Chaque geste garde une copie de la séance entière : plus sûr que
// de savoir défaire chacun d'eux (un outil, un bloc déplacé, un nombre corrigé, une autre séance ouverte par erreur).
import { icon } from "./icons.js";

const LIMIT = 80;         // gestes gardés, par séance
const PAUSE = 1500;       // ms : « 25 » tapé d'une traite est un seul geste

/** Les deux flèches, dans l'en-tête de l'éditeur : éteintes tant qu'il n'y a rien à annuler ou à rétablir. */
export const fleches = () => `<span class="sh" role="group" aria-label="Revenir en arrière">
  <button type="button" data-defaire disabled title="Annuler (Ctrl+Z)" aria-label="Annuler">${icon("undo")}</button>
  <button type="button" data-refaire disabled title="Rétablir (Ctrl+Y)" aria-label="Rétablir">${icon("redo")}</button></span>`;

/** Le champ où l'on tape, reconnu à son nom et à son bloc. */
function typing() {
  const el = document.activeElement;
  if (!el?.matches("input, textarea")) return "";
  const { block = "", row = "", bloc = "" } = el.closest("[data-block], [data-row], [data-bloc]")?.dataset || {};
  return `${el.dataset.k || el.dataset.f || el.dataset.r || el.dataset.b}|${block}${row || bloc}`;
}
/** Un champ de texte a son propre Ctrl+Z, lettre par lettre : on le lui laisse. */
const writes = (el) => Boolean(el?.closest?.('textarea, input:not([type="checkbox"], [type="radio"], [type="date"], [type="range"])'));

/** Ctrl+Z, et Ctrl+Y ou Ctrl+Maj+Z, tant que ``box`` est à l'écran : ``go(-1)`` ou ``go(1)``. ``ready()`` : pas en ce moment. */
export function clavier(box, go, ready = () => true) {
  document.addEventListener("keydown", function keys(e) {
    if (!box.isConnected) { document.removeEventListener("keydown", keys); return; }
    const key = e.key.toLowerCase();
    if (!(e.ctrlKey || e.metaKey) || e.altKey || !["z", "y"].includes(key) || writes(e.target) || !ready() || document.querySelector("dialog[open]")) return;
    e.preventDefault();
    go(key === "y" || e.shiftKey ? 1 : -1);
  });
}

// une séance qu'on garde reçoit un autre numéro : ce n'est pas un geste
const photo = (state) => ({ whole: JSON.stringify(state), said: JSON.stringify(state, (key, value) => (key === "id" ? undefined : value)) });

/** ``lire()`` : la séance telle qu'elle est ; ``poser(seance)`` la remet à l'écran ; ``fil()`` : laquelle, quand l'éditeur en a
 *  plusieurs (la course et le renfo, un groupe d'élèves et l'autre) ; ``champ()`` : où l'on tape. */
export function historique({ lire, poser, fil = () => "", champ = typing }) {
  const threads = new Map();
  let root = null;
  let busy = false;
  const here = () => {
    if (!threads.has(fil())) threads.set(fil(), { states: [], at: -1, field: "", when: 0 });
    return threads.get(fil());
  };
  const peut = (way) => { const t = here(); return Boolean(t.states[t.at + way]); };

  function paint() {
    if (!root?.isConnected) return;
    for (const [way, which] of [[-1, "[data-defaire]"], [1, "[data-refaire]"]]) root.querySelectorAll(which).forEach((button) => {
      if (!peut(way) && document.activeElement === button) button.blur();   // éteint, il garderait le clavier pour lui
      button.disabled = !peut(way);
    });
  }

  /** À chaque changement de la séance, quel qu'il soit (à appeler sans compter : rien de changé, rien de noté). */
  function noter() {
    if (busy) return;
    const t = here(); const now = photo(lire());
    const same = (i) => t.states[i]?.said === now.said;
    if (same(t.at)) t.states[t.at] = now;
    else if (same(t.at - 1)) { t.at -= 1; t.states[t.at] = now; t.field = ""; }   // le Ctrl+Z du navigateur, dans un champ
    else {
      const field = champ(); const when = Date.now();
      t.states.length = t.at + 1;                              // on repart d'ici : ce qu'on avait annulé ne revient plus
      if (t.at > 0 && field && field === t.field && when - t.when < PAUSE) t.states[t.at] = now;
      else { t.states.push(now); if (t.states.length > LIMIT) t.states.shift(); t.at = t.states.length - 1; }
      Object.assign(t, { field, when });
    }
    paint();
  }

  /** Un pas en arrière (-1) ou en avant (1). */
  function aller(way) {
    const t = here(); const from = t.states[t.at]?.said;
    for (let to = t.at + way; t.states[to]; to += way) {
      Object.assign(t, { at: to, field: "" });
      busy = true;
      try { poser(JSON.parse(t.states[to].whole)); } finally { busy = false; }
      t.states[to] = photo(lire());                            // l'éditeur réécrit parfois un détail (un nom effacé)
      if (t.states[to].said !== from) break;                   // rien de changé à l'écran : au geste d'avant
    }
    paint();
  }

  /** Les flèches de ``box`` (qui peut se redessiner), et le clavier quand on n'est pas dans un champ de texte. */
  function attacher(box) {
    root = box;
    box.addEventListener("click", (e) => {
      if (e.target.closest("[data-defaire]")) aller(-1); else if (e.target.closest("[data-refaire]")) aller(1);
    });
    clavier(box, aller);
    paint();
  }

  return { noter, aller, peut, attacher };
}
