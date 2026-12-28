// Foulée : chef d'orchestre de l'interface (navigation, vues, tuiles, édition, synchro, thème).
import "./installer.js";  // écoute dès le chargement l'offre d'installation de Chrome et Edge
import * as api from "./api.js";
import { renderAtelier } from "./atelier.js";
import { renderMyPlans } from "./coach-plans.js";
import { renderMesParcours, renderParcours } from "./parcours.js";
import { opensInTab, renderPartnerPage, siteIcon } from "./appli-externe.js";
import * as C from "./charts.js";
import { applyAppearance } from "./apparence.js";
import { shortcuts, tabbarHTML, watchTitle, watchTyping } from "./barre.js";
import { forWhom, keepAlerts } from "./avertir.js";
import { applyBodyColors } from "./bodymap.js";
import * as E from "./editor.js";
import * as F from "./format.js";
import { mayLeave } from "./garde.js";
import { renderHelp } from "./faq.js";
import { renderFeedback } from "./feedback.js";
import { renderOnlineFeedback } from "./feedback-en-ligne.js";
import { icon } from "./icons.js";
import { brandMark, setFavicon } from "./logos.js";
import { logoURL } from "./logo-choice.js";
import { startUpdateAlert } from "./maj.js";
import { renderSettings } from "./settings.js";
import { coachUnread, myCoachUnread, onStudentSide, renderCoachPage, watchCoach } from "./coach.js";
import { coachPageLabel } from "./settings-coach.js";
import { renderChooser, whoButton, wireWho } from "./users.js";
import { renderWelcome } from "./welcome.js";
import { mergeSources, rowSources, sourceText } from "./sources.js";
import { connPills, wireConn } from "./connections.js";
import { canSync, garminAttribution, isOnline, lastData, onlineStrip, wireStrip } from "./en-ligne.js";
import { opensOnStudents } from "./accueil-en-ligne.js";
import { renderOnboarding } from "./mise-en-route.js";
import * as A from "./tiles-activity.js";
import * as G from "./tiles-agenda.js";
import * as R from "./tiles-renfo.js";
import * as T from "./tiles-effet.js";
import * as D from "./tiles-data.js";
import * as O from "./goals.js";
import * as H from "./tiles-home.js";
import * as W from "./tiles-withings.js";
import * as J from "./tiles-jour.js";
import { tellLinked } from "./relier.js";
import { watchTypography } from "./typographie.js";
import { installBulles } from "./bulles.js";

const RENDERERS = {
  kpi: D.kpi, serie: D.serie, charge: D.charge, zones: D.zones, calendrier: D.calendrier, nuage: D.nuage,
  postes: D.postes, objectif: O.objectif, objectifs: O.objectifs, fractions: D.fractions, note: D.note,
  activites: A.activites, derniere_seance: A.derniere_seance, seance_resume: A.seance_resume,
  seance_carte: A.seance_carte, seance_courbes: A.seance_courbes, seance_tours: A.seance_tours, seance_analyse: A.seance_analyse,
  seance_mesures: A.seance_mesures, seance_zones: A.seance_zones,
  renfo: R.renfo, renfo_exercices: R.renfo_exercices, seance_renfo: R.seance_renfo, renfo_equilibre: R.renfo_equilibre, renfo_conseils: R.renfo_conseils,
  seance_renfo_mesures: R.seance_renfo_mesures,
  seance_effet: T.seance_effet,
  profil: H.profil, forme: H.forme, allures: H.allures, semaine: H.semaine, records: H.records, journee: H.journee,
  club: H.club, withings: W.withings, agenda: G.agenda, a_venir: G.a_venir, jour: J.jour,
};
const PERIODS = [[7, "7 j"], [30, "30 j"], [90, "90 j"], [180, "6 mois"], [365, "1 an"], [730, "2 ans"]];
// Tuiles qui ne dépendent pas de la période : une vue faite seulement de celles-ci se passe du sélecteur
const PERIOD_LABEL = Object.fromEntries(PERIODS);
/** La tuile a-t-elle une période (réglage « Période » de son type) ? */
const hasPeriod = (tile) => (state.types[tile.type]?.params || []).some((p) => p.kind === "periode");
/** … et suit-elle le sélecteur de la vue (plutôt qu'une période qui lui est propre) ? */
const followsView = (tile) => hasPeriod(tile) && (!tile.params?.periode || tile.params.periode === "herite");
/** La période de la vue : celle choisie sur cet appareil, sinon celle de la vue (Entraînement : 6 mois…), sinon 90 j. */
function viewDays(view) {
  const saved = Number(store(`foulee-period:${view.id}`));
  if (PERIOD_LABEL[saved]) return saved;
  if (PERIOD_LABEL[view.spec.periode]) return Number(view.spec.periode);
  return Number(store("foulee-period")) || 90;
}
const WIDTHS = [3, 4, 6, 8, 9, 12];
const MAX_H = 8;  // hauteur d'une tuile : de 1 à 8 rangées
const widthPct = (w) => `${Math.round((w / 12) * 100)} %`;
const THEMES = ["auto", "light", "dark"];
const THEME_LABELS = { auto: "Thème : automatique", light: "Thème : clair", dark: "Thème : sombre" };

const state = {
  boot: null, catalog: {}, types: {}, views: [], viewId: null, days: 90, editing: false,
  activityId: null, pass: { token: 0, disposers: [] }, syncTimer: null, dragIndex: null,
  syncPolling: false, connTimer: null,  // synchro suivie depuis cette page ; relecture des pastilles
  fromHash: "",  // dernière page visitée avant le formulaire de retours (jointe au signalement)
};

const $ = (sel, root = document) => root.querySelector(sel);

function store(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value);
  } catch (e) { /* stockage indisponible */ }
  return null;
}

/** ``lien`` : [adresse, texte], pour aller voir ce qui vient de se faire. */
export function toast(text, { error = false, lien = null, geste = null } = {}) {
  const box = document.createElement("div");
  box.className = `toast${error ? " error" : ""}`;
  box.textContent = text;
  box.dataset.text = text;
  [...$("#toasts").children].find((t) => t.dataset.text === text)?.remove();  // le même, encore affiché : pas deux fois
  if (lien) {
    const link = document.createElement("a");
    [link.href, link.textContent] = lien;
    link.onclick = () => box.remove();
    box.append(" ", link);
  }
  if (geste) {  // de quoi revenir dessus, le temps du message : « 5 parcours fermés. Les remettre »
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = geste[0];
    button.onclick = () => { box.remove(); geste[1](); };
    box.append(" ", button);
  }
  $("#toasts").appendChild(box);
  setTimeout(() => box.remove(), error || geste ? 7000 : 4500);
  return box;
}

// =================================================================== démarrage
async function start() {
  try {
    await loadBoot();
  } catch (err) {
    $("#page").innerHTML = `<div class="tile-msg" style="position:static;padding:60px 0">${F.escape(err.message)}${isLocalHost() ? " Relance « foulee web »." : ""}
      <p><button class="btn" type="button">Réessayer</button></p></div>`;
    $("#page button").addEventListener("click", () => location.reload());
    return;
  }
  registerServiceWorker();
  if (state.boot.profil_requis) {
    // Plusieurs profils et aucun choisi sur cet appareil : « Qui utilise Foulée ? », rien d'autre
    document.body.classList.add("choosing");
    paintTheme();
    renderChooser($("#page"), state.boot, { toast });
    return;
  }
  state.days = Number(store("foulee-period")) || 90;
  setupChrome();
  tellLinked(toast);  // de retour de chez Garmin ou COROS
  // « Une nouvelle version est disponible ! » en haut à droite (GitHub revérifié toutes les 3 heures)
  if (!isOnline(state.boot)) startUpdateAlert($("#update-alert"), () => state.boot);  // en ligne : le serveur se met à jour seul
  // Premier lancement (ni clé, ni données) : la page d'accueil guide pas à pas
  if (needsWelcome() && (!location.hash || location.hash === "#/")) history.replaceState(null, "", "#/bienvenue");
  // Foulée en ligne, première connexion : la mise en route (coach, montre, profil, calendrier, objectif)
  else if (isOnline(state.boot) && !state.boot.en_ligne?.mise_en_route && (!location.hash || location.hash === "#/")) history.replaceState(null, "", "#/mise-en-route");
  window.addEventListener("hashchange", async (e) => { if (await mayLeave(e.oldURL)) route(); });
  window.addEventListener("online", () => { if ($("[data-outage]")) retry(); });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (themeChoice() !== "auto") return;
    applyAppearance(state.boot.reglages?.apparence);
    rerender();
  });
  route();
  keepAlerts(state.boot);  // « M'avertir sur ce téléphone » : l'abonnement est-il toujours là ?
  if (state.boot.synchro?.en_cours) pollSync();
  // Pastilles de connexion : revérifiées toutes les 2 minutes et au retour sur l'onglet (synchros automatiques)
  setInterval(refreshConn, 120000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") { refreshConn(); watchClock(); } });
  // L'heure passe pendant que la fenêtre reste ouverte : « il y a… » remis à jour chaque minute, et la page
  // redessinée au changement de jour ou de moment (« Bonjour » / « Bonsoir »)
  state.clockKey = clockKey();
  setInterval(watchClock, 60000);
}

