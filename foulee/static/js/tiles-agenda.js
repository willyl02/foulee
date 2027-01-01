// Calendrier d'entraînement : la vue « Calendrier » (le mois jour par jour, les prochaines séances) et les
// séances prévues de « Ta semaine ». Elles viennent du calendrier relié dans les Réglages (lien iCal : il ne
// s'affiche jamais, il reste dans le coffre du serveur).
import * as api from "./api.js";
import * as F from "./format.js";
import { sketchSVG } from "./sketch.js";
import { icon } from "./icons.js";
import { suivi } from "./parcours-outils.js";
import { blocksHtml, renfoHtml } from "./coach-ui.js";
import { minutes, morceaux, series } from "./renfo-blocs.js";
import { editButton } from "./renfo-seance.js";

export const SPORT_ICON = {
  course: "run", trail: "run", velo: "activity", natation: "wave", marche: "map", rando: "map", renfo: "dumbbell",
  souplesse: "heart", cardio: "bolt",
};

const STATUS = {
  fait: { icon: "check", label: "Fait" },
  manque: { icon: "close", label: "Manqué" },
  aujourdhui: { icon: "clock", label: "Aujourd'hui" },
  a_venir: { icon: "calendar", label: "À venir" },
  passe: { icon: "calendar", label: "Passé" },
};
const DOW = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."];

/** Icône d'une séance prévue : le drapeau pour une course, sinon le sport. */
function planIcon(p) {
  if (p.type === "course") return icon("flag");
  if (p.type === "autre") return icon("calendar");
  return icon(SPORT_ICON[p.sport] || "activity");
}

/** « 09:30 » → « 9 h 30 » */
export function hour(text) {
  if (!text) return "";
  const [h, m] = text.split(":");
  return `${Number(h)} h ${m}`;
}

/** « Objectif principal · 21,1 km · visé 1:25:00 · 4:02 /km » */
function goalText(o) {
  return [o.principal ? "Objectif principal" : "Objectif", o.distance_km ? `${F.dec1(o.distance_km).replace(",0", "")} km` : "", o.d_plus_m ? `${F.int(o.d_plus_m)} m D+` : "",
    o.temps_cible ? `visé ${o.temps_cible}` : "", o.allure_cible || ""].filter(Boolean).join(" · ");
}

/** « Séance prévue · Course à pied · 9 h 30 · Fontainebleau » */
function planMeta(p) {
  if (typeof p.id !== "number" && p.objectif) return goalText(p.objectif);  // un objectif absent du calendrier relié
  const parts = [p.coach ? "Proposée par ton coach" : p.type === "course" ? "Course" : p.type === "seance" ? "Séance prévue" : "Événement"];
  if (p.type === "seance" && p.sport_label) parts.push(p.sport_label);
  if (p.heure) parts.push(hour(p.heure));
  else if (p.fin) parts.push(`jusqu'au ${F.dateLong(p.fin, { weekday: false })}`);
  if (p.lieu) parts.push(p.lieu);
  return parts.join(" · ");
}

function planTitle(p) {
  const state = STATUS[p.statut]?.label;
  return `${p.type === "course" ? "Course" : "Prévu"} : ${p.titre}${p.heure ? ` (${hour(p.heure)})` : ""}${p.type !== "autre" && state ? ` — ${state.toLowerCase()}` : ""}`;
}

/** Puce d'une séance prévue dans « Ta semaine » : son état (fait, manqué, à venir) et son titre. */
export function weekPlanChip(p) {
  const mark = p.type === "course" ? icon("flag") : p.statut === "fait" ? icon("check") : p.statut === "manque" ? icon("close") : planIcon(p);
  return `<button type="button" class="wday-plan is-${F.escape(p.statut)} is-${F.escape(p.type)}${p.coach ? " is-coach" : ""}" data-plan-day="${F.escape(p.date)}" title="${F.escape(planTitle(p))}">
    ${mark}<span>${F.escape(p.titre)}${p.type === "course" && p.heure ? ` · ${F.escape(hour(p.heure))}` : ""}</span></button>`;
}

/** Le parcours d'une séance : celui que la sortie a suivi, ou celui qui l'attend (``run`` : la séance faite, s'il y en a une). */
export function routeOf(p, run) {
  if (run?.parcours) return { ...run.parcours, title: `Parcours suivi : ${suivi(run.parcours)}` };
  return p?.parcours && !p.sortie && p.statut !== "fait" && p.statut !== "manque" ? { ...p.parcours, title: `Ton parcours : ${p.parcours.nom}` } : null;
}

