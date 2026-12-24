// Foulée en ligne (app.<domaine>, voir enligne.py) : la rubrique « Mon compte en ligne » des Réglages (compte,
// montre Garmin, accord pour recevoir ses données), le bandeau du haut, et la mention « Garmin [modèle] » qu'exige
// Garmin sous le titre de chaque vue qui montre ses données.
import * as api from "./api.js";
import * as F from "./format.js";
import { homeNews, listsWatch, wireHomeNews } from "./accueil-en-ligne.js";
import { WATCH_STEPS, tutorial, wireTutorials } from "./tuto.js";
import { icon } from "./icons.js";
import { ask, askErase } from "./fenetres.js";

export const isOnline = (boot) => boot?.machine === "en_ligne";

/** Sous le titre d'une vue : la source des données (« Garmin Forerunner 970 »), visible, jamais en infobulle. */
export function garminAttribution(boot) {
  if (!isOnline(boot)) return "";
  return `<span class="garmin-attr">Données : ${F.escape(boot.en_ligne?.appareil || "Garmin")}</span>`;
}

/** Le bandeau du haut, en ligne : ce qu'il reste à faire pour recevoir ses données. */
const SEEN = "foulee-annonce-fermee";

/** L'annonce du club (page d'administration), tant que ce navigateur ne l'a pas fermée. */
function announcement(boot) {
  const a = boot.en_ligne?.annonce;
  let closed = null;
  try { closed = localStorage.getItem(SEEN); } catch (e) { /* navigation privée : elle reste affichée */ }
  if (!a || closed === a.id) return "";
  return `<div class="demo-strip club-news">${icon("club")}<span><b>Le club :</b> ${F.escape(a.texte)}</span>
    ${a.lien ? `<a class="btn btn-ghost" href="${F.escape(a.lien)}" target="_blank" rel="noopener">${icon("external")}Voir</a>` : ""}
    <button class="btn btn-ghost icon-btn" type="button" data-annonce-off="${F.escape(a.id)}" title="Fermer l'annonce" aria-label="Fermer l'annonce">${icon("close")}</button></div>`;
}

/** Le bandeau du haut, en ligne : l'annonce du club, la maintenance (vue par l'administrateur), puis la montre. */
export function onlineStrip(boot, empty) {
  return (boot.en_ligne?.maintenance ? `<div class="demo-strip alert">${icon("warning")}<span>Maintenance en cours : Foulée en ligne est fermé aux autres comptes.</span><a class="btn btn-ghost" href="/admin">Administration</a></div>` : "")
    + announcement(boot) + homeNews(boot) + watchStrip(boot, empty);
}

/** Ferme l'annonce affichée dans ce navigateur (bouton × du bandeau). */
export function wireStrip(box, ctx) {
  wireHomeNews(box, ctx);
  box.querySelector("[data-annonce-off]")?.addEventListener("click", (e) => {
    try { localStorage.setItem(SEEN, e.currentTarget.dataset.annonceOff); } catch (err) { /* rien à retenir */ }
    e.currentTarget.closest(".club-news")?.remove();
  });
}

function watchStrip(boot, empty) {
  const g = boot.en_ligne?.garmin || {};
  const go = (text) => `<a class="btn btn-ghost" href="#/reglages?section=en-ligne">${text}</a>`;
  const strip = (kind, text, action) => `<div class="demo-strip${kind ? ` ${kind}` : ""}">${icon(kind === "alert" ? "warning" : "info")}<span>${text}</span>${action || ""}</div>`;
  const close = (item) => `<button class="btn btn-ghost icon-btn" type="button" data-todo-hide="${item}" title="Fermer pour de bon" aria-label="Fermer pour de bon">${icon("close")}</button>`;
  if (!g.disponible) return strip("alert", "La liaison avec Garmin n'est pas encore branchée sur ce serveur.");
  // l'accueil le dit déjà dans « À compléter » : ce bandeau-là est pour les autres pages. Écarté ici ou là-bas, le
  // rappel ne revient nulle part.
  if (!g.relie || !g.donnees) {
    if (!listsWatch(boot)) return "";
    return g.relie
      ? strip("not-home", "Ta montre est reliée : autorise la réception de tes données pour les voir ici.", go("Autoriser") + close("donnees"))
      : strip("not-home", "Relie ta montre Garmin : tes données arriveront à chaque synchro.", go("Relier ma montre") + close("montre"));
  }
  if (empty) return strip("", "C'est prêt : tes données arriveront à la prochaine synchro de ta montre (appli Garmin Connect ouverte).");
  return "";
}