/** Le jour et le moment de la journée tels que la page les affiche (Bonjour de 4 h à 18 h, Bonsoir ensuite). */
function clockKey() {
  const now = new Date();
  return `${F.isoDate(now)} ${now.getHours() >= 4 && now.getHours() < 18 ? "jour" : "soir"}`;
}

/** Chaque minute : les « il y a… » à jour ; au changement de jour ou de moment, la page relue en silence. */
function watchClock() {
  document.querySelectorAll("[data-rel]").forEach((el) => {
    el.textContent = `${el.dataset.relPrefix || ""}${F.relative(el.dataset.rel)}`;
  });
  const key = clockKey();
  if (key === state.clockKey || document.visibilityState !== "visible") return;
  state.clockKey = key;
  quietRefresh();
}

/** Relit le serveur et redessine la page en cours, sauf si on y fait quelque chose (saisie, fenêtre ouverte,
 * vue en modification) : on réessaiera au prochain signal. Garde la position dans la page. */
async function quietRefresh() {
  const busy = state.editing || document.querySelector("dialog[open]") ||
    (document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName));
  if (busy) { state.refreshPending = true; return; }
  state.refreshPending = false;
  api.clearCache();
  try { await loadBoot(); } catch (e) { return; }  // serveur injoignable : au prochain signal
  renderBrand();
  renderStrip();
  renderNav();
  paintFeedbackLink();
  renderSyncLine();
  const y = window.scrollY;
  rerender();
  requestAnimationFrame(() => window.scrollTo(0, y));
}

function noData() { return !state.boot.volumes.daily && !state.boot.volumes.activities && !state.boot.strava?.seances; }

function needsWelcome() {
  const b = state.boot;
  // Ni données ni démo : clé à enregistrer, premier import à lancer, ou ancienne installation à reprendre
  return b.acces === "local" && !b.demo && noData() && store(welcomeKey()) !== "vu";
}

// Chaque profil voit la page d'accueil une fois (le principal garde la clé d'avant les profils)
function welcomeKey() {
  const id = state.boot.utilisateur?.id;
  return !id || id === "p0" ? "foulee-bienvenue" : `foulee-bienvenue-${id}`;
}

function isLocalHost() {
  return ["127.0.0.1", "localhost"].includes(location.hostname);
}

// Sur le serveur (adresse Tailscale en HTTPS), Foulée s'installe comme une appli sur l'écran d'accueil.
// Sur le PC, inutile : l'interface est servie par la machine elle-même.
function registerServiceWorker() {
  if (isLocalHost() || !("serviceWorker" in navigator) || !window.isSecureContext) return;
  navigator.serviceWorker.register("/sw.js").catch(() => { /* l'interface marche aussi sans */ });
}

async function loadBoot() {
  state.boot = await api.get("/api/bootstrap", null, { fresh: true });
  if (state.boot.profil_requis) return;
  api.setProfile(state.boot.utilisateur?.id);
  state.catalog = Object.fromEntries(state.boot.metriques.map((m) => [m.key, m]));
  state.types = Object.fromEntries(state.boot.tuiles.map((t) => [t.type, t]));
  state.views = state.boot.vues;
  C.applyZoneColors(state.boot.reglages?.couleurs_zones);
  applyAppearance(state.boot.reglages?.apparence);
  applyBodyColors(state.boot.reglages?.renfo?.couleurs_carte);
  watchCoach(state.boot, { toast });
}

/** « Revenir en haut » : un bouton rond en bas à droite dès qu'on a bien descendu dans une page longue
 * (Réglages, fiche d'un élève…). */
function setupToTop() {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "to-top";
  button.hidden = true;
  button.title = "Revenir en haut de la page";
  button.setAttribute("aria-label", "Revenir en haut de la page");
  button.innerHTML = icon("moveup");
  button.addEventListener("click", () => {
    const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: smooth ? "smooth" : "auto" });
  });
  document.body.append(button);
  let ticking = false;
  const update = () => { ticking = false; button.hidden = window.scrollY < 700; };
  window.addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } }, { passive: true });
  window.addEventListener("hashchange", () => setTimeout(update, 50));
}

function setupChrome() {
  setupToTop();
  $("#sync-btn").innerHTML = `${icon("sync")}Synchroniser`;
  $("#sync-btn").addEventListener("click", startSync);
  $("#settings-btn").innerHTML = `${icon("settings")}Réglages`;
  $("#settings-btn").addEventListener("click", () => { location.hash = "#/reglages"; closeMenu(); });
  $("#help-link").innerHTML = `${icon("help")}<span>Aide et FAQ</span>`;
  paintFeedbackLink();  // à droite du thème : la colonne garde sa place pour les vues
  document.querySelectorAll("#help-link, #feedback-link").forEach((link) => link.addEventListener("click", closeMenu));
  $("#menu-btn").innerHTML = icon("menu");
  $("#menu-btn").addEventListener("click", toggleMenu);
  // Toucher à côté du menu, ou Échap, le referme : il cachait son propre bouton
  $("#rail-veil").addEventListener("click", closeMenu);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });
  $("#tabbar").addEventListener("click", (e) => {
    if (e.target.closest("[data-menu]")) { toggleMenu(); return; }
    const tab = e.target.closest("a");
    if (!tab) return;
    closeMenu();
    if (tab.getAttribute("href") === location.hash) window.scrollTo({ top: 0, behavior: "smooth" });  // déjà là : on remonte
  });
  watchTyping();
  $("#nav").addEventListener("scroll", markNavMore, { passive: true });
  window.addEventListener("resize", markNavMore);
  $("#theme-btn").addEventListener("click", cycleTheme);
  paintTheme();
  renderBrand();
  renderStrip();
  // Sur téléphone, les pastilles de connexion vont dans la barre du haut (toujours visible)
  paintConn();
  wireConn($(".topbar"), connState, { onSync: startSync });
  renderTopWho();
  renderNav();
  state.paintTitle = watchTitle($("#page"), $("#topbar-title"), () => $('#nav [aria-current="page"] > span')?.textContent || "");
  renderSyncLine();
}

/** La bulle rouge, avec une pastille quand une réponse attend. */
function paintFeedbackLink() {
  const link = $("#feedback-link");
  const n = state.boot.en_ligne?.retours?.non_lus || 0;
  link.innerHTML = `${icon("feedback")}${n ? `<span class="co-badge">${n}</span>` : ""}`;
  link.title = n ? "Une réponse à ton message" : "Un bug, une idée ? Parles-en !";
  link.setAttribute("aria-label", link.title);
}

// La version installée n'est plus suivie : Foulée en ligne prend le relais. Un grand encadré, en haut de chaque page.
const ONLINE_URL = "https://app.foulee-coach.com";
function endOfLife() {
  const mac = /Mac/i.test(navigator.userAgent);
  const remove = mac
    ? "Dans le Finder, ouvre Applications et glisse Foulée dans la corbeille."
    : "Paramètres de Windows → Applications → Applications installées → Foulée → Désinstaller. Windows te demande alors si tu veux effacer aussi tes données de ce PC.";
  return `<section class="eol" role="alert">
    <div class="eol-head">${icon("warning")}<h2>Cette version de Foulée n'est plus suivie</h2></div>
    <p><b>Foulée en ligne prend pleinement le relais</b> : tes séances, ta santé, tes vues et Claude, depuis ton navigateur
      ou ton téléphone, sans rien installer. Cette version installée ne recevra plus de mise à jour ni de correction.</p>
    <ol>
      <li><b>Crée ton compte en ligne</b> avec le code d'inscription que te donne ton coach, puis relie ta montre :
        Foulée en ligne reprend tout seul ton historique Garmin.</li>
      <li><b>Désinstalle ensuite cette version</b>. ${remove}</li>
    </ol>
    <div class="eol-actions"><a class="btn btn-primary" href="${ONLINE_URL}" target="_blank" rel="noopener">Ouvrir Foulée en ligne</a>
      <span>${ONLINE_URL.replace("https://", "")}</span></div>
  </section>`;
}

// Bandeau d'information en haut de page : démo, clé refusée ou absente, pas encore de données
function renderStrip() {
  const b = state.boot;
  if (isOnline(b)) { $("#demo-strip").innerHTML = onlineStrip(b, noData()); wireStrip($("#demo-strip"), { toast, refresh: refreshBoot, redraw: rerender }); return; }
  const local = b.acces === "local";
  const strip = (kind, text, action = "") => `<div class="demo-strip${kind ? ` ${kind}` : ""}">${icon(kind ? "warning" : "info")}<span>${text}</span>${action}</div>`;
  let html = "";
  if (b.demo) {
    html = strip("", "Mode démo : toutes les données sont fictives.",
      local ? `<button class="btn btn-ghost" type="button" data-demo-off>Quitter la démo</button>` : "");
  } else if (b.cle_refusee) {
    html = strip("alert", `Garmin refuse ta clé API depuis le ${F.escape(F.dateTime(b.cle_refusee.depuis))} : la synchro est en pause.`,
      local ? `<a class="btn btn-ghost" href="#/reglages?section=cle">Remplacer la clé</a>` : "");
  } else if (!b.cle) {
    html = noData()
      ? strip("", "Pas encore de clé API Garmin : l'accueil te guide en trois étapes.", local ? `<a class="btn btn-ghost" href="#/bienvenue">Commencer</a>` : "")
      : strip("alert", "Aucune clé API Garmin enregistrée : la synchro est en pause.", local ? `<a class="btn btn-ghost" href="#/reglages?section=cle">Ajouter ma clé</a>` : "");
  } else if (b.withings?.refus) {
    html = strip("alert", "Withings n'accepte plus l'accès de Foulée : la synchro de tes mesures Withings est en pause.",
      local ? `<a class="btn btn-ghost" href="#/reglages?section=withings">Reconnecter Withings</a>` : "");
  } else if (noData()) {
    html = strip("", "Pas encore de données : lance le premier import.", `<a class="btn btn-ghost" href="#/bienvenue">Premier import</a>`);
  }
  $("#demo-strip").innerHTML = endOfLife() + html;
  $("#demo-strip [data-demo-off]")?.addEventListener("click", async () => {
    try {
      await api.post("/api/demo", { actif: false });
      location.hash = "#/";
      location.reload();
    } catch (err) {
      toast(err.message, { error: true });
    }
  });
}

