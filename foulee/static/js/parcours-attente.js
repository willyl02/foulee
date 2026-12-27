// Pendant la recherche, au milieu de la carte : une boucle qui se remplit, un coureur dessus, et où l'on en est. La barre fine en haut
// de la carte passait inaperçue : on croyait que rien ne se passait.
import * as F from "./format.js";

const LOOP = "M50 88C28 90 12 76 14 56C16 40 6 34 16 20C27 6 44 18 56 14C72 8 90 16 88 34C86 48 94 56 86 70C78 84 66 86 50 88Z";

/** Où en est la recherche (recherches.py) : { progression, attend, essais, retenus }. */
export function dire({ attend, essais = 0, retenus = 0 }) {
  if (attend) return "Une autre recherche se termine : la tienne suit.";
  if (!essais) return "Je lis les chemins autour de ton départ.";
  return `${F.count(essais, "parcours comparé", "parcours comparés")}${retenus ? `, ${F.count(retenus, "retenu", "retenus")}` : ""}.`;
}

/** ``box`` : la place du panneau, dans la carte. Dessiné une fois par recherche, puis mis à jour : l'animation ne repart pas. */
export function attente(box) {
  return {
    show(state, title) {
      if (box.hidden) {
        box.hidden = false;
        box.innerHTML = `<div class="pc-cherche"><div class="pc-boucle"><svg viewBox="0 0 100 100" aria-hidden="true"><path class="fond" d="${LOOP}"/><path class="fait" d="${LOOP}" pathLength="100"/>
            <circle class="coureur" r="5.5" style="offset-path:path('${LOOP}')"/></svg><b></b></div>
          <div><strong role="status"></strong><p></p></div></div>`;
      }
      const part = Math.round((state.progression || 0) * 100);
      Object.assign(box.querySelector(".fait").style, { strokeDasharray: `${part} 100`, opacity: part ? 1 : 0 });  // à zéro, il resterait un point
      box.querySelector("b").textContent = `${part}\u00a0%`;
      const head = box.querySelector("strong");
      if (head.textContent !== title) head.textContent = title;
      box.querySelector("p").textContent = dire(state);
    },
    hide() { box.hidden = true; },
  };
}
