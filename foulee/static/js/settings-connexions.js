// Réglages → Connexions, dans Foulée en ligne : le compte en tête, puis une carte par service. Chacune dit où elle en est
// en une ligne et n'a qu'un bouton ; le pas-à-pas en images, la clé, le lien… s'ouvrent quand on le touche. (La version
// installée garde ses rubriques dépliées : system.js.)
import { watchPanel } from "./en-ligne.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { brandIcon } from "./marques.js";
import { deleteAccount, downloadData } from "./mon-compte.js";
import { corosPanel } from "./montre-coros.js";
import { calendarPanel } from "./settings-calendrier.js";
import { withingsPanel } from "./settings-withings.js";

const last = (boot, key) => (boot.connexions || []).find((c) => c.cle === key)?.derniere_reussie;
const ago = (iso) => F.escape(F.relative(iso));
/** Où revenir après avoir relié sa montre : la carte d'où l'on part, ouverte (l'adresse, elle, ne dit plus que le thème). */
const here = (section) => `#/reglages?section=${section}`;

// « mots » : ce que la recherche des Réglages trouve même quand la carte est repliée
const SERVICES = [
  { id: "montre", nom: "Montre Garmin", marque: "garmin", mots: "relier délier changer de compte Garmin Connect recevoir mes données accord sommeil séances",
    etat(boot) {
      const g = boot.en_ligne?.garmin || {};
      if (!g.disponible) return ["warn", "La liaison avec Garmin n'est pas encore branchée sur ce serveur.", "Voir"];
      if (!g.relie) return ["off", "Pas reliée. Une fois reliée, elle envoie tes séances, ton sommeil et ta forme toute seule.", "Relier"];
      if (!g.donnees) return ["warn", "Reliée, mais il manque ton accord pour recevoir tes données."];
      const seen = last(boot, "garmin");
      return ["ok", seen ? `Reliée, dernières données ${ago(seen)}.` : "Reliée. Tes données arrivent à la prochaine synchro de ta montre."];
    },
    ouvrir: (box, boot, ctx) => watchPanel(box, { toast: ctx.toast, onChange: ctx.onChange, guide: !boot.en_ligne?.garmin?.relie, retour: here("montre") }) },
  { id: "coros", nom: "Montre COROS", marque: "coros", nouveaute: "coros", mots: "relier délier PACE APEX VERTIX DURA séances sommeil VFC calendrier appli COROS historique anciennes séances",
    etat(boot) {
      const c = boot.en_ligne?.coros || {};
      if (!c.relie) return ["off", "Pas reliée. Tes séances, ton sommeil et ton calendrier COROS arrivent ; tes séances partent dessus.", "Relier"];
      if (c.refus) return ["warn", "COROS n'accepte plus l'accès de Foulée : relie ton compte de nouveau."];
      if (c.historique) return ["ok", c.fini ? "Tes anciennes séances sont là." : "Reliée pour tes anciennes séances : elles arrivent, les plus récentes d'abord."];
      const seen = last(boot, "coros");
      return ["ok", seen ? `Reliée, lue ${ago(seen)}.` : "Reliée. Tes séances arrivent, les plus récentes d'abord."];
    },
    ouvrir: (box, boot, ctx) => corosPanel(box, boot, { toast: ctx.toast, onChange: ctx.onChange, startSync: ctx.startSync, retour: here("coros") }) },
  { id: "calendrier", nom: "Calendrier d'entraînement", icone: "calendar", fonction: "calendrier", mots: "lien de publication iCal webcal Google Agenda Garmin Connect COROS séances prévues courses",
    etat(boot) {
      const c = boot.calendrier || {};
      const next = c.a_venir ? ` : ${F.count(c.a_venir, "séance")} à venir` : "";
      if (c.a_lien && c.refus) return ["warn", "Le lien ne répond plus : la publication a peut-être été annulée."];
      if (c.a_lien) return ["ok", `Relié${c.lu_le ? `, relu ${ago(c.lu_le)}` : ""}${c.coros ? ", en plus de celui de COROS" : ""}${next}.`];
      if (c.coros) return ["ok", `Celui de COROS est lu avec ta montre${next}.`];   // rien à coller : il vient avec elle
      return ["off", c.coach ? "Pas relié. Les séances de ton coach arrivent sans lui ; il ajoute celles de Garmin Connect."
        : "Pas relié. Il apporte tes séances programmées et tes courses de Garmin Connect.", "Relier"];
    },
    ouvrir: (box, boot, ctx) => calendarPanel(box, boot, { toast: ctx.toast, onChange: ctx.onChange }) },
  { id: "withings", nom: "Withings", icone: "scale", fonction: "withings", mots: "balance tensiomètre poids tension Sleep Analyzer ClientID Secret",
    etat(boot) {
      const w = boot.withings || {};
      if (w.refus) return ["warn", "Withings n'accepte plus l'accès de Foulée : reconnecte ton compte."];
      if (!w.connecte) return ["off", "Pas relié. Balance, tensiomètre, sommeil : tes mesures rejoignent les autres.", "Relier"];
      const seen = last(boot, "withings");
      return ["ok", seen ? `Relié, dernière synchro ${ago(seen)}.` : "Relié. Tes mesures arrivent avec la prochaine synchro."];
    },
    ouvrir: (box, boot, ctx) => withingsPanel(box, boot, { toast: ctx.toast, startSync: ctx.startSync, onChange: ctx.onChange }) },
  { id: "cle", nom: "Clé Garmin", marque: "garmin", fonction: "cle_garmin", mots: "clé API personnelle historique anciennes séances GCDC",
    etat(boot) {
      if (boot.cle && boot.cle_refusee) return ["warn", "Garmin refuse ta clé : remplace-la."];
      return boot.cle ? ["ok", "Enregistrée."] : ["off", "Facultative : elle récupère tes anciennes séances, et les allures visées de celles créées dans une autre appli.", "Ajouter"];
    },
    ouvrir: (box, boot, ctx) => ctx.keyPanel(box, boot, { toast: ctx.toast, onSaved: ctx.onChange, guide: !boot.cle }) },
];