/** Le menu, sur téléphone et tablette : il s'ouvre par « Menu », en bas, ou par ☰. */
function openMenu(open) {
  $("#rail").classList.toggle("open", open);
  $("#rail-veil").hidden = !open;
  document.querySelectorAll("#menu-btn, #tabbar [data-menu]").forEach((b) => b.setAttribute("aria-expanded", String(open)));
  if (open) markNavMore();
}
function toggleMenu() { openMenu(!$("#rail").classList.contains("open")); }
function closeMenu() { if ($("#rail").classList.contains("open")) openMenu(false); }

/** Au téléphone, le compte passe de l'Accueil à la barre du haut : le même bouton, réduit à son image. */
function renderTopWho() {
  state.topWho?.dispose();
  $("#topbar-who").innerHTML = whoButton(state.boot);
  state.topWho = wireWho($("#topbar-who"), state.boot, { toast });
}

function renderTabbar() {
  const tabs = shortcuts({ views: state.views, coach: state.boot?.coach, parcours: isOnline(state.boot) && state.boot.en_ligne?.fonctions?.parcours });
  const onCoach = location.hash.startsWith("#/coach") && !(state.boot?.coach?.double && onStudentSide());
  const isHere = (tab) => (tab.view ? !isOtherPage() && tab.view === state.viewId : tab.unread ? onCoach : location.hash.startsWith(tab.href));
  $("#tabbar").innerHTML = tabbarHTML(tabs, { isHere, unread: coachUnread(), open: $("#rail").classList.contains("open") });
}

// Logo choisi (ou photo de profil) dans la colonne, la barre du téléphone et l'onglet du navigateur
function renderBrand() {
  const profil = state.boot.profil || {};
  document.querySelectorAll(".brand-mark").forEach((box) => { box.innerHTML = brandMark(profil, box.dataset.size ? Number(box.dataset.size) : 28); });
  setFavicon();
}

/** Recharge l'état du serveur (après un réglage qui touche l'en-tête, les horaires…). */
async function refreshBoot() {
  api.clearCache();
  await loadBoot();
  renderBrand();
  renderTopWho();
  renderStrip();
  renderNav();
  renderSyncLine();                     // « Synchroniser » apparaît avec la première source à relire
  paintConn();                          // montre reliée, déliée, ou « pas de montre » : la pastille d'avant ne reste pas
}

// ======================================================================= thème
function themeChoice() { return store("foulee-theme") || "auto"; }

