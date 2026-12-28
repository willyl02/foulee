// « Plans » (coach) : un plan d'entraînement complet vers l'objectif d'un élève (5 km, 10 km, semi, marathon).
//   #/coach/plans            mes plans, et « Nouveau plan » (un élève)
//   #/coach/plans?eleve=<id> un nouveau plan pour cet élève (son objectif, sa VMA, son volume des 4 semaines)
//   #/coach/plans?id=<id>    un plan enregistré
// Les réglages à gauche (calendrier, volume, séances, intensités, cycles, affûtage, renfo), le plan à droite,
// recalculé à chaque réglage par le relais (plan_course) : le graphique du volume semaine par semaine (charge,
// décharge, affûtage, course) et le calendrier du plan. On l'envoie semaine par semaine dans le calendrier de l'élève.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon, retour } from "./icons.js";
import { avatar, blocksHtml, fail, loading, renfoHtml, rdel, rget, rpost, rput, watchSummary } from "./coach-ui.js";
import { ask } from "./fenetres.js";
import { guard } from "./garde.js";
import { brandOf } from "./marques.js";

const DISTANCES = [["5k", "5 km"], ["10k", "10 km"], ["semi", "Semi-marathon"], ["marathon", "Marathon"]];
const KM = { "5k": 5, "10k": 10, semi: 21.1, marathon: 42.195 };
const METHODS = [["polarise", "Polarisé 80/20"], ["pyramidal", "Pyramidal"], ["seuil", "Seuil (dominante)"]];
const DAYS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];
const PH_SHORT = { foncier: "Fonc.", developpement: "Dév.", specifique: "Spé.", affutage: "Aff.", course: "Course", recuperation: "Récup." };
const PH_INITIAL = { foncier: "F", developpement: "D", specifique: "S", affutage: "A", course: "C", recuperation: "R" };
const TYPE_ICON = { qualite: "bolt", sortie_longue: "map", endurance: "run", renfo: "dumbbell", course: "flag" };
const TYPE_NAME = { qualite: "Qualité", sortie_longue: "Sortie longue", endurance: "Endurance", renfo: "Renfo", course: "Course" };
const nearest = (km) => (km && km <= 60 ? Object.entries(KM).reduce((a, b) => (Math.abs(b[1] - km) < Math.abs(a[1] - km) ? b : a))[0] : null);

// La valeur d'un curseur, à côté de lui. L'unité se garde à part : relue dans le texte affiché, elle revenait avec
// l'ancien chiffre (« 80 80 % »), les espaces y étant devenus insécables (typographie.js).
const sayRange = (input, v = input.value) => { const out = input.nextElementSibling; out.textContent = `${v} ${out.dataset.unit}`; };