/** « 3 faites · 1 manquée » : bilan d'une liste de séances prévues. */
export function tallyText(t, { short = false } = {}) {
  if (!t?.prevues) return "";
  const parts = [`${t.prevues} prévue${t.prevues > 1 ? "s" : ""}`];
  if (t.faites) parts.push(`${t.faites} faite${t.faites > 1 ? "s" : ""}`);
  if (t.manquees) parts.push(`${t.manquees} manquée${t.manquees > 1 ? "s" : ""}`);
  if (!short && t.a_venir) parts.push(`${t.a_venir} à venir`);
  return parts.join(" · ");
}

/** Pas de calendrier relié : une ligne et, sur la machine elle-même, le bouton qui mène aux Réglages. */
function notLinked(body, ctx) {
  const local = ctx.boot.acces === "local";
  body.innerHTML = `<div class="agenda-empty">
    <p>${local ? "Relie ton calendrier Garmin Connect (ou un agenda iCal) : ta prochaine course et tes prochaines séances s'afficheront ici." : "Aucun calendrier d'entraînement relié : son lien se colle depuis le PC où tourne Foulée, ou par Tailscale."}</p>
    ${local ? `<a class="btn" href="#/reglages?section=calendrier">${icon("calendar")}Relier mon calendrier</a>` : ""}
  </div>`;
}

const DAY_SHORT = ["Dim.", "Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam."];

const when = (iso, today) => {
  const days = Math.round((F.parseDate(iso) - F.parseDate(today)) / 86400000);
  if (days === 0) return "Aujourd'hui";
  if (days === 1) return "Demain";
  return `${DAY_SHORT[F.parseDate(iso).getDay()]} ${F.dateShort(iso)}`;
};

function countdown(days) {
  return days === 0 ? "C'est aujourd'hui" : days === 1 ? "Demain" : `J−${days}`;
}

// ------------------------------------------------------------ prochaines séances
export const a_venir = {
  title: () => "Prochaines séances",
  async render(body, p, ctx) {
    const today = F.isoDate(new Date());
    const days = Number(p.jours) || 14;
    const d = await ctx.get("/api/calendrier", { start: today, end: F.isoDate(F.addDays(new Date(), days - 1)) });
    body.classList.add("upcoming-body");
    if (!d.lie && !d.evenements.length) return notLinked(body, ctx);
    const items = d.evenements.filter((e) => e.type !== "autre" || e.date !== today);
    const race = d.prochaine_course;
    const n = d.bilan.prevues;
    ctx.sub(n ? `${n} prévue${n > 1 ? "s" : ""} sur ${days} jours` : `Rien de prévu sur ${days} jours`);
    body.innerHTML = `<div class="upcoming">
      ${race ? `<button type="button" class="up-race" data-plan-day="${F.escape(race.date)}" title="${F.escape(`${race.titre}, ${F.dateLong(race.date, { year: true })}`)}">
          <span class="up-count">${icon("flag")}<b>${countdown(race.dans_jours)}</b></span>
          <span class="up-race-text"><b>${F.escape(race.titre)}</b><small>${F.escape([F.dateLong(race.date), hour(race.heure), race.lieu].filter(Boolean).join(" · "))}</small></span>
        </button>` : ""}
      ${items.length ? `<ol class="up-list">${items.map((e) => `<li>
          <button type="button" class="up-item is-${F.escape(e.statut)} is-${F.escape(e.type)}${e.coach ? " is-coach" : ""}" data-plan-day="${F.escape(e.date)}" title="${F.escape(planTitle(e))}">
            <span class="up-when">${F.escape(when(e.date, today))}${e.heure ? ` · ${F.escape(hour(e.heure))}` : ""}</span>
            <span class="up-name">${planIcon(e)}<b>${F.escape(e.titre)}</b></span>
            <small>${e.statut === "fait" ? `${icon("check")}Fait` : F.escape(e.type === "course" ? "Course" : e.sport_label || "Séance")}</small>
          </button></li>`).join("")}</ol>`
        : `<p class="up-none">${race ? "Pas d'autre séance prévue" : "Rien de prévu"} dans les ${days} prochains jours.</p>`}
    </div>`;
    body.querySelectorAll("[data-plan-day]").forEach((b) => b.addEventListener("click", () => ctx.openDay(b.dataset.planDay)));
    // Des cartes au-delà du bord : le bord droit s'estompe, pour inviter à faire défiler
    const list = body.querySelector(".up-list");
    if (list) {
      const edge = () => list.classList.toggle("overflows", list.scrollLeft + list.clientWidth < list.scrollWidth - 2);
      list.addEventListener("scroll", edge, { passive: true });
      requestAnimationFrame(edge);
    }
  },
};

