// Le matériel de renfo à disposition, par familles : le même choix dans Réglages → Renfo et dans l'Atelier
// (« Mon matériel »). null : pas précisé (tous les exercices) ; [] : rien, au poids du corps.
import * as F from "./format.js";
import { icon } from "./icons.js";

/** Ce matériel suffit-il ? needs : des groupes, tous nécessaires, chacun satisfait par l'un de ses éléments. */
export function gearOk(needs, gear) {
  if (gear == null || !needs?.length || gear.includes("salle")) return true;
  return needs.every((group) => group.some((g) => gear.includes(g)));
}

/** Le matériel d'un exercice, en clair : « Haltères ou kettlebell + banc », ou « poids du corps ». */
export function gearText(needs, labels) {
  if (!needs?.length) return "poids du corps";
  return needs.map((group) => group.map((g) => labels[g] || g).join(" ou ")).join(" + ");
}

/** Résumé d'un choix : « Poids du corps », « Haltères, élastiques et 2 autres ». */
export function gearSummary(gear, labels) {
  if (gear == null) return "Pas précisé : tous les exercices";
  if (!gear.length) return "Rien : au poids du corps";
  if (gear.includes("salle")) return "Salle de sport complète";
  const names = gear.map((g) => labels[g] || g);
  return names.length <= 3 ? names.join(", ") : `${names.slice(0, 2).join(", ")} et ${names.length - 2} autres`;
}

/**
 * Le choix du matériel, famille par famille. opts : renfo_options (materiel, groupes_materiel) ;
 * onChange(gear) à chaque coche. Renvoie { value }.
 */
export function gearPicker(box, opts, initial, onChange) {
  let gear = initial == null ? null : [...initial];
  const groups = opts.groupes_materiel || [];
  const items = opts.materiel || [];
  function render() {
    box.innerHTML = `<div class="gp-modes" role="radiogroup" aria-label="Matériel">
        <button type="button" class="gp-mode" data-gmode="all" aria-pressed="${gear === null}">${icon("check")}Je ne précise pas</button>
        <button type="button" class="gp-mode" data-gmode="none" aria-pressed="${Array.isArray(gear) && !gear.length}">${icon("user")}Rien : poids du corps</button>
        <button type="button" class="gp-mode" data-gmode="mine" aria-pressed="${Array.isArray(gear) && gear.length > 0}">${icon("dumbbell")}J'ai du matériel</button>
      </div>
      ${gear === null ? `<p class="hint">Tous les exercices sont proposés. Coche ton matériel pour n'avoir que ce que tu peux faire.</p>` : ""}
      ${Array.isArray(gear) ? `<div class="gp-groups">${groups.map((g) => `<fieldset class="gp-group"><legend>${F.escape(g.libelle)}</legend>
          ${items.filter((i) => i.groupe === g.cle).map((i) => `<label class="gp-chip"><input type="checkbox" data-g="${i.cle}" ${gear.includes(i.cle) ? "checked" : ""}><span>${F.escape(i.libelle)}</span></label>`).join("")}
        </fieldset>`).join("")}</div>
        <p class="hint">${gear.length ? "" : "Rien de coché : au poids du corps, avec ce qu'on trouve chez soi (un mur, une chaise, une marche, une table solide). "}Les exercices et les séances proposés s'y adaptent.</p>` : ""}`;
  }
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-gmode]");
    if (!b) return;
    const mode = b.dataset.gmode;
    gear = mode === "all" ? null : mode === "none" ? [] : (gear?.length ? gear : []);
    render();
    onChange?.(gear);
    if (mode === "mine") box.querySelector("[data-g]")?.focus();
  });
  box.addEventListener("change", (e) => {
    if (!e.target.dataset.g) return;
    gear = [...box.querySelectorAll("[data-g]:checked")].map((x) => x.dataset.g);
    box.querySelector('[data-gmode="none"]')?.setAttribute("aria-pressed", String(!gear.length));
    box.querySelector('[data-gmode="mine"]')?.setAttribute("aria-pressed", String(gear.length > 0));
    onChange?.(gear);
  });
  render();
  return { value: () => gear };
}
