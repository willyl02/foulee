// L'Atelier, renfo : les exercices proposés sous le nom, au fil de la frappe. La liste du navigateur (<datalist>) ne
// connaissait que les exercices conseillés, au caractère près (accents compris) ; celle-ci cherche dans tout le
// catalogue, par le nom, le muscle ou le matériel, comme « Ajouter un exercice ».
import * as F from "./format.js";
import { mainMuscles, search } from "./atelier-renfo.js";
import { drawThumbs, thumbHTML } from "./renfo-anim.js";
import { gearOk, gearText } from "./renfo-materiel.js";

const SHOWN = 8;

/** list : le conteneur des lignes ; cat() et gear() : le catalogue et le matériel du moment ; onPick(ligne, exercice). */
export function suggestNames(list, { cat, gear, onPick }) {
  let open = null;  // { input, box, found, at }
  const close = () => { open?.box.remove(); open?.input.setAttribute("aria-expanded", "false"); open?.input.removeAttribute("aria-activedescendant"); open = null; };
  const select = (at) => {
    open.at = at;
    open.box.querySelectorAll("[data-sg]").forEach((b, i) => {
      b.setAttribute("aria-selected", String(i === at));
      if (i === at) { b.scrollIntoView({ block: "nearest" }); open.input.setAttribute("aria-activedescendant", b.id); }
    });
    if (at < 0) open.input.removeAttribute("aria-activedescendant");
  };
  const show = (input) => {
    const q = input.value.trim();
    const found = cat() && q ? search(cat(), { q, mobilite: true, limites: false }, gear()).slice(0, SHOWN) : [];
    close();
    if (!found.length) return;
    const box = document.createElement("div");
    box.className = "rs-suggest";
    box.id = "rs-suggest";
    box.setAttribute("role", "listbox");
    box.innerHTML = found.map((e, i) => `<div class="rs-sg" role="option" id="rs-sg-${i}" data-sg="${i}" aria-selected="false">${thumbHTML(e, { still: true })}<span><b>${F.escape(e.nom)}</b><small>${F.escape([mainMuscles(e).map((m) => cat().muscleNames[m]).join(", "), gearText(e.materiel, cat().labels), gearOk(e.materiel, gear()) ? "" : "matériel manquant"].filter(Boolean).join(" · "))}</small></span></div>`).join("");
    input.closest(".rs-name").append(box);
    drawThumbs(box);
    input.setAttribute("aria-expanded", "true");
    open = { input, box, found, at: -1 };
  };
  const pick = (i) => { const { input, found } = open; close(); onPick(input.closest("[data-row]"), found[i]); };

  list.addEventListener("input", (e) => { if (e.target.matches("[data-r=nom]")) show(e.target); });
  list.addEventListener("focusout", (e) => { if (open && e.target === open.input) close(); });
  list.addEventListener("keydown", (e) => {
    if (!e.target.matches?.("[data-r=nom]")) return;
    if (!open) { if (e.key === "ArrowDown") { e.preventDefault(); show(e.target); } return; }
    const n = open.found.length;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); select(e.key === "ArrowDown" ? (open.at + 1) % n : (open.at <= 0 ? n : open.at) - 1); }
    else if (e.key === "Enter") { e.preventDefault(); if (open.at >= 0) pick(open.at); else close(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  });
  // mousedown et non click : le champ perdrait le focus, et la liste se fermerait avant le choix
  list.addEventListener("mousedown", (e) => { const b = e.target.closest("[data-sg]"); if (b && open) { e.preventDefault(); if (e.button === 0) pick(Number(b.dataset.sg)); } });
}
