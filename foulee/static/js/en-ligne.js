// Foulée en ligne (app.<domaine>, voir enligne.py) : la rubrique « Mon compte en ligne » des Réglages (compte,
// montre Garmin, accord pour recevoir ses données), le bandeau du haut, et la mention « Garmin [modèle] » qu'exige
// Garmin sous le titre de chaque vue qui montre ses données.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";

export const isOnline = (boot) => boot?.machine === "en_ligne";

/** Sous le titre d'une vue : la source des données (« Garmin Forerunner 970 »), visible, jamais en infobulle. */
export function garminAttribution(boot) {
  if (!isOnline(boot)) return "";
  return `<span class="garmin-attr">Données : ${F.escape(boot.en_ligne?.appareil || "Garmin")}</span>`;
}

/** Le bandeau du haut, en ligne : ce qu'il reste à faire pour recevoir ses données. */
export function onlineStrip(boot, empty) {
  const g = boot.en_ligne?.garmin || {};
  const go = (text) => `<a class="btn btn-ghost" href="#/reglages?section=en-ligne">${text}</a>`;
  const strip = (kind, text, action) => `<div class="demo-strip${kind ? ` ${kind}` : ""}">${icon(kind ? "warning" : "info")}<span>${text}</span>${action || ""}</div>`;
  if (!g.disponible) return strip("alert", "La liaison avec Garmin n'est pas encore branchée sur ce serveur.");
  if (!g.relie) return strip("", "Relie ta montre Garmin : tes données arriveront à chaque synchro.", go("Relier ma montre"));
  if (!g.donnees) return strip("", "Ta montre est reliée : autorise la réception de tes données pour les voir ici.", go("Autoriser"));
  if (empty) return strip("", "C'est prêt : tes données arriveront à la prochaine synchro de ta montre (appli Garmin Connect ouverte).");
  return "";
}

export function onlineSections() {
  return `<section data-section="en-ligne"><h2>Mon compte en ligne</h2>
    <p class="intro">Ton compte du club, ta montre Garmin, et ce que Foulée reçoit de Garmin.</p>
    <div data-body><p class="computed">Chargement…</p></div></section>`;
}

export function wireOnline(root, boot, { toast, onChange }) {
  const box = root.querySelector('[data-section="en-ligne"] [data-body]');
  if (!box) return;
  const roles = { coach: "coach", eleve: "élève", solo: "sans coach" };
  const paint = async () => {
    let info;
    try { info = await api.get("/api/en-ligne/moi", null, { fresh: true }); } catch (err) {
      box.innerHTML = `<p class="computed warn">${icon("warning")}<span>${F.escape(err.message)}</span></p>`;
      return;
    }
    const me = info.compte, g = info.garmin || {};
    const account = `<div class="ol-account"><div><b>${F.escape(me.nom)}</b><br><span class="hint">${F.escape(me.identifiant)} · ${F.escape(roles[me.role] || me.role)}${me.coach ? ` de ${F.escape(me.coach.nom)}` : ""}</span></div>
      <div class="inline-actions">${me.admin ? `<a class="btn" href="/admin">${icon("settings")}Administration</a>` : ""}<a class="btn btn-ghost" href="/deconnexion">${icon("close")}Déconnexion</a></div></div>`;
    let watch;
    if (!g.disponible) {
      watch = `<p class="computed">${icon("info")}<span>La liaison avec Garmin n'est pas encore branchée sur ce serveur.</span></p>`;
    } else if (!g.relie) {
      watch = `<p>Relie ton compte Garmin Connect : tu te connectes chez Garmin, sur le site de Garmin, et tu cliques sur « Accepter ». Laisse toutes les cases cochées : elles permettent de recevoir tes activités et tes données de santé, et d'envoyer des séances sur ta montre.</p>
        <div class="inline-actions"><button class="btn btn-primary" type="button" data-link>${icon("watch")}Relier ma montre Garmin</button>
        <button class="btn btn-ghost" type="button" data-refresh hidden>${icon("check")}J'ai accepté chez Garmin</button></div>`;
    } else {
      watch = `<p class="computed ok">${icon("watch")}<span>Montre Garmin reliée${g.relie_le ? ` depuis le ${F.escape(F.dateLong(g.relie_le.slice(0, 10), { weekday: false }))}` : ""}.</span></p>
        <label class="co-check ol-consent"><input type="checkbox" data-consent ${g.donnees ? "checked" : ""}>
          <span><b>Recevoir mes données Garmin</b> : séances, journée, sommeil, fréquence cardiaque et VFC, poids… Ce sont des données de santé : elles ne servent qu'à ton tableau de bord (et à ce que tu choisis de partager avec ton coach), jamais à une IA ni à quelqu'un d'autre. Décocher efface tout ce qui a été reçu.</span></label>
        ${g.donnees ? `<p class="hint">${F.int(g.recus || 0)} envoi(s) de Garmin ces 7 derniers jours. Tes données arrivent à chaque synchro de ta montre, à partir du jour où tu l'as reliée.</p>` : ""}
        <div class="inline-actions"><button class="btn btn-ghost" type="button" data-unlink>${icon("close")}Délier ma montre</button></div>`;
    }
    const site = boot.en_ligne?.site || "";
    box.innerHTML = `${account}<h3 class="ol-sub">Ta montre Garmin</h3>${watch}
      <p class="hint"><a href="${F.escape(site)}/confidentialite" target="_blank" rel="noopener">Politique de confidentialité</a> · <a href="${F.escape(site)}/conditions" target="_blank" rel="noopener">Conditions d'utilisation</a></p>`;
    box.querySelector("[data-link]")?.addEventListener("click", async () => {
      try {
        const res = await api.post("/api/en-ligne/garmin/relier", {});
        window.open(res.adresse, "_blank", "noopener");
        box.querySelector("[data-refresh]").hidden = false;
      } catch (err) { toast(err.message, true); }
    });
    box.querySelector("[data-refresh]")?.addEventListener("click", () => { paint(); onChange?.(); });
    box.querySelector("[data-consent]")?.addEventListener("change", async (e) => {
      const on = e.target.checked;
      if (!on && !window.confirm("Ne plus recevoir tes données Garmin ? Tout ce qui a été reçu est effacé de Foulée.")) { e.target.checked = true; return; }
      try { await api.put("/api/en-ligne/garmin/donnees", { accepte: on }); toast(on ? "C'est noté : tes données arriveront à la prochaine synchro." : "Réception arrêtée, données effacées."); paint(); onChange?.(); }
      catch (err) { e.target.checked = !on; toast(err.message, true); }
    });
    box.querySelector("[data-unlink]")?.addEventListener("click", async () => {
      if (!window.confirm("Délier ta montre ? Garmin n'enverra plus rien, et tes données Garmin sont effacées de Foulée.")) return;
      try { await api.del("/api/en-ligne/garmin"); toast("Montre déliée."); paint(); onChange?.(); } catch (err) { toast(err.message, true); }
    });
  };
  paint();
}
