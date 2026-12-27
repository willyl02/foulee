// Les outils de la retouche, en bas de la carte : revenir en arrière, tracer tout droit, changer de sens, rentrer, terminer.
import { icon } from "./icons.js";
import { clavier, fleches } from "./seance-historique.js";

const button = (what, label, cls = "") => `<button type="button" class="btn btn-small ${cls}" data-t="${what}">${label}</button>`;
const TOOLS = `<p class="pc-conseil"></p><div class="pc-ligne pc-outils">${fleches()}
  <button type="button" class="btn btn-small pc-manuel" data-t="droit" role="switch" aria-checked="false" title="Aller tout droit, sans suivre les chemins">${icon("tracer")}Mode manuel<i class="co-sw"></i></button>
  <button type="button" class="btn btn-small" data-t="reverse" aria-label="Inverser le sens" title="Courir ce parcours dans l'autre sens">${icon("inverser")}<span>Inverser le sens</span></button>
  ${button("home", "Rentrer par un autre chemin")}${button("back", "Rentrer par le même")}${button("remove", "Enlever ce point", "btn-danger")}
  <span class="pc-fin"><i class="pc-calcul">calcul…</i>${button("quit", "Abandonner", "btn-ghost")}${button("done", "Terminer", "btn-primary")}</span></div>`;

/** Ce qu'il y a à faire maintenant ; rien, une fois qu'il l'a fait. */
export function conseil(t) {
  if (!t.stops.length) return "Touche la carte pour poser ton départ.";
  if (!t.legs.length) return "Touche la carte pour le point suivant.";
  if (t.droit) return "Le tracé va tout droit, sans suivre les chemins.";
  if (t.su || t.live) return "";
  return t.souris ? "Tire le tracé pour le faire passer par une autre route." : "Touche le tracé pour y poser un point, puis tire ce point.";
}

/** ``tracer()`` : la retouche en cours ; ``onEnd(garder)`` : « Terminer » ou « Abandonner ». Posés une fois, puis mis à jour :
 *  redessinés à chaque geste, ils perdaient le clavier, et l'interrupteur ne glissait pas. */
export function barre(bar, { tracer, onEnd }) {
  const step = (way) => { const t = tracer(); if (way < 0) t.undo(); else t.redo(); };
  function click(e) {
    const b = e.target.closest("button"); const t = tracer();
    if (!b || !t) return;
    const what = b.dataset.t;
    if ("defaire" in b.dataset) step(-1); else if ("refaire" in b.dataset) step(1);
    else if (what === "droit") { t.droit = !t.droit; draw(); } else if (what === "quit" || what === "done") onEnd(what === "done");
    else t.run(() => (what === "remove" ? t.remove(t.sel) : t[what]()));
  }
  clavier(bar, step, () => Boolean(tracer()) && !tracer().live);

  function open() { bar.innerHTML = TOOLS; bar.onclick = click; bar.onchange = null; bar.hidden = false; draw(); }

  function draw() {
    const t = tracer(); const has = t.legs.length > 0; const $ = (what) => bar.querySelector(what);
    const text = conseil(t);
    $(".pc-conseil").hidden = !text;
    if ($(".pc-conseil").textContent !== text) $(".pc-conseil").textContent = text;
    for (const [what, on] of [["[data-defaire]", t.canUndo], ["[data-refaire]", t.canRedo], ["[data-t=done]", has && !t.busy]]) {
      if (!on && document.activeElement === $(what)) $(what).blur();  // éteint, il garderait le clavier pour lui
      $(what).disabled = !on;
    }
    $("[data-t=droit]").setAttribute("aria-checked", t.droit);
    $("[data-t=remove]").hidden = !(t.sel >= 0 && t.stops.length > 1);
    $("[data-t=reverse]").hidden = !has;
    $("[data-t=home]").hidden = $("[data-t=back]").hidden = !has || t.ferme;
    $(".pc-calcul").hidden = !t.busy;
  }
  return { open, draw };
}