/** Où en est un service : { tone: "ok" | "warn" | "off", text, action } (« Gérer » quand il est relié). */
export function serviceState(id, boot) {
  const [tone, text, action = "Gérer"] = SERVICES.find((s) => s.id === id).etat(boot);
  return { tone, text, action };
}

const DOT = { ok: "is-ok", warn: "is-ko", off: "" };

function accountSection(boot) {
  const me = boot.en_ligne?.compte || {};
  const site = F.escape(boot.en_ligne?.site || "");
  const role = boot.coach?.double ? "coach, et élève d'un coach" : { coach: "coach", eleve: "élève", solo: "sans coach" }[me.role] || me.role;
  const link = (href, text, out = false) => `<a href="${href}"${out ? ' target="_blank" rel="noopener"' : ""}>${text}</a>`;
  return `<section data-section="en-ligne" class="svc"><div class="svc-head">
      <span class="svc-icon">${icon("user")}</span>
      <div class="svc-text"><h2>Mon compte</h2><p class="svc-state"><b>${F.escape(me.nom)}</b> · ${F.escape(me.identifiant)} · ${F.escape(role)}</p></div>
      <div class="svc-actions">${me.admin ? `<a class="btn btn-small" href="/admin">${icon("settings")}Administration</a>` : ""}<a class="btn btn-small" href="/connexion?ajout=1">${icon("plus")}Ajouter un compte</a>
        <a class="btn btn-ghost btn-small" href="/deconnexion" title="Les autres comptes ouverts dans ce navigateur restent dans le menu de l'Accueil">${icon("power")}Déconnexion</a></div></div>
    <p class="svc-links">${[link("#/reglages?section=coach", "Mot de passe"), link("#/reglages?section=notifications", "Adresse e-mail"),
      link("#/mise-en-route?depuis=debut", "Relancer la mise en route"), link("/notice.pdf", "La notice (PDF)", true),
      link(`${site}/confidentialite`, "Confidentialité", true), link(`${site}/conditions`, "Conditions d'utilisation", true)].join("")}</p>
    <div class="svc-foot"><button class="btn btn-ghost btn-small" type="button" data-my-data>${icon("download")}Télécharger mes données</button>
      <button class="btn btn-ghost btn-small btn-danger" type="button" data-delete-account>${icon("trash")}Supprimer mon compte</button></div></section>`;
}

