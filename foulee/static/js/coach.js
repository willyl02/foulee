// Coach et élèves, quand le profil est relié au relais du club. Une page par adresse :
//   #/coach                       Mes élèves (coach) ou Mon coach (élève)
//   #/coach/eleve/<id>            la fiche d'un élève (coach)
//   #/coach/eleve/<id>/seance/<c> une séance d'un élève et son fil (coach)
//   #/coach/seance/<c>            une de mes séances partagées et son fil (élève)
//   #/coach/messages?fil=…        la messagerie (les deux)
//   #/coach/proposer              proposer une séance (coach) ; ?groupe=<id>, ?modele=<id> (&edition=1 : le modifier)
//   #/coach/reglages              groupes de niveau, VMA des élèves, bibliothèque de séances types (coach)
//   #/coach/organigramme          le coach, ses groupes de niveau et ses élèves, et la règle des VMA (coach)
//   #/coach/plans                 les plans d'entraînement vers un objectif ; ?eleve=<id> (nouveau), ?id=<id> (coach)
//   #/coach/partage               ce que je partage avec mon coach (élève)
//   #/coach/zones                 mes zones FC : celles de ma montre, celles de Foulée (élève)
//   #/moncoach[/…]                l'administrateur à double casquette, côté élève : les mêmes pages que l'élève
// La double casquette (l'administrateur coach, aussi élève d'un autre coach) : « Mes élèves » (#/coach) et
// « Mon coach » (#/moncoach). Une page qui n'existe que d'un côté choisit le sien ; les messages gardent le côté où
// l'on était (le fil du groupe de son coach, ou ceux de ses élèves).
// Le relevé des nouveautés (toutes les minutes) met à jour le badge de la colonne et prévient d'un message.
import * as api from "./api.js";
import { icon } from "./icons.js";
import { fail, setSide, tabs } from "./coach-ui.js";
import { renderGroup } from "./coach-groupe.js";
import { renderStudent, renderSession } from "./coach-fiche.js";
import { renderMessages } from "./coach-messages.js";
import { renderEditor } from "./coach-proposer.js";
import { renderCoachSettings } from "./coach-reglages.js";
import { renderOrgChart } from "./coach-organigramme.js";
import { renderPlans } from "./coach-plans.js";
import { renderMyCoach, renderAccord, renderMyZones } from "./coach-eleve.js";

// ------------------------------------------------------------ relevé
const watch = { timer: null, unread: 0, repere: null, role: null, toast: null, onBadge: null, busy: false, double: false,
  repereEleve: null, unreadEleve: 0 };

export function coachUnread() { return watch.unread; }
/** Double casquette : les messages non lus côté « Mon coach » (le badge de « Mes élèves » garde les siens). */
export function myCoachUnread() { return watch.unreadEleve; }

const STUDENT_ONLY = new Set(["seance", "partage", "zones"]);
const COACH_ONLY = new Set(["eleve", "proposer", "reglages", "organigramme", "plans"]);
let studentSide = false;  // double casquette : du côté « Mon coach » ?

/** Le côté où l'on est (double casquette) : pour la colonne de gauche. */
export function onStudentSide() { return studentSide; }

function setUnread(n) {
  watch.unread = n;
  watch.onBadge?.(n);
  document.querySelectorAll("[data-coach-unread]").forEach((el) => { el.textContent = n; el.hidden = !n; });
}