export function onlineSections() {
  return `<section data-section="en-ligne"><h2>Mon compte en ligne</h2>
    <p class="intro">Ton compte Foulée, ta montre Garmin, et ce que Foulée reçoit de Garmin.</p>
    <div data-body><p class="computed">Chargement…</p></div></section>`;
}

/** Avant de changer de compte Garmin : Garmin prend celui qui est ouvert dans ce navigateur. */
export const CHANGE_GARMIN = "Changer de compte Garmin ? Garmin va relier le compte ouvert dans ce navigateur : vérifie d'abord sur connect.garmin.com que c'est bien le tien. Tes séances, tes vues et tes réglages restent dans Foulée.";

/** La montre Garmin du compte : relier, « Recevoir mes données Garmin », délier (Réglages et mise en route). */
export function watchPanel(box, { toast, onChange, guide = false }) {
  const paint = async () => {
    let g;
    try { g = (await api.get("/api/en-ligne/moi", null, { fresh: true })).garmin || {}; } catch (err) {
      box.innerHTML = `<p class="computed warn">${icon("warning")}<span>${F.escape(err.message)}</span></p>`;
      return;
    }
    if (!g.disponible) {
      box.innerHTML = `<p class="computed">${icon("info")}<span>La liaison avec Garmin n'est pas encore branchée sur ce serveur.</span></p>`;
    } else if (!g.relie) {
      box.innerHTML = `<p>Relie ton compte Garmin Connect : tu te connectes chez Garmin, sur le site de Garmin, et tu cliques sur « Accepter ». Laisse toutes les cases cochées : elles permettent de recevoir tes activités et tes données de santé, et d'envoyer des séances sur ta montre.</p>
        <div class="inline-actions"><button class="btn btn-primary" type="button" data-link>${icon("watch")}Relier ma montre Garmin</button>
        <button class="btn btn-ghost" type="button" data-refresh hidden>${icon("check")}J'ai accepté chez Garmin</button></div>
        ${tutorial(WATCH_STEPS, { title: "Ce que Garmin va t'afficher", open: guide })}`;
      wireTutorials(box, WATCH_STEPS);
    } else {
      box.innerHTML = `<p class="computed ok">${icon("watch")}<span>Montre Garmin reliée${g.relie_le ? ` depuis le ${F.escape(F.dateLong(g.relie_le.slice(0, 10), { weekday: false }))}` : ""}.</span></p>
        <label class="co-check ol-consent"><input type="checkbox" data-consent ${g.donnees ? "checked" : ""}>
          <span><b>Recevoir mes données Garmin</b> : séances, journée, sommeil, fréquence cardiaque et VFC, poids… Ce sont des données de santé : elles ne servent qu'à ton tableau de bord (et à ce que tu choisis de partager avec ton coach), jamais à une IA ni à quelqu'un d'autre. Décocher efface tout ton espace Foulée.</span></label>
        ${g.donnees ? `<p class="hint">${F.count(g.recus || 0, "envoi")} de Garmin ces 7 derniers jours. Tes données arrivent à chaque synchro de ta montre, à partir du jour où tu l'as reliée.</p>` : ""}
        <div class="inline-actions"><button class="btn btn-ghost" type="button" data-link="change">${icon("sync")}Changer de compte Garmin</button>
        <button class="btn btn-ghost" type="button" data-refresh hidden>${icon("check")}J'ai accepté chez Garmin</button>
        <button class="btn btn-ghost" type="button" data-unlink>${icon("close")}Délier ma montre</button></div>
        <p class="hint">Tes séances envoyées n'arrivent pas dans ton calendrier Garmin ? Foulée est peut-être relié à un autre compte Garmin que le tien : « Changer de compte Garmin » le remplace, en gardant tout ce qui est dans Foulée.</p>`;
    }
    box.querySelector("[data-link]")?.addEventListener("click", async (e) => {
      const change = e.currentTarget.dataset.link === "change";
      if (change && !(await ask(CHANGE_GARMIN, "Changer de compte"))) return;
      try {
        const res = await api.post("/api/en-ligne/garmin/relier", {});
        window.open(res.adresse, "_blank", "noopener");
        box.querySelector("[data-refresh]").hidden = false;
        // Retour sur l'onglet de Foulée après « Accepter » chez Garmin : la liaison s'affiche toute seule
        const back = () => { if (document.visibilityState === "visible" && box.isConnected) { document.removeEventListener("visibilitychange", back); paint(); onChange?.(); } };
        document.addEventListener("visibilitychange", back);
      } catch (err) { toast(err.message, { error: true }); }
    });
    box.querySelector("[data-refresh]")?.addEventListener("click", () => { paint(); onChange?.(); });
    box.querySelector("[data-consent]")?.addEventListener("change", async (e) => {
      const on = e.target.checked;
      if (!on && !(await askErase("Ne plus recevoir tes données Garmin ?"))) { e.target.checked = true; return; }
      try { await api.put("/api/en-ligne/garmin/donnees", { accepte: on }); toast(on ? "C'est noté : tes données arriveront à la prochaine synchro." : "Réception arrêtée, données effacées."); paint(); onChange?.(); }
      catch (err) { e.target.checked = !on; toast(err.message, { error: true }); }
    });
    box.querySelector("[data-unlink]")?.addEventListener("click", async () => {
      if (!(await askErase("Délier ta montre ? Garmin n'enverra plus rien. Pour relier un autre compte Garmin sans rien perdre, annule et choisis « Changer de compte Garmin »."))) return;
      try { await api.del("/api/en-ligne/garmin"); toast("Montre déliée."); paint(); onChange?.(); } catch (err) { toast(err.message, { error: true }); }
    });
  };
  paint();
}