/** Les cartes, repliées. ``on(nom)`` : l'administrateur du club propose-t-il ce service ? Une nouveauté en test ne se montre
 *  qu'à ceux à qui elle est ouverte. */
export function connectionSections(boot, on) {
  const open = (s) => (!s.fonction || on(s.fonction)) && (!s.nouveaute || boot.en_ligne?.nouveautes?.[s.nouveaute]);
  return accountSection(boot) + SERVICES.filter(open).map((s) => `<section data-section="${s.id}" class="svc" data-service="${s.id}" data-mots="${F.escape(s.mots)}">
      <div class="svc-head"><span class="svc-icon">${s.marque ? brandIcon(s.marque) : icon(s.icone)}</span>
        <div class="svc-text"><h2${s.marque ? " data-sans-logo" : ""}>${s.nom}</h2><p class="svc-state" data-state></p></div>
        <div class="svc-actions"><button class="btn btn-small" type="button" data-toggle aria-expanded="false" aria-controls="svc-${s.id}"></button></div></div>
      <div class="svc-body" id="svc-${s.id}" data-panel hidden></div></section>`).join("");
}

/**
 * Branche les cartes : l'état, « Relier » ou « Gérer », et le panneau, lu la première fois qu'on l'ouvre.
 * ``section`` : la carte visée par un lien (« Relier ma montre »), ouverte d'office.
 */
export function wireConnections(root, boot, { toast, startSync, refresh, keyPanel, section }) {
  let now = boot;
  root.querySelector("[data-my-data]")?.addEventListener("click", () => downloadData({ toast }));
  root.querySelector("[data-delete-account]")?.addEventListener("click", () => deleteAccount({ toast }));
  const cards = [...root.querySelectorAll("[data-service]")];
  const paint = () => cards.forEach((card) => {
    const { tone, text, action } = serviceState(card.dataset.service, now);
    const button = card.querySelector("[data-toggle]");
    const open = button.getAttribute("aria-expanded") === "true";
    card.querySelector("[data-state]").innerHTML = `<i class="conn-dot ${DOT[tone]}" aria-hidden="true"></i><span>${text}</span>`;
    button.textContent = open ? "Fermer" : action;
    // un seul bouton plein : ce qui est en panne, et la montre, sans qui rien n'arrive (une COROS reliée suffit)
    button.classList.toggle("btn-primary", !open && (tone === "warn" || (tone === "off" && card.dataset.service === "montre" && !now.en_ligne?.montre)));
    button.setAttribute("aria-label", `${open ? "Fermer" : action} : ${card.querySelector("h2").textContent}`);
  });
  const onChange = async () => { now = (await refresh?.()) || now; paint(); return now; };
  const toggle = (card, open) => {
    const panel = card.querySelector("[data-panel]");
    card.querySelector("[data-toggle]").setAttribute("aria-expanded", String(open));
    panel.hidden = !open;
    if (open && !panel.dataset.lu) {
      panel.dataset.lu = "1";
      panel.innerHTML = `<p class="computed">Chargement…</p>`;
      SERVICES.find((s) => s.id === card.dataset.service).ouvrir(panel, now, { toast, startSync, onChange, keyPanel });
    }
    paint();
  };
  cards.forEach((card) => card.querySelector("[data-toggle]").addEventListener("click", (e) => toggle(card, e.currentTarget.getAttribute("aria-expanded") !== "true")));
  paint();
  const aimed = cards.find((card) => card.dataset.service === section);
  if (aimed) toggle(aimed, true);
}
