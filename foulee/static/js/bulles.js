// Une info-bulle : ce que veut dire un bouton, en une ou deux phrases. Elle s'ouvre quand la souris s'y arrête, au clavier, ou
// d'un appui long au téléphone, où rien ne se survole. L'élément la demande avec data-bulle (le texte), data-bulle-titre et
// data-bulle-note (une dernière ligne, plus discrète). Un « ? », qui ne sert qu'à expliquer, a aussi data-bulle-seule : un clic
// ouvre sa bulle ; au téléphone, un simple toucher l'ouvre, un second la referme (explique.js). Elle se place sous tout le cadre
// data-bulle-cadre, s'il y en a un autour : le chiffre qu'elle explique reste lisible. Une ligne vide dans le texte sépare deux
// paragraphes.
import { escape } from "./format.js";

const WAIT = 350;          // ms : passer sur un bouton n'ouvre rien, s'y arrêter oui
const HOLD = 500;          // ms : l'appui long
const tip = { el: null, from: null, timer: 0, closed: 0 };
const only = (el) => Boolean(el?.hasAttribute("data-bulle-seule"));
/** Le même bouton, une fois la page redessinée : à son texte, que typographie.js garnit d'espaces insécables. */
const said = (el) => el?.dataset.bulle.replace(/\s/g, " ") || null;

function hide() {
  clearTimeout(tip.timer);
  if (!tip.from) return;
  tip.from.removeAttribute("aria-describedby");
  tip.el.remove();
  Object.assign(tip, { el: null, from: null, closed: Date.now() });
}
function show(from) {
  if (tip.from === from || !from.isConnected) return;
  hide();
  const { bulle, bulleTitre, bulleNote } = from.dataset;
  tip.el = document.createElement("div");
  Object.assign(tip.el, { className: only(from) ? "bulle is-aide" : "bulle", id: "bulle" });
  tip.el.setAttribute("role", "tooltip");
  tip.el.innerHTML = `${bulleTitre ? `<b>${escape(bulleTitre)}</b>` : ""}${bulle.split("\n\n").map((p) => `<p>${escape(p)}</p>`).join("")}${bulleNote ? `<small>${escape(bulleNote)}</small>` : ""}`;
  (from.closest("dialog") || document.body).append(tip.el);   // dans une fenêtre, elle doit y être pour passer au-dessus
  tip.from = from;
  from.setAttribute("aria-describedby", "bulle");
  const r = from.getBoundingClientRect(); const w = tip.el.offsetWidth; const h = tip.el.offsetHeight;
  const { top, bottom } = (from.closest("[data-bulle-cadre]") || from).getBoundingClientRect();
  const under = bottom + 8 + h < innerHeight - 8;
  tip.el.style.left = `${Math.round(Math.max(8, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 8)))}px`;
  tip.el.style.top = `${Math.round(under ? bottom + 8 : Math.max(8, top - 8 - h))}px`;
}

let installed = false;
/** Une seule fois : les bulles de tous les éléments [data-bulle], ceux d'aujourd'hui et ceux à venir. */
export function installBulles() {
  if (installed || typeof document === "undefined") return;
  installed = true;
  const target = (e) => (e.target instanceof Element ? e.target.closest("[data-bulle]") : null);
  let held = false;                                            // un appui long vient d'ouvrir la bulle : ce n'est pas un clic
  let clicked = null;                                          // on vient de s'en servir : l'expliquer cacherait ce qu'il a fait
  let open = false;                                            // le doigt retouche un « ? » dont la bulle est ouverte : il la referme
  document.addEventListener("pointerover", (e) => {
    const from = target(e);
    // la page s'est redessinée sous la souris, qui n'a pas bougé
    if (clicked && Math.hypot(e.clientX - clicked.x, e.clientY - clicked.y) < 4) return;
    if (said(from) !== clicked?.said) clicked = null;
    if (!from || clicked || e.pointerType === "touch") return;
    clearTimeout(tip.timer);
    // d'un bouton à son voisin, la suivante vient tout de suite
    tip.timer = setTimeout(() => show(from), tip.from || Date.now() - tip.closed < 300 ? 60 : WAIT);
  });
  document.addEventListener("pointerout", (e) => {
    const from = target(e);
    if (from && !from.contains(e.relatedTarget) && e.pointerType !== "touch") hide();
  });
  document.addEventListener("pointerdown", (e) => {
    const from = target(e);
    open = only(from) && tip.from === from;
    if (open && e.pointerType !== "touch") { open = false; return; }   // la souris est sur le « ? » : sa bulle reste
    hide();
    held = false;
    clicked = from && (open || !only(from)) ? { said: said(from), x: e.clientX, y: e.clientY } : null;
    if (from && e.pointerType === "touch") tip.timer = setTimeout(() => { held = true; show(from); }, HOLD);
  }, true);
  for (const end of ["pointerup", "pointercancel"]) document.addEventListener(end, () => { if (!held) clearTimeout(tip.timer); }, true);
  document.addEventListener("contextmenu", (e) => { if (held && target(e)) e.preventDefault(); });
  document.addEventListener("click", (e) => {
    const from = target(e);
    if (held && from) { e.preventDefault(); e.stopPropagation(); }
    else if (only(from) && !open) show(from);
    held = open = false;
  }, true);
  document.addEventListener("focusin", (e) => { const from = target(e); if (from?.matches(":focus-visible") && said(from) !== clicked?.said) show(from); });
  document.addEventListener("focusout", (e) => { if (target(e)) hide(); });
  document.addEventListener("keydown", (e) => { clicked = null; if (e.key === "Escape") hide(); });
  addEventListener("scroll", hide, true);
}