function paintTheme() {
  const choice = themeChoice();
  if (choice === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = choice;
  if (state.boot?.reglages) applyAppearance(state.boot.reglages.apparence);  // le style du thème affiché
  const btn = $("#theme-btn");
  btn.innerHTML = icon("contrast");
  btn.title = THEME_LABELS[choice];
  btn.setAttribute("aria-label", THEME_LABELS[choice]);
}

function setTheme(choice) {
  store("foulee-theme", choice === "auto" ? null : choice);
  paintTheme();
}

function cycleTheme() {
  const next = THEMES[(THEMES.indexOf(themeChoice()) + 1) % THEMES.length];
  setTheme(next);
  toast(THEME_LABELS[next]);
  rerender();
}

// ================================================================== navigation
// Le logo du club (Réglages → Mon club, ou celui diffusé par l'administrateur), à droite du titre « Foulée »
function paintBrandClub() {
  const lib = state.boot?.logotheque;
  const entry = lib?.club ? (lib.logos || []).find((x) => x.id === lib.club) : null;
  document.querySelectorAll("[data-brand-club]").forEach((slot) => {
    slot.hidden = !entry;
    if (!entry) { slot.innerHTML = ""; return; }
    const src = logoURL(entry);
    if (slot.querySelector("img")?.getAttribute("src") !== src) slot.innerHTML = `<img src="${src}" alt="${F.escape(entry.nom)}">`;
    slot.title = entry.nom;
    // Un clic : la vue « Mon club » si elle est dans la colonne, sinon la section « Mon club » des Réglages
    if (slot.tagName === "A") slot.href = (state.views || []).some((v) => v.id === "club") ? "#/vue/club" : "#/reglages?section=club";
  });
}

function renderNav() {
  paintBrandClub();
  const nav = $("#nav");
  const partner = state.boot?.partenaire?.actif ? state.boot.partenaire : null;
  const sites = (state.boot?.sites_externes || []).filter((x) => x.actif);
  const coach = state.boot?.coach;
  // Trois parties, séparées d'un trait : les vues (à réordonner en les glissant), l'application partenaire, le coach
  nav.innerHTML = state.views.map((v, i) => `<button class="nav-item" type="button" data-id="${F.escape(v.id)}" data-index="${i}"
      ${v.id === state.viewId && !isOtherPage() ? 'aria-current="page"' : ""} draggable="true" title="Glisse pour changer l'ordre (ou Alt + ↑ ↓)">
      ${icon(v.icon)}<span>${F.escape(v.name)}</span></button>`).join("")
    + `<button class="nav-item nav-add" type="button" data-new>${icon("plus")}<span>Nouvelle vue</span></button>`
    + (partner || sites.length ? `<div class="nav-sep" role="separator"></div>` : "")
    // Un site qui s'ouvre dans un nouvel onglet : le lien y mène directement
    + (partner ? (opensInTab(partner)
      ? `<a class="nav-item nav-partner" href="${F.escape(partner.adresse)}" target="_blank" rel="noopener">${siteIcon(partner, "partenaire")}<span>${F.escape(partner.nom)}</span>${icon("external")}</a>`
      : `<a class="nav-item nav-partner" href="#/partenaire" ${location.hash.startsWith("#/partenaire") ? 'aria-current="page"' : ""}>${siteIcon(partner, "partenaire")}<span>${F.escape(partner.nom)}</span></a>`) : "")
    + sites.map((x) => opensInTab(x)
      ? `<a class="nav-item nav-site" href="${F.escape(x.adresse)}" target="_blank" rel="noopener">${siteIcon(x)}<span>${F.escape(x.nom)}</span>${icon("external")}</a>`
      : `<a class="nav-item nav-site" href="#/site/${encodeURIComponent(x.id)}" ${location.hash === `#/site/${x.id}` ? 'aria-current="page"' : ""}>${siteIcon(x)}<span>${F.escape(x.nom)}</span></a>`).join("")
    // L'Atelier (composer ses séances) et le coach : ce qu'on prépare, ensemble
    + `<div class="nav-sep" role="separator"></div><a class="nav-item nav-atelier" href="#/atelier" ${location.hash.startsWith("#/atelier") ? 'aria-current="page"' : ""}>${icon("atelier")}<span>Atelier</span></a>`
    // le générateur de parcours, si l'administrateur ne l'a pas retiré (relais/service.py)
    + (isOnline(state.boot) && state.boot.en_ligne?.fonctions?.parcours ? `<a class="nav-item nav-parcours" href="#/parcours" ${location.hash.startsWith("#/parcours") ? 'aria-current="page"' : ""}>${icon("map")}<span>Parcours</span></a>` : "")
    // mes plans d'entraînement : élève, compte sans coach, et coach pour lui-même (ceux de ses élèves sont dans
    // « Mes élèves »)
    + (coach || isOnline(state.boot) ? `<a class="nav-item nav-plans" href="#/plans" ${location.hash.startsWith("#/plans") ? 'aria-current="page"' : ""}>${icon("flag")}<span>${coach?.role === "coach" ? "Mes plans" : "Plans"}</span></a>` : "")
    + (isOnline(state.boot) && state.boot.en_ligne?.compte?.admin ? `<a class="nav-item nav-admin" href="/admin${feedbackToRead() ? "#/retours" : ""}">${icon("settings")}<span>Administration</span>${feedbackToRead() ? `<span class="co-badge nav-badge" title="Des messages à lire">${feedbackToRead()}</span>` : ""}</a>` : "")
    + (coach ? `<a class="nav-item nav-coach" href="#/coach" ${location.hash.startsWith("#/coach") && !(coach.double && onStudentSide()) ? 'aria-current="page"' : ""}>${icon(coach.role === "coach" ? "club" : "user")}<span>${coachPageLabel(coach)}</span><span class="co-badge nav-badge" data-coach-unread ${coachUnread() ? "" : "hidden"}>${coachUnread()}</span></a>` : "")
    // la double casquette (l'administrateur, aussi élève d'un coach) : « Mon coach » en plus de « Mes élèves »
    + (coach?.double ? `<a class="nav-item nav-moncoach" href="#/moncoach" ${location.hash.startsWith("#/moncoach") || (location.hash.startsWith("#/coach") && onStudentSide()) ? 'aria-current="page"' : ""}>${icon("user")}<span>Mon coach</span><span class="co-badge nav-badge" data-mycoach-unread ${myCoachUnread() ? "" : "hidden"}>${myCoachUnread()}</span></a>` : "");
  nav.querySelectorAll("[data-id]").forEach((b) => {
    b.addEventListener("click", () => { location.hash = `#/vue/${encodeURIComponent(b.dataset.id)}`; closeMenu(); });
    wireNavDrag(b);
  });
  nav.querySelectorAll("a.nav-item").forEach((a) => a.addEventListener("click", () => closeMenu()));
  nav.querySelector("[data-new]").addEventListener("click", newView);
  // La rubrique ouverte se voit, même quand la fenêtre est trop basse pour toute la colonne
  nav.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest" });
  markNavMore();
  renderTabbar();
}

/** Pour l'administrateur : les messages « Un bug, une idée ? » qui attendent une réponse. */
function feedbackToRead() { return state.boot.en_ligne?.retours?.a_lire || 0; }

/** Il reste des rubriques plus bas : le bas de la colonne s'efface (app.css, .nav.has-more). */
function markNavMore() {
  const nav = $("#nav");
  nav.classList.toggle("has-more", nav.scrollHeight - nav.scrollTop - nav.clientHeight > 4);
}

/** L'ordre des vues : glisser-déposer dans la colonne, ou Alt + ↑ / ↓ au clavier. */
async function moveView(from, to) {
  if (from === to || from == null || to < 0 || to >= state.views.length) return;
  const before = state.views.map((v) => v.id);
  const [moved] = state.views.splice(from, 1);
  state.views.splice(to, 0, moved);
  renderNav();
  $(`#nav [data-index="${to}"]`)?.focus();
  try {
    await api.post("/api/views/reorder", { ids: state.views.map((v) => v.id) });
  } catch (err) {
    state.views.sort((a, b) => before.indexOf(a.id) - before.indexOf(b.id));
    renderNav();
    toast(err.message, { error: true });
  }
}

function wireNavDrag(item) {
  const clear = () => document.querySelectorAll("#nav .drop-before, #nav .drop-after").forEach((el) => el.classList.remove("drop-before", "drop-after"));
  item.addEventListener("dragstart", (e) => {
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", item.dataset.id);
    item.classList.add("dragging");
    state.navDrag = Number(item.dataset.index);
  });
  item.addEventListener("dragend", () => { item.classList.remove("dragging"); clear(); state.navDrag = null; });
  item.addEventListener("dragover", (e) => {
    if (state.navDrag == null) return;
    e.preventDefault();
    const box = item.getBoundingClientRect();
    const after = e.clientY > box.top + box.height / 2;
    clear();
    item.classList.add(after ? "drop-after" : "drop-before");
  });
  item.addEventListener("dragleave", () => item.classList.remove("drop-before", "drop-after"));
  item.addEventListener("drop", (e) => {
    e.preventDefault();
    const from = state.navDrag;
    if (from == null) return;
    const after = item.classList.contains("drop-after");
    clear();
    let to = Number(item.dataset.index) + (after ? 1 : 0);
    if (from < to) to -= 1;
    moveView(from, to);
  });
  item.addEventListener("keydown", (e) => {
    if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    const from = Number(item.dataset.index);
    moveView(from, from + (e.key === "ArrowUp" ? -1 : 1));
  });
}

function isSettings() { return location.hash.startsWith("#/reglages"); }
/** Une page qui n'est pas une vue : réglages, bienvenue, aide, retours. */
function isOtherPage() { return /^#\/(reglages|bienvenue|mise-en-route|aide|retours|coach|atelier|parcours|plans|partenaire|site\/)/.test(location.hash); }

function markRailLinks(path) {
  [["#help-link", "/aide"], ["#feedback-link", "/retours"]].forEach(([selector, page]) => {
    if (path === page) $(selector).setAttribute("aria-current", "page");
    else $(selector).removeAttribute("aria-current");
  });
}

/** Une notification touchée dit pour quel compte elle est : ce téléphone peut en avoir plusieurs d'ouverts. */
async function openFor({ hash, switchTo, unknown }) {
  history.replaceState(null, "", unknown ? "#/" : hash);
  if (switchTo) {
    try {
      await api.post("/api/utilisateurs/choisir", { id: switchTo });
      location.reload();
      return;
    } catch (err) { toast(err.message, { error: true }); }
  }
  if (unknown) toast("Cette notification est pour un autre compte. Touche ton image, en haut, puis « Ajouter un compte » pour l'ouvrir ici.");
  route();
}

function route() {
  const meant = forWhom(location.hash, state.boot.utilisateurs || []);
  if (meant) { openFor(meant); return; }
  const [path, query] = location.hash.slice(1).split("?");
  const params = new URLSearchParams(query || "");
  const welcome = path === "/bienvenue" || path === "/mise-en-route";   // l'accueil dit déjà tout…
  $("#demo-strip").hidden = welcome && isOnline(state.boot);
  $("#demo-strip").classList.toggle("eol-only", welcome);               // …sauf la fin du suivi de la version installée
  document.body.classList.remove("is-home");
  markRailLinks(path);
  if (path !== "/retours") state.fromHash = location.hash;
  if ((!path || path === "/") && opensOnStudents(state.boot, noData())) { location.replace("#/coach"); return; }
  if (path === "/reglages") { showSettings(params.get("section")); return; }
  if (path === "/bienvenue") { showWelcome(); return; }
  if (path === "/mise-en-route" && isOnline(state.boot)) { showOnboarding(params); return; }
  if (path === "/aide") { showHelp(params); return; }
  if (path === "/retours") { showFeedback(params); return; }
  if (path === "/coach" || path.startsWith("/coach/") || path === "/moncoach" || path.startsWith("/moncoach/")) {
    showCoach(path, params);
    return;
  }
  if (path === "/partenaire") { showPartner(); return; }
  if (path === "/atelier") { showAtelier(params); return; }
  if (path === "/plans") { showPlans(params); return; }
  if (path === "/parcours" || path === "/parcours/mes") { showParcours(path, params); return; }
  if (path === "/objectifs") {  // la vue qui a le centre des objectifs, sinon les Réglages (vue supprimée)
    const goals = state.views.find((v) => v.spec.tuiles.some((t) => t.type === "objectifs"));
    location.replace(goals ? `#/vue/${encodeURIComponent(goals.id)}` : "#/reglages?section=objectif");
    return;
  }
  if (path === "/seance") {  // une séance précise, d'où qu'on vienne (« Mes passages ») : la vue qui en montre le détail
    const target = state.views.find((v) => v.spec.tuiles.some((t) => t.type.startsWith("seance_")));
    location.replace(target ? `#/vue/${encodeURIComponent(target.id)}?seance=${encodeURIComponent(params.get("id") || "")}` : "#/");
    return;
  }
  const siteMatch = path.match(/^\/site\/([^/]+)/);
  if (siteMatch) { showPartner(decodeURIComponent(siteMatch[1])); return; }
  const match = path.match(/^\/vue\/([^/]+)/);
  const wanted = match ? decodeURIComponent(match[1]) : null;
  if (wanted === "aujourdhui" && !state.views.some((v) => v.id === wanted)) {  // une page jusqu'en décembre 2026
    location.replace("#/vue/accueil");
    return;
  }
  const view = state.views.find((v) => v.id === wanted) || state.views[0];
  state.viewId = view?.id || null;
  document.body.classList.toggle("is-home", view === state.views[0]);  // la demande au coach et « À compléter »
  const seance = new URLSearchParams(query || "").get("seance");
  if (seance) state.activityId = seance;
  renderNav();
  renderView();
}

function currentView() { return state.views.find((v) => v.id === state.viewId); }

function rerender() {
  // Formulaires en cours (bienvenue, retours) ou texte sans graphique (aide) : on ne redessine pas
  if (/^#\/(bienvenue|mise-en-route|aide|retours|coach|atelier|parcours|plans|partenaire|site\/)/.test(location.hash)) return;
  if (isSettings()) showSettings(); else renderView();
}

// ======================================================================= vue
function disposePass() {
  state.pass.disposers.forEach((d) => { try { d.dispose(); } catch (e) { /* déjà libéré */ } });
  state.pass = { token: state.pass.token + 1, disposers: [] };
}

function shiftChip() {
  const today = new Date();
  const { week } = F.isoWeek(today);
  const plan = F.dayPlan(today, state.boot.reglages);
  if (!plan.actif) return `<span class="shift-chip">Semaine ${week}</span>`;
  const color = F.shiftColor(plan.poste, state.boot.reglages, C.palette());
  const text = plan.poste ? `${plan.nom}, ${plan.debut}–${plan.fin}` : plan.conges ? plan.conges : plan.nom;
  return `<span class="shift-chip" title="Semaine ISO ${week} (${week % 2 ? "impaire" : "paire"}) : ${F.escape(text)}"><i class="dot" style="background:${color}"></i>Semaine ${week}, ${F.escape(text.charAt(0).toLowerCase() + text.slice(1))}</span>`;
}

async function renderView() {
  disposePass();
  const token = state.pass.token;
  const page = $("#page");
  const view = currentView();
  if (!view) {
    page.innerHTML = `<div class="tile-msg" style="position:static;padding:60px 0">Aucune vue. Crée-en une avec « Nouvelle vue ».</div>`;
    return;
  }
  const needsActivity = view.spec.tuiles.some((t) => t.type.startsWith("seance_"));
  // Le sélecteur ne s'affiche que s'il change quelque chose : au moins une tuile qui suit la période de la vue
  const usesPeriod = state.editing || !view.spec.tuiles.length || view.spec.tuiles.some(followsView);
  state.days = viewDays(view);
  const todayIso = F.isoDate(new Date());
  const edit = `<button class="btn${state.editing ? " btn-primary" : ""}" type="button" data-edit>${icon(state.editing ? "check" : "edit")}${state.editing ? "Terminer" : "Modifier la vue"}</button>`;
  page.innerHTML = `
    <header class="head head-view${usesPeriod || state.editing ? "" : " head-bare"}${state.editing ? " is-editing" : ""}">
      <div class="conn" role="group" aria-label="Connexions">${connPills(connList(), connBusy())}</div>
      <div class="head-name"><h1>${F.escape(view.name)}</h1>
        <div class="head-sub"><span>${F.escape(F.dateLong(todayIso))}</span>${shiftChip()}${garminAttribution(state.boot)}</div></div>
      <div class="head-tools">
        ${usesPeriod ? `<div class="segmented" role="group" aria-label="Période affichée">${PERIODS.map(([d, l]) =>
          `<button type="button" data-days="${d}" aria-pressed="${d === state.days}">${l}</button>`).join("")}</div>` : ""}
        ${edit}
      </div>
      ${view.id === "accueil" && !state.editing ? whoButton(state.boot) : ""}
    </header>
    ${state.editing ? viewBar() : ""}
    ${needsActivity ? '<div class="picker" id="picker"></div>' : ""}
    <div class="grid${state.editing ? " editing" : ""}" id="grid"></div>
    <div class="view-foot">${edit}</div>`;

  page.querySelectorAll("[data-days]").forEach((b) => b.addEventListener("click", () => {
    state.days = Number(b.dataset.days);
    store(`foulee-period:${view.id}`, String(state.days));  // chaque vue garde la sienne
    store("foulee-period", String(state.days));  // et la dernière choisie sert aux vues sans période
    renderView();
  }));
  page.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => {
    state.editing = !state.editing;
    renderNav();
    renderView();
    if (b.closest(".view-foot")) window.scrollTo(0, 0);  // au téléphone, le bouton est en bas et les outils en haut
  }));
  const who = wireWho(page, state.boot, { toast });
  if (who) state.pass.disposers.push(who);
  const conn = wireConn(page.querySelector(".head"), connState, { onSync: startSync });
  if (conn) state.pass.disposers.push(conn);
  if (state.editing) wireViewBar(view);
  if (needsActivity) await renderPicker($("#picker"));
  if (token !== state.pass.token) return;

  const ctx = makeContext(token);
  const grid = $("#grid");
  view.spec.tuiles.forEach((tile, index) => grid.appendChild(renderTile(view, tile, index, ctx)));
  if (state.editing) {
    const add = document.createElement("button");
    add.className = "add-tile";
    add.type = "button";
    add.innerHTML = `${icon("plus")}Ajouter une tuile`;
    add.addEventListener("click", () => addTile(view));
    grid.appendChild(add);
  }
  if (!view.spec.tuiles.length && !state.editing) {
    grid.innerHTML = `<div class="tile" style="grid-column:span 12;grid-row:span 10;--h:1"><div class="tile-msg">Cette vue est vide. Clique sur « Modifier la vue » pour ajouter des tuiles.</div></div>`;
  }
}

function makeContext(token) {
  const bus = new EventTarget();
  const id = state.activityId;
  let detail = null;
  let streams = null;
  const getDetail = () => {
    if (!id) return Promise.resolve(null);
    detail ||= api.get(`/api/activities/${encodeURIComponent(id)}`).catch(() => null);
    return detail;
  };
  return {
    boot: state.boot,
    settings: state.boot.reglages,
    palette: C.palette(),
    bus,
    toast,
    activityId: id,
    /** Enregistre des réglages depuis une tuile, puis redessine la vue. */
    saveSettings: async (patch, done) => {
      try {
        const res = await api.put("/api/settings", patch);
        state.boot.reglages = res.reglages;
        state.boot.objectif = res.objectif;
        if (res.profil_fc) state.boot.profil_fc = res.profil_fc;
        if (res.planning) state.boot.planning = res.planning;
        api.clearCache();
        if (done) toast(done);
        renderView();
      } catch (err) {
        toast(err.message, { error: true });
      }
    },
    /** La vue affichée a-t-elle une tuile de ce type ? */
    viewHas: (type) => !!currentView()?.spec.tuiles.some((t) => t.type === type),
    /** La vue qui contient une tuile de ce type (pour un lien « Gérer »), ou undefined. */
    viewWith: (type) => state.views.find((v) => v.spec.tuiles.some((t) => t.type === type))?.id,
    /** Les objectifs ont changé (centre de gestion) : l'objectif principal sert à d'autres tuiles. */
    goalsChanged: (res, principalChanged) => {
      state.boot.reglages = res.reglages;
      state.boot.objectif = res.objectif;
      api.clearCache();
      if (principalChanged) renderView();
    },
    meta: (key) => state.catalog[key] || state.boot.metriques.find((m) => m.key === key) || { key, label: key, fmt: "num", unit: "" },
    sportLabel: (s) => E.sportLabel(s, state.boot.sports),
    period: (p) => {
      const days = !p?.periode || p.periode === "herite" ? state.days : Number(p.periode);
      const end = new Date();
      return { start: F.isoDate(F.addDays(end, -(days - 1))), end: F.isoDate(end), days };
    },
    activityDetail: getDetail,
    activityStreams: () => {
      if (!id) return Promise.resolve(null);
      streams ||= getDetail().then((d) => (d && d.has_streams === 1
        ? api.get(`/api/activities/${encodeURIComponent(id)}/streams`, { max_points: 2500 }).catch(() => null) : null));
      return streams;
    },
    openActivity: (activityId) => {
      const target = state.views.find((v) => v.spec.tuiles.some((t) => t.type.startsWith("seance_")));
      state.activityId = activityId;
      if (!target) { toast("Ajoute une tuile « Séance » à une vue pour ouvrir le détail des séances."); return; }
      location.hash = `#/vue/${encodeURIComponent(target.id)}?seance=${encodeURIComponent(activityId)}`;
    },
    /** Un jour du calendrier d'entraînement : la vue qui a la tuile « Calendrier d'entraînement », ce jour choisi. */
    openDay: (day) => {
      const here = currentView();
      const target = here?.spec.tuiles.some((t) => t.type === "agenda") ? here
        : state.views.find((v) => v.spec.tuiles.some((t) => t.type === "agenda"));
      if (!target) { toast("Ajoute la tuile « Calendrier d'entraînement » à une vue pour voir le détail de chaque jour."); return; }
      const wanted = `#/vue/${encodeURIComponent(target.id)}?jour=${encodeURIComponent(day)}`;
      if (location.hash === wanted) renderView(); else location.hash = wanted;
    },
    /** Paramètres de l'adresse (« ?jour=… » pour le calendrier). */
    query: new URLSearchParams(location.hash.split("?")[1] || ""),
    token,
  };
}

/** Une tuile s'est effacée : sa voisine de rangée (deux tuiles côte à côte, de même hauteur) prend toute la largeur. */
function widenNeighbour(el) {
  let row = [];
  let used = 0;
  for (const t of el.parentElement?.querySelectorAll(":scope > .tile") || []) {
    const w = Number(t.dataset.w);
    if (used + w > 12) { row = []; used = 0; }
    row.push(t);
    used += w;
    if (used < 12) continue;
    if (row.includes(el)) {
      const [a, b] = row;
      if (row.length === 2 && a.dataset.h === b.dataset.h) (a === el ? b : a).style.gridColumn = "span 12";
      return;
    }
    row = [];
    used = 0;
  }
}

// Les tuiles qu'on lit en entier (un bilan, un tableau de quelques lignes), par opposition à celles faites pour défiler
// (la liste des séances, les tours). Trop basses pour leur contenu, elles cachaient leur fin sans que rien le dise.
const READ_WHOLE = new Set(["records", "postes", "forme", "semaine", "objectif", "objectifs", "club", "withings",
  "renfo", "renfo_exercices", "renfo_equilibre", "renfo_conseils", "seance_renfo", "seance_renfo_mesures",
  "seance_mesures", "seance_zones", "seance_effet"]);
let fitAsked = 0;
function askFit() { cancelAnimationFrame(fitAsked); fitAsked = requestAnimationFrame(fitTiles); }

/** Allonge ces tuiles jusqu'à leur dernière ligne (au plus huit rangées de mieux), et avec elles leurs voisines de
 *  rangée de même hauteur. Pendant la modification de la vue, chacune garde la hauteur réglée ; au téléphone, la mise
 *  en page s'en charge (app.css). */
function fitTiles() {
  const grid = $("#grid");
  if (!grid) return;
  const tiles = [...grid.querySelectorAll(":scope > .tile")].filter((t) => !t.hidden);
  tiles.forEach((t) => { if (t.dataset.grown) { t.style.gridRow = F.rowSpan(t.dataset.h); delete t.dataset.grown; } });
  if (state.editing || matchMedia("(max-width: 900px)").matches) return;
  const row = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--row")) || 140;
  const gap = parseFloat(getComputedStyle(grid).rowGap) || 14;
  // Tout mesurer d'abord : allonger une tuile déplace les suivantes, pas leur contenu
  const wanted = new Map(tiles.map((t) => {
    const body = t.querySelector(".tile-body");
    const hidden = READ_WHOLE.has(t.dataset.type) && body ? body.scrollHeight - body.clientHeight : 0;
    return [t, hidden > 3 ? Math.min(Number(t.dataset.h) + 8, F.rowsFor(t.offsetHeight + hidden, row, gap)) : Number(t.dataset.h)];
  }));
  let line = [];
  let used = 0;
  const flush = () => {
    line.forEach((t) => {
      const h = Math.max(...line.filter((x) => x.dataset.h === t.dataset.h).map((x) => wanted.get(x)));
      if (h > Number(t.dataset.h)) { t.style.gridRow = F.rowSpan(h); t.dataset.grown = "1"; }
    });
    line = [];
    used = 0;
  };
  for (const t of tiles) {
    const w = Number(t.dataset.w);
    if (used + w > 12) flush();
    line.push(t);
    used += w;
  }
  flush();
}

function renderTile(view, tile, index, ctx) {
  const renderer = RENDERERS[tile.type];
  const type = state.types[tile.type];
  const el = document.createElement("section");
  el.className = `tile tile--${tile.type}`;
  el.style.gridColumn = `span ${tile.w}`;
  el.style.gridRow = F.rowSpan(tile.h);
  el.style.setProperty("--h", tile.h);  // hauteur utilisée sur téléphone
  Object.assign(el.dataset, { w: tile.w, h: tile.h, type: tile.type });
  if (!renderer || !type) {
    el.innerHTML = `<div class="tile-msg">Type de tuile inconnu : ${F.escape(tile.type)}</div>`;
    return el;
  }
  const title = tile.titre || renderer.title(tile.params, ctx);
  el.setAttribute("aria-label", title);
  // Une tuile à période fixe dans une vue qui a son sélecteur : on le dit, sinon le sélecteur semble en panne
  const fixed = hasPeriod(tile) && !followsView(tile) && view.spec.tuiles.some(followsView)
    ? `<span class="tile-fixed" title="Période propre à cette tuile : le sélecteur de la vue ne la change pas (Modifier la vue pour la changer).">${icon("lock")}${F.escape(PERIOD_LABEL[tile.params.periode] || `${tile.params.periode} j`)}</span>` : "";
  el.innerHTML = `${renderer.ownHead ? "" : `<div class="tile-head"><h2 class="tile-title" title="${F.escape(title)}">${F.escape(title)}</h2>${fixed}<span class="tile-src" hidden></span><span class="tile-sub"></span></div>`}
    <div class="tile-body"></div>${state.editing ? tileTools(tile) : ""}`;
  const body = el.querySelector(".tile-body");
  // Sources des chiffres (Garmin, Strava, Withings), d'après les réponses de chaque requête de la tuile
  let sources = [];
  const paintSources = () => {
    const text = sourceText(sources);
    if (!text || renderer.ownSource) return;
    let src = el.querySelector(".tile-src");
    if (!src) {  // tuile qui dessine son propre en-tête (les allures, la journée en détail…) : la source en haut à droite
      src = document.createElement("span");
      src.className = "tile-src tile-src-corner";
      el.appendChild(src);
    }
    src.textContent = text;
    src.title = `Données : ${text}`;
    src.hidden = false;
  };
  const noteSources = (list) => { sources = mergeSources(sources, list); paintSources(); };
  const tileCtx = {
    ...ctx,
    /** api.get, en notant d'où viennent les données reçues (mention à côté du titre). */
    get: (path, params, options) => api.get(path, params, options).then((res) => {
      if (Array.isArray(res)) noteSources(rowSources(res));
      else if (res?.sources) noteSources(res.sources);
      return res;
    }),
    noteSources,
    sub: (text) => { const s = el.querySelector(".tile-sub"); if (s) { s.textContent = text; s.title = text; } },
    /** La tuile n'a rien à montrer ici (séance sans renfo…) : elle s'efface, sauf pendant la modification de la vue. */
    hide: () => {
      if (state.editing || el.hidden) return;
      el.hidden = true;
      widenNeighbour(el);
    },
  };
  D.message(body, "Chargement…");
  const keep = (disposable) => {
    if (ctx.token !== state.pass.token) disposable.dispose();
    else state.pass.disposers.push(disposable);
  };
  Promise.resolve()
    .then(() => renderer.render(body, tile.params, tileCtx, tile, keep))
    .then(paintSources)  // l'en-tête propre à la tuile vient d'être dessiné : la source y trouve sa place
    .then(() => {
      askFit();
      const content = READ_WHOLE.has(tile.type) && body.firstElementChild;
      if (!content || !window.ResizeObserver) return;
      const seen = new ResizeObserver(askFit);  // un détail qu'on ouvre, la fenêtre qu'on rétrécit
      seen.observe(content);
      keep({ dispose: () => seen.disconnect() });
    })
    .catch((err) => {
      if (err.panne) { showOutage(err.message); D.message(body, "Pas de données pour l'instant."); return; }
      D.message(body, `Impossible d'afficher cette tuile : ${err.message}`);
    });
  if (state.editing) wireTileTools(view, el, index);
  return el;
}

/** Réseau coupé, serveur qui redémarre, maintenance : dit une fois, en haut de la page, avec de quoi réessayer ; et
 *  la page se relit d'elle-même au retour du réseau. */
function showOutage(text) {
  if ($("[data-outage]")) return;
  $("#page").insertAdjacentHTML("afterbegin", `<div class="outage" data-outage role="alert">${icon("warning")}<span>${F.escape(text)}</span>
    <button class="btn" type="button">Réessayer</button></div>`);
  $("[data-outage] button").addEventListener("click", retry);
}
function retry() { api.clearCache(); route(); }

// =================================================================== édition
function viewBar() {
  return `<div class="view-bar">
    <button class="btn" type="button" data-add>${icon("plus")}Ajouter une tuile</button>
    <button class="btn btn-ghost" type="button" data-rename>${icon("edit")}Renommer</button>
    <button class="btn btn-ghost" type="button" data-duplicate>${icon("copy")}Dupliquer</button>
    <button class="btn btn-ghost" type="button" data-export>${icon("download")}Exporter</button>
    <button class="btn btn-ghost" type="button" data-import>${icon("upload")}Importer une vue</button>
    <span class="spacer"></span>
    <button class="btn btn-ghost btn-danger" type="button" data-delete>${icon("trash")}Supprimer la vue</button>
    <input type="file" accept="application/json,.json" hidden data-file>
  </div>`;
}

function wireViewBar(view) {
  const bar = $(".view-bar");
  bar.querySelector("[data-add]").addEventListener("click", () => addTile(view));
  bar.querySelector("[data-rename]").addEventListener("click", async () => {
    const res = await E.editView(view, state.boot);
    if (!res) return;
    await saveView({ ...view, ...res });
    renderNav();
  });
  bar.querySelector("[data-duplicate]").addEventListener("click", async () => {
    const created = await api.post("/api/views", { name: `${view.name} (copie)`, icon: view.icon, spec: view.spec });
    state.views.push(created);
    location.hash = `#/vue/${encodeURIComponent(created.id)}`;
    toast("Vue dupliquée.");
  });
  bar.querySelector("[data-export]").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify({ foulee_vue: 1, name: view.name, icon: view.icon, spec: view.spec }, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `foulee-vue-${view.id}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  });
  const file = bar.querySelector("[data-file]");
  bar.querySelector("[data-import]").addEventListener("click", () => file.click());
  file.addEventListener("change", async () => {
    const picked = file.files[0];
    file.value = "";  // le même fichier, choisi de nouveau, doit se relire
    if (!picked) return;
    let data = null;
    try { data = JSON.parse(await picked.text()); } catch (err) { /* pas du JSON : le message d'en dessous */ }
    if (!data?.spec?.tuiles) { toast("Ce fichier n'est pas une vue Foulée (celle que donne « Exporter »).", { error: true }); return; }
    try {
      const created = await api.post("/api/views", { name: data.name || "Vue importée", icon: data.icon, spec: data.spec });
      state.views.push(created);
      location.hash = `#/vue/${encodeURIComponent(created.id)}`;
      toast("Vue importée.");
    } catch (err) {
      toast(`Import impossible : ${err.message}`, { error: true });
    }
  });
  bar.querySelector("[data-delete]").addEventListener("click", async () => {
    const ok = await E.confirm("Supprimer cette vue ?", `« ${view.name} » disparaîtra de la navigation. Tes données ne sont pas touchées.`, "Supprimer la vue");
    if (!ok) return;
    await api.del(`/api/views/${encodeURIComponent(view.id)}`);
    state.views = state.views.filter((v) => v.id !== view.id);
    state.editing = false;
    location.hash = state.views[0] ? `#/vue/${encodeURIComponent(state.views[0].id)}` : "#/";
    renderNav();
    toast("Vue supprimée.");
  });
}

