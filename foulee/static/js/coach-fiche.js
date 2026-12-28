// La fiche d'un élève (vue du coach) et la page d'une séance partagée, avec son fil (coach et élève).
import * as api from "./api.js";
import * as F from "./format.js";
import { analysisHTML, wireAnalysis } from "./fractions.js";
import { calendarCard, wireCalendar } from "./coach-cal.js";
import { levelChip } from "./coach-reglages.js";
import { pickPlan } from "./coach-groupe.js";
import { icon, retour } from "./icons.js";
import {
  avatar, blocksHtml, card, feeling, renfoHtml, dayLabel, dur, km, loading, mountThread, oneColumn, rdel, rget, sessionFigures, splitProposals,
  sportIcon, statusChip, traceSvg, vmaFor, watchLine, watchSummary, zoneProfilesHTML, myCoachHome, prepButton, rput,
} from "./coach-ui.js";
import { beam, headline, pairs } from "./tiles-renfo.js";
import { ask } from "./fenetres.js";

const DOW = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];

function shareSummary(accord) {
  if (!accord) return "rien encore : le choix n'est pas fait";
  const items = [accord.seances && "séances", accord.seances && accord.ressenti && "ressenti", accord.objectif && "objectif et VMA", accord.seances && accord.gps && (accord.masquer ? "tracés (départ et arrivée masqués)" : "tracés"),
    accord.sante && "sommeil et VFC", accord.poids && "poids", accord.zones && "zones cardio"].filter(Boolean);
  return items.length ? items.join(", ") : "rien";
}