async function tick() {
  if (document.hidden || watch.busy || !watch.role) return;
  watch.busy = true;
  try {
    const news = await api.get("/api/coach/r/nouveautes", null, { fresh: true });
    const before = watch.repere;
    if (before !== null && news.repere !== before) {
      const [msgBefore, otherBefore] = before.split("|");
      const [msgNow, otherNow] = news.repere.split("|");
      window.dispatchEvent(new CustomEvent("coach:news", { detail: news }));
      const onMessages = location.hash.startsWith("#/coach/messages");
      if (msgNow !== msgBefore && news.non_lus > watch.unread && !onMessages) {
        watch.toast?.(news.non_lus === 1 ? "Tu as un nouveau message." : `Tu as ${news.non_lus} messages non lus.`);
      }
      if (watch.role === "eleve" && otherNow !== otherBefore) {
        try { await api.post("/api/coach/echange"); } catch (e) { /* le calendrier suivra à la prochaine synchro */ }
        watch.toast?.("Ton coach a mis à jour tes séances : elles sont dans ton calendrier.");
      }
    }
    watch.repere = news.repere;
    if (watch.double) {  // la double casquette : les nouvelles de son coach aussi (côté élève)
      const mine = await api.get("/api/coach/re/nouveautes", null, { fresh: true });
      const was = watch.repereEleve;
      if (was !== null && mine.repere !== was && mine.repere.split("|")[1] !== was.split("|")[1]) {
        try { await api.post("/api/coach/echange"); } catch (e) { /* le calendrier suivra à la prochaine synchro */ }
        watch.toast?.("Ton coach a mis à jour tes séances : elles sont dans ton calendrier.");
      }
      watch.repereEleve = mine.repere;
      watch.unreadEleve = mine.non_lus;
      document.querySelectorAll("[data-mycoach-unread]").forEach((el) => { el.textContent = mine.non_lus; el.hidden = !mine.non_lus; });
    }
    setUnread(news.non_lus);
  } catch (err) {
    if (/session|relié|reconnect/i.test(err.message)) stopWatch();
  } finally {
    watch.busy = false;
  }
}

function stopWatch() { clearInterval(watch.timer); watch.timer = null; watch.role = null; }

/** À lancer au démarrage et après chaque changement de profil ou de lien. */
export function watchCoach(boot, { toast, onBadge } = {}) {
  stopWatch();
  watch.toast = toast || watch.toast;
  watch.onBadge = onBadge || watch.onBadge;
  watch.repere = null;
  watch.repereEleve = null;
  if (!boot?.coach) { setUnread(0); return; }
  watch.role = boot.coach.role;
  watch.double = Boolean(boot.coach.double);
  tick();
  watch.timer = setInterval(tick, 60000);
}

/** Relevé immédiat (après la lecture d'un fil : le badge baisse tout de suite). */
export function pokeCoach() { setTimeout(tick, 300); }

document.addEventListener("visibilitychange", () => { if (!document.hidden && watch.role) tick(); });

// ------------------------------------------------------------ pages
function head(title, sub = "", actions = "") {
  return `<header class="head co-head"><div>${title}${sub ? `<div class="head-sub">${sub}</div>` : ""}</div>${actions ? `<div class="head-tools">${actions}</div>` : ""}</header>`;
}

/** Au téléphone, les onglets débordent : celui qui est ouvert vient en vue (il restait caché hors de l'écran), et la
 *  barre s'efface du côté où il en reste. Chaque page redessine la sienne : on la règle à chaque fois. */
let tabWatch = null;
function watchTabs(page) {
  if (tabWatch) return;
  tabWatch = new MutationObserver(() => {
    const bar = page.querySelector(".co-tabs");
    if (!bar || bar.dataset.ready) return;
    bar.dataset.ready = "1";
    const open = bar.querySelector('[aria-current="page"]');
    if (open) bar.scrollLeft += open.getBoundingClientRect().left - bar.getBoundingClientRect().left - (bar.clientWidth - open.offsetWidth) / 2;
    const edges = () => {
      bar.classList.toggle("more-left", bar.scrollLeft > 4);
      bar.classList.toggle("more-right", bar.scrollWidth - bar.scrollLeft - bar.clientWidth > 4);
    };
    bar.addEventListener("scroll", edges, { passive: true });
    window.ResizeObserver && new ResizeObserver(edges).observe(bar);
    edges();
  });
  tabWatch.observe(page, { childList: true });
}