function tileTools(tile) {
  // largeur et hauteur : un petit compteur chacune (− valeur +), en % de la largeur et en rangées
  const stepper = (kind, ic, label, value, canDown, canUp) => `<span class="tt-step" title="${label}">${icon(ic)}
    <button type="button" data-tool="${kind}-" aria-label="${label} : moins" ${canDown ? "" : "disabled"}>${icon("minus")}</button>
    <b aria-live="polite">${value}</b>
    <button type="button" data-tool="${kind}+" aria-label="${label} : plus" ${canUp ? "" : "disabled"}>${icon("plus")}</button></span>`;
  const wi = WIDTHS.indexOf(tile.w);
  return `<div class="tile-tools" role="toolbar" aria-label="Outils de la tuile">
    <button type="button" data-tool="left" title="Déplacer avant" aria-label="Déplacer avant">${icon("left")}</button>
    <button type="button" data-tool="right" title="Déplacer après" aria-label="Déplacer après">${icon("right")}</button>
    ${stepper("width", "width", "Largeur", widthPct(tile.w), wi > 0, wi < WIDTHS.length - 1)}
    ${E.OWN_HEIGHT.has(tile.type) ? "" : stepper("height", "height", "Hauteur (rangées, au dixième)", F.rows(tile.h), tile.h > 1, tile.h < MAX_H)}
    <button type="button" data-tool="edit" title="Régler" aria-label="Régler la tuile">${icon("settings")}</button>
    <button type="button" data-tool="delete" title="Retirer" aria-label="Retirer la tuile">${icon("trash")}</button>
  </div>`;
}

