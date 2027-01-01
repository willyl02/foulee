// « Ma séance du jour », en haut de l'Accueil. Elle suit la journée : rien de prévu, une ligne et la prochaine séance ;
// avant, le conseil de la nuit, la séance, ses allures et le meilleur moment (poste, météo) ; après, le prévu face au
// fait et le ressenti (pour le coach).
import * as api from "./api.js";
import { renfoHtml, blocksHtml, blockSize, dayLabel, dur, km as kmText, myCoachHome, paceFor, RPE, sportIcon } from "./coach-ui.js";
import { alone, keyState, stepsHTML } from "./etapes.js";
import * as F from "./format.js";
import { sessionHTML, wireAnalysis } from "./fractions.js";
import { icon } from "./icons.js";
import { brandOf, myBrand } from "./marques.js";
import { km, pct, shape } from "./parcours-outils.js";
import { editButton } from "./renfo-seance.js";
import { sketchSVG } from "./sketch.js";
import { zoneTableHTML } from "./zone-table.js";

const LEVEL_ICON = { feu: "check", fait: "check", doucement: "gauge", repos: "moon" };  // pas de triangle : c'est un conseil
const LAST_HOUR = 21;      // la dernière heure de la météo du jour
const STILL = ["renfo", "souplesse"];  // le cœur n'y dit pas l'effort : le temps par zone reste replié

/** Où en est la journée : rien de prévu ni de fait, une séance encore à faire, ou tout est fait. */
export const momentOf = (d) => (d.prevues.some((p) => p.statut !== "fait") ? "avant" : d.faites.length || d.prevues.length ? "apres" : "rien");

/** « Prochaine séance : demain, Seuil 3 × 10 min (≈ 1 h 05). » ; ``view`` : la vue du calendrier, où ce jour s'ouvre. */
export function nextText(n, view) {
  if (!n) return "";
  const what = `${dayLabel(n.date)}, ${F.escape(n.titre)}`;
  const time = n.minutes ? dur(n.minutes * 60) : "", bare = (text) => text.replace(/\s/g, "");
  const said = bare(n.titre).includes(bare(time));  // « Sortie longue 1 h 20 » : son titre a déjà tout dit
  return `${n.type === "course" ? "Prochaine course" : "Prochaine séance"} : ${view ? `<a href="#/vue/${encodeURIComponent(view)}?jour=${encodeURIComponent(n.date)}">${what}</a>` : `<b>${what}</b>`}${said ? "" : ` (≈ ${time})`}.`;
}

/** Le prévu face au fait : [quoi, prévu, fait], seulement ce qui se compare. Les étapes, quand on les connaît, ont leur tableau
 *  (etapes.js) ; à défaut, toutes les fractions d'un bloc. */
export function face(a, plan, vma) {
  const pace = alone(a.etapes);
  if (!plan) return pace ? [pace] : [];
  const rows = [];
  if (plan.minutes && a.duree_s) rows.push(["Durée", `≈ ${dur(plan.minutes * 60)}`, dur(a.duree_s)]);
  if (plan.distance_m && a.distance_km) rows.push(["Distance", kmText(plan.distance_m), kmText(a.distance_km * 1000)]);
  const body = (plan.blocs || []).filter((b) => b.genre === "corps");
  if (a.efforts && body.length) {
    const done = body.every((b) => b.distance_m) ? kmText(a.efforts.distance_m) : dur(a.efforts.duree_s);
    rows.push([body.some((b) => b.repetitions > 1) || body.length > 1 ? "Fractions" : "Allure",
      `${body.map(blockSize).join(" + ")} à ${paceFor(vma, body[0].pct_vma)}`, `${done} à ${F.pace(a.efforts.vitesse)} /km`]);
  }
  return pace ? [...rows, pace] : rows;
}

