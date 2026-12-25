// « Je ne connais pas ma VMA » : une valeur approchée d'après un temps récent sur 5 ou 10 km, sous le champ VMA (mise en
// route et Réglages). Foulée préfère une estimation dite comme telle à une VMA par défaut qui fausserait les allures.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";

/** Le panneau replié, à poser après le champ. */
export function vmaHelpHTML() {
  return `<details class="vma-help" data-vma-help><summary>Je ne connais pas ma VMA</summary>
    <p class="hint">Donne un temps récent, couru à fond : Foulée en déduit une VMA approchée.</p>
    <div class="inline-actions">
      <label class="inline-field"><span>Sur</span><select data-vma-km><option value="5">5 km</option><option value="10" selected>10 km</option></select></label>
      <label class="inline-field"><span>en</span><input type="text" inputmode="text" size="6" data-vma-time placeholder="51:00" aria-label="Ton temps (minutes:secondes)"></label>
      <button class="btn" type="button" data-vma-go>${icon("run")}Estimer</button></div>
    <p class="computed" data-vma-out aria-live="polite" hidden></p></details>`;
}

/** Branche le panneau sur le champ VMA : l'estimation le remplit, comme si on l'avait tapée. */
export function wireVmaHelp(root, input) {
  const box = root.querySelector("[data-vma-help]");
  const out = box.querySelector("[data-vma-out]");
  const time = box.querySelector("[data-vma-time]");
  const km = box.querySelector("[data-vma-km]");
  km.addEventListener("change", () => { time.placeholder = km.value === "5" ? "24:30" : "51:00"; });
  const go = async () => {
    out.hidden = false;
    try {
      const { vma } = await api.get("/api/allures/estimation", { distance: km.value, temps: time.value.trim() }, { fresh: true });
      input.value = vma;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      out.innerHTML = `${icon("check")}<span>Environ <b>${F.dec1(vma)} km/h</b>. C'est une estimation : un test de VMA avec ton coach la précisera.</span>`;
      out.className = "computed ok";
    } catch (err) {
      out.innerHTML = `<span>${F.escape(err.message)}</span>`;
      out.className = "computed warn";
    }
  };
  box.querySelector("[data-vma-go]").addEventListener("click", go);
  // Entrée estime, sans valider le formulaire autour
  time.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
}