function wireTileTools(view, el, index) {
  const tiles = view.spec.tuiles;
  const tile = tiles[index];
  el.querySelector(".tile-tools").addEventListener("click", async (e) => {
    const tool = e.target.closest("[data-tool]")?.dataset.tool;
    if (!tool) return;
    if (tool === "left" && index > 0) [tiles[index - 1], tiles[index]] = [tiles[index], tiles[index - 1]];
    else if (tool === "right" && index < tiles.length - 1) [tiles[index + 1], tiles[index]] = [tiles[index], tiles[index + 1]];
    else if (tool === "width+" || tool === "width-") {
      const i = WIDTHS.indexOf(tile.w) + (tool === "width+" ? 1 : -1);
      if (i < 0 || i >= WIDTHS.length) return;
      tile.w = WIDTHS[i];
    } else if (tool === "height+" || tool === "height-") {
      const h = Math.round((tile.h + (tool === "height+" ? 0.1 : -0.1)) * 10) / 10;   // au dixième de rangée
      if (h < 1 || h > MAX_H) return;
      tile.h = h;
    }
    else if (tool === "edit") {
      const res = await E.editTile(tile, state.types[tile.type], state.boot);
      if (!res) return;
      Object.assign(tile, res);
      if (!res.titre) delete tile.titre;
    } else if (tool === "delete") {
      tiles.splice(index, 1);
    } else return;
    await saveView(view);
  });
  el.setAttribute("draggable", "true");
  el.addEventListener("dragstart", (e) => {
    if (e.target.closest(".tile-tools")) return;
    state.dragIndex = index;
    e.dataTransfer.effectAllowed = "move";
    el.classList.add("is-dragging");
  });
  el.addEventListener("dragend", () => {
    el.classList.remove("is-dragging");
    document.querySelectorAll(".drop-before,.drop-after").forEach((x) => x.classList.remove("drop-before", "drop-after"));
  });
  el.addEventListener("dragover", (e) => {
    e.preventDefault();
    const rect = el.getBoundingClientRect();
    const after = e.clientX > rect.left + rect.width / 2;
    el.classList.toggle("drop-after", after);
    el.classList.toggle("drop-before", !after);
  });
  el.addEventListener("dragleave", () => el.classList.remove("drop-before", "drop-after"));
  el.addEventListener("drop", async (e) => {
    e.preventDefault();
    const from = state.dragIndex;
    if (from == null) return;
    const rect = el.getBoundingClientRect();
    let to = index + (e.clientX > rect.left + rect.width / 2 ? 1 : 0);
    const [moved] = tiles.splice(from, 1);
    if (from < to) to -= 1;
    tiles.splice(to, 0, moved);
    state.dragIndex = null;
    await saveView(view);
  });
}