export async function renderCoachPage(page, boot, { toast, onUnlinked, path = "/coach", params = new URLSearchParams() }) {
  const parts = path.split("/").filter(Boolean).slice(1).map(decodeURIComponent);  // sans « coach »
  watchTabs(page);
  page.innerHTML = `<header class="head"><div><h1>…</h1></div></header><div class="co-page"><p class="computed co-wait">Chargement…</p></div>`;
  let info;
  try {
    info = parts.length ? await api.get("/api/coach", null, { fresh: true }) : await api.post("/api/coach/actualiser");
  } catch (err) {
    try { info = await api.get("/api/coach", null, { fresh: true }); } catch (e) { info = null; }
    if (!info?.relie) { page.querySelector(".co-page").innerHTML = fail(err.message); return; }
  }
  if (!info.relie) {
    page.innerHTML = `<header class="head"><div><h1>Coach et élèves</h1></div></header>
      <div class="co-page">${fail("Ta session est fermée (mot de passe changé, compte retiré…).")}
      <div class="inline-actions"><a class="btn btn-primary" href="#/reglages?section=coach">${icon("settings")}Me reconnecter</a></div></div>`;
    onUnlinked?.();
    return;
  }
  if (info.compte.role === "solo") {  // élève sans coach (il a quitté le sien, ou n'en a pas encore choisi)
    page.innerHTML = `${head("<h1>Mon coach</h1>")}
      <div class="co-page"><section class="coach-card"><p>Tu n'as pas de coach pour l'instant. Choisis-en un dans la liste du club : il verra ce que tu lui partages, et te proposera des séances.</p>
        <div class="inline-actions"><a class="btn btn-primary" href="${info.en_ligne ? "#/mise-en-route?seule=coach" : "#/reglages?section=coach"}">${icon("user")}Choisir un coach</a></div></section></div>`;
    return;
  }
  const double = Boolean(info.compte.double);
  if (!double) studentSide = false;
  else if (path.startsWith("/moncoach")) studentSide = true;
  else if (STUDENT_ONLY.has(parts[0])) studentSide = true;
  else if (!parts.length || COACH_ONLY.has(parts[0])) studentSide = false;
  setSide(studentSide, double);
  document.querySelectorAll(".nav-coach, .nav-moncoach").forEach((a) => {
    if (a.classList.contains("nav-moncoach") === studentSide) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  const role = studentSide ? "eleve" : info.compte.role;
  const ctx = {
    page, boot, info, role, me: info.compte, host: info.adresse.replace(/^https?:\/\//, ""), params, toast,
    head, poke: pokeCoach, refresh: onUnlinked,
    tabs: (active) => tabs(role, active, { unread: studentSide ? watch.unreadEleve : watch.unread }),
  };
  try {
    if (role === "coach") {
      if (parts[0] === "eleve" && /^\d+$/.test(parts[1] || "")) {
        if (parts[2] === "seance" && parts[3]) await renderSession(ctx, Number(parts[1]), parts.slice(3).join("/"));
        else await renderStudent(ctx, Number(parts[1]));
      } else if (parts[0] === "messages") await renderMessages(ctx);
      else if (parts[0] === "proposer") await renderEditor(ctx);
      else if (parts[0] === "reglages") await renderCoachSettings(ctx);
      else if (parts[0] === "organigramme") await renderOrgChart(ctx);
      else if (parts[0] === "plans") await renderPlans(ctx);
      else await renderGroup(ctx);
    } else if (parts[0] === "seance" && parts[1]) await renderSession(ctx, null, parts.slice(1).join("/"));
    else if (parts[0] === "messages") await renderMessages(ctx);
    else if (parts[0] === "partage") await renderAccord(ctx);
    else if (parts[0] === "zones") await renderMyZones(ctx);
    else await renderMyCoach(ctx);
  } catch (err) {
    page.innerHTML = `${head(`<h1>${role === "coach" ? "Mes élèves" : "Mon coach"}</h1>`)}${ctx.tabs("")}<div class="co-page">${fail(err.message)}</div>`;
  }
}