function zonesCard(list, profil, accord, name, folded, coros) {
  if (!accord?.zones) return "";
  const title = `${icon("heart")}Zones cardio`;
  if (!list?.length) {
    return card(title, `<p class="co-empty">${F.escape(name)} partage ses zones, mais ${coros ? "COROS ne donne pas à Foulée celles de sa montre." : `Garmin ne les a pas données : il faut pour ça sa clé d'API Garmin (chez ${F.escape(name.split(" ")[0])} : Réglages → Connexions).`}</p>`, { folded });
  }
  return card(`${title} <span class="co-sub">réglages Garmin Connect</span>`, zoneProfilesHTML(list, { fcMax: profil?.fc_max }), { cls: "co-zones", folded });
}

function goalPace(goal) {
  const parts = String(goal?.temps_cible || "").split(":").map(Number);
  if (!goal?.distance_km || parts.some(Number.isNaN) || !parts.length) return null;
  const secs = parts.reduce((a, v) => a * 60 + v, 0);
  if (!secs) return null;
  const per = secs / goal.distance_km;
  return { pace: `${Math.floor(per / 60)}:${String(Math.round(per % 60)).padStart(2, "0")} /km`, kmh: goal.distance_km / (secs / 3600) };
}

function spark(values, { color = "var(--s1)" } = {}) {
  const pts = values.map((v, i) => [i, v]).filter((p) => F.isNum(p[1]));
  if (pts.length < 2) return "";
  const ys = pts.map((p) => p[1]);
  const [lo, hi] = [Math.min(...ys), Math.max(...ys)];
  const w = 120;
  const h = 30;
  const x = (i) => (i / Math.max(1, values.length - 1)) * (w - 4) + 2;
  const y = (v) => h - 3 - ((v - lo) / (hi - lo || 1)) * (h - 6);
  return `<svg class="co-spark" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("")}" style="stroke:${color}"/></svg>`;
}

function dayCell(day, sid) {
  const today = F.isoDate(new Date());
  const d = F.parseDate(day.date);
  const planned = day.prevu.map((p) => {
    const cls = p.source === "coach" ? "coach" : "";
    const state = p.statut === "fait" ? "done-plan" : p.statut === "manque" ? "miss" : "next";
    // la case est étroite : le reste est dans la légende, dessous
    const tags = [p.source === "coach" ? "par toi" : "", p.statut === "manque" ? "manquée" : ""].filter(Boolean).join(" · ");
    return `<div class="co-pl ${cls} ${state}" title="${F.escape(`${p.source === "coach" ? "Proposée par toi" : "De son calendrier"} : ${p.titre}`)}">
      ${p.statut === "fait" ? icon("check") : ""}${F.escape(p.titre)}${tags ? `<small>${tags}</small>` : ""}</div>`;
  }).join("");
  const done = day.fait.map((s) => `<a class="co-pl done" href="#/coach/eleve/${sid}/seance/${encodeURIComponent(s.cle)}">${F.escape(s.nom || s.sport_label || "Séance")}
      <small>${F.escape([km(s.distance_m), dur(s.duree_s)].filter(Boolean).join(" · "))}</small></a>`).join("");
  return `<div class="co-day${day.date === today ? " today" : ""}${day.date > today ? " future" : ""}"><h4>${DOW[(d.getDay() + 6) % 7]} ${d.getDate()}</h4>${done}${planned}</div>`;
}

function sessionRow(s, href) {
  return `<a class="co-sess" href="${href}"><span class="co-ico">${sportIcon(s.sport)}</span>
    <div><b>${F.escape(s.nom || s.sport_label || "Séance")}</b><div class="co-meta">${F.escape([dayLabel(s.date), sessionFigures(s)].filter(Boolean).join(" · "))}</div>
      ${feeling(s) ? `<div class="co-feel co-rpe" title="Son ressenti">${F.escape(feeling(s))}</div>` : ""}
      ${s.note ? `<div class="co-feel">« ${F.escape(s.note)} »</div>` : ""}</div>
    <span class="co-sess-tail">${s.trace ? `<span class="co-chip" title="Tracé GPS partagé">${icon("map")}</span>` : ""}${s.messages ? `<span class="co-chip">${icon("chat")}${s.messages}</span>` : ""}${icon("right")}</span></a>`;
}

/** Le renfo de l'élève : l'équilibre avant / arrière de ses 4 semaines, ce que tu peux lui dire, et sa tendance. */
function renfoCard(r, sid, accord, folded) {
  if (accord?.seances === false) return "";
  const title = `${icon("balance")}Renfo : avant / arrière`;
  if (!r) return card(title, `<p class="co-empty">Pas de renfo sur les 4 dernières semaines.</p>`, { folded });
  if (r.zone === "vide") {
    return card(title, `<p class="co-empty">${r.seances} séance${r.seances > 1 ? "s" : ""} de renfo, mais aucune série rangée devant ou derrière (échauffement, cardio, latéral ou exercice non précisé).</p>`, { folded });
  }
  const hint = r.conseil;
  const weeks = (r.semaines || []).map((w) => {
    const label = `S${F.isoWeek(F.parseDate(w.lundi)).week}`;
    return `<li class="co-rw${w.zone ? ` z-${w.zone}` : ""}" title="${F.escape(`Semaine du ${F.dateLong(w.lundi, { weekday: false })} : ${w.ratio_texte ? `${w.ratio_texte}, ${w.series} séries` : "pas de renfo"}`)}">
        <small>${label}</small><b>${F.escape(w.ratio_texte ? w.ratio_texte.replace("1 : ", "1:") : "–")}</b></li>`;
  }).join("");
  const draft = hint?.brouillon ? `#/coach/messages?fil=eleve-${sid}&brouillon=${encodeURIComponent(hint.brouillon)}` : null;
  return card(`${title} <span class="co-count">${r.seances} séance${r.seances > 1 ? "s" : ""}</span>`, `${headline(r, { compact: true })}${beam(r, { compact: true })}
      ${hint ? `<p class="co-renfo-hint z-${F.escape(r.zone)}">${F.escape(hint.texte)}</p>` : ""}
      ${weeks ? `<ol class="co-rweeks" aria-label="Semaine par semaine">${weeks}</ol>` : ""}
      ${r.paires?.length ? `<details class="co-rpairs"><summary>Paire par paire</summary>${pairs(r)}</details>` : ""}
      <div class="inline-actions" style="margin:10px 0 0">${draft ? `<a class="btn btn-small" href="${draft}">${icon("chat")}Lui en parler</a>` : ""}
        <span class="hint">Cible du coureur : 1:1 à 1:2 (séries devant : derrière).</span></div>`, { cls: "co-renfo-card", folded });
}

/** Son objectif en trois lignes (la course, sa date, ce qu'il vise), sa VMA, et le plan qui y mène. */
function goalCard(data, plan, sid) {
  const goal = data.objectif;
  const vma = data.profil?.vma_kmh;
  const suivi = data.suivi || {};
  const test = suivi.vma_test ? `${F.dec1(suivi.vma_test)} km/h${suivi.vma_test_le ? ` (${F.escape(F.dateLong(suivi.vma_test_le, { weekday: false }))})` : ""}` : "";
  const pace = goalPace(goal);
  const facts = goal ? [goal.distance_km ? `${F.dec1(goal.distance_km)} km` : "", goal.d_plus_m ? `${F.int(goal.d_plus_m)} m D+` : "",
    goal.temps_cible ? `visé ${goal.temps_cible}` : "", pace ? `${pace.pace}${vma ? ` (${Math.round((pace.kmh / vma) * 100)} % VMA)` : ""}` : ""].filter(Boolean) : [];
  const speeds = [vma ? `VMA <b>${F.dec1(vma)} km/h</b>` : "", test ? `test du club <b>${test}</b>` : ""].filter(Boolean).join(" · ");
  const level = suivi.niveau ? `Groupe de niveau : <b>${F.escape(suivi.niveau.nom)}</b>${suivi.niveau_force ? " (placé à la main)" : ""}. ` : data.niveaux?.length ? "Dans aucun de tes groupes. " : "";
  return card(`${icon("flag")}Objectif`, `${goal ? `<div class="co-goalhead">${goal.dans_jours != null ? `<div class="co-big">${goal.dans_jours >= 0 ? `J-${goal.dans_jours}` : "passé"}</div>` : ""}
      <div><b>${F.escape(goal.nom)}</b>${goal.date ? `<span>${F.escape(F.dateLong(goal.date, { year: true }))}</span>` : ""}${facts.length ? `<span>${F.escape(facts.join(" · "))}</span>` : ""}</div></div>`
      : `<p class="co-empty">${data.accord?.objectif === false ? "Il ne partage pas son objectif." : "Pas d'objectif partagé."}</p>`}
    ${speeds ? `<p class="co-speeds">${speeds}</p>` : ""}
    ${plan ? `<a class="co-plan-row" href="#/coach/plans?id=${plan.id}">${icon("chart")}<span><b>${F.escape(plan.titre)}</b><small>Son plan · ${plan.envoyees} semaine${plan.envoyees > 1 ? "s" : ""} envoyée${plan.envoyees > 1 ? "s" : ""} sur ${plan.total}${plan.par_eleve ? " · fait par l'élève" : ""}</small></span>${icon("right")}</a>`
      : goal ? `<a class="btn btn-small btn-ghost" style="margin-top:10px" href="#/coach/plans?eleve=${sid}">${icon("plus")}Lui faire un plan vers cet objectif</a>` : ""}
    <p class="hint" style="margin:8px 0 0">${level}<a href="#/coach/reglages">${data.niveaux?.length ? "Groupes et test VMA" : "Créer des groupes de niveau"}</a></p>
    ${otherGoals(data.objectifs)}`);
}

/** Une séance proposée, avec ce qu'on peut en faire. */
function proposalRow(p, sid, canWatch) {
  const open = p.statut !== "fait" && p.statut !== "manque";
  return `<div class="co-prop"><div><b>${F.escape(p.titre)}</b><span>${F.escape(dayLabel(p.date))}${p.sport_label ? ` · ${F.escape(p.sport_label)}` : ""}</span></div>
    ${statusChip(p.statut)}<span class="co-prop-tools">${p.montre ? `<i class="co-watchmark${p.montre.a_jour ? "" : " warn"}" title="${p.montre.a_jour ? `Sur sa montre (${p.montre.par === "coach" ? "envoyée par toi" : "envoyée par lui"}, ${F.escape(F.relative(p.montre.envoye_le))})` : F.escape(p.montre.erreur || "À renvoyer")}">${icon("watch")}</i>` : ""}
    ${p.seance ? `<a class="co-mini" href="#/coach/eleve/${sid}/seance/${encodeURIComponent(p.seance.cle)}" title="Voir la séance faite">${icon("right")}</a>` : ""}
    ${canWatch && open ? `<button type="button" class="co-mini" data-watch="${p.id}" title="${p.montre ? "La renvoyer sur sa montre" : "L'envoyer sur sa montre"}">${icon("watch")}</button>` : ""}
    <a class="co-mini" href="/api/coach/eleves/${sid}/seances/${p.id}.fit" download title="Le fichier pour sa montre (.fit), avec ses allures">${icon("download")}</a>
    <a class="co-mini" href="#/coach/proposer?id=${p.id}&eleve=${sid}" title="Modifier">${icon("edit")}</a>
    <button type="button" class="co-mini" data-drop="${p.id}" title="Supprimer">${icon("trash")}</button></span></div>`;
}

const RECENT = 6;  // séances reçues montrées d'emblée : quatre semaines entières faisaient deux écrans à faire défiler

function otherGoals(list) {
  if (!list?.length) return "";
  return `<div class="co-goals2"><h3>Aussi au programme</h3><ul>${list.map((g) => `<li><span class="co-g2-name"><b>${F.escape(g.nom)}</b>
      <small>${F.escape([F.dateShort(g.date), g.distance_km ? `${F.dec1(g.distance_km).replace(",0", "")} km` : "", g.d_plus_m ? `${F.int(g.d_plus_m)} m D+` : "", g.temps_cible ? `visé ${g.temps_cible}` : ""].filter(Boolean).join(" · "))}</small></span>
      <span class="co-chip blue">J-${g.dans_jours}</span></li>`).join("")}</ul></div>`;
}

export async function renderStudent(ctx, sid) {
  const { page, params, toast } = ctx;
  const semaine = /^\d{4}-\d{2}-\d{2}$/.test(params.get("semaine") || "") ? params.get("semaine") : null;
  page.innerHTML = `${ctx.head(`<h1>…</h1>`)}${ctx.tabs("eleves")}<div class="co-page wide">${loading()}</div>`;
  const [data, plans] = await Promise.all([rget(`eleves/${sid}/fiche`, semaine ? { semaine } : null), rget("plans").catch(() => ({ plans: [] }))]);
  const plan = pickPlan(plans.plans, sid);
  const e = data.eleve;
  const goal = data.objectif;
  const vma = data.profil?.vma_kmh;
  const canWatch = Boolean(data.montre?.disponible && data.montre.relie && data.montre.coach_peut_envoyer);
  const week = data.semaine;
  const monday = F.parseDate(week.lundi);
  const prev = F.isoDate(F.addDays(monday, -7));
  const next = F.isoDate(F.addDays(monday, 7));
  const thisMonday = F.isoDate(F.mondayOf(new Date()));
  const days = data.jours || [];
  const metric = (key) => days.map((d) => d[key] ?? null);
  const lastOf = (key) => [...days].reverse().find((d) => F.isNum(d[key]))?.[key];
  const health = [["sommeil_h", "Sommeil", (v) => `${F.dec1(v)} h`, "var(--sl-deep)"], ["vfc", "VFC de la nuit", (v) => `${F.int(v)} ms`, "var(--s3)"],
    ["fc_repos", "FC au repos", (v) => `${F.int(v)}`, "var(--s2)"], ["poids_kg", "Poids", (v) => `${F.dec1(v)} kg`, "var(--s4)"]]
    .filter(([key]) => days.some((d) => F.isNum(d[key])));
  const t = data.total_28j;
  const b = week.bilan;
  const narrow = oneColumn();
  const { ahead, behind } = splitProposals(data.propositions, F.isoDate(new Date()));
  const received = data.seances.map((s) => sessionRow(s, `#/coach/eleve/${sid}/seance/${encodeURIComponent(s.cle)}`));
  const hidden = received.length - RECENT;

  const calendrier = data.mois ? calendarCard("Son calendrier", "", data.mois, {
    vma, goals: [goal, ...(data.objectifs || [])].filter(Boolean), coachSide: true,
    sessionHref: (s) => `#/coach/eleve/${sid}/seance/${encodeURIComponent(s.cle)}`,
    fetchRange: (debut, fin) => api.get(`/api/coach/r/eleves/${sid}/calendrier`, { debut, fin }) }) : "";
  const semaineCard = `<section class="coach-card"><div class="co-card-head"><h2>${icon("calendar")}${semaine && week.lundi !== thisMonday ? `Semaine du ${F.escape(F.dateLong(week.lundi, { weekday: false }))}` : "Sa semaine"}${b.prevues ? ` : ${b.faites} faite${b.faites > 1 ? "s" : ""} sur ${b.prevues} prévue${b.prevues > 1 ? "s" : ""}` : b.seances ? ` : ${b.seances} séance${b.seances > 1 ? "s" : ""}` : ""}</h2>
      <div class="co-weeknav"><a class="btn btn-ghost btn-small" href="#/coach/eleve/${sid}?semaine=${prev}" title="Semaine précédente">${icon("left")}</a>
        ${week.lundi !== thisMonday ? `<a class="btn btn-ghost btn-small" href="#/coach/eleve/${sid}">Cette semaine</a>` : ""}
        <a class="btn btn-ghost btn-small" href="#/coach/eleve/${sid}?semaine=${next}" title="Semaine suivante">${icon("right")}</a></div></div>
      <div class="co-week">${week.jours.map((d) => dayCell(d, sid)).join("")}</div>
      <div class="co-legend"><span class="co-pl done">fait</span><span class="co-pl coach next">proposée par toi</span><span class="co-pl next">de son calendrier</span><span class="co-pl miss">manquée</span></div></section>`;
  const recues = card(`${icon("activity")}Séances reçues <span class="co-count">${received.length}</span>`, received.length
    ? `${received.slice(0, RECENT).join("")}${hidden > 0 ? `<div data-rest hidden>${received.slice(RECENT).join("")}</div>
      <button type="button" class="btn btn-small" style="margin-top:12px" data-more>${hidden > 1 ? `Voir les ${hidden} autres` : "Voir l'autre"}</button>` : ""}`
    : `<p class="co-empty">${data.accord?.seances === false ? `${F.escape(e.nom)} ne partage pas ses séances.` : data.accord ? "Rien de reçu sur les 4 dernières semaines." : `${F.escape(e.nom)} n'a pas encore choisi ce qu'il partage : rien n'est envoyé avant son accord.`}</p>`);
  const forme = health.length ? card(`${icon("heart")}Forme <span class="co-sub">4 dernières semaines</span>`, `<div class="co-health">${health.map(([key, label, fmt, color]) => `<div>
      <small>${label}</small><b>${fmt(lastOf(key))}</b>${spark(metric(key), { color })}</div>`).join("")}</div>`) : "";
  const prochaines = card(`${icon("layers")}Ses prochaines séances`, `<div data-props>${ahead.length ? ahead.map((p) => proposalRow(p, sid, canWatch)).join("") : `<p class="co-empty">Tu ne lui as rien proposé pour la suite.</p>`}</div>
      ${behind.length ? `<details class="co-past"><summary>Proposées avant, ou déjà faites (${behind.length})</summary>${behind.map((p) => proposalRow(p, sid, canWatch)).join("")}</details>` : ""}
      ${watchLine(data.montre, e.nom)}
      <div class="inline-actions" style="margin:10px 0 0"><a class="btn btn-small" href="#/coach/proposer?eleves=${sid}">${icon("plus")}Proposer une séance</a><a class="btn btn-small" href="#/coach/proposer?type=renfo&eleves=${sid}">${icon("dumbbell")}Proposer du renfo</a></div>`);
  const bilan = card(`${icon("gauge")}4 dernières semaines`, `<dl class="co-dl"><dt>Séances</dt><dd>${t.seances}${t.renfo ? ` (dont ${t.renfo} renfo)` : ""}</dd><dt>Distance</dt><dd>${t.distance_m ? km(t.distance_m) : "–"}</dd>
      <dt>Durée</dt><dd>${t.duree_s ? dur(t.duree_s) : "–"}</dd><dt>Charge</dt><dd>${t.charge ? F.int(t.charge) : "–"}</dd></dl>`, { folded: narrow });
  const objectif = goalCard(data, plan, sid);
  const renfo = renfoCard(data.renfo, sid, data.accord, narrow);
  const zones = zonesCard(data.zones_fc, data.profil, data.accord, e.nom, narrow, data.montre?.marque === "coros");
  // Ce qu'un coach regarde d'abord, puis ce qu'il ouvre au besoin. Sur téléphone, la fiche faisait huit écrans : les
  // séances d'il y a un mois avant l'objectif, et la forme tout en bas.
  const layout = narrow
    ? `<div class="co-page wide">${objectif}${forme}${semaineCard}${prochaines}${recues}${calendrier}${bilan}${renfo}${zones}</div>`
    : `<div class="co-grid2"><div class="co-page">${semaineCard}${recues}${bilan}${renfo}</div>
        <div class="co-page">${objectif}${forme}${prochaines}${zones}</div></div>${calendrier}`;

  page.innerHTML = `${ctx.head(`${retour("#/coach", "Mes élèves")}<h1 class="co-title">${avatar(e.nom, { size: "lg" })}${F.escape(e.nom)}${levelChip(data.suivi?.niveau)}</h1>`,
    `<span>Partage : ${F.escape(shareSummary(data.accord))}${data.partage_recu_le ? ` · données reçues ${F.escape(F.relative(data.partage_recu_le))}` : ""}</span>`,
    `${prepButton({ id: sid, nom: e.nom, prepa: data.suivi?.prepa }, { label: true })}${plan ? `<a class="btn" href="#/coach/plans?id=${plan.id}" title="${F.escape(plan.titre)}">${icon("chart")}Son plan</a>` : ""}<a class="btn" href="#/coach/messages?fil=eleve-${sid}">${icon("chat")}Message</a><a class="btn btn-primary" href="#/coach/proposer?eleves=${sid}">${icon("plus")}Proposer une séance</a>`)}
    ${ctx.tabs("eleves")}
    ${layout}`;

  wireCalendar(page);
  page.querySelector("[data-more]")?.addEventListener("click", (ev) => {
    page.querySelector("[data-rest]").hidden = false;
    ev.currentTarget.remove();
  });
  const strip = page.querySelector(".co-week");  // sur téléphone, la bande défile : aujourd'hui, pas lundi
  const now = strip?.querySelector(".today");
  if (now && strip.scrollWidth > strip.clientWidth) strip.scrollLeft = now.offsetLeft - strip.offsetLeft - now.offsetWidth;
  page.querySelector("[data-prep]").addEventListener("click", async (ev) => {
    const b = ev.currentTarget;
    const on = b.getAttribute("aria-pressed") !== "true";
    b.disabled = true;
    try {
      await rput(`eleves/${sid}/prepa`, { prepa: on });
      b.setAttribute("aria-pressed", String(on));
      b.classList.toggle("is-on", on);
      toast(on ? `${e.nom} est en prépa spécifique, en haut de « Mes élèves ».` : `${e.nom} est de retour avec les autres.`);
    } catch (err) { toast(err.message, { error: true }); }
    b.disabled = false;
  });
  page.querySelectorAll("[data-watch]").forEach((btn) => btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const res = await api.post("/api/coach/montres", { propositions: [Number(btn.dataset.watch)] });
      toast(watchSummary(res));
      renderStudent(ctx, sid);
    } catch (err) { toast(err.message, { error: true }); btn.disabled = false; }
  }));
  page.querySelectorAll("[data-drop]").forEach((btn) => btn.addEventListener("click", async () => {
    if (!(await ask("Supprimer cette séance proposée ? Elle disparaît aussi du calendrier de l'élève.", "Supprimer"))) return;
    try { await rdel(`propositions/${btn.dataset.drop}`); toast("Séance supprimée."); renderStudent(ctx, sid); }
    catch (err) { toast(err.message, { error: true }); }
  }));
}

