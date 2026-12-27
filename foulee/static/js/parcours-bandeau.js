// Les propositions, sous la carte : une vignette chacune, et le repère de celles qu'on est en train de retoucher.
import * as F from "./format.js";
import { icon } from "./icons.js";
import { kept } from "./parcours-demande.js";
import { dplus, km, pct, shape } from "./parcours-outils.js";

/** Un parcours tel qu'il est en ce moment : en pleine retouche (parcours-tracer.js), ce qu'on en a déjà fait. */
export const present = (item) => (item?.retouche ? { ...item, points: null, mesures: null, calage: null, ...item.retouche.now } : item);

/** « Retouche en cours » : le même repère sur la fiche et sur la vignette. */
export const marque = (item) => `<span class="pc-encours">${icon("edit")}${item.points ? "Retouche" : "Tracé"} en cours</span>`;

function vignette(item, i, sel, form) {
  const { points, mesures: m } = present(item);
  const wishes = m ? kept(form, m).slice(0, 2) : [];
  const state = item.retouche ? marque(item) : item.origine ? `<span class="pc-frais"><em>Celui de départ</em></span>`
    : item.fraicheur != null ? `<span class="pc-frais"><em>${item.jamais ? "Jamais couru" : "Fraîcheur"} ${pct(item.fraicheur)}</em><i><u style="width:${Math.round(item.fraicheur * 100)}%"></u></i></span>`
      : `<span class="pc-frais"><em>${F.escape(item.kept?.nom || item.nom || "Mon tracé")}</em></span>`;
  return `<button type="button" class="pc-carte" data-i="${i}" aria-pressed="${i === sel}">
    <span class="pc-haut"><b>${m ? km(m.distance_m) : "–"}</b>${points?.length > 1 ? shape(points, 48) : ""}</span>
    <span>${m ? dplus(m.dplus) : "–"} D+</span><span>${m ? pct(m.chemin) : "–"} chemin</span>${wishes.map((x) => `<span class="pc-tenu">${x}</span>`).join("")}
    ${state}</button>`;
}

/** ``sel`` : le rang de celui que la carte montre ; ``form`` : ce qui a été demandé. */
export const vignettes = (list, sel, form) => `<div class="pc-cartes">${list.map((item, i) => vignette(item, i, sel, form)).join("")}</div>`;

/** Quand elles ne tiennent pas toutes, le bandeau glisse jusqu'à celle qui est choisie. */
export function centrer(box) {
  const on = box?.querySelector('[aria-pressed="true"]');
  if (!on) return;
  const left = on.offsetLeft - box.offsetLeft; const right = left + on.offsetWidth;
  if (left < box.scrollLeft || right > box.scrollLeft + box.clientWidth) box.scrollLeft = left - (box.clientWidth - on.offsetWidth) / 2;
}