/** Le temps d'une heure (codes météo de l'OMS) : une icône et un mot. */
function sky(h) {
  const c = h.code ?? 0;
  if (c >= 95) return ["storm", "Orage"];
  if (c >= 71 && c <= 77) return ["snow", "Neige"];
  if ((c >= 51 && c <= 67) || (c >= 80 && c <= 82)) return ["rain", "Pluie"];
  if (c === 45 || c === 48) return ["cloud", "Brouillard"];
  if (c >= 2) return ["cloud", "Nuageux"];
  return [h.jour ? "sun" : "moon", h.jour ? "Soleil" : "Nuit claire"];
}

function weatherHTML(w, slot, poste) {
  if (!w) return `<p class="hint">Météo indisponible (pas de sortie récente avec position, ou pas de réseau).</p>`;
  const from = slot ? Number(slot.debut.slice(0, 2)) : -1;
  const to = slot ? Number(slot.fin.slice(0, 2)) || 24 : -1;
  const work = (h) => {
    if (!poste?.debut || !poste?.fin) return false;
    const a = Number(poste.debut.slice(0, 2));
    const b = Number(poste.fin.slice(0, 2));
    return a < b ? h >= a && h < b : h >= a || h < b;
  };
  const hours = w.heures.filter((h) => h.heure >= Math.max(6, new Date().getHours()) && h.heure <= LAST_HOUR);  // les heures passées n'aident plus
  return `<div class="sj-hours" role="list">${hours.map((h) => {
    const [ico, label] = sky(h);
    const inSlot = h.heure >= from && h.heure < to;
    return `<div class="sj-hour${inSlot ? " slot" : ""}${work(h.heure) ? " work" : ""}${h.jour ? "" : " night"}" role="listitem" title="${F.escape(`${h.heure} h : ${label}, ${F.dec1(h.temp)} °C (ressenti ${F.dec1(h.ressentie)} °C), pluie ${h.pluie_pct ?? 0} %, vent ${F.int(h.vent)} km/h`)}">
      <span class="sj-h">${h.heure} h</span>${icon(ico)}<b>${F.int(h.temp)}°</b><small class="${(h.pluie_pct || 0) >= 50 ? "wet" : ""}">${h.pluie_pct ?? 0} %</small>
      ${work(h.heure) ? `<em>Travail</em>` : ""}</div>`;
  }).join("")}</div>
  <p class="sj-src">Prévisions <a href="${F.escape(w.lien)}" target="_blank" rel="noopener">${F.escape(w.source)}</a>, près de ta dernière sortie · pluie : probabilité</p>`;
}

/** Les parcours préparés la veille pour cette séance : on en choisit un d'un doigt. */
const readyHTML = (day, found) => (found ? `<div class="sj-prets"><b>${found.parcours.length > 1 ? `${found.parcours.length} parcours prêts` : "Un parcours prêt"}</b><div>${found.parcours.map((r, i) =>
  `<a href="#/parcours?${F.escape(new URLSearchParams({ pret: day, seance: found.cle, n: i }).toString())}">${shape(r.forme, 46)}<span><b>${km(r.distance_m)}</b>${F.isNum(r.dplus) ? `<small>${F.int(r.dplus)} m D+</small>` : ""}<small>${pct(r.chemin)} chemin</small></span></a>`).join("")}</div></div>` : "");

/** D'où vient une séance prévue (calendrier.plan) : « ton plan » n'est vrai que pour un plan fait dans Foulée. */
const FROM = { coach: "de ton coach", plan: "de ton plan", parcours: "ton parcours", atelier: "de l'Atelier", garmin: "de ton calendrier Garmin", coros: "de ton calendrier COROS", agenda: "de ton agenda" };
export const whence = (p) => (p.type === "course" ? "ta course" : FROM[p.origine] || "");