function lapsTable(laps, running) {
  const speeds = laps.map((l) => l.vitesse_kmh || 0);
  const top = Math.max(...speeds, 1);
  const low = Math.min(...speeds.filter(Boolean), top);
  return `<div class="co-table-wrap"><table class="co-tbl co-laps"><thead><tr><th>#</th><th>Durée</th><th>Distance</th><th>${running ? "Allure" : "Vitesse"}</th><th class="co-bar-col"></th><th>FC</th><th>D+</th></tr></thead><tbody>
    ${laps.map((l, i) => `<tr class="${l.intensite === "rest" || l.intensite === "recovery" ? "rest" : ""}"><td>${i + 1}</td><td>${F.escape(F.chrono(l.duree_s))}</td><td>${F.escape(km(l.distance_m) || "–")}</td>
      <td><b>${F.escape(running ? l.allure || "–" : l.vitesse_kmh ? `${F.dec1(l.vitesse_kmh)} km/h` : "–")}</b></td>
      <td class="co-bar-col"><span class="co-lapbar" style="width:${l.vitesse_kmh ? Math.max(8, ((l.vitesse_kmh - low * 0.85) / (top - low * 0.85)) * 100) : 0}%"></span></td>
      <td>${l.fc_moy ? F.int(l.fc_moy) : "–"}</td><td>${l.denivele_m ? `${F.int(l.denivele_m)} m` : "–"}</td></tr>`).join("")}
    </tbody></table></div>`;
}