// ------------------------------------------------- la semaine, le mois, l'année
// Au choix (retenu dans ce navigateur), comme le calendrier des pages coach et élève.
const VIEWS = [["semaine", "Semaine"], ["mois", "Mois"], ["annee", "Année"]];
const VIEW_KEY = "foulee-agenda-vue";
const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const MONTHS_LONG = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);
function storedView() {
  try { const v = localStorage.getItem(VIEW_KEY); return VIEWS.some(([k]) => k === v) ? v : "mois"; } catch (e) { return "mois"; }
}
function storeView(v) {
  try { localStorage.setItem(VIEW_KEY, v); } catch (e) { /* rien à retenir */ }
}

/** Les jours affichés pour une vue autour du jour choisi : du lundi au dimanche. */
function periodBounds(view, iso) {
  const d = F.parseDate(iso);
  if (view === "semaine") {
    const start = F.mondayOf(d);
    return { start, end: F.addDays(start, 6) };
  }
  const first = view === "mois" ? new Date(d.getFullYear(), d.getMonth(), 1) : new Date(d.getFullYear(), 0, 1);
  const last = view === "mois" ? new Date(d.getFullYear(), d.getMonth() + 1, 0) : new Date(d.getFullYear(), 11, 31);
  return { start: F.mondayOf(first), end: F.addDays(F.mondayOf(last), 6), first, last };
}

function periodName(view, iso) {
  const d = F.parseDate(iso);
  if (view === "annee") return String(d.getFullYear());
  if (view === "mois") return `${cap(MONTHS_LONG[d.getMonth()])} ${d.getFullYear()}`;
  const start = F.mondayOf(d);
  const end = F.addDays(start, 6);
  const left = start.getMonth() === end.getMonth() ? `${start.getDate()}`
    : `${start.getDate()} ${MONTHS[start.getMonth()]}${start.getFullYear() !== end.getFullYear() ? ` ${start.getFullYear()}` : ""}`;
  return `${left} – ${end.getDate()} ${MONTHS[end.getMonth()]} ${end.getFullYear()}`;
}

/** Le jour choisi quand on passe à la période voisine : même quantième (ou le dernier du mois), aujourd'hui s'il y tombe. */
function stepDay(view, iso, step, today) {
  const d = F.parseDate(iso);
  if (view === "semaine") return F.isoDate(F.addDays(d, 7 * step));
  const month = view === "mois" ? new Date(d.getFullYear(), d.getMonth() + step, 1) : new Date(d.getFullYear() + step, d.getMonth(), 1);
  const span = periodBounds(view, F.isoDate(month));
  if (today >= F.isoDate(span.first) && today <= F.isoDate(span.last)) return today;
  const last = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  return F.isoDate(new Date(month.getFullYear(), month.getMonth(), Math.min(d.getDate(), last)));
}

function dayLabel(iso, plans, acts) {
  const parts = [F.dateLong(iso)];
  plans.forEach((p) => parts.push(planTitle(p)));
  if (acts.length) parts.push(`${acts.length} séance${acts.length > 1 ? "s" : ""} faite${acts.length > 1 ? "s" : ""}`);
  return parts.join(". ");
}

function activityLine(a) {
  const amount = a.distance_km ? `${F.dec1(a.distance_km)} km` : a.duree;
  return `${icon(SPORT_ICON[a.sport] || "activity")}<span>${F.escape(amount)}</span>`;
}

const routeLine = (r) => (r ? `<span class="aitem is-route" title="${F.escape(r.title)}">${icon("map")}<span>${F.escape(r.nom)}</span></span>` : "");

// Un calendrier à qui relier une séance faite : les objectifs seuls (identifiant en texte) n'en sont pas un
const hasPlan = (d) => d.lie || d.evenements.some((e) => typeof e.id === "number");

// Une séance faite, et (calendrier relié) le bouton pour la relier à la main aux séances prévues. « p » : la séance
// prévue à laquelle elle répond, « inside » : on est dans le cadre de celle-ci. Faite la veille ou le lendemain, on
// le dit des deux côtés : reliée à la main, une séance semblait ne pas avoir bougé.
function actRow(a, d, p, inside) {
  const open = `<button type="button" class="aplan-done" data-act="${F.escape(a.id)}">${activityLine(a)}<b>${F.escape(a.nom || a.sport_label)}</b>${a.distance_km ? `<small>${F.escape(a.duree)}</small>` : ""}${icon("right")}</button>`;
  const route = a.parcours ? `<a class="aplan-coach is-route" href="#/parcours?id=${F.escape(a.parcours.id)}">${icon("map")}Parcours suivi : ${F.escape(suivi(a.parcours))}</a>` : "";
  if (!hasPlan(d)) return open + route;
  const hand = p?.lien === "manuel";
  const apart = p && p.date !== a.date;
  const note = [hand && "Reliée à la main", apart && (inside ? `Faite ${F.dateIn(a.date)}` : `Compte pour « ${p.titre} », prévue ${F.dateIn(p.date)}`)].filter(Boolean).join(" · ");
  return `<div class="aact${inside ? " in-plan" : ""}">${open}<button type="button" class="aact-link${hand ? " is-manual" : ""}" data-link="${F.escape(a.id)}"
      title="${hand ? "Reliée à la main : changer" : "Relier à une séance prévue du calendrier"}" aria-label="Relier au calendrier">${icon("calendar")}</button></div>
    ${note ? `<p class="aact-hand">${icon("check")}${F.escape(note)}</p>` : ""}${route}`;
}

