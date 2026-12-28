// Foulée en ligne, en haut du tableau de bord : où en est la demande à un coach, et ce qu'il reste à compléter.
// Chaque rappel mène à sa page de la mise en route, ou s'écarte (« Ça ne me concerne pas »).
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { brandOf, corosOpen } from "./marques.js";

const alone = (step) => `#/mise-en-route?seule=${step}`;
const TODO = {
  coach: ["club", "Choisis ton coach", "Il te propose tes séances et suit ce que tu partages.", alone("coach"), "Choisir"],
  partage: ["lock", "Dis ce que tu partages avec ton coach", "Tant que tu n'as pas choisi, il ne voit rien.", "#/coach/partage", "Choisir"],
  montre: ["watch", "Relie ta montre Garmin", "Tes séances et ta forme arrivent toutes seules.", alone("montre"), "Relier"],
  donnees: ["watch", "Autorise la réception de tes données", "Ta montre est reliée ; il ne manque que ton accord.", alone("montre"), "Autoriser"],
  vma: ["run", "Donne ta VMA", "Sans elle, tes séances s'affichent en %, sans allure.", alone("coureur"), "La donner"],
  calendrier: ["calendar", "Relie ton calendrier Garmin", "Tes séances programmées et tes courses, dans Foulée.", alone("calendrier"), "Relier"],
  objectif: ["flag", "Ajoute ton objectif", "Ta prochaine course, et le compte à rebours.", alone("objectif"), "Ajouter"],
  historique: ["download", "Récupère tes anciennes séances", "Il faut un ordinateur, une seule fois.", alone("historique"), "Importer"],
  horaires: ["clock", "Tu travailles en horaires décalés ?", "Foulée compare ta récupération d'un poste à l'autre.", alone("horaires"), "Régler"],
};
const FIRST = 3;  // au-delà, « Voir les autres » : la liste ne pousse pas le tableau de bord hors de l'écran

/** La demande à un coach : en attente (sur l'accueil), acceptée ou refusée (partout, jusqu'à ce que ce soit lu). */
function coachBanner(state) {
  const { demande, reponse } = state || {};
  if (reponse) {
    const name = F.escape(reponse.nom);
    const close = `<button class="btn btn-ghost icon-btn" type="button" data-coach-seen title="Fermer" aria-label="Fermer">${icon("close")}</button>`;
    if (reponse.repasse) {  // l'administrateur a « repassé élève » son compte de coach
      return `<div class="demo-strip coach-news two-acts">${icon("info")}<span><b>Ton compte n'est plus celui d'un coach.</b> ${reponse.nom ? `${name} est maintenant ton coach.` : "Tes séances, tes plans et tes réglages restent."}</span>
          <a class="btn btn-ghost" href="${reponse.nom ? "#/coach" : alone("coach")}" data-coach-seen>${reponse.nom ? "Voir" : "Choisir un coach"}</a>${close}</div>`;
    }
    if (reponse.reprend) {
      return `<div class="demo-strip coach-news">${icon("info")}<span><b>${name} est maintenant ton coach.</b> Il reprend le groupe ${F.de(reponse.reprend)}${F.escape(reponse.reprend)}. Tes séances prévues restent ; dis-lui ce que tu partages avec lui.</span>
          <a class="btn btn-ghost" href="#/coach/partage" data-coach-seen>Choisir</a>${close}</div>`;
    }
    if (reponse.parti) {
      return `<div class="demo-strip coach-news two-acts">${icon("info")}<span><b>${name} a quitté Foulée.</b> Ton compte et tes données restent ; tu peux choisir un autre coach.</span>
          <a class="btn btn-ghost" href="${alone("coach")}" data-coach-seen>Choisir un autre coach</a>${close}</div>`;
    }
    if (reponse.retire) {
      return `<div class="demo-strip coach-news two-acts">${icon("info")}<span><b>Tu n'es plus dans le groupe ${F.de(name)}${name}.</b> Ton compte et tes données restent ; tu peux choisir un autre coach.</span>
          <a class="btn btn-ghost" href="${alone("coach")}" data-coach-seen>Choisir un autre coach</a><button class="btn btn-ghost icon-btn" type="button" data-coach-seen title="Fermer" aria-label="Fermer">${icon("close")}</button></div>`;
    }
    return reponse.accepte
      ? `<div class="demo-strip coach-news good">${icon("check")}<span><b>${name} est maintenant ton coach.</b> Ses séances arriveront dans « Mon coach » et dans ton calendrier.</span>
          <a class="btn btn-ghost" href="#/coach" data-coach-seen>Voir</a><button class="btn btn-ghost icon-btn" type="button" data-coach-seen title="Fermer" aria-label="Fermer">${icon("close")}</button></div>`
      : `<div class="demo-strip coach-news two-acts">${icon("info")}<span><b>${name} ne peut pas te prendre dans son groupe.</b> Tu peux demander à un autre coach.</span>
          <a class="btn btn-ghost" href="${alone("coach")}" data-coach-seen>Choisir un autre coach</a><button class="btn btn-ghost icon-btn" type="button" data-coach-seen title="Fermer" aria-label="Fermer">${icon("close")}</button></div>`;
  }
  if (!demande) return "";
  return `<div class="demo-strip coach-news${demande.relancable ? " two-acts" : ""} only-home">${icon("clock")}<span><b>En attente de la réponse ${F.de(demande.nom)}${F.escape(demande.nom)}.</b> Ta demande est partie ${F.escape(F.relative(demande.le))} ; en attendant, tout le reste marche.</span>
    ${demande.relancable ? `<button class="btn btn-ghost" type="button" data-coach-remind>Relancer</button>` : ""}
    <button class="btn btn-ghost" type="button" data-coach-cancel>Annuler</button></div>`;
}