export async function renderSession(ctx, sid, key) {
  const { page, role, toast } = ctx;
  const coachSide = role === "coach";
  page.innerHTML = `${ctx.head(`<h1>…</h1>`)}${ctx.tabs(coachSide ? "eleves" : "coach")}<div class="co-page wide">${loading()}</div>`;
  const [data, who] = await Promise.all([
    rget(coachSide ? `eleves/${sid}/seances/${encodeURIComponent(key)}` : `moi/seances/${encodeURIComponent(key)}`),
    coachSide ? rget(`eleves/${sid}/fiche`).then((f) => f.eleve).catch(() => null) : Promise.resolve(null),
  ]);
  const s = data.seance;
  const running = ["course", "trail"].includes(s.sport);
  const stats = [
    ["Distance", km(s.distance_m)], ["Durée", dur(s.duree_s)], [running ? "Allure" : "Vitesse", running ? s.allure : s.vitesse_kmh ? `${F.dec1(s.vitesse_kmh)} km/h` : ""],
    ["FC moyenne", s.fc_moy ? F.int(s.fc_moy) : ""], ["FC max", s.fc_max ? F.int(s.fc_max) : ""], ["Dénivelé", s.denivele_m ? `${F.int(s.denivele_m)} m` : ""],
    ["Cadence", s.cadence ? F.int(s.cadence) : ""], ["Puissance", s.puissance ? `${F.int(s.puissance)} W` : ""],
    ["Effet aérobie", s.effet_aerobie ? F.dec1(s.effet_aerobie) : ""], ["Effet anaérobie", s.effet_anaerobie ? F.dec1(s.effet_anaerobie) : ""],
    ["Charge", s.charge ? F.int(s.charge) : ""], ["Calories", s.calories ? F.int(s.calories) : ""],
  ].filter(([, v]) => v);
  const prop = data.proposition;
  const name = who?.nom || "";
  const back = coachSide ? retour(`#/coach/eleve/${sid}`, F.escape(name || "Sa fiche")) : retour(myCoachHome(), "Mon coach");
  const when = s.debut ? F.whenActivity(s.debut) : F.dateLong(s.date, { year: true });
  const analysis = s.tours?.length > 1 ? analysisHTML(s.tours, s.courbe, { running }) : "";

  page.innerHTML = `${ctx.head(`${back}<h1 class="co-title"><span class="co-ico lg">${sportIcon(s.sport)}</span>${F.escape(s.nom || s.sport_label || "Séance")}</h1>`,
    `<span>${F.escape(when)}${s.sport_label ? ` · ${F.escape(s.sport_label.toLowerCase())}` : ""}${s.avantage ? ` · ${F.escape(s.avantage)}` : ""}</span>
     ${prop ? `<span class="co-chip blue">${icon("layers")}${coachSide ? "proposée par toi" : "proposée par ton coach"}</span>${statusChip(prop.statut)}` : data.prevue ? `<span class="co-chip">${icon("calendar")}prévue : ${F.escape(data.prevue.titre)}</span>` : ""}`,
    coachSide ? `<a class="btn" href="#/coach/messages?fil=eleve-${sid}">${icon("chat")}Conversation</a>` : "")}
    ${ctx.tabs(coachSide ? "eleves" : "coach")}
    ${analysis ? `<section class="coach-card co-analyse"><h2>${icon("wave")}Analyse fraction par fraction <span class="co-count">${s.tours.length}</span></h2>${analysis}</section>` : ""}
    <div class="co-grid2">
      <div class="co-page">
        <section class="coach-card"><div class="co-stats">${stats.map(([k, v]) => `<div><small>${k}</small><b>${F.escape(v)}</b></div>`).join("")}</div>
          ${feeling(s) ? `<p class="co-said">${icon(s.effort >= 8 ? "flame" : "heart")}<span><small>${coachSide ? "Son ressenti" : "Ton ressenti"}</small>${F.escape(feeling(s))}</span></p>` : ""}
          ${s.description ? `<blockquote class="co-quote">${F.escape(s.description)}</blockquote>` : ""}</section>
        ${prop ? `<section class="coach-card"><h2>${icon("layers")}Ce qui était proposé : ${F.escape(prop.titre)}</h2>${prop.renfo ? renfoHtml(prop.renfo) : blocksHtml(prop.blocs, vmaFor(prop.sport, data.vma_kmh))}
          ${prop.consigne ? `<p class="co-consigne">« ${F.escape(prop.consigne)} »</p>` : ""}</section>` : ""}
        ${s.tours?.length ? `<section class="coach-card"><h2>${icon("list")}Tours <span class="co-count">${s.tours.length}</span></h2>${lapsTable(s.tours, running)}</section>` : ""}
        ${s.renfo?.length ? `<section class="coach-card"><h2>${icon("dumbbell")}Renforcement</h2><div class="co-table-wrap"><table class="co-tbl"><thead><tr><th>Exercice</th><th>Séries</th><th>Répétitions</th><th>Charge</th><th>Chaîne</th></tr></thead><tbody>
          ${s.renfo.map((r) => `<tr><td><b>${F.escape(r.exercice)}</b></td><td>${r.series ?? "–"}</td><td>${r.reps ?? "–"}</td><td>${r.kg ? `${F.dec1(r.kg)} kg` : "–"}</td><td>${F.escape(r.chaine || "–")}</td></tr>`).join("")}
          </tbody></table></div></section>` : ""}
      </div>
      <div class="co-page">
        ${s.trace ? `<section class="coach-card"><h2>${icon("map")}Tracé</h2>${traceSvg(s.trace)}<p class="hint" style="margin:6px 0 0">Tracé simplifié, sans fond de carte. Si l'élève l'a choisi, le départ et l'arrivée sont masqués.</p></section>` : ""}
        <section class="coach-card"><h2>${icon("chat")}Fil de la séance</h2><div data-thread></div></section>
      </div>
    </div>`;

  wireAnalysis(page);
  mountThread(page.querySelector("[data-thread]"), {
    fil: data.fil, role, style: "comments", toast, onRead: () => ctx.poke(),
    placeholder: coachSide ? `Un mot à ${name || "l'élève"} sur cette séance…` : "Un mot à ton coach sur cette séance…",
    empty: coachSide ? "Pas encore de commentaire. Écris le premier : il le retrouvera dans ses messages, sous la séance." : "Pas encore de commentaire sur cette séance.",
  });
}