// Le choix des événements prévus (veille, jour, lendemain) auxquels répond la séance faite
function linkChooser(id, c) {
  const others = c.evenements.filter((e) => e.date !== c.date);
  const line = (e) => `<label class="check alink-item"><input type="checkbox" value="${e.id}" ${e.relie ? "checked" : ""}>
      <span>${e.type === "course" ? icon("flag") : ""}<b>${F.escape(e.titre)}</b>${e.heure ? ` · ${F.escape(e.heure.replace(":", " h "))}` : ""}
      ${e.date !== c.date ? `<small>${F.escape(F.dateLong(e.date))}</small>` : ""}
      ${e.autre_seance ? `<small>Pour l'instant reliée à « ${F.escape(e.autre_seance)} » : elle passera à celle-ci</small>` : ""}</span></label>`;
  return `<div class="alink" data-for="${F.escape(id)}">
    <p class="alink-head"><b>À quoi répond cette séance ?</b><span>Coche une ou plusieurs séances prévues. Celles que tu décoches ne la reprendront plus d'elles-mêmes.</span></p>
    ${c.evenements.length ? c.evenements.filter((e) => e.date === c.date).map(line).join("") + (others.length ? `<p class="alink-sub">La veille et le lendemain</p>${others.map(line).join("")}` : "")
      : `<p class="aday-none">Rien n'était prévu autour de ce jour-là.</p>`}
    <div class="alink-actions"><button type="button" class="btn btn-primary small" data-link-save>Enregistrer</button>
      ${c.manuel ? `<button type="button" class="btn btn-ghost small" data-link-auto title="Oublier les liens faits à la main pour cette séance">Revenir à l'automatique</button>` : ""}
      <button type="button" class="btn btn-ghost small" data-link-cancel>Annuler</button></div></div>`;
}

/** Une séance composée dans l'Atelier, telle qu'elle est partie sur la montre. Faite, elle se replie : on regarde ce qu'on a couru. */
function contentHTML(p, vma) {
  if (p.renfo) {
    const blocs = morceaux(p.renfo).filter((x) => x.tours && x.exercices.length).length;
    return `<details class="aplan-seance" ${p.statut === "fait" ? "" : "open"}><summary>${[F.count(p.renfo.exercices.length, "exercice", "exercices"), blocs ? F.count(blocs, "bloc", "blocs") : "",
      `${series(p.renfo)} séries`, `environ ${minutes(p.renfo)} min`].filter(Boolean).join(" · ")}</summary>${renfoHtml(p.renfo)}
      ${p.renfo.consigne ? `<p class="co-consigne">« ${F.escape(p.renfo.consigne)} »</p>` : ""}</details>${editButton(p)}`;
  }
  return p.origine === "atelier" && p.blocs?.length ? `<details class="aplan-seance" ${p.statut === "fait" ? "" : "open"}><summary>Le déroulé</summary>${blocksHtml(p.blocs, vma)}</details>` : "";
}

function dayPanel(iso, d, today) {
  const plans = d.evenements.filter((e) => e.date === iso);
  const linked = new Set(plans.map((p) => p.seance_id).filter(Boolean));
  const acts = d.seances.filter((a) => a.date === iso);
  const extra = acts.filter((a) => !linked.has(a.id));
  const none = !d.lie ? (extra.length ? "" : "Aucune séance ce jour-là.")
    : iso > today ? "Rien de prévu ce jour-là." : iso === today ? "Rien de prévu aujourd'hui." : "Rien n'était prévu ce jour-là.";
  const race = plans.find((p) => p.type === "course" && iso >= today);
  const days = Math.round((F.parseDate(iso) - F.parseDate(today)) / 86400000);
  return `<header class="aday-head"><h3>${F.escape(F.dateLong(iso, { year: F.parseDate(iso).getFullYear() !== new Date().getFullYear() }))}</h3>
      ${iso === today ? `<span class="badge">Aujourd'hui</span>` : race ? `<span class="badge is-race">${countdown(days)}</span>` : ""}</header>
    ${plans.length ? plans.map((p) => {
      const done = p.seance_id ? d.seances.find((a) => a.id === p.seance_id) : null;
      return `<article class="aplan is-${F.escape(p.statut)} is-${F.escape(p.type)}${p.coach ? " is-coach" : ""}">
        <div class="aplan-title">${planIcon(p)}<b>${F.escape(p.titre)}</b>
          ${p.type !== "autre" ? `<span class="aplan-state">${icon(STATUS[p.statut]?.icon || "calendar")}${F.escape(STATUS[p.statut]?.label || "")}</span>` : ""}</div>
        <p class="aplan-meta">${F.escape(planMeta(p))}</p>
        ${p.objectif && typeof p.id === "number" ? `<p class="aplan-meta">${F.escape(goalText(p.objectif))}</p>` : ""}
        ${p.blocs?.length ? `<div class="aplan-sk">${sketchSVG(p.blocs, { vma: d.vma, height: 34, approx: p.esquisse_approchee })}
          <small>${p.esquisse_approchee ? "Profil deviné du nom : ton calendrier ne donne pas la durée" : p.minutes ? `Environ ${F.escape(F.duration(p.minutes * 60))}` : "Le cœur de la séance, sans sa durée totale"}</small></div>` : ""}
        ${contentHTML(p, d.vma)}
        ${p.description && !p.renfo ? `<p class="aplan-desc">${F.escape(p.description)}</p>` : ""}
        ${p.coach ? `<a class="aplan-coach" href="#/coach">${icon("user")}Le détail et tes allures dans « Mon coach »</a>` : ""}
        ${p.coach && p.coach_id ? `<a class="aplan-coach" href="/api/coach/seances/${p.coach_id}.fit" download>${icon("download")}Le fichier pour ta montre (.fit)</a>` : ""}
        ${p.parcours && !done?.parcours ? `<a class="aplan-coach is-route" href="#/parcours?id=${F.escape(p.parcours.id)}">${icon("map")}${p.sortie ? "Voir le parcours" : `Ton parcours : ${F.escape(p.parcours.nom)}`}</a>` : ""}
        ${done ? actRow(done, d, p, true) : ""}
        ${p.retirable ? `<div class="aplan-remove" data-remove="${p.id}" ${p.statut === "manque" ? "" : "data-remove-venir"}><button type="button" class="btn btn-ghost small" data-remove-ask>${icon("close")}Retirer du calendrier</button></div>` : ""}
      </article>`;
    }).join("") : none ? `<p class="aday-none">${none}</p>` : ""}
    ${extra.length ? `<h4 class="aday-sub">${plans.length ? "Fait aussi ce jour-là" : "Fait ce jour-là"}</h4>
      ${extra.map((a) => actRow(a, d, d.evenements.find((e) => e.seance_id === a.id) || null, false)).join("")}` : ""}
    ${hasPlan(d) && acts.length ? `<p class="aday-tip">${icon("calendar")}<span>Une séance mal rangée ? Le bouton calendrier à côté d'elle la relie à la séance prévue de ton choix.</span></p>` : ""}`;
}

export const agenda = {
  title: () => "Calendrier d'entraînement",
  async render(body, p, ctx, tile, keep) {
    const today = F.isoDate(new Date());
    const asked = ctx.query?.get("jour");
    let selected = /^\d{4}-\d{2}-\d{2}$/.test(asked || "") ? asked : today;
    let view = storedView();
    let shown = null; // la période chargée : {view, start, end}
    let data = null;
    body.classList.add("agenda-body");

    const vma = Number(ctx.settings?.vma_kmh) || null;
    const load = async () => {
      const { start, end } = periodBounds(view, selected);
      data = await ctx.get("/api/calendrier", { start: F.isoDate(start), end: F.isoDate(end) });
      data.vma = vma;
      shown = { view, start: F.isoDate(start), end: F.isoDate(end), key: periodName(view, selected) };
    };
    const inShown = (iso) => shown && shown.view === view && shown.key === periodName(view, iso);

    const remember = () => {  // le jour choisi survit au rechargement de la page, sans redessiner la vue
      const [path, query] = location.hash.split("?");
      const params = new URLSearchParams(query || "");
      params.set("jour", selected);
      history.replaceState(null, "", `${path}?${params}`);
    };

    const cell = (day) => {
      const iso = F.isoDate(day);
      const plans = data.evenements.filter((e) => e.date === iso);
      const linked = new Set(plans.map((e) => e.seance_id).filter(Boolean));
      const acts = data.seances.filter((a) => a.date === iso);
      const extra = acts.filter((a) => !linked.has(a.id));
      const items = [
        ...plans.map((e) => `<span class="aitem is-${F.escape(e.statut)} is-${F.escape(e.type)}${e.coach ? " is-coach" : ""}">${e.type === "course" ? icon("flag") : e.statut === "fait" ? icon("check") : e.statut === "manque" ? icon("close") : planIcon(e)}<span>${F.escape(e.titre)}</span></span>${e.blocs?.length && e.statut !== "manque" ? `<span class="aday-sk">${sketchSVG(e.blocs, { vma, height: 16, approx: e.esquisse_approchee })}</span>` : ""}${routeLine(routeOf(e, acts.find((a) => a.id === e.seance_id)))}`),
        ...extra.map((a) => `<span class="aitem is-extra">${activityLine(a)}</span>${routeLine(routeOf(null, a))}`),
      ];
      const dots = [...plans.map((e) => `<i class="adot is-${F.escape(e.statut)} is-${F.escape(e.type)}${e.coach ? " is-coach" : ""}"></i>`), ...extra.map(() => `<i class="adot is-extra"></i>`)].slice(0, 4).join("");
      const out = view === "mois" && day.getMonth() !== F.parseDate(selected).getMonth();
      const classes = ["aday", out ? "out" : "", iso === today ? "today" : "", iso === selected ? "selected" : "",
        plans.some((e) => e.type === "course") ? "has-race" : "", iso < today ? "past" : ""].filter(Boolean).join(" ");
      return `<button type="button" class="${classes}" data-day="${iso}" aria-pressed="${iso === selected}" tabindex="${iso === selected ? 0 : -1}" aria-label="${F.escape(dayLabel(iso, plans, acts))}">
          <span class="aday-top"><span class="aday-num">${view === "semaine" ? `<span class="aday-dname">${DOW[(day.getDay() + 6) % 7]}</span> ` : ""}${day.getDate()}</span><span class="aday-more" aria-hidden="true" hidden></span></span>
          <span class="aday-items" aria-hidden="true">${items.join("")}</span>
          <span class="aday-dots" aria-hidden="true">${dots}</span>
        </button>`;
    };

    // À l'année : douze petits mois, une pastille par jour où il y a quelque chose
    const yearGrid = () => {
      const year = F.parseDate(selected).getFullYear();
      const months = [];
      for (let m = 0; m < 12; m += 1) {
        const first = new Date(year, m, 1);
        const last = new Date(year, m + 1, 0);
        const cells = [];
        for (let k = 0; k < (first.getDay() + 6) % 7; k += 1) cells.push(`<span class="cy-day out"></span>`);
        let count = 0;
        for (let n = 1; n <= last.getDate(); n += 1) {
          const iso = F.isoDate(new Date(year, m, n));
          const plans = data.evenements.filter((e) => e.date === iso);
          const linked = new Set(plans.map((e) => e.seance_id).filter(Boolean));
          const extra = data.seances.filter((a) => a.date === iso && !linked.has(a.id));
          const marks = [...plans.map((e) => (e.type === "course" ? "race" : e.statut === "fait" ? "done" : e.statut === "manque" ? "miss"
            : e.type === "autre" ? "other" : e.coach ? "coach" : "plan")), ...extra.map(() => "extra")];
          if (marks.length) count += 1;
          const dots = [...new Set(marks)].slice(0, 3).map((k) => `<i class="cy-dot ${k}"></i>`).join("");
          cells.push(`<button type="button" class="cy-day${iso === today ? " today" : ""}${iso === selected ? " selected" : ""}${marks.length ? " has" : ""}${iso < today ? " past" : ""}" data-day="${iso}"
              title="${F.escape(dayLabel(iso, plans, data.seances.filter((a) => a.date === iso)))}"><span class="cy-n">${n}</span><span class="cy-dots">${dots}</span></button>`);
        }
        months.push(`<section class="cy-month${today.startsWith(`${year}-${String(m + 1).padStart(2, "0")}`) ? " now" : ""}">
          <button type="button" class="cy-title" data-month="${F.isoDate(first)}" title="Ouvrir ${MONTHS_LONG[m]} ${year}">${cap(MONTHS_LONG[m])}${count ? `<small>${count} jour${count > 1 ? "s" : ""}</small>` : ""}</button>
          <div class="cy-grid">${["L", "M", "M", "J", "V", "S", "D"].map((d) => `<span class="cy-dow">${d}</span>`).join("")}${cells.join("")}</div></section>`);
      }
      return `<div class="cy agenda-year">${months.join("")}</div>`;
    };

    // Dans chaque case, ce qui tient en hauteur ; le reste devient « +n » à côté du quantième
    const fit = () => {
      body.querySelectorAll(".aday").forEach((cell) => {
        const box = cell.querySelector(".aday-items");
        const more = cell.querySelector(".aday-more");
        const items = [...box.children];
        items.forEach((item) => { item.hidden = false; });
        let hidden = 0;
        if (box.offsetParent !== null && items.length) {  // (téléphone : des pastilles à la place)
          const limit = box.getBoundingClientRect().bottom + 1;
          const first = items.findIndex((item) => item.getBoundingClientRect().bottom > limit);
          if (first >= 0) {
            items.slice(first).forEach((item) => { item.hidden = true; });
            hidden = items.length - first;
          }
        }
        more.textContent = hidden ? `+${hidden}` : "";
        more.hidden = !hidden;
      });
    };

    const draw = () => {
      const { start, end, first, last } = periodBounds(view, selected);
      const days = [];
      for (let d = new Date(start); d <= end; d = F.addDays(d, 1)) days.push(new Date(d));
      const from = F.isoDate(first || start); const to = F.isoDate(last || end);
      const inMonth = data.evenements.filter((e) => e.date >= from && e.date <= to);
      const t = { prevues: 0, faites: 0, manquees: 0, a_venir: 0 };
      inMonth.filter((e) => e.type !== "autre").forEach((e) => {
        t.prevues += 1;
        if (e.statut === "fait") t.faites += 1;
        else if (e.statut === "manque") t.manquees += 1;
        else t.a_venir += 1;
      });
      ctx.sub([data.lu_le ? `Lu ${F.relative(data.lu_le)}` : "", tallyText(t)].filter(Boolean).join(" · "));
      body.innerHTML = `<div class="agenda">
        <div class="agenda-main">
          <div class="agenda-bar">
            <div class="segmented small agenda-views" role="group" aria-label="Afficher le calendrier">${VIEWS.map(([k, label]) => `<button type="button" data-view="${k}" aria-pressed="${k === view}">${label}</button>`).join("")}</div>
            <span class="agenda-nav"><button class="btn btn-ghost icon-btn" type="button" data-nav="-1" title="Période précédente" aria-label="Période précédente">${icon("left")}</button>
            <h3 class="agenda-month" aria-live="polite">${F.escape(periodName(view, selected))}</h3>
            <button class="btn btn-ghost icon-btn" type="button" data-nav="1" title="Période suivante" aria-label="Période suivante">${icon("right")}</button></span>
            ${selected !== today ? `<button class="btn btn-ghost small" type="button" data-today>Aujourd'hui</button>` : ""}
            <span class="agenda-legend" aria-hidden="true"><i class="adot is-fait"></i>fait<i class="adot is-manque"></i>manqué<i class="adot is-a_venir"></i>prévu<i class="adot is-course"></i>course<i class="adot is-extra"></i>hors plan</span>
          </div>
          ${data.lie ? "" : `<p class="agenda-hint">${icon("info")}<span>Aucun calendrier relié : seuls tes objectifs et tes séances faites s'affichent.${ctx.boot.acces === "local" ? ` <a href="#/reglages?section=calendrier">Relier mon calendrier</a> pour voir aussi les séances prévues et les courses.` : ""}</span></p>`}
          ${view === "annee" ? yearGrid() : `<div class="agenda-grid${view === "semaine" ? " is-week" : ""}" aria-label="${F.escape(periodName(view, selected))}">
            ${view === "semaine" ? "" : DOW.map((d) => `<span class="agenda-dow" aria-hidden="true">${d}</span>`).join("")}
            ${days.map(cell).join("")}
          </div>`}
        </div>
        <aside class="agenda-day" aria-live="polite">${dayPanel(selected, data, today)}</aside>
      </div>`;
      fit();
      wire();
    };

    const select = async (iso, { focus = false } = {}) => {
      selected = iso;
      remember();
      if (!inShown(iso)) {
        await load();
        draw();
      } else {
        body.querySelectorAll(".aday, .cy-day[data-day]").forEach((b) => {
          const on = b.dataset.day === iso;
          b.classList.toggle("selected", on);
          if (b.classList.contains("aday")) { b.setAttribute("aria-pressed", String(on)); b.tabIndex = on ? 0 : -1; }
        });
        body.querySelector(".agenda-day").innerHTML = dayPanel(selected, data, today);
        wireDay();
      }
      body.querySelector("[data-today]")?.toggleAttribute("hidden", iso === today);
      if (focus) body.querySelector(`[data-day="${iso}"]`)?.focus();
    };

    const wireDay = () => {
      const panel = body.querySelector(".agenda-day");
      panel.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => ctx.openActivity(b.dataset.act)));
      // En deux temps : Garmin ne publie plus ce jour, une séance retirée ne reviendrait pas
      panel.querySelectorAll("[data-remove]").forEach((box) => {
        const ask = box.innerHTML;
        const start = () => box.querySelector("[data-remove-ask]").addEventListener("click", () => {
          box.innerHTML = `<p>${box.hasAttribute("data-remove-venir") ? "Retirer cette séance de Foulée ? Elle reste dans ton calendrier Garmin Connect : supprime-la là-bas aussi, sinon elle reviendra." : "Retirer cette séance ? Elle ne sera plus comptée comme manquée, et ne reviendra pas."}</p>
            <div class="alink-actions"><button type="button" class="btn btn-primary small" data-remove-ok>Retirer</button>
              <button type="button" class="btn btn-ghost small" data-remove-cancel>Annuler</button></div>`;
          box.querySelector("[data-remove-cancel]").addEventListener("click", () => { box.innerHTML = ask; start(); box.querySelector("button").focus(); });
          box.querySelector("[data-remove-ok]").addEventListener("click", async (e) => {
            e.currentTarget.disabled = true;
            try { await api.del(`/api/calendrier/evenements/${box.dataset.remove}`); } catch (err) { ctx.toast(err.message, { error: true }); }
            await load();
            draw();
          });
          box.querySelector("[data-remove-cancel]").focus();
        });
        start();
      });
      panel.querySelectorAll("[data-link]").forEach((b) => b.addEventListener("click", async () => {
        const id = b.dataset.link;
        panel.querySelector(".alink")?.remove();
        let choices;
        try { choices = await api.get("/api/calendrier/liens", { seance: id }, { fresh: true }); } catch (err) { ctx.toast(err.message, { error: true }); return; }
        const row = b.closest(".aact");
        (row.nextElementSibling?.classList.contains("aact-hand") ? row.nextElementSibling : row).insertAdjacentHTML("afterend", linkChooser(id, choices));
        const box = panel.querySelector(".alink");
        box.scrollIntoView({ block: "nearest", behavior: "smooth" });
        const done = async (promise, text) => {
          try { await promise; } catch (err) { ctx.toast(err.message, { error: true }); return; }
          ctx.toast(text);
          await load();
          draw();
        };
        box.querySelector("[data-link-cancel]").addEventListener("click", () => box.remove());
        box.querySelector("[data-link-save]").addEventListener("click", () => {
          const ids = [...box.querySelectorAll("input[type=checkbox]:checked")].map((c) => Number(c.value));
          done(api.put(`/api/calendrier/liens?seance=${encodeURIComponent(id)}`, { evenements: ids }),
            ids.length ? `Séance reliée à ${ids.length > 1 ? `${ids.length} séances prévues` : "la séance prévue"}.` : "Séance détachée du calendrier.");
        });
        box.querySelector("[data-link-auto]")?.addEventListener("click", () => {
          done(api.del(`/api/calendrier/liens?seance=${encodeURIComponent(id)}`), "Séance rendue à l'appariement automatique.");
        });
      }));
    };

    const wire = () => {
      body.querySelectorAll("[data-nav]").forEach((b) => b.addEventListener("click", async () => {
        selected = stepDay(view, selected, Number(b.dataset.nav), today);
        remember();
        await load();
        draw();
      }));
      body.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", async () => {
        if (b.dataset.view === view) return;
        view = b.dataset.view;
        storeView(view);
        await load();
        draw();
      }));
      body.querySelectorAll("[data-month]").forEach((b) => b.addEventListener("click", async () => {
        view = "mois";
        storeView(view);
        const first = b.dataset.month;
        selected = today.slice(0, 7) === first.slice(0, 7) ? today : first;
        remember();
        await load();
        draw();
      }));
      body.querySelector("[data-today]")?.addEventListener("click", () => select(today, { focus: true }));
      const grid = body.querySelector(".agenda-grid, .agenda-year");
      grid.addEventListener("click", (e) => {
        const day = e.target.closest("[data-day]");
        if (day) select(day.dataset.day);
      });
      grid.addEventListener("keydown", (e) => {
        if (!e.target.closest("[data-day]")) return;
        const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
        if (!step) return;
        e.preventDefault();
        select(F.isoDate(F.addDays(F.parseDate(selected), step)), { focus: true });
      });
      wireDay();
    };

    await load();
    draw();
    // Fenêtre redimensionnée, tuile élargie : les cases se remplissent de nouveau
    let frame = 0;
    const observer = new ResizeObserver(() => { cancelAnimationFrame(frame); frame = requestAnimationFrame(fit); });
    observer.observe(body);
    keep?.({ dispose: () => { observer.disconnect(); cancelAnimationFrame(frame); } });
  },
};