/** Le même rappel, à la marque de sa montre s'il l'a dite dans la mise en route (« marque »). */
function wording(item, both) {
  const [glyph, name, why, href, action] = TODO[item.id];
  if (item.id === "montre") return [glyph, item.marque ? `Relie ta montre ${brandOf(item.marque).nom}` : both ? "Relie ta montre" : name, why, href, action];
  if (item.id === "historique" && item.marque) {   // sa COROS a donné son passé à elle : reste celui d'une Garmin d'avant
    return [glyph, `As-tu un historique ${brandOf(item.marque).nom} ?`, "Tes séances d'avant ta COROS. Il faut un ordinateur, une seule fois.", href, "Répondre"];
  }
  return [glyph, item.id === "historique" && both ? `${name} Garmin` : name, why, href, action];   // chez COROS, la liaison s'en charge
}

function row(item, both) {
  const [glyph, title, why, href, action] = wording(item, both);
  if (item.a_confirmer) {
    return `<li class="todo-ask">${icon(glyph)}<span><b>Ta VMA est bien de ${F.dec1(item.a_confirmer).replace(/,0$/, "")} km/h ?</b><small>C'était la valeur par défaut de Foulée. Elle règle toutes tes allures.</small></span>
      <span class="todo-act"><button class="btn btn-small" type="button" data-todo-hide="vma">Oui</button><a class="btn btn-small" href="${href}">Non, la corriger</a></span></li>`;
  }
  return `<li>${icon(glyph)}<span><b>${title}</b><small>${why}</small></span>
    <span class="todo-act"><a class="btn btn-small" href="${href}">${action}</a>
      <button class="btn btn-ghost btn-small icon-btn" type="button" data-todo-hide="${item.id}" title="Ça ne me concerne pas" aria-label="Ça ne me concerne pas : ${title}">${icon("close")}</button></span></li>`;
}

function todoCard(list, both) {
  const items = (list || []).filter((item) => TODO[item.id]);
  if (!items.length) return "";
  const rest = items.slice(FIRST);
  return `<section class="todo only-home" aria-label="À compléter"><h2>À compléter <span>${items.length}</span></h2>
    <ul>${items.slice(0, FIRST).map((item) => row(item, both)).join("")}</ul>
    ${rest.length ? `<details><summary>Voir ${rest.length > 1 ? `les ${rest.length} autres` : "l'autre"}</summary><ul>${rest.map((item) => row(item, both)).join("")}</ul></details>` : ""}</section>`;
}