export async function renderPlans(ctx) {
  const { params } = ctx;
  if (params.get("id") || params.get("eleve")) return renderCoachPlan(ctx);
  const { page } = ctx;
  page.innerHTML = `${ctx.head("<h1>Plans d'entraînement</h1>", "<span>Un plan complet vers l'objectif d'un élève, semaine par semaine.</span>")}${ctx.tabs("plans")}${loading()}`;
  const [{ plans }, group] = await Promise.all([rget("plans"), rget("groupe")]);
  const students = [...group.eleves].sort((a, b) => a.nom.localeCompare(b.nom, "fr"));
  page.innerHTML = `${ctx.head("<h1>Plans d'entraînement</h1>", "<span>Un plan complet vers l'objectif d'un élève, semaine par semaine.</span>")}${ctx.tabs("plans")}
    <div class="co-grid2 pl-home">
      <section class="coach-card"><h2>${icon("flag")}Les plans de mes élèves</h2>
        ${plans.length ? planList(plans, "#/coach/plans", true) : `<p class="co-empty">Pas encore de plan. Choisis un élève qui a un objectif (une course notée dans Foulée) : le plan part de là.</p>`}
      </section>
      <section class="coach-card"><h2>${icon("plus")}Nouveau plan</h2>
        ${students.length ? `<div class="pl-kids">${students.map((s) => `<a class="pl-kid" href="#/coach/plans?eleve=${s.id}">${avatar(s.nom, { size: "sm" })}<span><b>${F.escape(s.nom)}</b><small>${s.objectif ? F.escape(s.objectif.nom) : "pas d'objectif partagé"}</small></span></a>`).join("")}</div>`
          : `<p class="co-empty">Ton groupe est vide : <a href="#/coach">invite un élève</a> d'abord.</p>`}
        <p class="hint">Le plan suit l'objectif de l'élève (sa course : distance, date, temps visé). Sans objectif, on reste sur des séances proposées une par une. Les plans que tes élèves se font eux-mêmes sont là aussi (« fait par l'élève ») : tu peux les ajuster.</p>
      </section>
    </div>`;
}

function planList(plans, base, coachView) {
  return `<div class="pl-list">${plans.map((p) => `<a class="pl-item" href="${base}?id=${p.id}">
    ${avatar(p.eleve_nom || "?", { size: "sm" })}<span><b>${F.escape(p.titre)}</b>${p.par_eleve && coachView ? `<em class="pl-by">fait par l'élève</em>` : !p.par_eleve && !coachView ? `<em class="pl-by">fait par ton coach</em>` : ""}
    <small>${coachView ? `${F.escape(p.eleve_nom || "Élève parti")} · ` : ""}course le ${F.escape(F.dateIn(p.date_course, { year: true }))} · ${p.total} semaines · pic ${F.dec1(p.resume.pic_km)} km</small></span>
    <span class="pl-sent" title="Semaines envoyées dans le calendrier">${p.envoyees}/${p.total}</span></a>`).join("")}</div>`;
}

// Le coureur (élève ou compte sans coach) : #/plans, menu de gauche. Ses plans à lui, et ceux de son coach (à lire).
//   #/plans            mes plans, « Nouveau plan » (vers mon objectif)
//   #/plans?nouveau=1  un nouveau plan ; #/plans?id=<id> un plan enregistré
export async function renderMyPlans(page, boot, { toast, params = new URLSearchParams() }) {
  // la même tête que les pages coach (coach.js)
  const topped = (title, sub = "", actions = "") => `<header class="head co-head"><div>${title}${sub ? `<div class="head-sub">${sub}</div>` : ""}</div>${actions ? `<div class="head-tools">${actions}</div>` : ""}</header>`;
  const head = (title, sub, actions) => topped(`<h1>${title}</h1>`, sub, actions);
  const ctx = { page, params, toast, head: topped, tabs: () => "" };
  page.innerHTML = `${head("Mes plans", "Chargement…")}${loading()}`;
  let me;
  try {
    me = await api.get("/api/plans/moi", null, { fresh: true });
  } catch (err) {
    page.innerHTML = `${head("Mes plans")}${fail(err.message)}`;
    return;
  }
  if (!me.relie) {
    page.innerHTML = `${head("Mes plans", "Un plan d'entraînement vers ta course, semaine par semaine.")}
      <section class="coach-card"><p>Les plans passent par le relais du club : relie ce profil (Réglages → Coach et élèves), avec ou sans coach.</p></section>`;
    return;
  }
  if (params.get("id") || params.get("nouveau")) return renderPlan(ctx, { mode: "moi", me });
  const { plans } = await rget("plans", { moi: 1 });  // les miens seulement (un coach a aussi ceux de ses élèves)
  const goal = me.objectif || me.objectifs?.[0] || null;
  page.innerHTML = `${head("Mes plans", "Un plan d'entraînement complet vers ta course, semaine par semaine.")}
    <div class="co-grid2 pl-home">
      <section class="coach-card"><h2>${icon("flag")}Mes plans</h2>
        ${plans.length ? planList(plans, "#/plans", false) : `<p class="co-empty">Pas encore de plan.</p>`}</section>
      <section class="coach-card"><h2>${icon("plus")}Nouveau plan</h2>
        ${goal ? `<p>Vers ton objectif : <b>${F.escape(goal.nom)}</b>${goal.date ? `, le ${F.escape(F.dateIn(goal.date, { year: true }))}` : ""}.</p>
          <a class="btn btn-primary" href="#/plans?nouveau=1">${icon("plus")}Faire mon plan</a>`
          : `<p>Le plan part de ton objectif : une course (distance, date, temps visé). Note-la d'abord dans <a href="#/objectifs">Objectifs</a>.</p>`}
        ${me.role === "eleve" ? `<p class="hint">Ton coach voit tes plans et peut les ajuster ; ceux qu'il te fait arrivent ici aussi.</p>`
          : me.role === "coach" ? `<p class="hint">Tes plans à toi, pour ta propre course : tes élèves ne les voient pas. Les plans de tes élèves sont dans <a href="#/coach/plans">Mes élèves → Plans</a>.</p>` : ""}
      </section>
    </div>`;
}

async function renderCoachPlan(ctx) {
  return renderPlan(ctx, { mode: "coach" });
}

async function renderPlan(ctx, who) {
  const { page, params, toast } = ctx;
  const coachMode = who.mode === "coach";
  const home = coachMode ? "#/coach/plans" : "#/plans";
  const head = (title, sub, actions = "") => `${ctx.head(`${retour(home, coachMode ? "Tous les plans" : "Mes plans")}<h1 data-keep>${title}</h1>`, `<span>${sub}</span>`, actions)}${ctx.tabs("plans")}`;
  page.innerHTML = `${head("Plan d'entraînement", "Chargement…")}${loading()}`;
  let saved = params.get("id") ? (await rget(`plans/${Number(params.get("id"))}`)).plan : null;
  // d'où part le plan : la fiche de l'élève (coach), ou mes propres données (coureur)
  let runner, goal, vma, recentKm, student = null, noGoalText, goals = [];
  if (coachMode) {
    const studentId = saved ? saved.eleve_id : Number(params.get("eleve"));
    const [fiche, group] = await Promise.all([rget(`eleves/${studentId}/fiche`), rget("groupe")]);
    student = group.eleves.find((s) => s.id === studentId);
    runner = { id: studentId, nom: fiche.eleve.nom };
    goal = fiche.objectif || fiche.objectifs?.[0] || null;
    goals = [fiche.objectif, ...(fiche.objectifs || [])].filter(Boolean);
    vma = fiche.suivi?.vma_kmh || fiche.profil?.vma_kmh || null;
    // la course à pied seulement (le vélo ou la marche ne comptent pas dans le volume du plan)
    const runKm = (fiche.seances || []).filter((x) => ["course", "trail", "tapis"].includes(x.sport)).reduce((t, x) => t + (x.distance_m || 0), 0) / 1000;
    recentKm = runKm ? Math.round(runKm / 4) : null;
    noGoalText = `<p>${F.escape(runner.nom)} n'a pas d'objectif ${fiche.accord?.objectif === false ? "partagé avec toi" : "noté dans Foulée"} : le plan part d'une course (distance, date, temps visé).
      En attendant, propose-lui ses séances une par une.</p>
      <div class="inline-actions"><a class="btn" href="#/coach/proposer?eleves=${studentId}">${icon("plus")}Proposer une séance</a>
      <a class="btn btn-ghost" href="#/coach/messages?fil=eleve-${studentId}">${icon("chat")}Lui écrire</a></div>`;
  } else {
    runner = { id: null, nom: "toi" };
    goal = who.me.objectif || who.me.objectifs?.[0] || null;
    goals = [who.me.objectif, ...(who.me.objectifs || [])].filter(Boolean);
    vma = who.me.vma_kmh;
    recentKm = who.me.km_4s;
    noGoalText = `<p>Le plan part de ton objectif : une course (distance, date, temps visé). Note-la d'abord dans <a href="#/objectifs">Objectifs</a>.</p>`;
  }
  if (!saved && !goal) {
    page.innerHTML = `${head("Nouveau plan", coachMode ? F.escape(runner.nom) : "")}
      <section class="coach-card"><h2>${icon("flag")}Pas d'objectif</h2>${noGoalText}</section>`;
    return;
  }
  // un plan que je ne peux que lire : celui de mon coach (côté coureur)
  const readOnly = saved ? !saved.modifiable : false;
  const by = saved ? (coachMode && saved.par_eleve ? `<em class="pl-by">fait par l'élève</em>` : !coachMode && !saved.par_eleve ? `<em class="pl-by">fait par ton coach</em>` : "") : "";
  // les réglages : ceux du plan enregistré, sinon l'objectif ; le relais complète le reste
  const P = saved ? { ...saved.parametres } : {
    distance: nearest(goal.distance_km) || "10k", date_course: goal.date, temps_cible: goal.temps_cible || "",
    vma_kmh: vma, volume_depart_km: recentKm || undefined, seances: 4,
    renfo: { inclus: false, seances: 1, mode: "seances", duree_min: 20, materiel: "poids", niveau: "intermediaire" },
  };
  let title = saved?.titre || (goal ? `${goal.nom}` : "");
  let current = saved;  // le dernier plan calculé
  let unsaved = false;  // changé depuis le dernier enregistrement
  if (!readOnly) guard(() => unsaved && form.isConnected && { titre: "Quitter ce plan sans l'enregistrer ?", texte: saved ? "Tes derniers changements seront perdus." : "Il n'est pas encore enregistré : il sera perdu." });
  let timer = 0;
  const wrongDistance = goal && goal.distance_km && !nearest(goal.distance_km);
  const first = coachMode ? runner.nom.split(" ")[0] : "";
  const subtitle = `${coachMode ? F.escape(runner.nom) : "Mon plan"}${by}${goal ? ` · objectif : ${F.escape(goal.nom)}${goal.date ? `, le ${F.escape(F.dateIn(goal.date, { year: true }))}` : ""}` : ""}`;

  page.innerHTML = `${head(saved ? "Plan d'entraînement" : "Nouveau plan", subtitle,
    readOnly ? "" : `${saved ? `<button class="btn btn-ghost" type="button" data-drop>${icon("trash")}Supprimer</button>` : ""}<button class="btn btn-primary" type="button" data-save>${icon("check")}${saved ? "Enregistrer" : "Enregistrer le plan"}</button>`)}
    ${readOnly ? `<p class="computed">${icon("info")}<span>Ton coach a fait ce plan : il le règle et t'envoie ses semaines. Pour un changement, écris-lui.</span></p>` : ""}
    <div class="pl-stack">
      <form class="coach-card pl-form" data-form autocomplete="off"></form>
      <div class="pl-out"><div data-out>${loading("Calcul du plan…")}</div></div>
    </div>`;
  const form = page.querySelector("[data-form]");
  const out = page.querySelector("[data-out]");

  const sel = (name, options, value) => `<select name="${name}">${options.map(([k, l]) => `<option value="${k}" ${String(value) === String(k) ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  const num = (name, value, min, max, step = 1, unit = "") => `<span class="pl-num"><input type="number" name="${name}" value="${value ?? ""}" min="${min}" max="${max}" step="${step}" inputmode="decimal">${unit ? `<i>${unit}</i>` : ""}</span>`;
  // les réglages en cinq onglets, sur un seul niveau ; chacun résume ses réglages sous son nom, pour voir le plan
  // d'un coup d'œil sans rien ouvrir. Un plan enregistré s'ouvre replié (le graphique d'abord), un nouveau sur
  // l'objectif ; un clic sur l'onglet ouvert le replie.
  const TABS = [["objectif", "flag", "Objectif"], ["courses", "trophy", "Courses"], ["semaine", "calendar", "Semaine type"], ["volume", "chart", "Volume et cycles"],
    ["seances", "run", "Séances"], ["renfo", "dumbbell", "Renfo et récup"]];
  let tab = saved ? null : "objectif";
  function showTab(id) {
    tab = id;
    form.querySelectorAll("[data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === id)));
    form.querySelectorAll("[data-panel]").forEach((pn) => { pn.hidden = pn.dataset.panel !== id; });
    form.querySelector(".pl-panels").hidden = !id;
    const fold = form.querySelector("[data-fold]");
    fold.classList.toggle("pl-open", Boolean(id));
    fold.title = id ? "Replier les réglages" : "Déplier les réglages";
  }
  function summarize() {
    const p = readOnly ? P : read();
    const fd = new FormData(form);
    const pressed = (seg) => form.querySelector(`[data-seg="${seg}"] [aria-pressed="true"]`)?.dataset.val;
    const dist = (DISTANCES.find(([k]) => k === p.distance) || [, "—"])[1];
    const days = (p.jours?.length ? p.jours : current?.parametres?.jours || []).map((d) => DAYS[d].toLowerCase()).join(" ");
    const method = (METHODS.find(([k]) => k === (p.methode || "polarise")) || [, ""])[1].replace(/ 80\/20/, "");
    const cp = current?.parametres || {};
    const put = (id, text) => { const el = form.querySelector(`[data-sum="${id}"]`); if (el) el.textContent = text; };
    put("objectif", [dist, p.date_course ? F.dateShort(p.date_course) : null, p.temps_cible || null, p.vma_kmh ? `VMA ${F.dec1(p.vma_kmh)}` : null].filter(Boolean).join(" · "));
    put("semaine", [`${pressed("seances") || p.seances || 4} séances`, days, `${method} ${fd.get("part_facile") || p.part_facile || cp.part_facile || ""} %`].filter(Boolean).join(" · "));
    const charge = pressed("semaines_charge") ?? String(p.semaines_charge ?? 3);
    const bs = current?.resume?.blocs_semaines;
    put("volume", [`${fd.get("volume_depart_km") || cp.volume_depart_km || "?"} → ${fd.get("volume_pic_km") || cp.volume_pic_km || "?"} km`,
      bs ? `blocs ${bs.foncier}·${bs.developpement}·${bs.specifique} sem.` : null,
      charge === "0" ? "sans décharge" : `${charge} + 1`, `affûtage ${pressed("affutage_semaines") || cp.affutage_semaines || "?"} sem.`,
      Object.keys(p.volumes || {}).length ? `${Object.keys(p.volumes).length} à la main` : null].filter(Boolean).join(" · "));
    const nRaces = (p.courses || []).length, nCand = raceCandidates().length;
    put("courses", nRaces ? `${nRaces} course${nRaces > 1 ? "s" : ""} intégrée${nRaces > 1 ? "s" : ""} sur ${nCand}` : nCand ? `${nCand} course${nCand > 1 ? "s" : ""} avant le jour J, aucune intégrée` : "aucune course avant le jour J");
    const hill = { non: "sans côtes", foncier: "côtes au foncier", souvent: "côtes tout le plan" }[pressed("cotes") || hills(p.cotes)];
    put("seances", [hill, (pressed("lieu") || p.lieu) === "piste" ? "piste" : "route", (pressed("titres") || p.titres) === "technique" ? "titres techniques" : "titres classiques"].join(" · "));
    const rf = readOnly ? p.renfo || {} : { inclus: fd.get("renfo_inclus") === "on", seances: Number(pressed("renfo_seances") || 1), duree_min: Number(pressed("renfo_duree") || 20) };
    put("renfo", [rf.inclus ? `renfo ${rf.seances} × ${rf.duree_min} min` : "sans renfo", (readOnly ? p.recup_apres : fd.get("recup_apres") === "on") ? "récup après la course" : null].filter(Boolean).join(" · "));
  }
  // les courses secondaires : les objectifs entre aujourd'hui et le jour J (et celles déjà dans le plan, même si
  // l'objectif a disparu depuis) ; pour chacune, comment la courir, l'allègement avant, la récupération après
  const RMODES = [["fond", "À fond", "Une course B : un vrai résultat, un test"], ["seance", "Comme une séance", "En contrôle, à l'allure de l'objectif (ou en tempo)"], ["tranquille", "Tranquille", "En endurance, à la place de la sortie longue"]];
  const RBEFORE = [["rien", "Rien de spécial"], ["jours", "3 jours légers"], ["semaine", "Semaine allégée"]];
  const raceKey = (c) => `${c.date}|${c.nom}`;
  function raceCandidates() {
    const today = F.isoDate(new Date());
    const main = form.elements.date_course?.value || P.date_course;
    const pool = new Map();
    for (const g of goals) {
      if (!g?.date || !g.distance_km || g.date <= today || !main || g.date >= main) continue;
      pool.set(raceKey(g), { nom: g.nom, date: g.date, distance_km: g.distance_km, d_plus_m: g.d_plus_m || null });
    }
    for (const c of P.courses || []) if (!pool.has(raceKey(c))) pool.set(raceKey(c), { ...c, orphan: true });
    return [...pool.values()].sort((a, b) => a.date.localeCompare(b.date));
  }
  function suggestMode(c) {  // un premier choix : plus longue que l'objectif → tranquille ; trop près → comme une séance
    const mainKm = { "5k": 5, "10k": 10, semi: 21.1, marathon: 42.2 }[form.elements.distance?.value || P.distance] || 10;
    const gap = (F.parseDate(form.elements.date_course?.value || P.date_course) - F.parseDate(c.date)) / 864e5;
    if (c.distance_km > mainKm * 1.1) return "tranquille";
    if (gap < 21 || c.distance_km >= 15) return "seance";
    return "fond";
  }
  function drawRaces() {
    const box = form.querySelector("[data-races]");
    if (!box) return;
    const list = raceCandidates();
    const cleaned = new Map((current?.parametres?.courses || []).map((c) => [raceKey(c), c]));
    const weekOf = (d) => current?.semaines?.find((w) => w.lundi <= d && d <= F.isoDate(F.addDays(F.parseDate(w.lundi), 6)));
    if (!list.length) {
      box.innerHTML = `<p class="co-empty">Aucun objectif entre aujourd'hui et le jour J. ${coachMode ? "Quand l'élève en note un dans Foulée (et le partage), il apparaît ici." : `Note tes autres courses dans <a href="#/objectifs">Objectifs</a> : elles apparaissent ici.`}</p>`;
      return;
    }
    box.innerHTML = list.map((c) => {
      const on = (P.courses || []).some((x) => raceKey(x) === raceKey(c));
      const v = cleaned.get(raceKey(c)) || {};
      const w = weekOf(c.date);
      const facts = [F.dateLong(c.date, { weekday: true }), `${F.dec1(c.distance_km)} km`, c.d_plus_m ? `${F.int(c.d_plus_m)} m D+` : null, w ? `S${w.num} · ${w.phase_nom.toLowerCase()}` : null].filter(Boolean).join(" · ");
      const seg = (field, opts, val) => `<span class="segmented small" role="group">${opts.map(([k, l, t]) => `<button type="button" data-rset="${field}:${k}" aria-pressed="${val === k}"${t ? ` title="${F.escape(t)}"` : ""}>${l}</button>`).join("")}</span>`;
      const what = { fond: `Elle remplace la séance de son jour (et une séance de qualité si la semaine en a deux) ; ${{ rien: "la veille, un footing court", jours: "les 3 jours d'avant, des footings courts", semaine: "la semaine allégée (−20 %), des footings courts" }[v.avant] || ""}, puis ${v.recup_jours} jour${v.recup_jours > 1 ? "s" : ""} faciles, sans fractions ni sortie longue.`,
        seance: `Une séance dure de la semaine : en contrôle, pas à fond. Ensuite ${v.recup_jours} jour${v.recup_jours > 1 ? "s" : ""} facile${v.recup_jours > 1 ? "s" : ""}.`,
        tranquille: "Elle tient lieu de sortie longue : à l'aise, sans se laisser emporter." }[v.mode] || "";
      const [, recAdv] = adviceFor(c.distance_km, v.mode);
      return `<div class="pl-race${on ? " on" : ""}" data-race="${F.escape(raceKey(c))}">
        <label class="pl-race-head"><input type="checkbox" data-race-toggle ${on ? "checked" : ""}><span><b>${F.escape(c.nom)}</b><small>${F.escape(facts)}${c.orphan ? " · plus dans les objectifs" : ""}</small></span></label>
        ${on && v.mode ? `<div class="pl-race-body">
          <div class="pl-race-row"><span>Comment la courir</span>${seg("mode", RMODES, v.mode)}</div>
          <div class="pl-race-row"><span>Avant</span>${seg("avant", RBEFORE, v.avant)}</div>
          <div class="pl-race-row"><span>Récupération après</span><span class="pl-bctl"><button type="button" data-rset="recup:-1" ${v.recup_jours <= 0 ? "disabled" : ""} aria-label="Un jour de moins">−</button><b>${v.recup_jours} j</b><button type="button" data-rset="recup:1" ${v.recup_jours >= 21 ? "disabled" : ""} aria-label="Un jour de plus">+</button></span><small>conseillé : ${recAdv} j</small></div>
          <p class="hint">${F.escape(what)}</p></div>` : ""}
      </div>`;
    }).join("");
  }
  // les conseils du relais (race_defaults), repris ici pour l'affichage
  const adviceFor = (km, mode) => (mode === "fond" ? [km >= 15 ? "semaine" : "jours", Math.max(2, Math.min(21, Math.round(km / 1.6)))] : ["rien", mode === "seance" ? 2 : 1]);
  function setRace(key, patch) {
    const list = [...(P.courses || [])];
    const i = list.findIndex((x) => raceKey(x) === key);
    if (patch === null) { if (i >= 0) list.splice(i, 1); }
    else if (i < 0) list.push(patch);
    else list[i] = { ...list[i], ...patch };
    P.courses = list;
    compute().then(() => saved && save(null, { quiet: true }));
  }
  // la durée des blocs : les nombres, le conseil, la barre du découpage et ce qui s'écarte d'un plan classique
  function drawBlocks(r) {
    const now = r.blocs_semaines, adv = r.blocs_conseil;
    if (!now || !adv) return;
    const total = now.foncier + now.developpement + now.specifique;
    for (const k of ["foncier", "developpement", "specifique"]) {
      const [lo, hi] = adv[k], n = now[k];
      const row = form.querySelector(`[data-bstep-row="${k}"]`);
      row.classList.toggle("pl-bout", n < lo || n > hi);
      row.querySelector(`[data-bw="${k}"]`).textContent = `${n} sem.`;
      row.querySelector(`[data-badv="${k}"]`).textContent = `conseillé : ${lo === hi ? lo : `${lo} à ${hi}`}`;
      row.querySelector(`[data-bstep="${k}:-1"]`).disabled = n <= 0;
      row.querySelector(`[data-bstep="${k}:1"]`).disabled = n >= total;
    }
    form.querySelector("[data-blocks-bar]").innerHTML = ["foncier", "developpement", "specifique"].filter((k) => now[k])
      .map((k) => `<span class="pl-ph-${k}" style="flex:${now[k]}">${now[k]}</span>`).join("");
    form.querySelector("[data-balerts]").innerHTML = (r.blocs_alertes || []).map((a) => `<p class="pl-week-warn">${icon("warning")}<span>${F.escape(a)}</span></p>`).join("");
    form.querySelector("[data-blocks-reset]").hidden = form.elements.foncier_semaines.value === "" && form.elements.developpement_semaines.value === "";
  }
  // une semaine de plus ou de moins à un bloc : le spécifique compense le foncier et le développement, le
  // développement compense le spécifique (puis le foncier s'il n'a plus rien)
  function stepBlock(k, d) {
    const now = { ...(current?.resume?.blocs_semaines || {}) };
    if (!("foncier" in now)) return;
    const total = now.foncier + now.developpement + now.specifique;
    now[k] = Math.max(0, Math.min(total, now[k] + d));
    if (k === "specifique") {
      now.developpement = total - now.foncier - now.specifique;
      if (now.developpement < 0) { now.foncier += now.developpement; now.developpement = 0; }
    } else {
      now.specifique = total - now.foncier - now.developpement;
      if (now.specifique < 0) { const other = k === "foncier" ? "developpement" : "foncier"; now[other] += now.specifique; now.specifique = 0; }
    }
    form.elements.foncier_semaines.value = Math.max(0, now.foncier);
    form.elements.developpement_semaines.value = Math.max(0, now.developpement);
    touched.add("foncier_semaines"); touched.add("developpement_semaines");
    compute().then(() => saved && save(null, { quiet: true }));
  }
  // les jours : pas plus de cases cochées que de séances ; au-delà, les autres se grisent. Moins de séances : les
  // dernières cases cochées se décochent. Le compte dit où on en est.
  function limitDays() {
    for (const [name, seg, need] of [["jours", "seances", true], ["renfo_jours", "renfo_seances", false]]) {
      const box = form.querySelector(`[data-limit="${name}"]`);
      if (!box) continue;
      const max = Number(form.querySelector(`[data-seg="${seg}"] [aria-pressed="true"]`)?.dataset.val || (name === "jours" ? 4 : 1));
      const all = [...box.querySelectorAll("input")];
      let on = all.filter((c) => c.checked);
      on.slice(max).forEach((c) => { c.checked = false; });
      on = on.slice(0, max);
      all.forEach((c) => { c.disabled = !c.checked && on.length >= max; });
      const count = form.querySelector(`[data-days-count="${name}"]`);
      if (count) count.textContent = need
        ? (on.length === max ? `(${max} sur ${max})` : `(${on.length} sur ${max} : coche encore ${max - on.length} jour${max - on.length > 1 ? "s" : ""})`)
        : `(${on.length} sur ${max} au plus)`;
    }
  }
  // les anciens plans gardent un booléen pour les côtes
  const hills = (v) => (v === false ? "non" : v === true || v == null ? "foncier" : v);
  // des choix en texte (data-str) : la valeur part telle quelle, pas en nombre
  const segStr = (name, options, value) => `<span class="segmented small" data-seg="${name}" data-str>${options.map(([k, l]) => `<button type="button" data-val="${k}" aria-pressed="${value === k}">${l}</button>`).join("")}</span>`;
  const range = (name, value, min, max, step, unit) => `<span class="pl-range"><input type="range" name="${name}" value="${value}" min="${min}" max="${max}" step="${step}"><output data-unit="${unit}">${value} ${unit}</output></span>`;
  function drawForm(p) {
    const r = p.renfo || {};
    const days = p.jours || [];
    form.innerHTML = `
      <div class="pl-tabs"><div class="pl-tablist" role="tablist" aria-label="Les réglages du plan">${TABS.map(([id, ic, label]) => `<button type="button" role="tab" class="pl-tab" data-tab="${id}" aria-selected="${id === tab}"><span>${icon(ic)}${label}</span><small data-sum="${id}"></small></button>`).join("")}</div>
        <button type="button" class="pl-tabs-fold${tab ? " pl-open" : ""}" data-fold title="${tab ? "Replier les réglages" : "Déplier les réglages"}" aria-label="Replier ou déplier les réglages">${icon("chevron")}</button></div>
      <fieldset class="pl-panels" ${readOnly ? "disabled" : ""} ${tab ? "" : "hidden"}>
      <div class="pl-panel" data-panel="objectif" ${tab === "objectif" ? "" : "hidden"}>
      <fieldset><legend>${icon("flag")}L'objectif</legend>
        <label class="field"><span>Nom du plan</span><input type="text" name="titre" maxlength="80" value="${F.escape(title)}" placeholder="10 km de printemps"></label>
        <div class="pl-row"><label class="field"><span>Distance</span>${sel("distance", DISTANCES, p.distance)}</label>
          <label class="field"><span>Date de la course</span><input type="date" name="date_course" value="${p.date_course || ""}"></label></div>
        ${wrongDistance ? `<p class="hint">${icon("warning")}L'objectif fait ${F.dec1(goal.distance_km)} km : le plan est fait pour une course sur route de 5 km à 42 km.</p>` : ""}
        <div class="pl-row"><label class="field"><span>Temps visé <small>(facultatif)</small></span><input type="text" name="temps_cible" value="${F.escape(p.temps_cible || "")}" placeholder="45:00, 1:45:00, 3h30"></label>
          <label class="field"><span>VMA</span>${num("vma_kmh", p.vma_kmh, 8, 25, 0.1, "km/h")}</label></div>
        <p class="hint" data-pace></p>
      </fieldset>
      <fieldset><legend>${icon("calendar")}Le calendrier</legend>
        <div class="pl-row"><label class="field"><span>Début du plan <small>(un lundi)</small></span><input type="date" name="debut" value="${p.debut || ""}"></label>
          <label class="field"><span>Semaines</span><output class="pl-big" data-weeks>${p.semaines || "–"}</output></label></div>
      </fieldset>
      </div>
      <div class="pl-panel pl-panel-wide" data-panel="courses" ${tab === "courses" ? "" : "hidden"}>
      <fieldset><legend>${icon("trophy")}Les courses avant le jour J</legend>
        <p class="hint pl-help">Les objectifs ${coachMode ? "de l'élève" : "que tu as notés"} entre aujourd'hui et la course du plan. Coche ceux à intégrer : la course prend la place d'une séance, et la semaine s'organise autour (allègement avant, récupération après).</p>
        <div class="pl-races" data-races></div>
      </fieldset>
      </div>
      <div class="pl-panel" data-panel="semaine" ${tab === "semaine" ? "" : "hidden"}>
      <fieldset><legend>${icon("run")}La semaine</legend>
        <label class="field"><span>Séances de course par semaine</span><span class="segmented small" data-seg="seances">${[3, 4, 5, 6, 7].map((n) => `<button type="button" data-val="${n}" aria-pressed="${p.seances === n}">${n}</button>`).join("")}</span></label>
        <label class="field"><span>Les jours <small data-days-count="jours"></small></span><span class="pl-days" data-limit="jours">${DAYS.map((d, i) => `<label><input type="checkbox" name="jours" value="${i}" ${days.includes(i) ? "checked" : ""}><span>${d}</span></label>`).join("")}</span></label>
        <label class="field"><span>Sortie longue le</span>${sel("jour_sortie_longue", DAYS.map((d, i) => [i, ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"][i]]), p.jour_sortie_longue ?? 6)}</label>
      </fieldset>
      <fieldset><legend>${icon("gauge")}Les intensités</legend>
        <label class="field"><span>Répartition des intensités</span>${sel("methode", METHODS, p.methode || "polarise")}</label>
        <p class="hint" data-method></p>
        <label class="field"><span>Part du temps en endurance facile</span>${range("part_facile", p.part_facile ?? 80, 60, 95, 1, "%")}</label>
        <p class="hint" data-eff="facile"></p>
      </fieldset>
      </div>
      <div class="pl-panel" data-panel="volume" ${tab === "volume" ? "" : "hidden"}>
      <fieldset><legend>${icon("chart")}Le volume</legend>
        <div class="pl-row"><label class="field"><span>Au départ</span>${num("volume_depart_km", p.volume_depart_km, 5, 250, 1, "km / sem.")}</label>
          <label class="field"><span>Pic visé</span>${num("volume_pic_km", p.volume_pic_km, 5, 300, 1, "km / sem.")}</label></div>
        ${recentKm ? `<p class="hint pl-help">Ces 4 dernières semaines : ≈ ${recentKm} km de course à pied par semaine (séances partagées).</p>` : ""}
        <label class="field"><span>Progression maximale d'une semaine à l'autre</span>${range("progression_max", p.progression_max ?? 10, 3, 20, 1, "%")}</label>
        <p class="hint" data-eff="progression"></p>
        <label class="field"><span>Quand le volume est trop petit pour toutes les séances</span>${segStr("priorite", [["volume", "Retirer des séances"], ["seances", "Garder toutes les séances"]], p.priorite || "volume")}</label>
        <p class="hint pl-help">Retirer : la semaine perd un footing, puis une séance de qualité, comme un coach allège une semaine (elles reviennent quand le volume monte). Garder : toutes les séances, au plus court, et le volume réel dépasse le visé.</p>
        ${readOnly ? "" : `<p class="hint pl-help">${icon("chart")}Une semaine en particulier : tire le haut de sa colonne sur le graphique, ou clique dessus.</p>`}
      </fieldset>
      <fieldset><legend>${icon("layers")}Les blocs</legend>
        <div class="pl-bbar" data-blocks-bar aria-hidden="true"></div>
        <div class="pl-bsteps">${[["foncier", "Foncier"], ["developpement", "Développement"], ["specifique", "Spécifique"]].map(([k, l]) => `<div class="pl-bstep pl-ph-${k}" data-bstep-row="${k}">
          <span class="pl-bname"><i></i>${l}</span>
          <span class="pl-bctl"><button type="button" data-bstep="${k}:-1" aria-label="${l} : une semaine de moins">−</button><b data-bw="${k}">–</b><button type="button" data-bstep="${k}:1" aria-label="${l} : une semaine de plus">+</button></span>
          <small data-badv="${k}"></small></div>`).join("")}</div>
        <div data-balerts></div>
        <p class="hint pl-help">Le spécifique prend ce que laissent le foncier et le développement (et inversement) ; l'affûtage se règle plus bas. <button type="button" class="link-btn" data-blocks-reset hidden>Revenir aux durées conseillées</button></p>
        <input type="hidden" name="foncier_semaines" value="${p.foncier_semaines ?? ""}"><input type="hidden" name="developpement_semaines" value="${p.developpement_semaines ?? ""}">
      </fieldset>
      <fieldset><legend>${icon("sync")}Charge et décharge</legend>
        <label class="field"><span>Semaines de charge avant une semaine allégée</span><span class="segmented small" data-seg="semaines_charge">${[[2, "2 + 1"], [3, "3 + 1"], [4, "4 + 1"], [0, "Aucune"]].map(([n, l]) => `<button type="button" data-val="${n}" aria-pressed="${(p.semaines_charge ?? 3) === n}">${l}</button>`).join("")}</span></label>
        <label class="field"><span>Volume en moins la semaine de décharge</span>${range("decharge_reduction", p.decharge_reduction ?? 30, 10, 50, 5, "%")}</label>
        <p class="hint" data-eff="decharge"></p>
        <p class="hint pl-help">La surcompensation : le corps progresse pendant la récupération qui suit la charge.</p>
      </fieldset>
      <fieldset><legend>${icon("trend")}L'affûtage</legend>
        <label class="field"><span>Il commence <small>(semaines avant la course, celle-ci comprise)</small></span><span class="segmented small" data-seg="affutage_semaines">${[1, 2, 3, 4].map((n) => `<button type="button" data-val="${n}" aria-pressed="${p.affutage_semaines === n}">${n}</button>`).join("")}</span></label>
        <label class="field"><span>Volume en moins la semaine de course</span>${range("affutage_reduction", p.affutage_reduction ?? 40, 10, 70, 5, "%")}</label>
        <p class="hint" data-eff="affutage"></p>
        <p class="hint pl-help">Le volume baisse peu à peu ; l'intensité reste (des rappels courts à l'allure de course).</p>
      </fieldset>
      </div>
      <div class="pl-panel" data-panel="seances" ${tab === "seances" ? "" : "hidden"}>
      <fieldset><legend>${icon("map")}Le terrain</legend>
        <label class="field"><span>Une côte près de chez ${coachMode ? "l'élève" : "toi"} ?</span>${segStr("cotes", [["non", "Non"], ["foncier", "Oui, au foncier"], ["souvent", "Oui, tout le plan"]], hills(p.cotes))}</label>
        <p class="hint pl-help">Au foncier : des côtes courtes (45 s) pour la force. Tout le plan : en plus, des côtes longues (1 min 30) une semaine de charge sur trois. Sans côte : de la VMA courte à la place.</p>
        <label class="field"><span>Les fractions</span>${segStr("lieu", [["route", "Sur route, au temps"], ["piste", "Sur piste, à la distance"]], p.lieu || "route")}</label>
        <p class="hint pl-help">Sur piste : 150 m, 800 m, 2 500 m… avec le temps de chaque répétition et le temps au tour. Sur route : 30/30, 3 min, 10 min.</p>
      </fieldset>
      <fieldset><legend>${icon("note")}L'écriture des séances</legend>
        <label class="co-check"><input type="checkbox" name="gammes" ${p.gammes !== false ? "checked" : ""}><span>Gammes et lignes droites à l'échauffement</span></label>
        <label class="field"><span>Les titres des séances</span>${segStr("titres", [["explicite", "Classiques"], ["technique", "Techniques"]], p.titres || "explicite")}</label>
        <p class="hint" data-title-example></p>
      </fieldset>
      </div>
      <div class="pl-panel" data-panel="renfo" ${tab === "renfo" ? "" : "hidden"}>
      <fieldset><legend>${icon("dumbbell")}Le renfo</legend>
        <label class="co-check"><input type="checkbox" name="renfo_inclus" ${r.inclus ? "checked" : ""}><span>Le plan inclut du renfo</span></label>
        <div data-renfo ${r.inclus ? "" : "hidden"}>
          <label class="field"><span>Séances de renfo par semaine</span><span class="segmented small" data-seg="renfo_seances">${[1, 2, 3].map((n) => `<button type="button" data-val="${n}" aria-pressed="${(r.seances || 1) === n}">${n}</button>`).join("")}</span></label>
          <label class="field"><span>Les jours du renfo <small data-days-count="renfo_jours"></small></span><span class="pl-days" data-limit="renfo_jours">${DAYS.map((d, i) => `<label><input type="checkbox" name="renfo_jours" value="${i}" ${(r.jours || []).includes(i) ? "checked" : ""}><span>${d}</span></label>`).join("")}</span></label>
          <p class="hint pl-help">Sans jour coché, Foulée choisit : un jour facile ou sans course, jamais la veille d'une séance de qualité.</p>
          <label class="field"><span>Temps disponible par séance</span><span class="segmented small" data-seg="renfo_duree">${[15, 20, 30, 45].map((n) => `<button type="button" data-val="${n}" aria-pressed="${(r.duree_min || 20) === n}">${n} min</button>`).join("")}</span></label>
          <label class="pl-radio"><input type="radio" name="renfo_mode" value="seances" ${r.mode !== "rappel" ? "checked" : ""}><span><b>Créer les séances avec le plan</b><small>Orientées course à pied (fessiers, ischios, mollets, gainage…), exercice par exercice, variées d'une semaine à l'autre.</small></span></label>
          <label class="pl-radio"><input type="radio" name="renfo_mode" value="rappel" ${r.mode === "rappel" ? "checked" : ""}><span><b>Un simple rappel dans le calendrier</b><small>L'élève compose son renfo lui-même, dans l'Atelier.</small></span></label>
          <div class="pl-row"><label class="field"><span>Matériel</span>${sel("renfo_materiel", [["poids", "Poids du corps"], ["elastique", "Élastiques"], ["maison", "À la maison (élastiques, haltères, kettlebell, box)"]], r.materiel || "poids")}</label>
            <label class="field"><span>Niveau</span>${sel("renfo_niveau", [["debutant", "Débutant"], ["intermediaire", "Intermédiaire"], ["confirme", "Confirmé"]], r.niveau || "intermediaire")}</label></div>
        </div>
      </fieldset>
      <fieldset><legend>${icon("heart")}Après la course</legend>
        <label class="co-check"><input type="checkbox" name="recup_apres" ${p.recup_apres ? "checked" : ""}><span>Ajouter la récupération après la course</span></label>
        <p class="hint" data-eff="recup"></p>
      </fieldset>
      </div>
      </fieldset>`;
    summarize();
    limitDays();
  }

  // le formulaire → les paramètres (les champs vides : la valeur conseillée du relais)
  const touched = new Set(saved ? Object.keys(saved.parametres) : Object.keys(P).filter((k) => P[k] != null && P[k] !== ""));
  function read() {
    const fd = new FormData(form);
    title = String(fd.get("titre") || "").trim();
    const p = { ...P };
    for (const k of ["distance", "date_course", "temps_cible", "debut", "methode"]) p[k] = fd.get(k) || undefined;
    for (const k of ["vma_kmh", "volume_depart_km", "volume_pic_km", "jour_sortie_longue", "part_facile", "progression_max", "decharge_reduction", "affutage_reduction", "foncier_semaines", "developpement_semaines"]) {
      const v = String(fd.get(k) ?? "").replace(",", ".");
      p[k] = v === "" ? undefined : Number(v);
    }
    p.jours = fd.getAll("jours").map(Number);
    p.gammes = fd.get("gammes") === "on";
    p.recup_apres = fd.get("recup_apres") === "on";
    form.querySelectorAll("[data-seg]").forEach((seg) => {
      const on = seg.querySelector('[aria-pressed="true"]');
      if (!on) return;
      const v = seg.dataset.str !== undefined ? on.dataset.val : Number(on.dataset.val);
      if (seg.dataset.seg === "renfo_seances") p.renfo = { ...p.renfo, seances: v };
      else if (seg.dataset.seg === "renfo_duree") p.renfo = { ...p.renfo, duree_min: v };
      else p[seg.dataset.seg] = v;
    });
    p.renfo = { ...p.renfo, inclus: fd.get("renfo_inclus") === "on", mode: fd.get("renfo_mode") || "seances", jours: fd.getAll("renfo_jours").map(Number),
      materiel: fd.get("renfo_materiel") || "poids", niveau: fd.get("renfo_niveau") || "intermediaire" };
    // ce que l'entraîneur n'a pas touché suit les conseils du relais (ils changent avec la distance)
    for (const k of ["volume_pic_km", "affutage_semaines", "affutage_reduction", "part_facile", "debut", "jours"]) if (!touched.has(k)) delete p[k];
    return p;
  }
  // les valeurs calculées par le relais, dans les champs que l'entraîneur n'a pas touchés
  function fill(p) {
    const set = (name, v) => { const el = form.elements[name]; if (el && !touched.has(name) && v != null) { el.value = v; if (el.type === "range") sayRange(el, v); } };
    set("volume_pic_km", p.volume_pic_km); set("affutage_reduction", p.affutage_reduction); set("part_facile", p.part_facile); set("debut", p.debut);
    if (!touched.has("volume_depart_km")) set("volume_depart_km", p.volume_depart_km);
    if (!touched.has("affutage_semaines")) form.querySelectorAll('[data-seg="affutage_semaines"] button').forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.val) === p.affutage_semaines)));
    if (!touched.has("jours")) form.querySelectorAll('input[name="jours"]').forEach((c) => { c.checked = p.jours.includes(Number(c.value)); });
    form.querySelector("[data-weeks]").textContent = p.semaines;
    form.querySelector("[data-pace]").textContent = `Allure de course : ${current.resume.allure} (${F.dec1(p.allure_pct)} % de VMA)${p.temps_cible ? `, pour ${p.temps_cible}` : ", la valeur repère de la distance"}.`;
    form.querySelector("[data-method]").textContent = current.methode_texte;
    effects(current.resume);
    summarize();
    limitDays();
  }
  // sous chaque curseur, ce qu'il change vraiment dans ce plan : la part facile et la progression sont des limites
  // (elles n'agissent que si le plan les touche), et un petit volume a un plancher (les séances les plus courtes)
  function effects(r) {
    const put = (k, text) => { const el = form.querySelector(`[data-eff="${k}"]`); if (el) el.textContent = text; };
    const aim = Number(form.elements.part_facile?.value);
    put("facile", r.part_facile < aim - 1
      ? `Ce plan : ${r.part_facile} % du temps en facile, sous les ${aim} % visés : les fractions sont déjà au plus court (l'allure de course compte comme « dur »).`
      : `Ce plan : ${r.part_facile} % du temps en facile. C'est un minimum : les fractions ne raccourcissent que si une semaine passe dessous.`);
    put("progression", !r.progression_pct ? "Ici : le volume reste à celui du départ (le pic n'est pas plus haut)."
      : r.progression_plafonnee ? `Ici : +${F.dec1(r.progression_pct)} % par semaine de charge, le plafond : le pic n'est peut-être pas atteint.`
        : `Ici : +${F.dec1(r.progression_pct)} % par semaine de charge ; le pic est atteint sans aller jusqu'au plafond.`);
    put("decharge", r.decharge_km == null ? "Pas de semaine allégée dans ce plan."
      : `Ici : ${F.dec1(r.decharge_km)} km la semaine allégée, contre ${F.dec1(r.avant_decharge_km)} km la semaine d'avant.`);
    const ex = form.querySelector("[data-title-example]");
    if (ex) ex.textContent = form.querySelector('[data-seg="titres"] [aria-pressed="true"]')?.dataset.val === "technique"
      ? "Comme au club : « 20' + gammes + 3 LD / 5 × 1000 (95 %) r2' / 10' » (minutes ', secondes '', r : la récup, LD : lignes droites, EF : endurance fondamentale)."
      : "En clair : « VMA longue 5 × 1 km », « Footing 40 min + lignes droites ». Le détail (échauffement, allures) est dans la séance.";
    put("recup", form.elements.recup_apres?.checked
      ? `Ici : ${r.recup_repos_jours} jours sans courir après la course, puis ${r.recup_semaines} semaine${r.recup_semaines > 1 ? "s" : ""} de footings qui remontent peu à peu, sans fractions (des lignes droites à la fin, pour repartir).`
      : "Le « reverse taper » : quelques jours sans courir, puis des footings qui remontent (repère courant : un jour facile par mile couru, ≈ 3 semaines après un marathon).");
    put("affutage", `Ici : ${F.dec1(r.course_semaine_km)} km la semaine de course (hors course), contre ${F.dec1(r.pic_reel_km)} km au pic.`);
    drawBlocks(r);
    drawRaces();
  }

  async function compute() {
    unsaved = true;
    const p = read();
    try {
      current = await rpost("plans/apercu", { parametres: p });
      if (saved) current = { ...current, semaines: mergeSent(current.semaines, saved.semaines) };
      fill(current.parametres);
      drawOut();
    } catch (err) {
      out.innerHTML = fail(err.message);
    }
  }
  // les semaines déjà envoyées restent celles que l'élève a reçues (le relais fait de même à l'enregistrement)
  function mergeSent(fresh, old) {
    const sent = new Map(old.filter((w) => w.envoi).map((w) => [w.lundi, w]));
    return fresh.map((w) => (sent.has(w.lundi) ? { ...sent.get(w.lundi), num: w.num } : w));
  }

  // le volume d'une semaine à la main, directement sur sa colonne : on tire le haut de la barre (une poignée
  // apparaît au survol), ou un clic ouvre une pastille « − 19,7 km + » au-dessus. Pas la semaine de course, ni
  // une semaine déjà envoyée. Le trait pointillé : le volume visé, quand le réel s'en écarte.
  let picked = null;  // le lundi de la colonne choisie (gardé d'un recalcul à l'autre)
  let geo = null;     // l'échelle du graphique, pour convertir un glissé en km
  function chart(weeks) {
    const editable = !readOnly;
    // À la largeur de l'écran quand il est étroit : réduit d'un bloc, le dessin avait des lettres de 4 pixels
    const W = Math.max(320, Math.min(760, (out.clientWidth || 800) - 30)), H = 236, top = 40, bottom = 28, left = 34, gap = W < 500 ? 2 : 4;
    const max = Math.max(...weeks.map((w) => Math.max(w.volume_km, w.volume_vise || 0)), 10) * 1.15;
    const bw = (W - left - 8) / weeks.length;
    const y = (v) => top + (H - top - bottom) * (1 - v / max);
    geo = { W, H, top, bottom, max };
    const step = max > 120 ? 40 : max > 60 ? 20 : 10;
    const ticks = Array.from({ length: Math.floor(max / step) + 1 }, (_, k) => k * step);
    const phases = [];
    weeks.forEach((w, i) => { if (!phases.length || phases.at(-1).phase !== w.phase) phases.push({ phase: w.phase, nom: w.phase_nom, from: i, to: i }); else phases.at(-1).to = i; });
    // le nom de la phase selon la place : en entier avec ses semaines, en entier, en abrégé, ou rien (le survol le dit)
    // le nom de la phase qui tient dans sa case : en entier avec ses semaines, en entier, abrégé, puis l'initiale,
    // la police réduite au besoin (jusqu'à 7) : jamais de case vide (le survol donne le nom complet)
    const phLabel = (ph, width) => {
      const weeksTxt = ph.from === ph.to ? `S${ph.from + 1}` : `S${ph.from + 1}–${ph.to + 1}`;
      const tries = [[`${ph.nom} · ${weeksTxt}`, 11.5], [ph.nom, 11.5], [PH_SHORT[ph.phase] || ph.nom.slice(0, 4), 11.5],
        [PH_SHORT[ph.phase] || "", 7], [PH_INITIAL[ph.phase] || ph.nom[0], 7]];
      for (const [txt, minSize] of tries) {
        const size = Math.min(11.5, (width - 6) / (txt.length * 0.62));
        if (txt && size >= minSize) return { txt, size };
      }
      return { txt: PH_INITIAL[ph.phase] || ph.nom[0], size: Math.max(5, Math.min(11.5, (width - 2) / 0.7)) };
    };
    const off = (w) => !["course", "recup"].includes(w.type) && w.volume_vise != null && Math.abs(w.volume_km - w.volume_vise) > Math.max(1, w.volume_vise * 0.1);
    const adjustable = (w) => editable && w.type !== "course" && !w.envoi;
    const sel = weeks.findIndex((w) => w.lundi === picked && adjustable(w));
    const pill = (w, i) => {
      const cx = Math.min(W - 50, Math.max(left + 48, left + i * bw + bw / 2));
      const v = w.volume_vise ?? w.volume_km, py = Math.max(top - 2, Math.min(y(v), y(w.volume_km)) - 30);
      return `<g class="pl-pill-adj" transform="translate(${cx} ${py})">
        <rect x="-48" y="-11" width="96" height="22" rx="11"/>
        <g class="pl-pa-btn" data-adj="${w.lundi}:-1" role="button" aria-label="Moins de volume"><rect x="-48" y="-11" width="24" height="22" rx="11"/><text x="-36" y="4.5" text-anchor="middle">−</text></g>
        <text class="pl-pa-val" x="0" y="4" text-anchor="middle">${F.dec1(v)} km</text>
        <g class="pl-pa-btn" data-adj="${w.lundi}:1" role="button" aria-label="Plus de volume"><rect x="24" y="-11" width="24" height="22" rx="11"/><text x="36" y="4.5" text-anchor="middle">+</text></g></g>`;
    };
    return `<svg class="pl-chart${editable ? " pl-editable" : ""}" viewBox="0 0 ${W} ${H}" role="${editable ? "group" : "img"}" aria-label="Volume par semaine">
      ${ticks.map((t) => `<line x1="${left}" x2="${W - 4}" y1="${y(t)}" y2="${y(t)}" class="pl-grid-line"/><text x="${left - 6}" y="${y(t) + 4}" text-anchor="end" class="pl-axis">${t}</text>`).join("")}
      ${phases.map((ph, k) => `<g class="pl-phase pl-ph-${ph.phase}${k === pickedBlock ? " pl-ph-on" : ""}" data-block="${k}" data-from="${ph.from + 1}" data-to="${ph.to + 1}" role="button" tabindex="0" aria-label="Le bloc ${F.escape(ph.nom)}"><title>${F.escape(ph.nom)} · ${ph.from === ph.to ? `S${ph.from + 1}` : `S${ph.from + 1} à S${ph.to + 1}`} — clique pour voir le bloc</title><rect x="${left + ph.from * bw + 1}" y="4" width="${(ph.to - ph.from + 1) * bw - 2}" height="20" rx="5"/>
        ${(() => { const l = phLabel(ph, (ph.to - ph.from + 1) * bw - 2); return `<text x="${left + (ph.from + ph.to + 1) * bw / 2}" y="${14 + l.size * 0.36}" text-anchor="middle" style="font-size:${l.size.toFixed(1)}px">${F.escape(l.txt)}</text>`; })()}</g>`).join("")}
      ${weeks.map((w, i) => {
        const x = left + i * bw + gap / 2, top_ = y(w.volume_km);
        return `<g class="pl-bar pl-t-${w.type}${pickedBlock != null && phases[pickedBlock] && (i < phases[pickedBlock].from || i > phases[pickedBlock].to) ? " pl-dim" : ""}${w.manuel ? " pl-manual" : ""}${i === sel ? " pl-picked" : ""}${adjustable(w) ? " pl-adjustable" : ""}" data-week="${w.num}" data-lundi="${w.lundi}"><title>S${w.num} · ${w.type_nom} · ${F.dec1(w.volume_km)} km${off(w) ? ` (visé ${F.dec1(w.volume_vise)} km)` : ""}${w.manuel ? ` · réglée à la main (calcul : ${F.dec1(w.volume_calcule)} km)` : ""}${w.part_facile != null ? ` · ${w.part_facile} % facile` : ""}${adjustable(w) ? " · tire le haut de la colonne, ou clique" : ""}${(w.alertes || []).map((a) => `\n⚠ ${a}`).join("")}</title>
        <rect class="pl-col" x="${x}" y="${top_}" width="${bw - gap}" height="${Math.max(1, y(0) - top_)}" rx="3"/>
        ${off(w) ? `<line class="pl-target" x1="${x - 1}" x2="${x + bw - gap + 1}" y1="${y(w.volume_vise)}" y2="${y(w.volume_vise)}"/>` : ""}
        ${adjustable(w) ? `<rect class="pl-grip" data-grip="${w.lundi}" x="${x}" y="${top_ - 7}" width="${bw - gap}" height="14"/><line class="pl-grip-mark" x1="${x + (bw - gap) * 0.3}" x2="${x + (bw - gap) * 0.7}" y1="${top_ + 4}" y2="${top_ + 4}"/>` : ""}
        ${w.alertes?.length ? `<text class="pl-alert" x="${left + i * bw + bw / 2}" y="${Math.min(top_, off(w) ? y(w.volume_vise) : 1e9) - 6}" text-anchor="middle">!</text>`
          : w.envoi ? `<circle cx="${left + i * bw + bw / 2}" cy="${top_ - 6}" r="3" class="pl-dot"/>` : ""}
        <text x="${left + i * bw + bw / 2}" y="${H - 10}" text-anchor="middle" class="pl-axis">${bw >= 24 || i % 2 === 0 ? `S${w.num}` : ""}</text></g>`;
      }).join("")}
      ${sel >= 0 ? pill(weeks[sel], sel) : ""}
      <text x="4" y="${top - 4}" class="pl-axis">km</text>
    </svg>
    <p class="pl-legend"><span class="pl-t-charge"><i></i>Charge</span><span class="pl-t-decharge"><i></i>Décharge</span><span class="pl-t-affutage"><i></i>Affûtage</span><span class="pl-t-course"><i></i>Course</span>${weeks.some((w) => w.type === "recup") ? `<span class="pl-t-recup"><i></i>Récupération</span>` : ""}<span><i class="pl-dot-l"></i>Envoyée</span>${weeks.some(off) ? `<span><i class="pl-target-l"></i>Volume visé</span>` : ""}${weeks.some((w) => w.manuel) ? `<span><i class="pl-manual-l"></i>Réglée à la main</span>${editable ? `<button type="button" class="link-btn" data-reset-volumes>Tout remettre au calcul</button>` : ""}` : ""}</p>
    ${editable ? `<p class="hint pl-chart-hint">${icon("edit")}Le volume d'une semaine : tire le haut de sa colonne, ou clique dessus pour − / +.</p>` : ""}`;
  }
  // le bloc choisi (un clic sur une phase du graphique) : ses semaines, son volume, ce qu'il vise, ses séances
  let pickedBlock = null;
  function blocksOf(plan) {
    if (plan.blocs) return plan.blocs;
    const out = [];  // un plan enregistré avant les blocs : on les retrouve à partir des semaines
    for (const w of plan.semaines) {
      if (!out.length || out.at(-1).phase !== w.phase) out.push({ phase: w.phase, nom: w.phase_nom, objectif: "", debut: w.num, fin: w.num, km_min: w.volume_km, km_max: w.volume_km, seances: [] });
      const b = out.at(-1);
      b.fin = w.num; b.km_min = Math.min(b.km_min, w.volume_km); b.km_max = Math.max(b.km_max, w.volume_km);
    }
    return out;
  }
  function blockCard(plan) {
    const blocks = blocksOf(plan);
    if (pickedBlock == null || !blocks[pickedBlock]) {
      pickedBlock = null;
      return `<p class="hint pl-help pl-block-hint">${icon("layers")}Clique une phase, au-dessus du graphique, pour voir son bloc et ses séances.</p>`;
    }
    const b = blocks[pickedBlock];
    const weeks = b.debut === b.fin ? `S${b.debut}` : `S${b.debut} à S${b.fin}`;
    const km = b.km_min === b.km_max ? `${F.dec1(b.km_min)} km` : `${F.dec1(b.km_min)} à ${F.dec1(b.km_max)} km par semaine`;
    return `<div class="pl-block pl-ph-${b.phase}">
      <header><b>${F.escape(b.nom)}</b><span>${weeks} · ${b.fin - b.debut + 1} semaine${b.fin > b.debut ? "s" : ""} · ${km}</span>
        <button type="button" class="pl-block-x" data-block-close aria-label="Fermer">×</button></header>
      ${b.objectif ? `<p>${F.escape(b.objectif)}</p>` : ""}
      ${b.seances?.length ? `<div class="pl-block-s"><small>Les séances de qualité du bloc</small>${b.seances.map((x) => `<span>${F.escape(x.nom)}<i>× ${x.fois}</i></span>`).join("")}</div>` : `<div class="pl-block-s"><small>Pas de séance de qualité : de l'endurance</small></div>`}
      <div class="pl-block-nav">${blocks.map((x, k) => `<button type="button" class="pl-ph-${x.phase}${k === pickedBlock ? " on" : ""}" data-block="${k}">${F.escape(x.nom)}</button>`).join("")}</div>
    </div>`;
  }
  // le pas de − / + : 1 km, 2 km au-delà de 40 km par semaine
  const stepOf = (w) => ((w.volume_vise ?? w.volume_km) >= 40 ? 2 : 1);

  function drawOut() {
    const plan = current;
    const r = plan.resume;
    const p = plan.parametres;
    out.innerHTML = `<section class="coach-card"><h2>${icon("chart")}Le plan · ${F.escape(plan.distance_nom)}</h2>
      <div class="pl-sum">
        <span><b>${r.semaines}</b> semaines</span><span><b>${F.dec1(r.pic_km)}</b> km au pic</span><span><b>${r.total_km}</b> km en tout</span>
        <span><b>${F.escape(r.allure)}</b> allure de course</span><span><b>${r.part_facile} %</b> facile (visé ${p.part_facile} %)</span><span><b>${F.escape(plan.methode_nom)}</b></span>
      </div>
      ${plan.avertissements.map((a) => `<p class="computed warn">${icon("warning")}<span>${F.escape(a)}</span></p>`).join("")}
      ${chart(plan.semaines)}${blockCard(plan)}</section>
      <section class="coach-card"><h2>${icon("calendar")}Semaine par semaine</h2>
      ${readOnly ? "" : saved ? `<p class="hint">${icon("grip")}Glisse une séance par sa petite main vers un autre jour de sa semaine ; « Envoyer la semaine » quand elle te va.</p>`
        : `<p class="hint">${icon("info")}Enregistre le plan pour envoyer ses semaines dans ${coachMode ? `le calendrier ${F.de(first)}${F.escape(first)}` : "ton calendrier"}.</p>`}
      ${!coachMode && !readOnly && saved ? `<label class="co-check pl-watch"><input type="checkbox" data-to-watch checked><span>${icon("watch")} Envoyer aussi les séances sur ma montre</span></label>` : ""}
      <div class="pl-weeks">${plan.semaines.map(weekRow).join("")}</div></section>`;
  }

  function weekRow(w) {
    const byDay = DAYS.map((_, i) => w.seances.filter((s) => s.jour === i));
    const sent = w.envoi ? `<span class="pl-sent-ok">${icon("check")}Envoyée le ${F.escape(F.dateShort(w.envoi.le.slice(0, 10)))}</span>` : "";
    const canSend = saved && !readOnly && !w.envoi && w.seances.some((s) => s.type !== "course");
    const movable = (s) => !readOnly && !w.envoi && s.type !== "course";
    // les kilomètres, sinon les minutes, sauf si le titre les dit déjà (« Gainage · 20 min »)
    const size = (s) => (s.km ? `<i>${F.dec1(s.km)} km</i>` : s.duree_min && !s.titre.includes(`${s.duree_min} min`) ? `<i>${s.duree_min} min</i>` : "");
    return `<article class="pl-week pl-t-${w.type}" data-week-row="${w.num}">
      <header><b>S${w.num}</b><span>${F.escape(F.dateShort(w.lundi))}</span><span class="pl-pill pl-ph-${w.phase}">${F.escape(w.phase_nom)}</span>
        ${w.type === "decharge" ? `<span class="pl-pill pl-light">Décharge</span>` : ""}
        <span class="pl-km">${F.dec1(w.volume_km)} km${w.part_facile != null ? ` · ${w.part_facile} % facile` : ""}</span>
        ${w.manuel ? `<span class="pl-pill pl-hand" title="Le calcul donnait ${F.dec1(w.volume_calcule)} km">${icon("edit")}${F.dec1(w.volume_vise)} km à la main${!readOnly && !w.envoi ? `<button type="button" data-reset-week="${w.lundi}" aria-label="Revenir au calcul" title="Revenir au calcul (${F.dec1(w.volume_calcule)} km)">×</button>` : ""}</span>` : ""}
        ${w.retirees ? `<span class="pl-pill pl-light" title="Pour rester au volume visé (${F.dec1(w.volume_vise)} km)">${w.retirees} séance${w.retirees > 1 ? "s" : ""} en moins</span>` : ""}
        ${sent}${canSend ? `<button type="button" class="btn btn-small" data-send-week="${w.num}">${icon("calendar")}Envoyer la semaine</button>` : ""}</header>
      ${(w.alertes || []).map((a) => `<p class="pl-week-warn">${icon("warning")}${F.escape(a)}</p>`).join("")}
      <div class="pl-days-grid">${byDay.map((list, i) => `<div class="pl-day" data-day="${w.num}:${i}"><small>${DAYS[i]}</small>${list.map((s, k) => `<button type="button" class="pl-chip pl-c-${s.type}${movable(s) ? " pl-movable" : ""}" data-session="${w.num}:${w.seances.indexOf(s)}" ${movable(s) ? "data-drag" : ""} title="${F.escape(s.titre)}">
        ${icon(TYPE_ICON[s.type] || "run")}<span>${F.escape(s.titre)}</span>${size(s)}</button>`).join("")}</div>`).join("")}</div>
    </article>`;
  }

  function showSession(w, s) {
    const dialog = document.createElement("dialog");
    dialog.className = "dlg pl-dlg";
    dialog.innerHTML = `<div class="dlg-head"><h2>${icon(TYPE_ICON[s.type] || "run")}${F.escape(s.titre)}</h2></div>
      <div class="dlg-body"><p class="hint">${F.escape(F.dateLong(s.date))} · S${w.num} (${F.escape(w.phase_nom)}) · ${TYPE_NAME[s.type] || ""}${s.km ? ` · ${F.dec1(s.km)} km` : ""}${s.duree_min ? ` · ≈ ${s.duree_min} min` : ""}</p>
        ${s.renfo ? renfoHtml(s.renfo) : s.blocs?.length ? blocksHtml(s.blocs, current.parametres.vma_kmh) : ""}
        ${s.consigne ? `<p class="co-consigne">« ${F.escape(s.consigne)} »</p>` : ""}
        <p class="hint">${coachMode ? "Une fois la semaine envoyée, la séance se modifie comme les autres, depuis la fiche de l'élève." : "Une fois la semaine envoyée, la séance est dans ton calendrier (et sur ta montre si tu l'as demandé)."}</p></div>
      <div class="dlg-foot"><button type="button" class="btn" data-close>Fermer</button></div>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => dialog.remove());
    dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
    dialog.showModal();
  }

  /** La montre n'est pas (ou plus) reliée : où aller, sous la semaine qu'on voulait envoyer. */
  function linkFirst(num, res) {
    out.querySelector(".pl-link")?.remove();
    const brand = brandOf(res);
    out.querySelector(`[data-week-row="${num}"]`)?.insertAdjacentHTML("beforeend", `<p class="at-link pl-link" role="status">${icon("watch")}<span>${F.escape(res.raison || `Relie d'abord ton ${brand.compte} (une seule fois) :`)}
      <a href="${F.escape(res.adresse || "")}" target="_blank" rel="noopener">ouvrir ${brand.site}</a>, accepte, puis renvoie la semaine. Ou décoche « Envoyer aussi les séances sur ma montre » : elle ira seulement dans ton calendrier.</span></p>`);
  }

  async function sendWeek(button, num) {
    button.disabled = true;
    try {
      if (!coachMode) {  // mon plan : dans mon calendrier, et sur ma montre si je le veux
        const res = await api.post(`/api/plans/${saved.id}/semaines/${num}/envoi`, { montre: Boolean(out.querySelector("[data-to-watch]")?.checked) });
        if (res.a_relier) {  // rien n'est parti : la semaine reste à envoyer
          linkFirst(num, res);
          button.disabled = false;
          return;
        }
        saved = res.plan;
        current = { ...current, semaines: mergeSent(current.semaines, saved.semaines) };
        toast(`Semaine ${num} : ${res.seances} séance${res.seances > 1 ? "s" : ""} dans ton calendrier${res.montre ? `, ${res.montre} sur ta montre` : ""}.${res.erreurs?.length ? ` ${res.erreurs.join(" · ")}` : ""}`);
        drawOut();
        return;
      }
      const res = await rpost(`plans/${saved.id}/semaines/${num}/envoi`, {});
      saved = res.plan;
      current = { ...current, semaines: mergeSent(current.semaines, saved.semaines) };
      let watched = "";
      if (student?.montre?.relie && student.montre.coach_peut_envoyer && res.propositions.length) {
        try { watched = ` ${watchSummary(await api.post("/api/coach/montres", { propositions: res.propositions }))}`; }
        catch (err) { watched = ` Montre : ${err.message}`; }
      }
      toast(`Semaine ${num} envoyée : ${res.propositions.length} séance${res.propositions.length > 1 ? "s" : ""} dans le calendrier ${F.de(first)}${first}.${watched}`);
      drawOut();
    } catch (err) {
      toast(err.message, { error: true });
      button.disabled = false;
    }
  }

  async function save(button, { quiet = false } = {}) {
    const p = read();
    if (button) button.disabled = true;
    try {
      const body = { titre: title, parametres: p, ...(coachMode ? { eleve: runner.id } : {}) };
      const wasNew = !saved;
      saved = saved ? (await rput(`plans/${saved.id}`, body)).plan : (await rpost("plans", body)).plan;
      current = saved;
      unsaved = false;
      history.replaceState(null, "", `${home}?id=${saved.id}`);
      if (!quiet) toast("Plan enregistré : envoie-le semaine par semaine, quand tu es d'accord avec chacune.");
      if (wasNew && button) {
        page.querySelector(".head h1").textContent = "Plan d'entraînement";
        button.innerHTML = `${icon("check")}Enregistrer`;
        button.insertAdjacentHTML("beforebegin", `<button class="btn btn-ghost" type="button" data-drop>${icon("trash")}Supprimer</button>`);
      }
      drawOut();
    } catch (err) {
      toast(err.message, { error: true });
    } finally {
      if (button) button.disabled = false;
    }
  }

  // Glisser une séance vers un autre jour de SA semaine (la petite main) : le déplacement est gardé dans les
  // réglages du plan (il tient quand on recalcule), et un plan enregistré l'est aussitôt.
  let drag = null;
  let droppedAt = 0;
  out.addEventListener("pointerdown", (e) => {
    const chip = e.target.closest("[data-drag]");
    if (!chip || e.button > 0) return;
    const [n, k] = chip.dataset.session.split(":").map(Number);
    drag = { chip, n, k, x: e.clientX, y: e.clientY, moving: false, target: null };
    chip.setPointerCapture(e.pointerId);
  });
  out.addEventListener("pointermove", (e) => {
    if (!drag) return;
    if (!drag.moving && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
    drag.moving = true;
    drag.chip.classList.add("pl-dragging");
    drag.chip.style.transform = `translate(${e.clientX - drag.x}px, ${e.clientY - drag.y}px)`;
    const under = document.elementsFromPoint(e.clientX, e.clientY).find((el) => el.matches?.("[data-day]"));
    const ok = under && Number(under.dataset.day.split(":")[0]) === drag.n ? under : null;  // bornée à sa semaine
    if (drag.target !== ok) {
      drag.target?.classList.remove("pl-drop");
      ok?.classList.add("pl-drop");
      drag.target = ok;
    }
  });
  const endDrag = async () => {
    if (!drag) return;
    const { chip, n, k, moving, target } = drag;
    drag = null;
    chip.classList.remove("pl-dragging");
    chip.style.transform = "";
    target?.classList.remove("pl-drop");
    if (!moving) return;
    droppedAt = Date.now();  // le clic qui suit le lâcher n'ouvre pas la fiche de la séance
    const w = current.semaines.find((x) => x.num === n);
    const s = w.seances[k];
    const to = target ? Number(target.dataset.day.split(":")[1]) : s.jour;
    if (to === s.jour) return;
    P.deplacements = [...(P.deplacements || []).filter((m) => !(m.semaine === n && m.vers === s.jour && m.type === s.type)),
      { semaine: n, de: (P.deplacements || []).find((m) => m.semaine === n && m.vers === s.jour && m.type === s.type)?.de ?? s.jour, vers: to, type: s.type }]
      .filter((m) => m.de !== m.vers);
    await compute();
    if (saved) save(null, { quiet: true });
    toast(`${s.titre} : ${["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"][to]}${saved ? " (enregistré)" : ""}.`);
  };
  // le survol d'une phase : ses colonnes ressortent, les autres s'effacent
  out.addEventListener("pointerover", (e) => {
    const ph = e.target.closest?.(".pl-phase");
    const svg = out.querySelector(".pl-chart");
    if (!svg) return;
    svg.querySelectorAll(".pl-bar").forEach((g) => {
      const n = Number(g.dataset.week);
      g.classList.toggle("pl-fade", Boolean(ph) && (n < Number(ph.dataset.from) || n > Number(ph.dataset.to)));
    });
  });
  // tirer le haut d'une colonne : la barre suit le doigt, le volume s'affiche, et il est retenu au lâcher
  let pull = null;
  out.addEventListener("pointerdown", (e) => {
    const grip = e.target.closest("[data-grip]");
    if (!grip || !geo) return;
    e.preventDefault();
    const svg = grip.ownerSVGElement, g = grip.closest(".pl-bar");
    pull = { lundi: grip.dataset.grip, svg, col: g.querySelector(".pl-col"), mark: g.querySelector(".pl-grip-mark"), km: null };
    svg.setPointerCapture?.(e.pointerId);
    g.classList.add("pl-pulling");
    picked = pull.lundi;
  });
  out.addEventListener("pointermove", (e) => {
    if (!pull) return;
    const pt = pull.svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
    const yy = pt.matrixTransform(pull.svg.getScreenCTM().inverse()).y;
    const base = geo.H - geo.bottom, span = base - geo.top;
    const km = Math.max(3, Math.round(Math.max(0, (base - yy) / span) * geo.max * 2) / 2);
    const top = base - span * km / geo.max;
    pull.km = km;
    pull.col.setAttribute("y", top); pull.col.setAttribute("height", Math.max(1, base - top));
    pull.mark?.setAttribute("y1", top + 4); pull.mark?.setAttribute("y2", top + 4);
    let tip = pull.svg.querySelector(".pl-pull-val");
    if (!tip) { tip = document.createElementNS("http://www.w3.org/2000/svg", "text"); tip.setAttribute("class", "pl-pull-val"); tip.setAttribute("text-anchor", "middle"); pull.svg.append(tip); }
    tip.setAttribute("x", Number(pull.col.getAttribute("x")) + Number(pull.col.getAttribute("width")) / 2);
    tip.setAttribute("y", top - 10);
    tip.textContent = `${F.dec1(km)} km`;
  });
  const endPull = () => {
    if (!pull) return;
    const { lundi, km } = pull;
    pull = null;
    droppedAt = Date.now();  // le clic qui suit le lâcher ne referme pas la pastille
    if (km != null) setVolume(lundi, km); else drawOut();
  };
  out.addEventListener("pointerup", endPull);
  out.addEventListener("pointercancel", endPull);
  out.addEventListener("pointerup", endDrag);
  out.addEventListener("pointercancel", endDrag);

  drawForm({ ...P, ...(saved?.parametres || {}) });
  const later = () => { clearTimeout(timer); timer = setTimeout(compute, 350); };
  form.addEventListener("input", (e) => {
    const name = e.target.name;
    if (name) touched.add(name === "renfo_inclus" ? "renfo" : name);
    if (name === "distance") ["volume_pic_km", "affutage_semaines", "affutage_reduction"].forEach((k) => touched.delete(k));
    if (e.target.type === "range") sayRange(e.target);
    if (name === "renfo_inclus") form.querySelector("[data-renfo]").hidden = !e.target.checked;
    if (name === "jours") touched.add("jours");
    if (name === "jours" || name === "renfo_jours") limitDays();
    if (e.target.matches?.("[data-race-toggle]")) {
      const key = e.target.closest("[data-race]").dataset.race;
      const c = raceCandidates().find((x) => raceKey(x) === key);
      if (c) setRace(key, e.target.checked ? { nom: c.nom, date: c.date, distance_km: c.distance_km, d_plus_m: c.d_plus_m, mode: suggestMode(c) } : null);
      return;
    }
    later();
  });
  form.addEventListener("click", (e) => {
    const rs = e.target.closest("[data-rset]");
    if (rs) {
      const key = rs.closest("[data-race]").dataset.race;
      const [field, val] = rs.dataset.rset.split(":");
      const cur = (current?.parametres?.courses || []).find((x) => raceKey(x) === key) || {};
      if (field === "mode") setRace(key, { mode: val, avant: undefined, recup_jours: undefined });  // les conseils du nouveau choix
      else if (field === "avant") setRace(key, { avant: val });
      else setRace(key, { recup_jours: Math.max(0, Math.min(21, (cur.recup_jours ?? 0) + Number(val))) });
      return;
    }
    const st = e.target.closest("[data-bstep]");
    if (st) { const [k, d] = st.dataset.bstep.split(":"); stepBlock(k, Number(d)); return; }
    if (e.target.closest("[data-blocks-reset]")) {
      form.elements.foncier_semaines.value = ""; form.elements.developpement_semaines.value = "";
      compute().then(() => saved && save(null, { quiet: true }));
      return;
    }
    const t = e.target.closest("[data-tab]");
    if (t) { showTab(tab === t.dataset.tab ? null : t.dataset.tab); return; }
    if (e.target.closest("[data-fold]")) { showTab(tab ? null : "objectif"); return; }
    const b = e.target.closest("[data-seg] button");
    if (!b) return;
    const seg = b.closest("[data-seg]");
    seg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    touched.add(seg.dataset.seg);
    if (seg.dataset.seg === "seances") {  // d'autres jours conseillés pour ce nombre de séances
      touched.delete("jours");
    }
    limitDays();
    later();
  });
  form.addEventListener("submit", (e) => e.preventDefault());
  // le volume d'une semaine à la main : gardé dans les paramètres (par lundi), recalculé, enregistré si le plan l'est
  async function setVolume(lundi, km) {
    const w = current.semaines.find((x) => x.lundi === lundi);
    const vols = { ...(P.volumes || {}) };
    if (km == null || (w && Math.abs(km - w.volume_calcule) < 0.05)) delete vols[lundi];
    else vols[lundi] = Math.max(3, Math.round(km * 10) / 10);
    P.volumes = vols;
    await compute();
    if (saved) save(null, { quiet: true });
  }
  out.addEventListener("click", (e) => {
    const adj = e.target.closest("[data-adj]");
    if (adj) {
      const [lundi, dir] = adj.dataset.adj.split(":");
      const w = current.semaines.find((x) => x.lundi === lundi);
      if (w) setVolume(lundi, (w.volume_vise ?? w.volume_km) + Number(dir) * stepOf(w));
      return;
    }
    const blk = e.target.closest("[data-block]");
    if (blk) { const k = Number(blk.dataset.block); pickedBlock = pickedBlock === k && blk.closest(".pl-chart") ? null : k; picked = null; drawOut(); return; }
    if (e.target.closest("[data-block-close]")) { pickedBlock = null; drawOut(); return; }
    const reset = e.target.closest("[data-reset-week]");
    if (reset) { setVolume(reset.dataset.resetWeek, null); return; }
    if (e.target.closest("[data-reset-volumes]")) { P.volumes = {}; compute().then(() => saved && save(null, { quiet: true })); return; }
    const chip = e.target.closest("[data-session]");
    if (chip && Date.now() - droppedAt < 400) return;
    if (chip) {
      const [n, k] = chip.dataset.session.split(":").map(Number);
      const w = current.semaines.find((x) => x.num === n);
      showSession(w, w.seances[k]);
      return;
    }
    const send = e.target.closest("[data-send-week]");
    if (send) sendWeek(send, Number(send.dataset.sendWeek));
    const bar = e.target.closest("[data-week]");
    if (bar && Date.now() - droppedAt > 400) {
      const w = current.semaines.find((x) => x.num === Number(bar.dataset.week));
      if (!readOnly && w && w.type !== "course" && !w.envoi) {
        picked = picked === w.lundi ? null : w.lundi;
        drawOut();
      } else out.querySelector(`[data-week-row="${bar.dataset.week}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (!e.target.closest(".pl-chart") && picked) { picked = null; drawOut(); }
  });
  // Sur l'en-tête, refait à chaque plan, et pas sur la page, qui reste : sinon « Enregistrer » et « Supprimer » agissent
  // aussi sur les plans ouverts avant celui-ci
  page.querySelector(".head").addEventListener("click", async (e) => {
    if (e.target.closest("[data-save]")) save(e.target.closest("[data-save]"));
    else if (e.target.closest("[data-drop]") && saved && await ask(`Supprimer le plan « ${saved.titre} » ? Les séances déjà envoyées restent dans ${coachMode ? "son" : "ton"} calendrier.`, "Supprimer")) {
      await rdel(`plans/${saved.id}`);
      unsaved = false;
      toast("Plan supprimé.");
      location.hash = home;
    }
  });
  if (saved) { drawOut(); fill(saved.parametres); }
  if (!readOnly) { compute(); unsaved = false; }  // le plan de mon coach : tel qu'il l'a enregistré
}
