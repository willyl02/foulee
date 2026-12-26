// Le champ « Nom » d'une séance en blocs (Atelier, « Proposer une séance »). « Classique » : il suit la séance tant qu'on n'écrit
// pas le sien. « Technique » : il s'écrit toujours d'après les blocs, à la façon des coachs. Les noms : seance-titre.js.
import { classique, technique } from "./seance-titre.js";

// la façon choisie la dernière fois, sur cet appareil : elle vaut pour la prochaine séance qu'on commence
const KEY = "atelier.titres";
const habit = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
const learn = (mode) => { try { localStorage.setItem(KEY, mode); } catch { /* navigation privée : tant pis */ } };

const MODES = [["classique", "Classique"], ["technique", "Technique"]];
const HINTS = {
  technique: "Il s'écrit tout seul pendant que tu composes. EF : endurance fondamentale, LD : lignes droites, r : récup.",
  suit: "Il suit ta séance. Tu peux aussi écrire le tien.",
  mien: "C'est le tien. Efface-le, et le nom suivra de nouveau la séance.",
};

export const chooser = (label = "Nom") => `<div class="field sn"><span class="sn-tete"><label for="sn-titre">${label}</label>
    <span class="segmented small" role="radiogroup" aria-label="Façon d'écrire le nom">${MODES.map(([k, l]) => `<button type="button" role="radio" data-noms="${k}">${l}</button>`).join("")}</span></span>
  <input type="text" id="sn-titre" data-f="titre" maxlength="80" autocomplete="off" placeholder="ex. Seuil 3 × 10 min">
  <output class="sn-tech" data-tech hidden></output>
  <small class="sn-mot" data-mot></small></div>`;

const own = (s) => Boolean(s.titre) && s.titres !== "technique" && s.titre !== classique(s.blocs, s.sport);
/** Passe une séance d'une façon à l'autre. Un nom écrit à la main se met de côté (``mien``), et revient avec « Classique ». */
export function rename(s, mode) {
  if (mode === "technique") {
    if (own(s)) s.mien = s.titre;
    s.titres = "technique";
    s.titre = technique(s.blocs);
  } else if (s.titres === "technique") {
    delete s.titres;
    s.titre = s.mien || classique(s.blocs, s.sport);
    delete s.mien;
  }
}

/** ``session()`` : la séance à l'écran ({ titre, titres, blocs }) ; ``onMode`` : on vient de choisir l'une ou l'autre façon. */
export function naming(session, { onMode = () => {} } = {}) {
  let el = null;      // le champ, les boutons, l'aide
  let suit = true;    // le nom suit la séance
  const tech = () => session().titres === "technique";

  function paint() {
    if (!el?.input.isConnected) return;
    const s = session(); const technical = tech();
    if (technical || suit) el.input.value = s.titre;
    el.input.hidden = technical; el.tech.hidden = !technical;
    if (technical && el.shown !== s.titre) {                   // il vient de changer : un éclat, pour que l'œil le suive
      el.shown = el.tech.textContent = s.titre;
      el.tech.classList.remove("is-fresh"); void el.tech.offsetWidth; el.tech.classList.add("is-fresh");
    }
    el.modes.forEach((b) => b.setAttribute("aria-checked", String((b.dataset.noms === "technique") === technical)));
    el.hint.textContent = HINTS[technical ? "technique" : suit ? "suit" : "mien"];
  }

  /** La séance a changé (ou son nom) : le nom d'aujourd'hui, dans la séance et dans le champ. */
  function write() {
    const s = session();
    if (tech()) s.titre = technique(s.blocs);
    else if (suit) s.titre = classique(s.blocs, s.sport);
    else if (el?.input.isConnected) s.titre = el.input.value.trim();
    paint();
  }

  /** Une autre séance arrive à l'écran. ``fresh`` : on la commence, elle prend la façon choisie la dernière fois ; sinon elle
   *  vient avec son nom (technique, si c'est celui que ses blocs donnent : un modèle, une séance d'un plan). */
  function adopt(fresh = false) {
    const s = session();
    if (s.titre && s.titre === technique(s.blocs)) s.titres = "technique";
    if (tech() || (fresh && habit() === "technique")) rename(s, "technique");
    suit = !own(s);
    if (el) el.input.value = s.titre || "";
  }

  function choose(mode) {
    const s = session();
    if (mode === (tech() ? "technique" : "classique")) return;
    rename(s, mode);
    suit = !own(s);
    el.input.value = s.titre;
    learn(mode);
    onMode(mode);
  }

  /** Le champ vient d'être dessiné dans ``box`` ; ``onChange`` : le nom a changé par ici. */
  function attach(box, onChange) {
    el = { input: box.querySelector('[data-f="titre"]'), tech: box.querySelector("[data-tech]"), hint: box.querySelector("[data-mot]"), modes: [...box.querySelectorAll("[data-noms]")] };
    el.input.value = session().titre || "";
    el.input.addEventListener("input", () => { suit = false; onChange(); });
    // effacé pour de bon (en quittant le champ, pas pendant qu'on en tape un autre) : le nom suit de nouveau la séance
    el.input.addEventListener("change", () => { if (!el.input.value.trim()) { suit = true; onChange(); } });
    el.modes.forEach((b) => b.addEventListener("click", () => { choose(b.dataset.noms); onChange(); }));
    write();
  }

  return { adopt, attach, write };
}