export function plannedCard(p, vma, day, watch = brandOf(p.origine)) {
  const race = p.type === "course";
  const goal = (race && p.objectif) || {};  // sa distance, le temps visé et l'allure à tenir : ce qu'on cherche le matin d'une course
  return `<article class="sj-plan${p.statut === "fait" ? " done" : ""}">
    <header><span class="co-ico">${race ? icon("flag") : sportIcon(p.sport)}</span><div><b>${F.escape(p.titre)}</b>
      <span>${[whence(p), p.heure ? `à ${p.heure}` : "", race && p.lieu ? p.lieu.slice(0, 60) : "",
        goal.distance_km ? `${F.dec1(goal.distance_km).replace(",0", "")} km` : "", goal.temps_cible ? `visé ${goal.temps_cible}` : "", goal.allure_cible || "", p.minutes ? `≈ ${F.duration(p.minutes * 60, { short: true })}` : ""].filter(Boolean).map(F.escape).join(" · ")}</span></div>
      ${p.statut === "fait" ? `<span class="sj-chip ok">${icon("check")}Faite</span>` : ""}</header>
    ${p.blocs?.length ? `<div class="sj-sk">${sketchSVG(p.blocs, { vma, height: 30, approx: p.esquisse_approchee })}</div>${p.esquisse_approchee ? `<p class="sj-desc">Profil deviné du nom de la séance : ton calendrier ne donne ni sa durée ni son contenu.</p>` : blocksHtml(p.blocs, vma)}`
      : p.renfo ? `${renfoHtml(p.renfo)}${p.renfo.consigne ? `<p class="co-consigne">« ${F.escape(p.renfo.consigne)} »</p>` : ""}${editButton(p)}` : p.description ? `<p class="sj-desc">${F.escape(p.description.slice(0, 400))}</p>` : ""}
    ${p.parcours ? `<a class="btn btn-small sj-parcours" href="#/parcours?id=${F.escape(p.parcours.id)}">${icon("map")}${p.sortie ? "Voir le parcours" : `Ton parcours : ${F.escape(p.parcours.nom)}`}</a>` : readyHTML(day, p.prets)}
    ${p.statut !== "fait" && !race && (p.coach_id || p.sur_montre) ? `<div class="inline-actions">${p.coach_id
      ? `<button class="btn btn-small btn-primary" type="button" data-watch="${p.coach_id}">${icon("watch")}Envoyer sur ma montre</button>
         ${watch.cle === "coros" ? "" : `<a class="btn btn-small btn-ghost" href="/api/coach/seances/${p.coach_id}.fit" download>${icon("download")}Fichier .fit</a>`}`
      : `<span class="sj-note">${icon("watch")}${watch.recue}</span>`}</div>` : ""}
  </article>`;
}

/** Le ressenti donné, en une ligne : « 7/10, difficile · « jambes lourdes » · envoyé à ton coach ». ``shared`` : son coach le voit
 *  d'office (« Mon partage »), sans rien envoyer. */
export const feelText = (feel, linked, shared = false) => [feel.rpe ? `${feel.rpe}/10, ${RPE[feel.rpe].toLowerCase()}` : "",
  feel.note ? `« ${feel.note.length > 60 ? `${feel.note.slice(0, 58).trim()}…` : feel.note} »` : "",
  !linked ? "" : shared ? "ton coach le voit" : !feel.envoye_le ? "pas encore envoyé à ton coach" : feel.a_renvoyer ? "changé depuis l'envoi à ton coach" : "envoyé à ton coach"]
  .filter(Boolean).join(" · ");

/** L'analyse fraction par fraction, ouverte une fois, le reste : on ne la redemande pas à chaque séance. */
const OPEN = "foulee-jour-analyse";
const wasOpen = () => { try { return localStorage.getItem(OPEN) === "1"; } catch (e) { return false; } };
const setOpen = (on) => { try { localStorage.setItem(OPEN, on ? "1" : "0"); } catch (e) { /* navigation privée */ } };