async function addTile(view) {
  const type = await E.pickTileType(state.boot);
  if (!type) return;
  const def = state.types[type];
  const draft = {
    type, w: def.taille.w, h: def.taille.h,
    params: Object.fromEntries(def.params.map((p) => [p.key, structuredClone(p.default)])),
  };
  if (def.params.length) {
    const res = await E.editTile(draft, def, state.boot);
    if (!res) return;
    Object.assign(draft, res);
    if (!res.titre) delete draft.titre;
  }
  view.spec.tuiles.push(draft);
  await saveView(view);
  toast(`Tuile « ${def.label} » ajoutée.`);
}

async function saveView(view) {
  try {
    const saved = await api.put(`/api/views/${encodeURIComponent(view.id)}`, { name: view.name, icon: view.icon, spec: view.spec });
    const i = state.views.findIndex((v) => v.id === view.id);
    state.views[i] = { ...state.views[i], ...saved };
  } catch (err) {
    toast(`Enregistrement impossible : ${err.message}`, { error: true });
  }
  renderView();
}

async function newView() {
  closeMenu();
  const res = await E.editView(null, state.boot);
  if (!res) return;
  const created = await api.post("/api/views", { name: res.name, icon: res.icon, spec: { tuiles: [] } });
  state.views.push(created);
  state.editing = true;
  location.hash = `#/vue/${encodeURIComponent(created.id)}`;
}

// ============================================================ choix de séance
async function renderPicker(box) {
  let list = [];
  try { list = await api.get("/api/activities", { limit: 80 }); } catch (e) { list = []; }
  if (!list.length) {
    box.innerHTML = `<span class="tile-sub">Aucune séance pour l'instant.</span>`;
    state.activityId = null;
    return;
  }
  if (!state.activityId) state.activityId = list[0].id;
  if (!list.some((a) => a.id === state.activityId)) {
    try {
      const one = await api.get(`/api/activities/${encodeURIComponent(state.activityId)}`, { fetch: 0 });
      list.unshift(one);
    } catch (e) { state.activityId = list[0].id; }
  }
  const index = list.findIndex((a) => a.id === state.activityId);
  const option = (a) => `${F.dateShort(a.date)} : ${a.name || a.sport_label}${a.distance_m ? `, ${F.dec1(a.distance_m / 1000)} km` : ""}`;
  box.innerHTML = `
    <button class="btn btn-ghost icon-btn" type="button" data-step="1" aria-label="Séance précédente" ${index >= list.length - 1 ? "disabled" : ""}>${icon("left")}</button>
    <select aria-label="Séance affichée">${list.map((a) => `<option value="${F.escape(a.id)}" ${a.id === state.activityId ? "selected" : ""}>${F.escape(option(a))}</option>`).join("")}</select>
    <button class="btn btn-ghost icon-btn" type="button" data-step="-1" aria-label="Séance suivante" ${index <= 0 ? "disabled" : ""}>${icon("right")}</button>`;
  const go = (id) => { location.hash = `#/vue/${encodeURIComponent(state.viewId)}?seance=${encodeURIComponent(id)}`; };
  box.querySelector("select").addEventListener("change", (e) => go(e.target.value));
  box.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => {
    const next = list[index + Number(b.dataset.step)];
    if (next) go(next.id);
  }));
}

// ============================================================== aide et retours
function showHelp(params) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  renderHelp($("#page"), state.boot, { query: params.get("q") || "", theme: params.get("theme") || "", question: params.get("question") || "" });
}

function showCoach(path = "/coach", params = new URLSearchParams()) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  renderCoachPage($("#page"), state.boot, { toast, path, params, onUnlinked: async () => { await refreshBoot(); renderNav(); } });
}

function showPartner(siteId = null) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  renderPartnerPage($("#page"), state.boot, { siteId, keep: (disposable) => state.pass.disposers.push(disposable) });
}

function showAtelier(params) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  renderAtelier($("#page"), state.boot, { toast, params });
}

function showPlans(params) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  renderMyPlans($("#page"), state.boot, { toast, params });
}

function showParcours(path, params) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  const draw = path === "/parcours/mes" ? renderMesParcours : renderParcours;
  draw($("#page"), state.boot, { toast, params, sync: startSync, keep: (disposable) => state.pass.disposers.push(disposable) });
}

function showFeedback(params) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  window.scrollTo(0, 0);
  (isOnline(state.boot) ? renderOnlineFeedback : renderFeedback)($("#page"), state.boot, {
    toast,
    from: state.fromHash,
    kind: params.get("type") || "",
    keep: (disposable) => state.pass.disposers.push(disposable),
    onSeen: () => { state.boot.en_ligne.retours.non_lus = 0; paintFeedbackLink(); renderStrip(); },
  });
}

// =================================================================== réglages
function showOnboarding(params) {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  renderOnboarding($("#page"), state.boot, {
    toast, params,
    refreshBoot: async () => { await refreshBoot(); return state.boot; },
    onDone: async (where) => { await refreshBoot(); location.hash = where || "#/"; },
  });
}

function showWelcome() {
  disposePass();
  state.editing = false;
  closeMenu();
  renderNav();
  renderWelcome($("#page"), state.boot, {
    toast,
    onImport: () => pollSync(),
    onDone: () => { store(welcomeKey(), "vu"); location.hash = "#/"; },
  });
}

