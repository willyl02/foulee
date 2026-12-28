// Au téléphone : quatre boutons sous le pouce (Accueil, Calendrier, Mon coach, Menu), et le nom de la page dans la barre du
// haut. Avant, changer de page demandait deux gestes, dont le premier là où le pouce n'arrive pas, et la première
// information utile commençait à mi-écran. Ordinateur et tablette : rien de tout cela (app.css, « la barre du bas »).
import * as F from "./format.js";
import { icon } from "./icons.js";
import { coachPageLabel } from "./settings-coach.js";

export const PHONE = "(max-width: 640px)";

/** Les raccourcis, avant « Menu » : la première page, le calendrier (à défaut l'entraînement), puis le coach ; sans coach,
 *  les parcours, ou les plans tant que les parcours sont fermés. Chacun renomme et retire ses vues : on suit les siennes. */
export function shortcuts({ views = [], coach = null, parcours = false }) {
  const has = (v, type) => v.spec?.tuiles?.some((t) => t.type === type);
  const home = views.find((v) => v.id === "accueil") || views[0];
  const others = views.filter((v) => v !== home);
  const second = others.find((v) => v.id === "calendrier") || others.find((v) => has(v, "agenda"))
    || others.find((v) => v.id === "entrainement") || others[0];
  const tabs = [home, second].filter(Boolean).map((v) => ({ view: v.id, href: `#/vue/${encodeURIComponent(v.id)}`, icon: v.icon, label: v.name }));
  if (coach) tabs.push({ href: "#/coach", icon: coach.role === "coach" ? "club" : "user", label: coachPageLabel(coach), unread: true });
  else if (parcours) tabs.push({ href: "#/parcours", icon: "map", label: "Parcours" });
  else tabs.push({ href: "#/plans", icon: "flag", label: "Mes plans" });
  return tabs;
}

/** La barre. ``isHere(tab)`` : la page ouverte est-elle celle de ce bouton ? Aucune : elle vient du menu, qui le montre. */
export function tabbarHTML(tabs, { isHere, unread = 0, open = false }) {
  const here = tabs.findIndex(isHere);
  return tabs.map((t, i) => `<a class="tab" href="${F.escape(t.href)}" ${i === here ? 'aria-current="page"' : ""}>
      <span class="tab-ico">${icon(t.icon)}${t.unread ? `<span class="co-badge" data-coach-unread ${unread ? "" : "hidden"}>${unread}</span>` : ""}</span><span class="tab-name">${F.escape(t.label)}</span></a>`).join("")
    + `<button class="tab tab-menu${here < 0 ? " is-here" : ""}" type="button" data-menu aria-expanded="${open}" aria-controls="rail">
      <span class="tab-ico">${icon("menu")}</span><span class="tab-name">Menu</span></button>`;
}

// ------------------------------------------------------------------ on écrit : la barre s'efface
/** Les champs qui ouvrent le clavier (pas une case, une date ni une liste). */
export const TEXT_FIELD = ['textarea', '[contenteditable="true"]', 'input:not([type])',
  ...["text", "search", "email", "password", "number", "url", "tel"].map((type) => `input[type="${type}"]`)].join(", ");

/** Écrit-on ? Un champ choisi suffit, tant que le clavier ne s'est pas montré ; ensuite c'est lui qui compte : Android le
 *  referme sans quitter le champ, et la barre doit alors revenir. */
export function typingState(before, { field, keyboard }) {
  if (!field) return { hidden: false, seen: false };
  const seen = before.seen || keyboard;
  return { hidden: keyboard || !seen, seen };
}

export function watchTyping() {
  const view = window.visualViewport;
  let state = { hidden: false, seen: false };
  let tall = 0;
  let wide = window.innerWidth;
  const update = () => {
    const height = view ? view.height * view.scale : window.innerHeight;     // sans l'effet du zoom à deux doigts
    if (window.innerWidth !== wide) { wide = window.innerWidth; tall = 0; }  // le téléphone a tourné
    tall = Math.max(tall, height);
    state = typingState(state, { field: Boolean(document.activeElement?.matches?.(TEXT_FIELD)), keyboard: tall - height > 140 });
    document.body.classList.toggle("typing", state.hidden);
  };
  document.addEventListener("focusin", update);
  document.addEventListener("focusout", () => setTimeout(update, 60));       // d'un champ au suivant, elle ne clignote pas
  view?.addEventListener("resize", update);
  update();
}

// ------------------------------------------------------------------ le nom de la page, en haut
/** Le titre de la page monte dans la barre du haut, et s'efface de la page : une ligne de gagnée partout. Il y reste quand
 *  c'est un contenu (un élève, une séance : ``data-keep``) ou qu'il ne tient pas en haut : la barre dit alors la rubrique. */
export function watchTitle(page, slot, section) {
  const media = window.matchMedia(PHONE);
  const name = slot.querySelector("b");
  const note = slot.querySelector("small");
  let seen = {};
  const paint = (again) => {
    const h1 = media.matches ? page.querySelector("h1:not(.welcome-head h1, .chooser h1)") : null;
    const text = h1 ? (h1.dataset.short || h1.textContent).trim() : "";
    const source = page.querySelector(".head .garmin-attr")?.textContent || "";
    if (again !== true && h1 === seen.h1 && text === seen.text && source === seen.source) return;
    seen = { h1, text, source };
    slot.parentElement.classList.toggle("titled", Boolean(h1));
    if (!h1) return;
    name.textContent = text;
    note.textContent = source;
    note.hidden = !source;
    const stays = h1.matches(".co-title, [data-keep]") || text === "…" || name.scrollWidth > name.clientWidth + 1;
    if (stays) name.textContent = section() || "Foulée";
    h1.classList.toggle("in-bar", !stays);
  };
  new MutationObserver(paint).observe(page, { childList: true, subtree: true, characterData: true });
  media.addEventListener("change", () => paint(true));
  window.addEventListener("resize", () => paint(true));
  paint(true);
  return () => paint(true);
}