function doneCard(a, d, linked, wide, cle) {
  const plans = d.prevues.filter((p) => p.seance_id === a.id);  // reliée à la main, une sortie peut répondre à deux séances
  const feel = a.ressenti || {};
  const given = Boolean(feel.rpe || feel.note);  // déjà donné : une ligne suffit, l'Accueil respire
  const figures = [a.heure ? `à ${a.heure}` : "", a.distance_km ? `${F.dec1(a.distance_km)} km` : "", a.duree, a.allure, a.fc_moy ? `FC\u00a0${a.fc_moy}` : ""].filter(Boolean);
  const rows = plans.length > 1 ? [] : face(a, plans[0], d.vma);
  const steps = stepsHTML(a.etapes, { vma: d.vma, cle });
  return `<article class="sj-done${steps ? " has-steps" : ""}" data-done="${F.escape(a.id)}">
    <div class="sj-what">
      <header><span class="co-ico">${sportIcon(a.sport)}</span><div><b>${F.escape(a.nom || a.sport_label || "Séance")}</b>
        <span>${F.escape(figures.join(" · "))}</span></div>
        <button class="btn btn-small btn-ghost" type="button" data-open="${F.escape(a.id)}">${icon("activity")}Détail</button></header>
      ${plans.length ? `<p class="sj-vs">${icon("check")}<span>${plans.length > 1 ? "Prévues" : "Prévue"} : ${plans.map((p) => `<b>${F.escape(p.titre)}</b>`).join(" et ")}</span></p>` : ""}
      ${rows.length ? `<table class="sj-face"><thead><tr><td></td><th scope="col">Prévu</th><th scope="col">Fait</th></tr></thead>
        <tbody>${rows.map((r) => `<tr><th scope="row">${r[0]}</th><td>${F.escape(r[1])}</td><td>${F.escape(r[2])}</td></tr>`).join("")}</tbody></table>` : ""}
      ${a.parcours ? `<p class="sj-vs is-route">${icon("map")}<span>Sur ton parcours <a href="#/parcours?id=${F.escape(a.parcours.id)}">${F.escape(a.parcours.nom)}</a>, ${a.parcours.tours > 1 ? `${a.parcours.tours} tours` : `en ${F.chrono(a.parcours.secondes)}`}</span></p>` : ""}
    </div>
    ${steps ? `<div class="sj-steps">${steps}</div>` : ""}
    <details class="sj-feel"${given ? "" : " open"}><summary><span class="sj-label">Ton ressenti</span><span data-sum>${F.escape(feelText(feel, linked, d.partage_ressenti))}</span><span class="sj-edit">Modifier</span></summary>
      <div class="sj-rpe" role="radiogroup" aria-label="Ressenti de 1 (très facile) à 10 (maximal)">${[...Array(10)].map((_, i) => `<button type="button" role="radio" aria-checked="${feel.rpe === i + 1}" data-rpe="${i + 1}" title="${RPE[i + 1]}">${i + 1}</button>`).join("")}</div>
      <span class="sj-rpe-word" data-word>${feel.rpe ? RPE[feel.rpe] : "de 1 (très facile) à 10 (maximal)"}</span>
      <textarea rows="1" maxlength="500" data-note aria-label="Un mot sur la séance" placeholder="Un mot : jambes lourdes, bonnes sensations…">${F.escape(feel.note || "")}</textarea>
      <div class="sj-send">${linked && !d.partage_ressenti ? `<button class="btn btn-small" type="button" data-coach>${icon("chat")}${feel.envoye_le ? "Renvoyer à mon coach" : "Envoyer à mon coach"}</button>` : ""}
        ${linked && d.partage_ressenti ? `<span class="hint">Ton coach voit ta note et ton mot (<a href="${myCoachHome()}/partage">ton partage</a>).</span>` : ""}
        <span class="hint" data-saved>${given ? "Enregistré" : ""}</span></div>
    </details>
    ${a.zones_fc ? `<details class="sj-more sj-zones"${wide && !STILL.includes(a.sport) ? " open" : ""}><summary>${icon("heart")}Temps par zone FC</summary>${zoneTableHTML(a.zones_fc, "fc", { title: "Temps par zone FC" })}</details>` : ""}
    ${STILL.includes(a.sport) ? "" : `<details class="sj-more sj-laps" data-more${wide && wasOpen() ? " open" : ""}><summary>${icon("wave")}Analyse fraction par fraction</summary><div class="sj-analysis" data-analysis><p class="hint">Lecture des tours…</p></div></details>`}
  </article>`;
}

