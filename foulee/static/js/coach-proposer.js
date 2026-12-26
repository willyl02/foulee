// Proposer une séance (coach) : un déroulé en blocs, en % de VMA ou en zone de FC, envoyé à un ou plusieurs élèves.
// Chaque élève la reçoit dans son calendrier, avec ses allures à lui (calculées avec sa VMA).
// « Une séance par groupe » (mode=groupes, deux groupes de niveau ou plus) : une date, un onglet par groupe avec sa
// séance à lui, et un seul envoi ; chaque élève reçoit celle de son groupe.
// Renfo (?type=renfo) : la page de l'Atelier, pour les élèves (exercice par exercice, même bibliothèque que pour soi).
import * as api from "./api.js";
import { renderAtelier } from "./atelier.js";
import { levelRange } from "./coach-reglages.js";
import * as F from "./format.js";
import { icon, retour } from "./icons.js";
import { blockForm, clone, readBlock, showRest, SPORTS } from "./bloc-editor.js";
import { fleches, historique } from "./seance-historique.js";
import { chooser, naming, rename } from "./seance-nom.js";
import { boite, BRIQUES, ecouter } from "./seance-outils.js";
import { FAMILLES, liste, trouver } from "./seances-types.js";
import {
  avatar, blockIntensity, blockRest, blockSize, blocksHtml, dayStillAhead, fail, loading, paceFor, rdel, rget, rpost, rput, totalMinutes,
  vmaFor, watchSummary,
} from "./coach-ui.js";
import { ask } from "./fenetres.js";
import { keepFocus } from "./focus.js";
import { guard, release } from "./garde.js";

// Sous les onglets : une séance de course (en blocs) ou de renfo (exercice par exercice). Les élèves cochés, le
// groupe et la date suivent d'un choix à l'autre.
function kinds(active, params) {
  const keep = new URLSearchParams([...params].filter(([k]) => ["eleves", "groupe", "date"].includes(k)));
  const course = keep.toString();
  keep.set("type", "renfo");
  return `<nav class="segmented co-kinds" aria-label="Sorte de séance">
    <a href="#/coach/proposer${course ? `?${course}` : ""}" ${active === "course" ? 'aria-current="page"' : ""}>${icon("run")}Course et endurance</a>
    <a href="#/coach/proposer?${keep}" ${active === "renfo" ? 'aria-current="page"' : ""}>${icon("dumbbell")}Renfo</a></nav>`;
}

function sortStudents(group) {
  const students = [...group.eleves].sort((a, b) => (a.niveau ? 0 : 1) - (b.niveau ? 0 : 1)
    || (b.vma_kmh || 0) - (a.vma_kmh || 0) || a.nom.localeCompare(b.nom, "fr"));
  const levels = [];
  students.forEach((s) => { if (s.niveau && !levels.some((g) => g.id === s.niveau.id)) levels.push(s.niveau); });
  return { students, levels };
}

/** Une séance de renfo pour mes élèves (ou en modifier une déjà proposée : edit, la proposition). */
async function renderRenfo(ctx, edit = null) {
  const { page, params, toast } = ctx;
  const { students, levels } = sortStudents(await rget("groupe"));
  const watchers = students.filter((s) => s.montre?.relie && s.montre.coach_peut_envoyer);
  const chosen = new Set(edit ? [edit.eleve_id] : []);
  (params.get("eleves") || "").split(",").map(Number).filter((id) => students.some((s) => s.id === id)).forEach((id) => chosen.add(id));
  const groupParam = Number(params.get("groupe")) || null;
  if (groupParam) students.filter((s) => s.niveau?.id === groupParam).forEach((s) => chosen.add(s.id));
  if (!edit && students.length === 1) chosen.add(students[0].id);
  const back = edit ? retour(`#/coach/eleve/${edit.eleve_id}`, F.escape(students.find((s) => s.id === edit.eleve_id)?.nom || "Sa fiche")) : "";
  const top = `${ctx.head(`${back}<h1>${edit ? "Modifier une séance de renfo" : "Proposer une séance"}</h1>`,
    `<span>${edit ? "L'élève voit la nouvelle version dans son calendrier à sa prochaine synchro." : "Elle arrive dans le calendrier de chaque élève choisi, exercice par exercice avec les dessins."}</span>`,
    `<button class="btn btn-primary" type="button" data-pour-send>${icon("check")}<span data-send-label>Envoyer</span></button>`)}
    ${ctx.tabs("proposer")}${edit ? "" : kinds("renfo", params)}`;
  await renderAtelier(page, ctx.boot, { toast, params, pour: { top, students, levels, watchers, eleves: [...chosen], edit } });
}