export function wireOnline(root, boot, { toast, onChange }) {
  const box = root.querySelector('[data-section="en-ligne"] [data-body]');
  if (!box) return;
  const roles = { coach: "coach", eleve: "élève", solo: "sans coach" };
  const me = boot.en_ligne?.compte || {};
  const site = boot.en_ligne?.site || "";
  box.innerHTML = `<div class="ol-account"><div><b>${F.escape(me.nom)}</b><br><span class="hint">${F.escape(me.identifiant)} · ${F.escape(roles[me.role] || me.role)}</span></div>
      <div class="inline-actions">${me.admin ? `<a class="btn" href="/admin">${icon("settings")}Administration</a>` : ""}<a class="btn btn-ghost" href="/connexion?ajout=1">${icon("plus")}Ajouter un compte</a><a class="btn btn-ghost" href="/deconnexion" title="Les autres comptes ouverts dans ce navigateur restent dans le menu de l'Accueil">${icon("close")}Déconnexion</a></div></div>
    <h3 class="ol-sub">Ta montre Garmin</h3><div data-watch></div>
    <h3 class="ol-sub">Mise en route</h3>
    <p class="hint">La visite guidée du début : ton coach, ta montre, ton profil de coureur, ton calendrier, ton objectif.</p>
    <div class="inline-actions"><a class="btn" href="#/mise-en-route?depuis=debut">${icon("reset")}Relancer la mise en route</a></div>
    <p class="hint"><a href="/notice.pdf" target="_blank" rel="noopener">La notice (PDF)</a> · <a href="${F.escape(site)}/confidentialite" target="_blank" rel="noopener">Politique de confidentialité</a> · <a href="${F.escape(site)}/conditions" target="_blank" rel="noopener">Conditions d'utilisation</a></p>`;
  watchPanel(box.querySelector("[data-watch]"), { toast, onChange });
}

const BACK = "foulee-mise-en-route";

/** Les Réglages ouverts depuis la mise en route : un rappel pour y revenir (étape suivante). */
export function onboardingReturn() {
  let step = null;
  try { step = sessionStorage.getItem(BACK); } catch (e) { /* rien */ }
  if (step === null) return "";
  return `<div class="callout mer-back"><b>Mise en route</b><p>Une fois ce réglage fait, reprends là où tu en étais.</p>
    <div class="inline-actions"><a class="btn btn-primary" href="#/mise-en-route?etape=${encodeURIComponent(step)}">${icon("right")}Continuer la mise en route</a></div></div>`;
}
export function setOnboardingReturn(step) { try { if (step === null) sessionStorage.removeItem(BACK); else sessionStorage.setItem(BACK, String(step)); } catch (e) { /* rien */ } }