/** Le conseil du jour, en une phrase ; dessous, en petit, ``detail`` (HTML). */
function verdictHTML(c, detail = "") {
  return `<p class="sj-verdict ${c.niveau || ""}">${icon(LEVEL_ICON[c.niveau] || "info")}<span><b>${F.escape(c.titre)}</b> ${F.escape(c.texte)}${detail ? `<small>${detail}</small>` : ""}</span></p>`;
}

/** « Rien de prévu aujourd'hui » et la suite : la prochaine séance, ou d'où elle viendrait (un coach, un calendrier relié). */
export function quietText(d, boot, view) {
  if (d.prochaine) return `<b>Rien de prévu aujourd'hui.</b> ${nextText(d.prochaine, view)}`;
  const cal = boot.calendrier || {};
  const fed = cal.a_lien || cal.coros || cal.coach || boot.coach?.role === "eleve" || boot.coach?.double || boot.en_ligne?.fonctions?.calendrier === false;
  return fed ? "<b>Rien de prévu aujourd'hui</b>, ni dans les trois semaines qui viennent."
    : `<b>Rien de prévu aujourd'hui.</b> <a href="#/reglages?section=calendrier">Relie ton calendrier</a> : ta séance s'affichera ici.`;
}

/** Rien de prévu : une ligne, et la météo pour qui veut courir quand même. */
function quietHTML(d, ctx, weather) {
  return `<div class="sj-quiet"><p>${icon("calendar")}<span>${quietText(d, ctx.boot, ctx.viewWith("agenda"))}</span></p>
    ${weather ? `<button class="btn btn-small btn-ghost" type="button" data-when aria-expanded="false">${icon("sun")}Quand courir ?</button>` : ""}</div>
    ${weather ? `<section data-weather-box hidden><div data-weather><p class="hint">Lecture de la météo…</p></div></section>` : ""}`;
}

/** Avant la séance : le conseil, ce qui est prévu, et le meilleur moment. */
function beforeHTML(d, ctx, weather) {
  const c = d.conseil;
  // « Synchronise ta montre pour le verdict du jour » ne dit rien à qui n'en a pas reliée
  const watch = !ctx.boot.en_ligne || ctx.boot.en_ligne.montre || ctx.boot.en_ligne.garmin?.relie;
  const todo = d.prevues.filter((p) => p.statut !== "fait");
  return `${c.niveau || watch ? verdictHTML(c, c.niveau && !ctx.viewHas("forme") ? F.escape(d.forme?.resume || "") : "") : ""}
    <div class="sj-cols">
      <section class="sj-col"><h3>Prévu aujourd'hui</h3>${todo.map((p) => plannedCard(p, d.vma, d.date, myBrand(ctx.boot))).join("")}</section>
      ${weather ? `<section class="sj-col" data-weather-box><h3>Quand courir</h3><div data-weather><p class="hint">Lecture de la météo…</p></div></section>` : ""}
    </div>`;
}

/** La hauteur de la tuile suit son contenu ; la dernière est gardée, pour que l'Accueil ne saute pas à l'ouverture. */
const HEIGHT = "foulee-jour-hauteur";
function wireHeight(body) {
  const tile = body.closest(".tile");
  if (!tile) return () => {};
  const set = (rows) => { tile.style.gridRow = F.rowSpan(rows); tile.style.setProperty("--h", rows); };
  try { const last = Number(localStorage.getItem(HEIGHT)); if (last) set(last); } catch (e) { /* navigation privée */ }
  const fit = () => {
    const content = body.querySelector(".sj");
    if (!content || !tile.isConnected || matchMedia("(max-width: 900px)").matches) return;  // au téléphone : app.css
    const row = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--row")) || 140;
    const gap = parseFloat(getComputedStyle(tile.parentElement).rowGap) || 16;
    const rows = Math.max(0.6, F.rowsFor(body.offsetTop + content.scrollHeight + 16, row, gap));
    set(rows);
    try { localStorage.setItem(HEIGHT, String(rows)); } catch (e) { /* rien à retenir */ }
  };
  return () => new ResizeObserver(() => requestAnimationFrame(fit)).observe(body.querySelector(".sj"));
}