/** Une réponse à « Un bug, une idée ? » : sur téléphone, la bulle et sa pastille sont derrière le menu. */
const answerBanner = (n) => (n ? `<div class="demo-strip coach-news only-home">${icon("chat")}<span><b>${n > 1 ? "Des réponses t'attendent." : "Une réponse t'attend."}</b> Il y a du nouveau sur ${n > 1 ? "tes messages" : "ton message"}.</span>
    <a class="btn btn-ghost" href="#/retours">Lire</a></div>` : "");

/** Un Accueil qu'il a arrangé reste comme il est : la séance du jour ne s'y ajoute que s'il le veut, et on ne le demande qu'une fois. */
const dayOffer = (boot) => (boot.seance_du_jour_a_proposer ? `<div class="demo-strip coach-news two-acts only-home">${icon("sun")}<span><b>Ta séance du jour en haut de l'Accueil ?</b> Avant : quoi courir, et quand. Après : le prévu face au fait, et ton ressenti.</span>
    <button class="btn btn-ghost" type="button" data-day-offer="oui">L'ajouter</button>
    <button class="btn btn-ghost" type="button" data-day-offer="non">Non merci</button></div>` : "");

/** Ce que l'accueil dit de l'inscription, des réponses reçues, et ce qu'il propose (HTML). */
export function homeNews(boot) {
  const html = coachBanner(boot.en_ligne?.coach) + answerBanner(boot.en_ligne?.retours?.non_lus) + dayOffer(boot) + todoCard(boot.en_ligne?.a_completer, corosOpen(boot));
  return boot.coach?.double ? html.replaceAll('href="#/coach', 'href="#/moncoach') : html;   // chez un coach, #/coach est « Mes élèves »
}

/** Le rappel de la montre est déjà dans la liste de l'accueil ? */
export const listsWatch = (boot) => (boot.en_ligne?.a_completer || []).some((item) => item.id === "montre" || item.id === "donnees");

/** Un coach sans montre reliée ni données à lui : Foulée s'ouvre sur « Mes élèves », pas sur un tableau de bord vide. */
export const opensOnStudents = (boot, empty) =>
  Boolean(boot.en_ligne) && boot.coach?.role === "coach" && !boot.en_ligne.montre && !boot.en_ligne.garmin?.relie && empty;

/** Branche les boutons ; ``refresh`` relit l'état du serveur et redessine les bandeaux et le menu, ``redraw`` la page. */
export function wireHomeNews(box, { toast, refresh, redraw }) {
  const act = (selector, run) => box.querySelectorAll(selector).forEach((el) => el.addEventListener("click", async () => {
    try { await run(el); await refresh(); } catch (err) { toast(err.message, { error: true }); }
  }));
  box.querySelectorAll("[data-day-offer]").forEach((el) => el.addEventListener("click", async () => {
    const add = el.dataset.dayOffer === "oui";
    try {
      const views = await api.post("/api/views/seance-du-jour", { ajouter: add });
      await refresh();
      if (add) redraw();
      else if (views.some((v) => v.id === "aujourdhui")) toast("D'accord : elle reste dans « Aujourd'hui », dans le menu.");
    } catch (err) { toast(err.message, { error: true }); }
  }));
  act("[data-coach-seen]", () => api.put("/api/en-ligne/coachs/reponse", {}));
  act("[data-coach-remind]", async () => { await api.post("/api/en-ligne/coachs/relance", {}); toast("Ton coach vient de recevoir un rappel."); });
  act("[data-coach-cancel]", async () => { await api.del("/api/en-ligne/coachs/demande"); toast("Demande annulée."); });
  act("[data-todo-hide]", (el) => api.put("/api/en-ligne/a-completer", { masquer: el.dataset.todoHide }));
}