export async function renderEditor(ctx) {
  const { page, params, toast } = ctx;
  if (params.get("type") === "renfo" && !params.get("modele")) { await renderRenfo(ctx); return; }
  const editId = /^\d+$/.test(params.get("id") || "") ? Number(params.get("id")) : null;
  const editStudent = /^\d+$/.test(params.get("eleve") || "") ? Number(params.get("eleve")) : null;
  const tplParam = params.get("modele") || "";
  // Bibliothèque : « Nouvelle séance type » (modele=nouveau) ou « Modifier » (modele=<id>&edition=1) : on édite le
  // modèle lui-même, sans élève ni envoi
  const tplMode = tplParam === "nouveau" ? "new" : /^\d+$/.test(tplParam) && params.get("edition") === "1" ? "edit" : null;
  const tplTitle = tplMode === "new" ? "Nouvelle séance type" : tplMode === "edit" ? "Modifier la séance type" : null;
  page.innerHTML = `${ctx.head(`<h1>${tplTitle || (editId ? "Modifier une séance" : "Proposer une séance")}</h1>`)}${ctx.tabs(tplMode ? "reglages" : "proposer")}<div class="co-page wide">${loading()}</div>`;
  const [group, saved] = await Promise.all([rget("groupe"), rget("modeles").then((r) => r.modeles).catch(() => [])]);
  // Groupés par niveau (s'il y en a), puis par VMA décroissante : on coche un groupe d'un clic
  const students = [...group.eleves].sort((a, b) => (a.niveau ? 0 : 1) - (b.niveau ? 0 : 1)
    || (b.vma_kmh || 0) - (a.vma_kmh || 0) || a.nom.localeCompare(b.nom, "fr"));
  const levelList = [];
  students.forEach((s) => { if (s.niveau && !levelList.some((g) => g.id === s.niveau.id)) levelList.push(s.niveau); });
  let templates = saved;
  const tomorrow = F.isoDate(F.addDays(new Date(), 1));
  const start = () => ({ titre: "", sport: "course", consigne: "", blocs: clone([BRIQUES.echauffement, BRIQUES.seuil, BRIQUES.calme]) });
  let state = { eleves: new Set(), date: /^\d{4}-\d{2}-\d{2}$/.test(params.get("date") || "") ? params.get("date") : tomorrow, ...start() };
  // Une séance par groupe : un onglet (et une séance) par groupe de niveau, tous ses élèves cochés au départ
  const multi = !editId && !tplMode && levelList.length >= 2 && params.get("mode") === "groupes";
  const low = (g) => (F.isNum(g.vma_min) ? g.vma_min : -1);
  const tabs = multi ? [...levelList].sort((a, b) => low(a) - low(b)).map((g) => ({ level: g, eleves: new Set(students.filter((s) => s.niveau?.id === g.id).map((s) => s.id)),
    date: state.date, ...start() })) : [];
  let cur = 0;
  if (multi) state = tabs[0];
  const loose = multi ? students.filter((s) => !s.niveau).length : 0;
  (params.get("eleves") || "").split(",").map(Number).filter((id) => students.some((s) => s.id === id)).forEach((id) => state.eleves.add(id));
  const groupParam = Number(params.get("groupe")) || null;
  if (groupParam) students.filter((s) => s.niveau?.id === groupParam).forEach((s) => state.eleves.add(s.id));
  const startTpl = /^\d+$/.test(tplParam) ? templates.find((t) => t.id === Number(tplParam)) : null;
  if (tplParam && /^\d+$/.test(tplParam) && !startTpl) {
    page.innerHTML = `${ctx.head(`<h1>${tplTitle || "Proposer une séance"}</h1>`)}${ctx.tabs("reglages")}<div class="co-page">${fail("Cette séance type n'existe plus.")}</div>`;
    return;
  }
  if (startTpl) Object.assign(state, { titre: startTpl.titre, sport: startTpl.sport || "course", blocs: clone(startTpl.blocs), consigne: startTpl.consigne || "" });
  // le nom suit la séance (seance-nom.js) ; les groupes d'un même envoi s'écrivent de la même façon
  const nom = naming(() => state, { onMode: (mode) => { tabs.forEach((t) => { if (t !== state) rename(t, mode); }); if (multi) drawTabs(); } });
  // « Annuler » et « Rétablir » : la séance, pas les élèves ni la date ; chaque groupe a son passé
  const past = historique({
    fil: () => state,
    lire: () => ({ titre: state.titre, titres: state.titres, mien: state.mien, sport: state.sport, consigne: state.consigne, blocs: state.blocs }),
    poser: (seance) => { Object.assign(state, { titres: undefined, mien: undefined }, seance); fill(); if (multi) drawTabs(); },
  });

  let editSent = false; // déjà sur sa montre : le relais la renvoie tout seul, modifiée
  const watchers = students.filter((s) => s.montre?.relie && s.montre.coach_peut_envoyer);
  if (editId && editStudent) {
    const fiche = await rget(`eleves/${editStudent}/fiche`);
    const p = fiche.propositions.find((x) => x.id === editId);
    if (!p) {
      page.innerHTML = `${ctx.head(`<h1>Modifier une séance</h1>`)}${ctx.tabs("proposer")}<div class="co-page">${fail("Cette séance proposée n'existe plus (ou elle est trop ancienne).")}</div>`;
      return;
    }
    if (p.renfo) { await renderRenfo(ctx, { ...p, eleve_id: editStudent }); return; }  // renfo : la page de l'Atelier
    Object.assign(state, { date: p.date, titre: p.titre, sport: p.sport, blocs: clone(p.blocs), consigne: p.consigne || "" });
    state.eleves = new Set([editStudent]);
    editSent = Boolean(p.montre);
  }
  if (!editId && !tplMode && students.length === 1) state.eleves.add(students[0].id);

  const pageTitle = tplTitle || (editId ? "Modifier une séance" : multi ? "Une séance par groupe" : "Proposer une séance");
  const sendButton = tplMode
    ? `<button class="btn btn-primary" type="button" data-save-model>${icon("check")}Enregistrer la séance type</button>`
    : `<button class="btn btn-primary" type="button" data-send>${icon("check")}<span data-send-label>Envoyer</span></button>`;
  const headActions = `${tplMode ? "" : `<button class="btn" type="button" data-save-tpl>${icon("layers")}Enregistrer comme modèle</button>`}${sendButton}`;
  const back = tplMode ? retour("#/coach/reglages", "Bibliothèque") : editId && editStudent ? retour(`#/coach/eleve/${editStudent}`, F.escape(students.find((s) => s.id === editStudent)?.nom || "Sa fiche")) : "";
  page.innerHTML = `${ctx.head(`${back}<h1>${pageTitle}</h1>`,
    `<span>${tplMode ? "Elle reste dans ta bibliothèque : tu la proposeras quand tu voudras, à un élève ou à tout un groupe." : editId ? "L'élève voit la nouvelle version dans son calendrier à sa prochaine synchro." : multi ? "Une séance par onglet, le même jour : chaque élève reçoit celle de son groupe, avec ses allures à lui." : "Elle arrive dans le calendrier de chaque élève choisi, avec ses allures à lui."}</span>`,
    headActions)}
    ${ctx.tabs(tplMode ? "reglages" : "proposer")}${tplMode || editId ? "" : kinds("course", params)}
    <div class="co-grid2 editor">
      <div class="co-page">
        ${tplMode ? "" : multi ? `<section class="coach-card"><h2>${icon("club")}Pour qui</h2>
          <div class="co-levels-pick co-group-tabs" role="tablist" aria-label="Séance de chaque groupe">${tabs.map((t, i) => `<button type="button" role="tab" class="lv-pick lv-${F.escape(t.level.couleur || "gris")}" data-tab="${i}" title="${F.escape(levelRange(t.level))}">${F.escape(t.level.nom)}<small data-tab-count="${i}"></small></button>`).join("")}</div>
          <p class="hint" style="margin:0 0 10px">Chaque onglet a sa séance : choisis un groupe, compose sa séance, puis passe au suivant. Décoche un élève pour ne rien lui envoyer.${loose ? ` ${loose} élève${loose > 1 ? "s" : ""} sans groupe ne recevr${loose > 1 ? "ont" : "a"} rien.` : ""}</p>
          <div class="co-pick" data-pick></div>
          <div class="inline-actions co-copy-from" style="margin:10px 0 0"><label class="field"><span>Repartir de la séance d'un autre groupe</span>
            <select data-copy-from><option value="">Choisir un groupe…</option></select></label></div>
          ${watchers.length ? `<label class="co-check"><input type="checkbox" data-to-watch checked><span>${icon("watch")} Envoyer aussi sur leur montre Garmin (élèves qui l'ont reliée)</span></label>` : ""}
          <p class="hint" style="margin:10px 0 0"><a href="#/coach/proposer">Une seule séance pour tous</a></p>
        </section>` : `<section class="coach-card"><h2>${icon("club")}Pour qui</h2>
          ${students.length ? `${!editId && levelList.length ? `<div class="co-levels-pick"><span>Cocher un groupe :</span>${levelList.map((g) => `<button type="button" class="lv-pick lv-${F.escape(g.couleur || "gris")}" data-level-pick="${g.id}" title="${F.escape(levelRange(g))}">${F.escape(g.nom)}<small>${students.filter((s) => s.niveau?.id === g.id).length}</small></button>`).join("")}</div>` : ""}
            <div class="co-pick" data-pick>${students.map((s) => `<label class="co-pickone${editId ? " locked" : ""}"><input type="checkbox" value="${s.id}" ${state.eleves.has(s.id) ? "checked" : ""} ${editId ? "disabled" : ""}>
            ${avatar(s.nom, { size: "sm" })}<span>${F.escape(s.nom)}${s.montre?.relie && s.montre.coach_peut_envoyer ? `<i class="co-watchmini" title="Montre Garmin reliée">${icon("watch")}</i>` : ""}<small>${s.vma_kmh ? `VMA ${F.dec1(s.vma_kmh)}${s.vma_source === "test" ? " (test)" : ""}` : "VMA inconnue"}${s.niveau ? ` · ${F.escape(s.niveau.nom)}` : ""}</small></span></label>`).join("")}</div>
            ${!editId && students.length > 1 ? `<div class="inline-actions" style="margin:8px 0 0"><button type="button" class="btn btn-ghost btn-small" data-all>Tout le groupe</button><button type="button" class="btn btn-ghost btn-small" data-none>Personne</button></div>` : ""}
            ${!editId && levelList.length >= 2 ? `<p class="hint" style="margin:10px 0 0">Une séance différente pour chaque groupe ? <a href="#/coach/proposer?mode=groupes&date=${state.date}">Une séance par groupe</a>, en un seul envoi.</p>` : ""}`
          : `<p class="co-empty">Ton groupe est vide : <a href="#/coach">invite un élève</a> d'abord.</p>`}
          ${watchers.length && !editSent ? `<label class="co-check"><input type="checkbox" data-to-watch checked><span>${icon("watch")} Envoyer aussi sur leur montre Garmin (élèves qui l'ont reliée : ${F.escape(watchers.map((w) => w.nom.split(" ")[0]).join(", "))})</span></label>` : ""}
          ${editSent ? `<p class="hint" style="margin:8px 0 0">${icon("watch")} Déjà sur sa montre : elle y sera remplacée par la version modifiée.</p>` : ""}
        </section>`}
        <section class="coach-card" data-seance><div class="at-edit-h"><h2>${icon("edit")}La séance</h2>${fleches()}</div>
          <div class="co-form3${tplMode ? " no-date" : ""}">
            <label class="field"${tplMode ? " hidden" : ""}><span>Date</span><input type="date" data-f="date" value="${state.date}"></label>
            <label class="field"><span>Sport</span><select data-f="sport">${SPORTS.map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select></label>
          </div>
          ${chooser("Titre")}
          <div data-boite></div>
          <p class="co-lbl">Déroulé</p><div class="co-bforms" data-blocks></div>
          <div class="inline-actions" style="margin:10px 0 4px"><button type="button" class="btn btn-ghost" data-ajouter>${icon("plus")}Ajouter un bloc</button><span class="muted" data-total></span></div>
          <label class="field"><span>Consigne (facultatif)</span><textarea data-f="consigne" rows="3" maxlength="1500" placeholder="Ce qui compte dans cette séance, en une ou deux phrases."></textarea></label>
        </section>
        <div class="inline-actions co-sendbar">${sendButton}</div>
      </div>
      <div class="co-page">
        <section class="coach-card"><h2>${icon("gauge")}${tplMode ? "Les allures, pour exemple" : "Les allures de chacun"}</h2><div data-paces></div></section>
        <section class="coach-card"><h2>${icon("eye")}Ce que l'élève verra</h2><div data-preview></div></section>
        ${tplMode ? "" : `<section class="coach-card"><h2>${icon("layers")}Partir d'un modèle</h2><div data-templates></div></section>`}
      </div>
    </div>`;

  const $ = (sel) => page.querySelector(sel);
  const blocksBox = $("[data-blocks]");
  const field = (k) => page.querySelector(`[data-f="${k}"]`);
  const fill = () => {
    field("date").value = state.date;
    field("sport").value = state.sport || "course";
    nom.adopt();
    field("consigne").value = state.consigne || "";
    drawBlocks();
  };
  const collect = () => {
    const old = state.blocs;
    state.blocs = [...blocksBox.querySelectorAll("[data-block]")].map((el, i) => readBlock(el, old[i]));
    state.date = field("date").value;
    state.sport = field("sport").value;
    nom.write();
    state.consigne = field("consigne").value.trim();
    tabs.forEach((t) => { t.date = state.date; });  // le même jour pour tous les groupes
  };
  // Les allures, comme l'élève et sa montre les auront : sa VMA à lui s'il la partage, sinon celle du test du club
  const chosen = () => (tplMode ? [{ id: 0, nom: "VMA 15 km/h (exemple)", vma_kmh: 15 }]
    : students.filter((s) => state.eleves.has(s.id)).map((s) => ({ ...s, vma_kmh: s.vma_partagee || s.vma_kmh })));

  // Mode « une séance par groupe » : les onglets, les élèves de l'onglet courant, « repartir de »
  const drawTabs = () => {
    page.querySelectorAll("[data-tab]").forEach((btn) => {
      const i = Number(btn.dataset.tab);
      btn.setAttribute("aria-selected", String(i === cur));
      const t = tabs[i];
      btn.querySelector("small").textContent = t.eleves.size ? `${t.eleves.size} · ${t.titre || "sans titre"}` : "rien à envoyer";
    });
    const copy = $("[data-copy-from]");
    if (copy) copy.innerHTML = `<option value="">Choisir un groupe…</option>${tabs.map((t, i) => (i === cur ? "" : `<option value="${i}">${F.escape(t.level.nom)} : ${F.escape(t.titre || "sans titre")}</option>`)).join("")}`;
  };
  const drawPick = () => {
    const box = $("[data-pick]");
    const members = students.filter((s) => s.niveau?.id === state.level.id);
    box.innerHTML = members.map((s) => `<label class="co-pickone"><input type="checkbox" value="${s.id}" ${state.eleves.has(s.id) ? "checked" : ""}>
      ${avatar(s.nom, { size: "sm" })}<span>${F.escape(s.nom)}${s.montre?.relie && s.montre.coach_peut_envoyer ? `<i class="co-watchmini" title="Montre Garmin reliée">${icon("watch")}</i>` : ""}<small>${s.vma_kmh ? `VMA ${F.dec1(s.vma_kmh)}${s.vma_source === "test" ? " (test)" : ""}` : "VMA inconnue"}</small></span></label>`).join("")
      || `<p class="co-empty">Personne dans ce groupe.</p>`;
    box.querySelectorAll("input").forEach((input) => input.addEventListener("change", () => {
      if (input.checked) state.eleves.add(Number(input.value)); else state.eleves.delete(Number(input.value));
      drawTabs();
      drawSide();
    }));
  };
  const showTab = (i) => {
    collect();
    cur = i;
    state = tabs[i];
    fill();
    drawPick();
    drawTabs();
  };

  const drawSide = () => {
    past.noter();
    const list = chosen();
    page.querySelectorAll("[data-level-pick]").forEach((btn) => {
      const members = students.filter((s) => s.niveau?.id === Number(btn.dataset.levelPick));
      btn.setAttribute("aria-pressed", String(members.length > 0 && members.every((s) => state.eleves.has(s.id))));
    });
    const sending = tabs.filter((t) => t.eleves.size);
    const total = sending.reduce((n, t) => n + t.eleves.size, 0);
    const label = editId ? "Enregistrer" : multi ? (sending.length ? `Envoyer ${sending.length} séance${sending.length > 1 ? "s" : ""} (${total} élève${total > 1 ? "s" : ""})` : "Envoyer") : list.length > 1 ? `Envoyer à ${list.length} élèves` : list.length ? `Envoyer à ${list[0].nom.split(" ")[0]}` : "Envoyer";
    page.querySelectorAll("[data-send-label]").forEach((el) => { el.textContent = label; });
    const onFoot = vmaFor(state.sport, true);
    const paced = state.blocs.map((b, i) => [b, i]).filter(([b]) => b.pct_vma);
    $("[data-paces]").innerHTML = !list.length ? `<p class="co-empty">Choisis au moins un élève.</p>`
      : !onFoot ? `<p class="co-empty">Pas d'allure au kilomètre pour ce sport : chacun voit les pourcentages.</p>`
      : !paced.length ? `<p class="co-empty">Aucun bloc en % de VMA : rien à calculer.</p>`
        : `<div class="co-table-wrap"><table class="co-paces"><thead><tr><th>Élève</th><th>VMA</th>${paced.map(([b]) => `<th>${F.escape(b.nom || "Bloc")}<small>${(b.repetitions || 1) > 1 ? `${b.repetitions} × ` : ""}${b.pct_vma} %</small></th>`).join("")}</tr></thead><tbody>
          ${list.map((s) => `<tr><td><b>${F.escape(s.nom)}</b></td><td>${s.vma_kmh ? F.dec1(s.vma_kmh) : "–"}</td>${paced.map(([b]) => `<td class="f">${s.vma_kmh ? paceFor(s.vma_kmh, b.pct_vma) : "–"}</td>`).join("")}</tr>`).join("")}
          </tbody></table></div>${list.some((s) => !s.vma_kmh) ? `<p class="hint" style="margin:8px 0 0">Sans VMA partagée, l'élève voit les pourcentages, sans allure.</p>` : ""}
          ${list.some((s) => s.vma_test && s.vma_partagee && Math.abs(s.vma_test - s.vma_partagee) >= 0.3) ? `<p class="hint" style="margin:8px 0 0">Allures calculées avec la VMA de l'élève, celle de son appli et de sa montre ; ton test du club sert à le classer dans un groupe.</p>` : ""}`;
    const first = list.find((s) => s.vma_kmh) || list[0];
    const vma = vmaFor(state.sport, first?.vma_kmh);
    const t = totalMinutes(state.blocs, vma);
    $("[data-total]").textContent = t.minutes ? `Durée totale : ${F.duration(t.minutes * 60, { short: true })}${t.km ? ` · environ ${F.dec1(t.km)} km${list.length > 1 && first ? ` (pour ${first.nom.split(" ")[0]})` : ""}` : ""}` : "";
    $("[data-preview]").innerHTML = `<div class="co-prevcard"><div class="co-prevhead"><b>${F.escape(state.titre || "Titre de la séance")}</b>
        <span>${F.escape(state.date && !tplMode ? F.dateLong(state.date) : "")}${first ? `${tplMode ? "" : " · "}pour ${F.escape(first.nom)}` : ""}</span></div>
      ${blocksHtml(state.blocs, vma)}${state.consigne ? `<p class="co-consigne">« ${F.escape(state.consigne)} »</p>` : ""}</div>`;
  };

  function drawBlocks() {
    nom.write();
    boite($("[data-boite]"), state.blocs);
    blocksBox.innerHTML = state.blocs.map((b, i) => blockForm(b, i, state.blocs.length)).join("");
    blocksBox.querySelectorAll("[data-block]").forEach((el) => {
      const i = Number(el.dataset.block);
      el.addEventListener("input", () => { showRest(el); collect(); drawSide(); });
      el.addEventListener("change", (e) => {
        collect();
        if (["effort", "genre", "unit", "restunit"].includes(e.target.dataset.k)) {
          if (e.target.dataset.k === "effort" && e.target.value === "vma" && !state.blocs[i].pct_vma) state.blocs[i].pct_vma = 70;
          keepFocus(blocksBox, drawBlocks);
        } else drawSide();
      });
      el.querySelector("[data-del]").addEventListener("click", () => { collect(); state.blocs.splice(i, 1); keepFocus(blocksBox, drawBlocks); });
      el.querySelector("[data-dup]").addEventListener("click", () => { collect(); state.blocs.splice(i + 1, 0, clone(state.blocs[i])); keepFocus(blocksBox, drawBlocks); });
      el.querySelectorAll("[data-move]").forEach((btn) => btn.addEventListener("click", () => {
        collect();
        const j = i + Number(btn.dataset.move);
        [state.blocs[i], state.blocs[j]] = [state.blocs[j], state.blocs[i]];
        keepFocus(blocksBox, drawBlocks);
      }));
    });
    drawSide();
  }

  // la séance telle qu'elle s'est ouverte (ou le modèle qu'on vient de charger) : au-delà, il y a du travail à perdre
  const shot = () => JSON.stringify((multi ? tabs : [state]).map((t) => [t.titre, t.sport, t.blocs, t.consigne]));
  let opened = "";
  const mark = () => { collect(); opened = shot(); };
  guard(() => {
    if (!blocksBox.isConnected) return null;
    collect();
    return shot() !== opened && { titre: tplMode ? "Quitter sans enregistrer la séance type ?" : "Quitter sans envoyer la séance ?", texte: "Ce que tu as composé sera perdu." };
  });

  let family = FAMILLES[0].cle;
  /** Une autre séance prend la place de celle qu'on compose : on demande si elle a changé. */
  const mayReplace = async () => { collect(); return shot() === opened || ask("Remplacer la séance en cours ? Tes changements ne sont pas gardés.", "Remplacer"); };
  const load = async (t, fresh = false) => {
    if (!(await mayReplace())) return;
    Object.assign(state, { titre: t.titre, titres: undefined, mien: undefined, sport: t.sport || "course", blocs: clone(t.blocs), consigne: t.consigne || "" });
    nom.adopt(fresh);
    fill();
    mark();
    if (multi) drawTabs();
    page.querySelector("[data-blocks]").scrollIntoView({ behavior: "smooth", block: "center" });
  };
  const drawTemplates = () => {
    if (!$("[data-templates]")) return;
    const row = (t, i) => `<div class="co-tpl"><span class="co-ico">${icon(t.sport === "renfo" ? "dumbbell" : "run")}</span>
      <div><b>${F.escape(t.titre)}</b><span>${F.escape(t.blocs.map((b) => [blockSize(b), blockIntensity(b), blockRest(b)].filter(Boolean).join(" ")).join(" · "))}</span></div>
      <span class="co-btools"><button type="button" class="btn btn-small btn-ghost" data-use="${i}">Utiliser</button>
      <button type="button" class="co-mini" data-drop-tpl="${t.id}" title="Supprimer ce modèle">${icon("trash")}</button></span></div>`;
    $("[data-templates]").innerHTML = `${templates.length ? `<p class="co-lbl">Mes modèles</p>${templates.map((t, i) => row(t, i)).join("")}` : `<p class="co-empty">Pas encore de modèle à toi : compose une séance, puis « Enregistrer comme modèle ».</p>`}
      <p class="co-lbl" style="margin-top:14px">Toutes faites</p><div class="at-box co-types"><p class="hint">Choisis-en une et ajuste-la ; « Enregistrer comme modèle » la garde pour une autre fois.</p>${liste({ famille: family, vma: chosen().find((s) => s.vma_kmh)?.vma_kmh })}</div>`;
    $("[data-templates]").querySelectorAll("[data-use]").forEach((btn) => btn.addEventListener("click", () => load(templates[Number(btn.dataset.use)])));
    $("[data-templates]").querySelectorAll("[data-example]").forEach((btn) => btn.addEventListener("click", () => load(trouver(btn.dataset.example), true)));
    $("[data-templates]").querySelectorAll("[data-famille]").forEach((btn) => btn.addEventListener("click", () => { family = btn.dataset.famille; drawTemplates(); $(`[data-famille="${family}"]`).focus(); }));
    $("[data-templates]").querySelectorAll("[data-drop-tpl]").forEach((btn) => btn.addEventListener("click", async () => {
      if (!(await ask("Supprimer ce modèle ?", "Supprimer"))) return;
      try { templates = (await rdel(`modeles/${btn.dataset.dropTpl}`)).modeles; drawTemplates(); } catch (err) { toast(err.message, { error: true }); }
    }));
  };

  page.querySelectorAll("[data-level-pick]").forEach((btn) => btn.addEventListener("click", () => {
    const members = students.filter((s) => s.niveau?.id === Number(btn.dataset.levelPick));
    const allIn = members.every((s) => state.eleves.has(s.id));
    members.forEach((s) => (allIn ? state.eleves.delete(s.id) : state.eleves.add(s.id)));
    page.querySelectorAll("[data-pick] input").forEach((box) => { box.checked = state.eleves.has(Number(box.value)); });
    drawSide();
  }));
  page.querySelectorAll("[data-pick] input").forEach((box) => box.addEventListener("change", () => {
    if (box.checked) state.eleves.add(Number(box.value)); else state.eleves.delete(Number(box.value));
    drawSide();
  }));
  const setAll = (on) => page.querySelectorAll("[data-pick] input").forEach((box) => { box.checked = on; if (on) state.eleves.add(Number(box.value)); else state.eleves.delete(Number(box.value)); });
  $("[data-all]")?.addEventListener("click", () => { setAll(true); drawSide(); });
  $("[data-none]")?.addEventListener("click", () => { setAll(false); drawSide(); });
  ["date", "sport", "consigne"].forEach((k) => field(k).addEventListener("input", () => { collect(); drawSide(); if (multi) drawTabs(); }));
  // une séance qu'on commence prend la façon d'écrire choisie la dernière fois ; un modèle, une séance envoyée, leur nom à eux
  if (!editId && !startTpl) (multi ? tabs : [state]).forEach((t) => { state = t; nom.adopt(true); });
  if (multi) state = tabs[cur];
  nom.adopt();
  nom.attach(page, () => { collect(); drawSide(); if (multi) drawTabs(); });
  past.attacher($("[data-seance]"));
  ecouter(page, { blocs: () => { collect(); return state.blocs; }, poser: (blocs) => { state.blocs = blocs; drawBlocks(); if (multi) drawTabs(); } });
  page.querySelectorAll("[data-tab]").forEach((btn) => btn.addEventListener("click", () => showTab(Number(btn.dataset.tab))));
  $("[data-copy-from]")?.addEventListener("change", (e) => {
    if (e.target.value === "") return;
    collect();
    const from = tabs[Number(e.target.value)];
    Object.assign(state, { titre: from.titre, titres: from.titres, mien: from.mien, sport: from.sport, blocs: clone(from.blocs), consigne: from.consigne });
    fill();
    drawTabs();
    toast(`Séance de « ${from.level.nom} » reprise : ajuste-la pour « ${state.level.nom} ».`);
  });

  page.querySelectorAll("[data-save-model]").forEach((btn) => btn.addEventListener("click", async () => {
    collect();
    if (!state.titre) { toast("Donne un titre à la séance type."); field("titre").focus(); return; }
    const body = { titre: state.titre, sport: state.sport, blocs: state.blocs, consigne: state.consigne };
    try {
      if (tplMode === "edit") await rput(`modeles/${startTpl.id}`, body);
      else {
        if (templates.some((t) => t.titre === state.titre) && !(await ask(`Remplacer « ${state.titre} » ? Tu as déjà une séance type de ce nom.`, "Remplacer"))) return;
        await rpost("modeles", body);
      }
      toast(`Séance type « ${state.titre} » enregistrée.`);
      release();
      location.hash = "#/coach/reglages";
    } catch (err) { toast(err.message, { error: true }); }
  }));

  $("[data-save-tpl]")?.addEventListener("click", async () => {
    collect();
    if (!state.titre) { toast("Donne d'abord un titre à la séance : ce sera le nom du modèle."); field("titre").focus(); return; }
    try {
      templates = (await rpost("modeles", { titre: state.titre, sport: state.sport, blocs: state.blocs, consigne: state.consigne })).modeles;
      drawTemplates();
      mark();
      toast(`Modèle « ${state.titre} » enregistré.`);
    } catch (err) { toast(err.message, { error: true }); }
  });

  const busy = (on) => page.querySelectorAll("[data-send]").forEach((btn) => { btn.disabled = on; });
  const sendGroups = async () => {
    collect();
    const sending = tabs.filter((t) => t.eleves.size);
    if (!sending.length) { toast("Aucun élève coché dans aucun groupe."); return; }
    const untitled = sending.find((t) => !t.titre);
    if (untitled) { showTab(tabs.indexOf(untitled)); toast(`Donne un titre à la séance de « ${untitled.level.nom} ».`); field("titre").focus(); return; }
    if (!(await dayStillAhead(state.date))) return;
    busy(true);
    const ids = [];
    const done = [];
    try {
      for (const t of sending) {
        const body = { eleves: [...t.eleves], date: t.date, titre: t.titre, sport: t.sport, blocs: t.blocs, consigne: t.consigne };
        ids.push(...((await rpost("propositions", body)).propositions || []).map((p) => p.id));
        done.push(`${t.level.nom} (${t.eleves.size})`);
      }
    } catch (err) {
      toast(done.length ? `Envoyées : ${done.join(", ")}. Puis : ${err.message}` : err.message, { error: true });
      busy(false);
      return;
    }
    let watched = "";
    if ($("[data-to-watch]")?.checked && sending.some((t) => watchers.some((w) => t.eleves.has(w.id)))) {
      try { watched = ` ${watchSummary(await api.post("/api/coach/montres", { propositions: ids }))}`; }
      catch (err) { watched = ` Montres : ${err.message}`; }
    }
    toast(`${done.length} séance${done.length > 1 ? "s" : ""} envoyée${done.length > 1 ? "s" : ""} : ${done.join(", ")}.${watched}`);
    release();
    location.hash = "#/coach";
  };

  const send = async () => {
    if (multi) { await sendGroups(); return; }
    collect();
    const list = chosen();
    if (!list.length) { toast("Choisis au moins un élève."); return; }
    if (!state.titre) { toast("Donne un titre à la séance."); field("titre").focus(); return; }
    if (!editId && !(await dayStillAhead(state.date))) return;
    busy(true);
    const body = { eleves: list.map((s) => s.id), date: state.date, titre: state.titre, sport: state.sport, blocs: state.blocs, consigne: state.consigne };
    try {
      let ids = [];
      if (editId) { await rput(`propositions/${editId}`, body); ids = [editId]; }
      else ids = ((await rpost("propositions", body)).propositions || []).map((p) => p.id);
      const names = list.map((s) => s.nom.split(" ")[0]);
      let watched = "";
      if ($("[data-to-watch]")?.checked && list.some((s) => watchers.some((w) => w.id === s.id))) {  // « chosen » rend des copies : on compare les numéros
        try { watched = ` ${watchSummary(await api.post("/api/coach/montres", { propositions: ids }))}`; }
        catch (err) { watched = ` Montres : ${err.message}`; }
      }
      toast((editId ? "Séance modifiée." : `Séance envoyée à ${names.length > 2 ? `${names.length} élèves` : names.join(" et ")} : elle arrive dans ${names.length > 1 ? "leur" : "son"} calendrier.`) + watched);
      release();
      location.hash = list.length === 1 ? `#/coach/eleve/${list[0].id}` : "#/coach";
    } catch (err) {
      toast(err.message, { error: true });
      busy(false);
    }
  };
  page.querySelectorAll("[data-send]").forEach((btn) => btn.addEventListener("click", send));

  fill();
  mark();
  if (multi) { drawPick(); drawTabs(); }
  drawTemplates();
}