/** Le champ grandit avec le texte : une ligne suffit le plus souvent. */
function grow(area) {
  if (!area.offsetParent) return;  // ressenti replié : rien à mesurer
  area.style.height = "auto";
  area.style.height = `${area.scrollHeight + 2}px`;
}

export const jour = {
  title: () => "Ma séance du jour",
  async render(body, p, ctx) {
    const followHeight = wireHeight(body);
    const d = await ctx.get("/api/jour");
    const linked = ctx.boot.coach?.role === "eleve" || Boolean(ctx.boot.coach?.double);  // double casquette comprise
    const poste = d.poste;
    ctx.sub([poste?.nom && poste.actif ? `${poste.nom}${poste.debut ? ` ${poste.debut}–${poste.fin}` : ""}` : "", F.dateLong(d.date)].filter(Boolean).join(" · "));
    const moment = momentOf(d);
    const todo = d.prevues.filter((x) => x.statut !== "fait");
    const race = todo.some((x) => x.type === "course");  // son heure ne se choisit pas : la météo, sans créneau
    // pas de météo après la séance ni la nuit (trop tard pour choisir une heure), ni pour un renfo
    const weather = p.meteo !== false && moment !== "apres" && new Date().getHours() < LAST_HOUR
      && (!todo.length || todo.some((x) => !STILL.includes(x.sport)));
    const wide = !matchMedia("(max-width: 900px)").matches;
    const done = d.faites.map((a) => doneCard(a, d, linked, wide, keyState(ctx.boot))).join("");
    const seen = new Set(d.faites.map((a) => a.id));
    body.innerHTML = `<div class="sj is-${moment}">${moment === "rien" ? quietHTML(d, ctx, weather)
      : moment === "avant" ? `${beforeHTML(d, ctx, weather)}${done ? `<section class="sj-after"><h3>Déjà fait aujourd'hui</h3>${done}</section>` : ""}`
        : `${d.conseil.niveau === "fait" ? verdictHTML(d.conseil, nextText(d.prochaine, ctx.viewWith("agenda"))) : ""}${done}${
          d.prevues.filter((x) => !seen.has(x.seance_id)).map((x) => plannedCard(x, d.vma, d.date, myBrand(ctx.boot))).join("")}`}</div>`;
    body.classList.remove("scroll");
    followHeight();

    // météo et créneau, sans retarder le reste
    const readWeather = () => ctx.get("/api/jour/meteo").then((m) => {
      const box = body.querySelector("[data-weather]");
      if (!box) return;
      const slot = race ? null : m.creneau;
      const title = box.closest("[data-weather-box]").querySelector("h3");
      if (!slot && title) title.textContent = "La météo du jour";
      box.innerHTML = `${slot ? `<p class="sj-slot">${icon("clock")}<span><b>Ton créneau : ${F.escape(slot.debut.replace(":00", " h"))} – ${F.escape(slot.fin.replace(":00", " h"))}</b>${slot.raison ? ` · ${F.escape(slot.raison)}` : ""}</span></p>` : ""}${weatherHTML(m.meteo, slot, poste)}`;
      const strip = box.querySelector(".sj-hours");
      const best = strip?.querySelector(".slot");
      if (best) strip.scrollLeft = best.offsetLeft - strip.offsetLeft - 60;  // au téléphone, les heures défilent : celles du créneau d'abord
    }).catch(() => {
      const box = body.querySelector("[data-weather]");
      if (box) box.innerHTML = `<p class="hint">Météo indisponible pour l'instant.</p>`;
    });
    if (weather && moment === "avant") readWeather();
    body.querySelector("[data-when]")?.addEventListener("click", (e) => {
      const button = e.currentTarget;
      const box = body.querySelector("[data-weather-box]");
      box.hidden = !box.hidden;
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.dataset.read) { box.dataset.read = "1"; readWeather(); }
    });

    body.querySelectorAll("[data-watch]").forEach((btn) => btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        const res = await api.post(`/api/coach/seances/${btn.dataset.watch}/montre`, {});
        if (res.a_relier && res.adresse) {
          window.open(res.adresse, "_blank", "noopener");
          ctx.toast(`Relie ton ${brandOf(res).compte} dans la fenêtre ouverte, puis renvoie la séance.`);
        } else ctx.toast(`Séance envoyée : ${brandOf(res.envoi).geste}.`);
      } catch (err) { ctx.toast(err.message, { error: true }); }
      btn.disabled = false;
    }));

    body.querySelectorAll("[data-done]").forEach((card) => {
      const id = card.dataset.done;
      card.querySelector("[data-open]").addEventListener("click", () => ctx.openActivity(id));
      // l'analyse fraction par fraction de la séance faite, à la demande (elle prend de la place) : la même que sur sa page
      const more = card.querySelector("[data-more]");
      const analyse = async () => {
        more.dataset.loaded = "1";
        const box = card.querySelector("[data-analysis]");
        try {
          const a = await api.get(`/api/activities/${encodeURIComponent(id)}`);
          const curves = a.has_streams === 1 ? await api.get(`/api/activities/${encodeURIComponent(id)}/streams`, { max_points: 2500 }).catch(() => null) : null;
          const html = sessionHTML(a, curves);
          box.innerHTML = html || `<p class="hint">Pas de tours à découper pour cette séance.</p>`;
          if (html) wireAnalysis(box);
        } catch (e) { box.innerHTML = `<p class="hint">Analyse indisponible.</p>`; delete more.dataset.loaded; }
      };
      if (more?.open) analyse();
      more?.addEventListener("toggle", () => {
        if (wide) setOpen(more.open);
        if (more.open && !more.dataset.loaded) analyse();
      });
      const saved = card.querySelector("[data-saved]");
      const note = card.querySelector("[data-note]");
      let rpe = (d.faites.find((x) => x.id === id)?.ressenti || {}).rpe || null;
      const tell = (feel) => { card.querySelector("[data-sum]").textContent = feelText(feel, linked, d.partage_ressenti); };  // la ligne, une fois replié
      const save = async () => {
        try {
          tell((await api.put(`/api/jour/ressenti/${encodeURIComponent(id)}`, { rpe, note: note.value })).ressenti);
          saved.textContent = "Enregistré";
        } catch (err) { ctx.toast(err.message, { error: true }); }
      };
      card.querySelectorAll("[data-rpe]").forEach((b) => b.addEventListener("click", () => {
        rpe = Number(b.dataset.rpe);
        card.querySelectorAll("[data-rpe]").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
        card.querySelector("[data-word]").textContent = RPE[rpe];
        save();
      }));
      let timer = null;
      grow(note);
      card.querySelector(".sj-feel").addEventListener("toggle", () => grow(note));
      note.addEventListener("input", () => { grow(note); saved.textContent = ""; clearTimeout(timer); timer = setTimeout(save, 800); });
      card.querySelector("[data-coach]")?.addEventListener("click", async (e) => {
        const btn = e.currentTarget; // après un await, e.currentTarget ne vaut plus rien
        if (!rpe && !note.value.trim()) { ctx.toast("Donne d'abord une note de 1 à 10, ou écris un mot."); note.focus(); return; }
        btn.disabled = true;
        try {
          clearTimeout(timer);
          await save();
          await api.post(`/api/jour/ressenti/${encodeURIComponent(id)}/coach`, {});
          ctx.toast("Envoyé à ton coach, dans votre conversation.", d.partage_ressenti === false
            ? { lien: [`${myCoachHome()}/partage`, "Le partager à chaque séance ?"] } : {});
          btn.innerHTML = `${icon("chat")}Renvoyer à mon coach`;
          tell({ rpe, note: note.value.trim(), envoye_le: true });
          card.querySelector(".sj-feel").open = false;  // c'est fait : la carte se referme sur l'essentiel
        } catch (err) { ctx.toast(err.message, { error: true }); }
        btn.disabled = false;
      });
    });
  },
};