function showSettings(section = null) {
  disposePass();
  state.editing = false;
  renderNav();
  renderSettings($("#page"), state.boot, {
    toast,
    section,
    onSaved: (res) => {
      state.boot.reglages = res.reglages;
      if (res.objectif) state.boot.objectif = res.objectif;
      if (res.profil_fc) state.boot.profil_fc = res.profil_fc;
      if (res.planning) state.boot.planning = res.planning;
      api.clearCache();
    },
    onProfile: (profil) => {
      state.boot.profil = profil;
      // le bouton du compte (Accueil, barre du téléphone) : la nouvelle photo, le nouveau prénom, sans recharger la page
      const me = (state.boot.utilisateurs || []).find((u) => u.courant);
      if (me) Object.assign(me, { prenom: profil.prenom_affiche || me.prenom, photo: profil.photo, photo_maj: profil.photo_maj, logo: profil.logo });
      renderBrand();
      renderTopWho();
    },
    getTheme: themeChoice,
    setTheme,
    refreshBoot: async (again) => { await refreshBoot(); if (again) showSettings(again); return state.boot; },
    startSync,
    resetViews: async () => {
      const ok = await E.confirm("Restaurer les vues d'origine ?", "Les vues fournies avec Foulée (dont l'Accueil) reprennent leur contenu de départ. Tes vues personnelles ne bougent pas.", "Restaurer");
      if (!ok) return;
      state.views = await api.post("/api/views/reset");
      renderNav();
      toast("Vues d'origine restaurées.");
    },
  });
}

// ===================================================================== synchro
function renderSyncLine(job) {
  const line = $("#sync-line");
  const bar = $("#sync-progress");
  const s = state.boot.synchro || {};
  if (job?.en_cours) {
    line.innerHTML = `<strong>Synchro en cours</strong><br>${F.escape(job.message || "")}`;
    bar.hidden = false;
    bar.firstElementChild.style.width = `${Math.round((job.progression || 0) * 100)}%`;
    $("#sync-btn").disabled = true;
    return;
  }
  bar.hidden = true;
  $("#sync-btn").disabled = false;
  if (state.boot.demo) { line.innerHTML = "Données fictives : la synchro est désactivée en mode démo."; return; }
  // En ligne, la montre envoie ses données d'elle-même : la clé API n'est qu'un plus (historique)
  const online = isOnline(state.boot);
  $("#sync-btn").hidden = !canSync(state.boot);
  if (!canSync(state.boot)) {
    const sent = lastData(state.boot);
    line.innerHTML = sent ? `Dernières données <strong data-rel="${F.escape(sent)}">${F.escape(F.relative(sent))}</strong>` : "";
    return;
  }
  if (!state.boot.cle && !online) {
    line.innerHTML = state.boot.acces === "local" ? `Aucune clé API : <a href="#/reglages?section=cle">ajoute-la</a>.` : "Aucune clé API enregistrée.";
    return;
  }
  if (state.boot.cle_refusee && !online) {
    line.innerHTML = `<strong>Synchro en pause</strong><br>Garmin refuse la clé API.`;
    return;
  }
  const last = s.derniere_reussie;
  line.innerHTML = last ? `Dernière synchro <strong data-rel="${F.escape(last)}">${F.escape(F.relative(last))}</strong>` : "Jamais synchronisé";
  if (s.derniere?.statut === "echec") line.innerHTML += "<br>La dernière tentative a échoué.";
}

/** Lance la synchro de toutes les sources, ou des seules sources données (pastille du calendrier). */
async function startSync(sources = null) {
  const only = Array.isArray(sources) && sources.length ? sources : null;  // (un clic passe un évènement)
  try {
    const res = await api.post("/api/sync", only ? { sources: only } : undefined);
    if (!res.lance) { toast(res.message); return; }
    pollSync();
  } catch (err) {
    toast(`Synchro impossible : ${err.message}`, { error: true });
  }
}

function pollSync() {
  clearTimeout(state.syncTimer);
  state.syncPolling = true;
  paintConn();
  const tick = async () => {
    let status;
    try { status = await api.get("/api/sync", null, { fresh: true }); } catch (e) { state.syncTimer = setTimeout(tick, 3000); return; }
    const job = status.job;
    if (job.en_cours || status.en_cours) {
      renderSyncLine({ en_cours: true, message: job.message, progression: job.progression });
      state.syncTimer = setTimeout(tick, 1500);
      return;
    }
    state.syncPolling = false;
    if (job.erreur) toast(`Synchro impossible : ${job.erreur}`, { error: true });
    else if (job.resultat) syncToast(job.resultat.sources || {});
    api.clearCache();
    await loadBoot();
    renderStrip();
    renderSyncLine();
    renderNav();
    paintConn();
    // Sur les Réglages, la page reste en place (saisie en cours, position) : le panneau Withings suit seul
    if (!isSettings()) rerender();
  };
  tick();
}

// ------------------------------------------------------------ pastilles de connexion
function connBusy() { return Boolean(state.syncPolling || state.boot.synchro?.en_cours); }

/** Les sources à montrer : à qui n'a pas de montre Garmin, une pastille « Garmin » rouge n'apprend rien. */
function connList() {
  const list = state.boot.connexions || [];
  const absent = (c) => c.bloque && (c.cle === "garmin" || (c.cle === "coros" && !state.boot.en_ligne.coros?.relie));
  return state.boot.en_ligne?.sans_montre ? list.filter((c) => !absent(c)) : list;
}

function connState() {
  return { list: connList(), busy: connBusy(), demo: state.boot.demo, local: state.boot.acces === "local" };
}

/** Redessine les pastilles (en-tête de la vue, barre du téléphone), sauf celles dont le détail est ouvert. */
function paintConn() {
  document.querySelectorAll("#page .head > .conn, .topbar > .conn").forEach((box) => {
    if (!box.querySelector(".conn-pill[aria-expanded='true']")) box.innerHTML = connPills(connList(), connBusy());
  });
}

/** État des sources relu sans recharger la page : une synchro automatique a pu passer entre-temps. */
async function refreshConn() {
  if (document.visibilityState !== "visible" || state.syncPolling || !state.boot || state.boot.profil_requis) return;
  clearTimeout(state.connTimer);
  let status;
  try { status = await api.get("/api/sync", null, { fresh: true }); } catch (e) { return; }  // serveur injoignable : plus tard
  if (state.syncPolling) return;
  const { connexions, en_cours: busy, derniere_reussie: lastOk, derniere: last } = status;
  const before = state.boot.synchro?.derniere_reussie;
  if (connexions) state.boot.connexions = connexions;
  state.boot.synchro = { ...state.boot.synchro, en_cours: busy, derniere_reussie: lastOk, derniere: last };
  paintConn();
  renderSyncLine(busy ? { en_cours: true, message: "Synchro automatique" } : undefined);
  if (busy) { state.connTimer = setTimeout(refreshConn, 15000); return; }
  // Une synchro automatique vient de finir (ou une page en attente) : ses nouvelles données, sans F5
  if ((lastOk && lastOk !== before) || state.refreshPending) quietRefresh();
}

/** Bilan d'une synchro, source par source (Garmin, COROS, Withings, Strava, calendrier), dans un seul message. */
function syncToast(sources) {
  const { garmin: g, coros: o, withings: w, strava: s, calendrier: c } = sources;
  const several = [g, o, w, s, c].filter(Boolean).length > 1;
  const done = [];
  const failed = [];
  if (g?.erreur) failed.push(several ? `Garmin : ${g.erreur}` : g.erreur);
  else if (g) done.push(`${F.count(g.seances_nouvelles || 0, "nouvelle séance", "nouvelles séances")}${g.fit ? `, ${F.count(g.fit, "fichier")} FIT${g.restent ? ` (encore ${F.int(g.restent)} à reprendre)` : ""}` : ""}${g.erreurs?.length ? `, ${F.count(g.erreurs.length, "alerte")} dans le journal` : ""}`);
  if (o?.erreur) failed.push(several ? `COROS : ${o.erreur}` : o.erreur);
  else if (o) done.push(`${several ? "COROS : " : ""}${F.count(o.seances || 0, "nouvelle séance", "nouvelles séances")}${o.fichiers ? `, ${F.count(o.fichiers, "fichier")}` : ""}${o.erreurs?.length ? `, ${F.count(o.erreurs.length, "alerte")} (${o.erreurs[0]})` : ""}`);
  if (w?.erreur) failed.push(several ? `Withings : ${w.erreur}` : w.erreur);
  else if (w) done.push(`mesures Withings à jour${w.erreurs?.length ? ` (${F.count(w.erreurs.length, "alerte")} dans le journal)` : ""}`);
  if (s?.erreur) failed.push(several ? `Strava : ${s.erreur}` : s.erreur);
  else if (s) done.push("séances Strava à jour");
  if (c?.erreur) failed.push(several ? `Calendrier : ${c.erreur}` : c.erreur);
  else if (c) done.push(`calendrier à jour (${F.count(c.a_venir || 0, "séance ou course", "séances ou courses")} à venir)`);
  if (!failed.length) toast(`Synchro terminée : ${done.join(" ; ") || "rien de nouveau"}.`);
  else if (!done.length) toast(`Synchro impossible : ${failed.join(" ; ")}`, { error: true });
  else toast(`Synchro partielle : ${done.join(" ; ")}. ${failed.join(" ; ")}`, { error: true });
}

watchTypography();
installBulles();
start();
