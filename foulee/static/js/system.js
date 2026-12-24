// Réglages de l'installation : clé Garmin, dossier des données, Claude Desktop, application,
// réseau local, mises à jour. Chaque rubrique a ses propres boutons (rien à « enregistrer »).
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { installUpdate, noAnswer as noUpdateAnswer, refreshUpdateAlert, waitFor } from "./maj.js";
import { isOnline, onlineSections, wireOnline } from "./en-ligne.js";
import { calendarPanel } from "./settings-calendrier.js";
import { coachPanel } from "./settings-coach.js";
import { KEY_STEPS, tutorial, wireTutorials } from "./tuto.js";
import { notificationsPanel } from "./settings-notifs.js";
import { stravaPanel } from "./settings-strava.js";
import { withingsPanel } from "./settings-withings.js";
import { claudeOnlinePanel } from "./claude-en-ligne.js";
import { betaOnlinePanel } from "./beta-en-ligne.js";
import { installPanel } from "./installer.js";
import { ask } from "./fenetres.js";

const CLAUDE_DOWNLOAD = "https://claude.ai/download";
const GITHUB_TOKEN_PAGE = "https://github.com/settings/personal-access-tokens/new";

const link = (href, text) => `<a href="${F.escape(href)}" target="_blank" rel="noopener">${text}${icon("external")}</a>`;
const fail = (text) => `<p class="computed warn">${icon("warning")}<span>${F.escape(text)}</span></p>`;

function contentText(content) {
  if (!content) return "aucune donnée pour l'instant";
  if (content.illisible) return "base illisible";
  const span = content.debut ? `, du ${F.dateLong(content.debut, { year: true, weekday: false })} au ${F.dateLong(content.fin, { year: true, weekday: false })}` : "";
  return `${F.int(content.seances)} séances, ${F.int(content.valeurs)} valeurs quotidiennes${span}`;
}

// ================================================================ sections
export function systemSections(boot) {
  if (isOnline(boot)) {
    // Foulée en ligne : son compte et sa montre, puis les mêmes connexions que la version installée (sauf Strava,
    // réservé à la version installée par ses règles) ; rien de la machine
    const on = (name) => boot.en_ligne?.fonctions?.[name] !== false;  // l'administrateur du club peut en retirer
    return onlineSections(boot)
      + (on("cle_garmin") ? section("cle", "Clé API Garmin (facultative)", "La liaison de ta montre (au-dessus) suffit : Garmin envoie tes données tout seul. Ta clé de l'API personnelle de Garmin, en plus, importe tout ton historique et complète chaque synchro, automatique (toutes les 3 heures par défaut) ou lancée avec le bouton « Synchroniser », comme dans la version installée. Elle est rangée sur le serveur, dans un fichier que seul Foulée lit ; « Supprimer » l'efface.") : "")
      + (on("withings") ? section("withings", "Withings", "Balance, tensiomètre, Sleep Analyzer, montre : relie ton compte Withings et tes mesures arrivent dans Foulée avec la synchro, dans une vue « Withings » qui s'ajoute toute seule.") : "")
      + (on("calendrier") ? section("calendrier", "Calendrier d'entraînement", "Tes séances prévues et tes courses, depuis ton calendrier Garmin Connect (ou un agenda Google, celui du club…) : colle son lien de publication, et Foulée ajoute une vue «&nbsp;Calendrier&nbsp;» à la colonne et tes séances prévues dans «&nbsp;Ta semaine&nbsp;», face à ce que tu as fait.") : "")
      + section("coach", "Coach et élèves", boot.coach?.role === "coach" ? "Ton groupe est dans «&nbsp;Mes élèves&nbsp;», dans la colonne de gauche. Ici : ton compte de coach et ton mot de passe."
        : "Ton coach te propose des séances et suit ton entraînement, avec ce que tu choisis de partager. Avec ou sans coach, les séances de l'Atelier partent sur ta montre.")
      + section("notifications", "Notifications", `${boot.coach ? `Sois prévenu sur ton téléphone ${boot.coach.role === "coach" ? "quand un élève t'écrit" : "quand ton coach t'envoie une séance, la modifie ou l'annule, et quand il t'écrit"} : même quand Foulée est fermée. ` : "Ton adresse e-mail, et comment Foulée te prévient. "}Et ta semaine par e-mail le dimanche soir, si tu veux.`)
      // le connecteur Claude (l'administrateur du club peut le retirer)
      + (on("claude") ? section("claude-en-ligne", "Claude", "Pose tes questions à Claude sur tes séances, ta forme, ton sommeil ou tes allures : il lit tes données Foulée, celles de ton compte seulement, une fois que tu l'as autorisé.") : "")
      + section("installer", "Installer Foulée", "Foulée comme une application, sur cet ordinateur ou ce téléphone : rien à télécharger, c'est ton navigateur qui l'installe.")
      + section("beta", "Version bêta", "Essaie les nouveautés avant tout le monde : celles que l'administrateur met à l'essai n'apparaissent d'abord qu'à ceux qui ont choisi la bêta.");
  }
  const local = boot.acces === "local";
  const parts = [];
  if (local && !boot.demo) {
    parts.push(section("cle", "Clé API Garmin", `Foulée s'en sert pour récupérer tes données chez Garmin${(boot.utilisateurs || []).length > 1 ? " ; chaque profil a la sienne" : ""}. Elle est rangée ${boot.machine === "pc" ? "dans le Gestionnaire d'identification de Windows" : "sur le serveur, dans un fichier que seul Foulée peut lire"} : ni l'interface ni Claude ne la voient.`));
  }
  parts.push(section("withings", "Withings", `Balance, tensiomètre, Sleep Analyzer, montre : relie ton compte Withings et tes mesures arrivent dans Foulée avec la synchro, dans une vue « Withings » qui s'ajoute toute seule${(boot.utilisateurs || []).length > 1 ? ". Chaque profil relie son propre compte" : ""}.`));
  parts.push(section("strava", "Strava", `Une montre Coros, Suunto, Polar ou Apple, un compteur de vélo, une séance de musculation notée sur Strava : relie ton compte Strava, en lecture seule, et ces séances rejoignent les tiennes. Celles que Garmin donne déjà ne comptent qu'une fois${(boot.utilisateurs || []).length > 1 ? ". Chaque profil relie son propre compte" : ""}.`));
  parts.push(section("calendrier", "Calendrier d'entraînement", `Tes séances prévues et tes courses, depuis ton calendrier Garmin Connect (ou un agenda Google, celui du club…) : colle son lien de publication, et Foulée ajoute une vue «&nbsp;Calendrier&nbsp;» à la colonne et tes séances prévues dans «&nbsp;Ta semaine&nbsp;», face à ce que tu as fait${(boot.utilisateurs || []).length > 1 ? ". Chaque profil relie son propre calendrier" : ""}.`));
  parts.push(section("coach", "Coach et élèves", `Relie ce profil au relais de ton club : comme élève, avec le code d'invitation de ton coach, ou comme coach, pour inviter tes élèves (une page «&nbsp;Mon coach&nbsp;» ou «&nbsp;Mes élèves&nbsp;» s'ajoute alors à la colonne). Sans coach, un compte sur le relais Foulée sert à envoyer les séances de l'Atelier sur ta montre${(boot.utilisateurs || []).length > 1 ? ". Chaque profil se relie avec son propre compte" : ""}.`));
  if (boot.coach) parts.push(section("notifications", "Notifications", `Sois prévenu sur ton téléphone ${boot.coach.role === "coach" ? "quand un élève t'écrit" : "quand ton coach t'envoie une séance, la modifie ou l'annule, et quand il t'écrit"} : même quand Foulée est fermée.`));
  if (boot.utilisateur && !boot.utilisateur.principal) {
    // Le reste concerne toute l'installation : c'est l'affaire de l'utilisateur principal
    const head = (boot.utilisateurs || []).find((u) => u.principal);
    parts.push(`<section data-section="installation"><h2>Installation</h2><p class="intro">Mises à jour, dossier des données${boot.machine === "pc" ? ", Claude Desktop, lancement à l'ouverture de session" : ", accès par le réseau local"} : ces réglages concernent toute l'installation. Ils se règlent depuis le profil de l'utilisateur principal${head ? `, ${F.escape(head.prenom)}` : ""}.</p></section>`);
    return parts.join("");
  }
  if (local) {
    parts.push(section("dossier", "Dossier des données", "Ta base (séances, mesures, réglages, vues) et tes fichiers FIT. Tu peux la ranger ailleurs, sur un autre disque par exemple. L'ancien dossier n'est jamais effacé : tu le supprimes toi-même une fois rassuré."));
  }
  if (local && boot.machine === "pc") {
    parts.push(section("claude", "Claude Desktop", "Relie Foulée à Claude Desktop pour lui demander d'analyser tes séances, ta forme ou tes allures. Claude lit ta base ici même, sur ce PC."));
  }
  if (boot.application) {
    parts.push(section("app", "Application", "Foulée tourne en arrière-plan, avec son icône près de l'horloge : clic pour ouvrir l'interface, clic droit pour synchroniser ou quitter."));
  }
  if (local && boot.machine === "pc") {
    parts.push(section("telephone", "Foulée sur ton téléphone", "Ouvre ton Foulée depuis ton téléphone, où que tu sois, grâce à Tailscale : une liaison privée et chiffrée entre tes appareils, gratuite. Ce PC doit rester allumé, avec Foulée lancé."));
  }
  if (boot.machine === "serveur" && !boot.demo) {
    parts.push(section("lan", "Accès depuis le réseau local", "Ouvre Foulée depuis n'importe quel appareil de la maison, sans Tailscale, avec l'adresse du serveur. Un mot de passe le protège ; par Tailscale, il n'est jamais demandé."));
  }
  if (!local) {
    parts.push(`<section data-section="distant"><h2>Installation</h2><p class="intro">La clé Garmin et le dossier des données se règlent par Tailscale ou sur le serveur lui-même.</p></section>`);
  }
  parts.push(section("maj", "Mises à jour", ""));
  return parts.join("");
}

function section(name, title, intro) {
  return `<section data-section="${name}">
      <h2>${F.escape(title)}</h2>${intro ? `<p class="intro">${intro}</p>` : ""}
      <div data-body><p class="computed">Chargement…</p></div>
    </section>`;
}

export function wireSystem(root, boot, ctx) {
  const find = (name) => root.querySelector(`[data-section="${name}"] [data-body]`);
  if (isOnline(boot)) wireOnline(root, boot, { toast: ctx.toast, onChange: ctx.onWithings });
  if (find("cle")) keyPanel(find("cle"), boot, ctx);
  if (find("withings")) withingsPanel(find("withings"), boot, { toast: ctx.toast, startSync: ctx.startSync, onChange: ctx.onWithings });
  if (find("strava")) stravaPanel(find("strava"), boot, { toast: ctx.toast, startSync: ctx.startSync, onChange: ctx.onWithings });
  if (find("calendrier")) calendarPanel(find("calendrier"), boot, { toast: ctx.toast, onChange: ctx.onWithings });
  if (find("coach")) coachPanel(find("coach"), boot, { toast: ctx.toast, onChange: ctx.onWithings });
  if (find("notifications")) notificationsPanel(find("notifications"), { toast: ctx.toast });
  if (find("dossier")) folderPanel(find("dossier"), boot, ctx);
  if (find("claude")) claudePanel(find("claude"), ctx);
  if (find("claude-en-ligne")) claudeOnlinePanel(find("claude-en-ligne"), { toast: ctx.toast });
  if (find("installer")) installPanel(find("installer"), { toast: ctx.toast });
  if (find("beta")) betaOnlinePanel(find("beta"), boot, { toast: ctx.toast, refresh: ctx.onWithings });
  if (find("app")) appPanel(find("app"), ctx);
  if (find("telephone")) phonePanel(find("telephone"), ctx);
  if (find("lan")) lanPanel(find("lan"), ctx);
  if (find("maj")) updatesPanel(find("maj"), boot, ctx);
}

// ============================================================ clé Garmin
export async function keyPanel(box, boot, { toast, onSaved, compact = false, guide = false }) {
  let info;
  try {
    info = await api.get("/api/cle", null, { fresh: true });
  } catch (err) {
    box.innerHTML = fail(`État de la clé indisponible : ${err.message}`);
    return;
  }
  const where = boot.machine === "pc" ? "sur ce PC" : "sur le serveur";

  // Le pas-à-pas en images (déplié d'office à l'accueil et dans la mise en route), puis le champ
  const form = () => `
    ${tutorial(KEY_STEPS, { title: "Où trouver ma clé ? Le pas-à-pas en images", open: guide })}
    <p class="key-paste">Colle ta clé ici (elle commence par <code>GCDC_</code>) : Foulée la teste auprès de Garmin avant de l'enregistrer.</p>
    <div class="key-row">
      <input type="password" data-key-input autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="GCDC_…" aria-label="Clé API Garmin">
      <button class="btn btn-ghost icon-btn" type="button" data-key-show title="Afficher la clé" aria-label="Afficher la clé" aria-pressed="false">${icon("eye")}</button>
      <button class="btn btn-primary" type="button" data-key-save>${icon("check")}Tester et enregistrer</button>
      ${info.enregistree ? `<button class="btn btn-ghost" type="button" data-key-cancel>Annuler</button>` : ""}
    </div>
    <p class="hint" data-key-status aria-live="polite"></p>`;

  const render = (editing) => {
    const refused = info.refus;
    let status;
    if (refused) {
      const gone = [404, 410].includes(Number(refused.statut));
      status = `<p class="computed warn">${icon("warning")}<span><b>${gone ? "Garmin ne connaît plus ta clé" : "Garmin refuse ta clé"}</b> depuis le ${F.escape(F.dateTime(refused.depuis))}${refused.statut ? ` (HTTP ${F.escape(refused.statut)})` : ""} : la synchro est en pause. ${gone ? "Elle a été supprimée ou régénérée dans Garmin Connect" : "Elle a peut-être été révoquée ou régénérée"} : remplace-la par ta clé actuelle.</span></p>`;
    } else if (info.enregistree) {
      status = `<p class="computed ok">${icon("check")}<span>Clé enregistrée ${where}${info.enregistree_le ? ` le ${F.escape(F.dateTime(info.enregistree_le))}` : ""}.</span></p>`;
    } else {
      status = `<p class="computed">Aucune clé ${where} pour l'instant.</p>`;
    }
    const open = editing || refused || !info.enregistree;
    box.innerHTML = `${status}${open ? form() : `
      <div class="inline-actions">
        <button class="btn" type="button" data-key-edit>${icon("key")}Remplacer la clé</button>
        ${compact ? "" : `<button class="btn btn-ghost btn-danger" type="button" data-key-forget>${icon("trash")}Supprimer la clé ${where}</button>`}
      </div>`}`;
    wire();
  };

  const wire = () => {
    wireTutorials(box, KEY_STEPS);
    box.querySelector("[data-key-edit]")?.addEventListener("click", () => { render(true); box.querySelector("[data-key-input]")?.focus(); });
    box.querySelector("[data-key-cancel]")?.addEventListener("click", () => render(false));
    box.querySelector("[data-key-forget]")?.addEventListener("click", async () => {
      if (!(await ask(`Supprimer la clé ${where} ? La synchro s'arrêtera jusqu'à ce que tu en enregistres une autre.`, "Supprimer"))) return;
      try {
        info = await api.del("/api/cle");
        toast("Clé supprimée.");
        render(false);
        onSaved?.(info);
      } catch (err) {
        toast(`Suppression impossible : ${err.message}`, { error: true });
      }
    });
    const input = box.querySelector("[data-key-input]");
    if (!input) return;
    const status = box.querySelector("[data-key-status]");
    const show = box.querySelector("[data-key-show]");
    show.addEventListener("click", () => {
      const visible = input.type === "password";
      input.type = visible ? "text" : "password";
      show.setAttribute("aria-pressed", String(visible));
    });
    const save = async () => {
      const value = input.value;
      if (!value.trim()) { status.textContent = "Colle d'abord ta clé dans le champ."; input.focus(); return; }
      const button = box.querySelector("[data-key-save]");
      button.disabled = true;
      status.classList.remove("error");
      status.textContent = "Test auprès de Garmin…";
      try {
        const res = await api.put("/api/cle", { cle: value });
        input.value = "";  // vidé tout de suite : rien ne reste dans la page
        info = res;
        toast("Clé acceptée par Garmin et enregistrée.");
        render(false);
        if (res.corrections?.length) {
          box.insertAdjacentHTML("beforeend", `<p class="hint">Copie nettoyée : ${F.escape(res.corrections.join(", "))}.</p>`);
        }
        onSaved?.(res);
      } catch (err) {
        status.classList.add("error");
        status.textContent = err.message;
        button.disabled = false;
      }
    };
    box.querySelector("[data-key-save]").addEventListener("click", save);
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); save(); } });
  };
  render(false);
  return info;
}

// ================================================== dossier des données
export async function folderPanel(box, boot, { toast }) {
  let info;
  try {
    info = await api.get("/api/dossier", { anciennes: 1 }, { fresh: true });
  } catch (err) {
    box.innerHTML = fail(`Dossier indisponible : ${err.message}`);
    return;
  }
  const badge = info.source === "env" ? "fixé par le serveur" : info.est_defaut ? "par défaut" : "choisi par toi";
  const empty = !info.contenu;
  const previous = empty ? (info.anciennes || []) : [];
  box.innerHTML = `
    <dl class="about">
      <dt>Emplacement</dt><dd><code>${F.escape(info.chemin)}</code> <span class="badge">${badge}</span></dd>
      <dt>Contenu</dt><dd>${F.escape(contentText(info.contenu))} · ${F.size(info.taille)}</dd>
    </dl>
    ${info.onedrive ? `<p class="computed warn">${icon("warning")}<span>Ce dossier est synchronisé par OneDrive : tes données de santé partent dans le cloud de Microsoft. Mieux vaut un dossier hors OneDrive.</span></p>` : ""}
    ${previous.map((old) => `
      <div class="callout" data-previous="${F.escape(old.chemin)}">
        <b>Données d'une autre installation de Foulée</b>
        <p><code>${F.escape(old.chemin)}</code> : ${F.escape(contentText(old.contenu))} (${F.size(old.taille)}).</p>
        <div class="inline-actions"><button class="btn btn-primary" type="button" data-import>${icon("download")}Copier ces données ici</button>
          <span class="hint">L'ancien dossier n'est pas modifié.</span></div>
      </div>`).join("")}
    ${info.modifiable ? `
      <div class="inline-actions">
        <button class="btn" type="button" data-change>${icon("folder")}Changer de dossier…</button>
        ${info.est_defaut ? "" : `<button class="btn btn-ghost" type="button" data-default>Revenir au dossier par défaut</button>`}
      </div>
      <div class="change-panel" data-panel hidden>
        <label class="field"><span>Nouveau dossier</span>
          <span class="path-row"><input type="text" data-path spellcheck="false" placeholder="${boot.machine === "pc" ? "D:\\Sport\\Foulee" : "/chemin/vers/le/dossier"}">
          ${info.choix_fenetre ? `<button class="btn" type="button" data-browse>${icon("folder")}Parcourir…</button>` : ""}</span></label>
        <div data-verdict aria-live="polite"></div>
      </div>` : `<p class="computed">Ce dossier est imposé par la configuration du serveur (variable FOULEE_DATA).</p>`}`;

  const panel = box.querySelector("[data-panel]");
  const input = box.querySelector("[data-path]");
  const verdict = box.querySelector("[data-verdict]");

  const run = async (path, mode, button) => {
    const labels = { deplacer: "Copie de tes données…", utiliser: "Vérification de la base…", importer: "Copie des données…" };
    if (button) button.disabled = true;
    const note = document.createElement("p");
    note.className = "hint";
    note.textContent = labels[mode];
    (verdict || box).appendChild(note);
    try {
      const res = await api.put("/api/dossier", { chemin: path, mode });
      const base = res.rapport.base || {};
      toast(mode === "importer"
        ? `Données importées : ${F.int(base.seances)} séances, ${F.int(base.valeurs)} valeurs.`
        : `Foulée utilise maintenant ${res.rapport.nouveau}.`);
      setTimeout(() => location.reload(), 900);  // tout vient d'une autre base : on repart de zéro
    } catch (err) {
      note.textContent = err.message;
      note.classList.add("error");
      if (button) button.disabled = false;
    }
  };

  box.querySelectorAll("[data-import]").forEach((button) => button.addEventListener("click", () => {
    run(button.closest("[data-previous]").dataset.previous, "importer", button);
  }));
  if (!panel) return info;

  let timer = null;
  let asked = 0;
  const examine = async () => {
    const path = input.value.trim();
    if (!path) { verdict.innerHTML = ""; return; }
    const ticket = ++asked;
    let res;
    try {
      res = await api.post("/api/dossier/examiner", { chemin: path });
    } catch (err) {
      verdict.innerHTML = fail(err.message);
      return;
    }
    if (ticket !== asked) return;  // une saisie plus récente a pris le relais
    if (res.probleme) { verdict.innerHTML = fail(res.probleme); return; }
    const actions = [];
    if (res.modes.includes("deplacer")) {
      actions.push(`<p class="computed">${res.existe ? (res.vide ? "Dossier vide." : "Dossier sans données Foulée.") : "Ce dossier sera créé."} Foulée y copiera tes données (${F.size(info.taille)}) puis s'en servira.</p>
        <div class="inline-actions"><button class="btn btn-primary" type="button" data-mode="deplacer">${icon("folder")}Déplacer mes données ici</button></div>`);
    }
    if (res.contenu && !res.contenu.illisible) {
      actions.push(`<p class="computed">Ce dossier contient déjà des données Foulée : ${F.escape(contentText(res.contenu))}.</p>
        <div class="inline-actions">
          ${res.modes.includes("utiliser") ? `<button class="btn btn-primary" type="button" data-mode="utiliser">Utiliser ce dossier</button>` : ""}
          ${res.modes.includes("importer") ? `<button class="btn" type="button" data-mode="importer">${icon("download")}Copier ces données ici</button>` : ""}
        </div>
        <p class="hint">« Utiliser » : Foulée travaille désormais dans ce dossier ; tes données actuelles restent dans l'ancien.${res.modes.includes("importer") ? " « Copier » : ces données remplacent ta base actuelle, encore vide." : ""}</p>`);
    }
    if (!actions.length) {
      const reasons = Object.values(res.refus || {});
      actions.push(fail(reasons[0] || "Ce dossier ne convient pas."));
    }
    if (res.onedrive) actions.push(`<p class="computed warn">${icon("warning")}<span>Ce dossier est synchronisé par OneDrive : tes données de santé partiraient dans le cloud.</span></p>`);
    verdict.innerHTML = actions.join("");
    verdict.querySelectorAll("[data-mode]").forEach((button) => button.addEventListener("click", () => run(res.chemin, button.dataset.mode, button)));
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(examine, 450); });
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); clearTimeout(timer); examine(); } });

  box.querySelector("[data-change]").addEventListener("click", () => {
    panel.hidden = !panel.hidden;
    if (!panel.hidden) input.focus();
  });
  box.querySelector("[data-default]")?.addEventListener("click", () => {
    panel.hidden = false;
    input.value = info.defaut;
    examine();
  });
  box.querySelector("[data-browse]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const res = await api.post("/api/dossier/parcourir", { depart: input.value.trim() || info.chemin });
      if (res.chemin) { input.value = res.chemin; examine(); }
    } catch (err) {
      verdict.innerHTML = fail(err.message);
    }
    button.disabled = false;
  });
  return info;
}

// ========================================================= Claude Desktop
export async function claudePanel(box, { toast, compact = false, onChange = null }) {
  let info;
  try {
    info = await api.get("/api/claude", null, { fresh: true });
  } catch (err) {
    box.innerHTML = fail(`État de Claude Desktop indisponible : ${err.message}`);
    return;
  }
  if (!info.possible) {
    box.innerHTML = `<p class="computed">Claude Desktop se relie depuis le PC où il est installé.</p>`;
    return;
  }
  const tutorial = (open) => `
    <details class="howto" ${open ? "open" : ""}>
      <summary>Comment ça marche ?</summary>
      <ol class="steps">
        <li>Clique sur « Relier ». Foulée s'ajoute à la configuration de Claude Desktop (une copie de sauvegarde est faite à côté).</li>
        <li>Ouvre Claude Desktop. La toute première fois, Foulée met une vingtaine de secondes à apparaître.</li>
        <li>Dans une conversation, clique sur <b>+</b> puis <b>Connecteurs</b> : « foulee » y figure, activé.</li>
        <li>Demande par exemple : « Résume ma semaine d'entraînement », « Compare mon sommeil d'un poste à l'autre » ou « Quelles allures pour 6 × 800 m à 100 % de VMA ? ».</li>
      </ol>
      <p class="hint">Foulée n'apparaît pas ? Dans Claude Desktop, Paramètres → Développeur : l'entrée « foulee » indique ce qui ne va pas.</p>
    </details>`;
  if (!info.installe) {
    box.innerHTML = `<p class="computed">Claude Desktop ne semble pas installé sur ce PC. ${link(CLAUDE_DOWNLOAD, "Télécharge-le")}, ouvre-le une première fois, puis reviens ici.</p>
      <div class="inline-actions"><button class="btn" type="button" data-again>${icon("reset")}Vérifier à nouveau</button></div>${compact ? "" : tutorial(false)}`;
    box.querySelector("[data-again]").addEventListener("click", () => claudePanel(box, { toast, compact, onChange }));
    onChange?.(info);
    return info;
  }
  const other = info.fichiers.find((f) => f.foulee && !f.a_jour);
  const broken = info.fichiers.find((f) => !f.valide);
  let status;
  if (info.connecte) status = `<p class="computed ok">${icon("check")}<span>Foulée est relié à Claude Desktop.</span></p>`;
  else if (other) status = `<p class="computed">Claude Desktop est relié à une autre installation de Foulée (<code>${F.escape(other.commande || "?")}</code>) : relie-le à celle-ci.</p>`;
  else status = `<p class="computed">Foulée n'est pas encore relié à Claude Desktop.</p>`;
  const verb = info.connecte ? "Relier à nouveau" : "Relier Foulée à Claude Desktop";
  box.innerHTML = `${status}
    ${broken ? fail(`Le fichier ${broken.chemin} n'est pas un JSON valide : Foulée n'y touche pas. Corrige-le ou supprime-le, puis réessaie.`) : ""}
    ${info.ouvert ? `<p class="computed warn">${icon("info")}<span>Claude Desktop est ouvert. Il doit être fermé le temps de la modification : Foulée peut le fermer pour toi (pense à envoyer le message en cours).</span></p>` : ""}
    <div class="inline-actions">
      ${!info.connecte || !compact ? `<button class="btn ${info.connecte ? "" : "btn-primary"}" type="button" data-claude="relier">${icon("chat")}${info.ouvert ? "Fermer Claude et relier" : verb}</button>` : ""}
      ${info.connecte && !compact ? `<button class="btn btn-ghost btn-danger" type="button" data-claude="retirer">Retirer Foulée de Claude</button>` : ""}
      <span class="hint" data-claude-status aria-live="polite"></span>
    </div>
    ${tutorial(!info.connecte && !compact)}`;
  const status2 = box.querySelector("[data-claude-status]");
  box.querySelectorAll("[data-claude]").forEach((button) => button.addEventListener("click", async () => {
    const action = button.dataset.claude;
    button.disabled = true;
    status2.textContent = info.ouvert ? "Fermeture de Claude…" : "Modification…";
    try {
      const res = await api.post("/api/claude", { action, fermer: info.ouvert });
      if (res.rapport.erreurs.length) throw new Error(res.rapport.erreurs.join(" "));
      toast(action === "retirer" ? "Foulée est retiré de Claude Desktop." : "C'est fait : ouvre Claude Desktop, Foulée apparaît dans ses connecteurs.");
      claudePanel(box, { toast, compact, onChange });
    } catch (err) {
      if (/ouvert/i.test(err.message)) { claudePanel(box, { toast, compact, onChange }); return; }
      status2.textContent = err.message;
      button.disabled = false;
    }
  }));
  onChange?.(info);
  return info;
}

// ============================================================ application
async function appPanel(box, { toast }) {
  let info;
  try {
    info = await api.get("/api/app", null, { fresh: true });
  } catch (err) {
    box.innerHTML = fail(err.message);
    return;
  }
  box.innerHTML = `
    ${info.demarrage_windows === null ? "" : `<label class="check"><input type="checkbox" data-startup ${info.demarrage_windows ? "checked" : ""}>Lancer Foulée à l'ouverture de session ${info.systeme === "mac" ? "(Mac)" : "Windows"}</label>`}
    ${info.fenetre ? `<fieldset class="app-window">
      <legend>Ouvrir Foulée</legend>
      <label class="radio"><input type="radio" name="fenetre" value="application" ${info.fenetre === "application" ? "checked" : ""}>
        <span><b>Dans une fenêtre à part</b><small>${info.systeme === "mac"
          ? `Sa propre fenêtre, sans barre d'adresse, d'onglets ni de favoris (avec Google Chrome ou Microsoft Edge ; Safari n'a pas ce mode).${info.fenetre_possible ? "" : " Ni Chrome ni Edge sur ce Mac : Foulée s'ouvrira dans ton navigateur."}`
          : `Sa propre fenêtre et son icône dans la barre des tâches, sans barre d'adresse, d'onglets ni de favoris (avec Microsoft Edge).${info.fenetre_possible ? "" : " Edge est introuvable sur ce PC : Foulée s'ouvrira dans ton navigateur."}`}</small></span></label>
      <label class="radio"><input type="radio" name="fenetre" value="navigateur" ${info.fenetre === "navigateur" ? "checked" : ""}>
        <span><b>Dans mon navigateur</b><small>Un onglet de ton navigateur habituel.</small></span></label>
      <p class="computed">${info.systeme === "mac" ? "Ça vaut pour l'icône de la barre des menus et le Launchpad" : "Ça vaut pour l'icône près de l'horloge, celle du Bureau et le menu Démarrer"} : la prochaine fois que tu ouvres Foulée. Fermer la fenêtre n'arrête pas Foulée.</p>
    </fieldset>` : ""}
    <p class="computed">Tant que Foulée tourne, la synchro se fait toute seule, au rythme choisi dans « Synchro et calculs » (toutes les 3 heures par défaut). Pour l'arrêter : ${info.systeme === "mac" ? "clic sur son icône dans la barre des menus, en haut à droite" : "clic droit sur son icône près de l'horloge"}, puis « Quitter Foulée ».</p>`;
  box.querySelectorAll('input[name="fenetre"]').forEach((input) => input.addEventListener("change", async () => {
    try {
      const res = await api.put("/api/app", { fenetre: input.value });
      toast(res.fenetre === "application" ? "Foulée s'ouvrira dans sa propre fenêtre." : "Foulée s'ouvrira dans ton navigateur.");
    } catch (err) {
      toast(err.message, { error: true });
    }
  }));
  box.querySelector("[data-startup]")?.addEventListener("change", async (event) => {
    const wanted = event.target.checked;
    try {
      const res = await api.put("/api/app", { demarrage_windows: wanted });
      event.target.checked = res.demarrage_windows;
      toast(res.demarrage_windows ? "Foulée se lancera à l'ouverture de session." : "Foulée ne se lancera plus tout seul.");
    } catch (err) {
      event.target.checked = !wanted;
      toast(err.message, { error: true });
    }
  });
}

// ============================================ Foulée sur ton téléphone (PC)
async function phonePanel(body, { toast }) {
  const paint = async () => {
    let info;
    try {
      info = await api.get("/api/telephone", null, { fresh: true });
    } catch (err) {
      body.innerHTML = fail(err.message);
      return;
    }
    const recheck = `<button class="btn btn-ghost" type="button" data-phone-check>${icon("sync")}Vérifier à nouveau</button>`;
    const step = (n, title, done, text = "") => `<li class="phone-step${done ? " done" : ""}"><span class="phone-n">${done ? icon("check") : n}</span>
        <div><b>${title}</b>${text ? `<p>${text}</p>` : ""}</div></li>`;
    if (!info.actif || !info.autorise) {
      const ready = info.installe && info.connecte && info.https;
      body.innerHTML = `<ol class="phone-steps">
          ${step(1, "Tailscale installé sur ce PC", info.installe, info.installe ? "" : `Télécharge-le sur ${link(info.telechargement, "tailscale.com/download")}, installe-le, puis connecte-toi (avec ton compte Google, Microsoft ou Apple).`)}
          ${step(2, "Tailscale connecté", info.connecte, info.installe && !info.connecte ? "Ouvre Tailscale (son icône près de l'horloge) et connecte-toi." : "")}
          ${step(3, "Certificats HTTPS activés", info.https, info.connecte && !info.https ? `Une fois pour toutes : dans ${link(info.console_dns, "la console Tailscale, page DNS")}, active MagicDNS puis « Enable HTTPS ».` : "")}
          ${step(4, "Tailscale installé sur ton téléphone", false, "Depuis le Play Store ou l'App Store, avec le même compte que sur ce PC.")}
        </ol>
        <div class="inline-actions">
          ${ready ? `<button class="btn btn-primary" type="button" data-phone-on>${icon("check")}Activer l'accès depuis mon téléphone</button>` : ""}
          ${recheck}
        </div>
        ${ready && !/Mac/.test(navigator.platform) ? `<p class="computed">Si Windows demande « Autoriser cette application à apporter des modifications ? », réponds « Oui » : c'est Tailscale.</p>` : ""}`;
    } else {
      body.innerHTML = `<div class="phone-on">
          <img class="phone-qr" src="/api/telephone/qr.svg?v=${encodeURIComponent(info.nom)}" alt="QR code de l'adresse" width="150" height="150">
          <div>
            <p class="phone-state">${icon("check")}Accès depuis le téléphone activé</p>
            <p class="phone-url"><code>${F.escape(info.adresse)}</code></p>
            <ol class="steps">
              <li>Sur ton téléphone, ouvre Tailscale : il doit être connecté.</li>
              <li>Scanne ce QR code avec l'appareil photo (ou tape l'adresse) : ton Foulée s'ouvre.</li>
              <li>Pour l'avoir comme une appli : sur Android, menu ⋮ › « Installer l'application » ; sur iPhone, Partager › « Sur l'écran d'accueil ».</li>
            </ol>
            <div class="inline-actions">
              <button class="btn" type="button" data-phone-copy>${icon("copy")}Copier l'adresse</button>
              <button class="btn btn-ghost btn-danger" type="button" data-phone-off>${icon("close")}Couper l'accès</button>
            </div>
          </div>
        </div>
        <p class="computed">Seuls tes appareils connectés à ton compte Tailscale peuvent ouvrir cette adresse, par une liaison chiffrée. Ce PC doit rester allumé (pas en veille), avec Foulée lancé.</p>`;
    }
    body.querySelector("[data-phone-check]")?.addEventListener("click", paint);
    body.querySelector("[data-phone-copy]")?.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(info.adresse); toast("Adresse copiée."); } catch { toast(info.adresse); }
    });
    for (const [sel, on] of [["[data-phone-on]", true], ["[data-phone-off]", false]]) {
      body.querySelector(sel)?.addEventListener("click", async (event) => {
        event.currentTarget.disabled = true;
        try {
          await api.put("/api/telephone", { actif: on });
          toast(on ? "C'est prêt : scanne le QR code avec ton téléphone." : "Accès depuis le téléphone coupé.");
        } catch (err) {
          toast(err.message, { error: true });
        }
        paint();
      });
    }
  };
  paint();
}

// ===================================================== réseau local (serveur)
async function lanPanel(body, { toast }) {
  let info;
  try {
    info = await api.get("/api/acces-reseau", null, { fresh: true });
  } catch (err) {
    body.innerHTML = fail(`État indisponible : ${err.message}`);
    return;
  }
  const links = info.adresses.map((a) => `<a href="${F.escape(a)}/" target="_blank" rel="noopener">${F.escape(a)}</a>`).join(", ");
  if (!info.ecoute) {
    body.innerHTML = `<p class="computed">Le serveur n'écoute pas encore le réseau local : installe la dernière mise à jour, puis reviens ici.</p>`;
    return;
  }
  if (info.depuis === "reseau") {
    body.innerHTML = `<p class="computed">Tu es connecté par le réseau local${links ? ` (${links})` : ""}. Pour changer le mot de passe ou couper cet accès, passe par Tailscale.</p>
      <button class="btn" type="button" data-lan-logout>${icon("close")}Se déconnecter</button>`;
    body.querySelector("[data-lan-logout]").addEventListener("click", async () => {
      try { await api.post("/api/deconnexion"); } finally { location.replace("/connexion"); }
    });
    return;
  }
  const state = info.actif
    ? `<b>Activé</b>${links ? ` : ${links}` : ""}${info.modifie_le ? `, mot de passe choisi le ${F.escape(info.modifie_le)}` : ""}.`
    : `<b>Désactivé.</b> Les autres appareils de la maison voient une page qui les renvoie vers Tailscale${links ? ` (adresse : ${F.escape(info.adresses[0])})` : ""}.`;
  body.innerHTML = `
    <p class="computed">${state}</p>
    <div class="form-grid">
      <label class="field"><span>${info.actif ? "Nouveau mot de passe" : "Mot de passe"}</span><input type="password" name="lan_pw1" autocomplete="new-password"></label>
      <label class="field"><span>Encore une fois</span><input type="password" name="lan_pw2" autocomplete="new-password"></label>
    </div>
    <div class="inline-actions">
      <button class="btn btn-primary" type="button" data-lan-save>${icon("check")}${info.actif ? "Changer le mot de passe" : "Activer l'accès"}</button>
      ${info.actif ? `<button class="btn" type="button" data-lan-off>Couper l'accès</button>` : ""}
      <span class="hint" data-lan-status></span>
    </div>
    <p class="hint">${info.longueur_min} caractères au moins. Réservé à ta maison : cette adresse n'est pas chiffrée, n'ouvre jamais ce port sur ta box Internet.</p>`;
  const status = body.querySelector("[data-lan-status]");
  const save = async () => {
    const first = body.querySelector("[name=lan_pw1]").value;
    const second = body.querySelector("[name=lan_pw2]").value;
    if (first.length < info.longueur_min) { status.textContent = `${info.longueur_min} caractères au moins.`; return; }
    if (first !== second) { status.textContent = "Les deux saisies diffèrent."; return; }
    status.textContent = "Enregistrement…";
    try {
      await api.put("/api/acces-reseau", { mot_de_passe: first });
      toast(info.actif ? "Mot de passe changé : les appareils connectés devront le saisir à nouveau." : "Accès par le réseau local activé.");
      lanPanel(body, { toast });
    } catch (err) {
      status.textContent = err.message;
    }
  };
  body.querySelector("[data-lan-save]").addEventListener("click", save);
  body.querySelectorAll("input[type=password]").forEach((input) => input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); save(); }
  }));
  body.querySelector("[data-lan-off]")?.addEventListener("click", async () => {
    try {
      await api.del("/api/acces-reseau");
      toast("Accès par le réseau local coupé.");
      lanPanel(body, { toast });
    } catch (err) {
      status.textContent = err.message;
    }
  });
}

// ============================================================ mises à jour
async function updatesPanel(box, boot, { toast }) {
  let info;
  try {
    info = await api.get("/api/maj", null, { fresh: true });
  } catch (err) {
    box.innerHTML = fail(err.message);
    return;
  }
  const isBeta = /(a|b|rc)\d*$/i.test(info.version);
  if (info.mode === "dev") {
    box.innerHTML = `<p class="computed">Version installée : <b>${F.escape(info.version)}</b>. Cette copie de Foulée a été installée à la main (dossier décompressé) : elle se met à jour avec <code>Mettre-a-jour-Foulee.cmd</code>, ou passe à l'installateur ${link(`https://github.com/${info.depot}/releases`, "Foulee-Setup.exe")}.</p>`;
    return;
  }
  const lead = info.mode === "exe"
    ? "Foulée cherche sur GitHub une version plus récente, la télécharge, vérifie son empreinte puis l'installe. Tes données, ta clé et tes vues sont conservées."
    : "Foulée regarde sur GitHub s'il existe une version plus récente et l'installe, sans commande à taper. Tes données, ta clé et tes vues sont conservées.";
  box.innerHTML = `
    <p class="intro">${lead}</p>
    <div class="inline-actions"><span>Version installée : <b>${F.escape(info.version)}</b>${isBeta ? ` <span class="badge">bêta</span>` : ""}</span>
      <button class="btn" type="button" data-maj-check>${icon("sync")}Vérifier les mises à jour</button></div>
    <label class="check"><input type="checkbox" data-beta ${info.canal === "beta" ? "checked" : ""}>Recevoir les versions bêta (avant-premières)</label>
    <p class="hint beta-hint">Les bêtas apportent les nouveautés avant tout le monde, avec parfois quelques défauts : idéal pour tester. Décoche pour revenir aux versions stables (tu y repasses à la prochaine version stable).</p>
    ${info.mode === "exe" ? tokenBlock(info) : ""}
    <div data-maj-body aria-live="polite"></div>`;
  const body = box.querySelector("[data-maj-body]");
  const button = box.querySelector("[data-maj-check]");

  box.querySelector("[data-beta]").addEventListener("change", async (event) => {
    const canal = event.target.checked ? "beta" : "stable";
    try {
      await api.put("/api/settings", { canal_maj: canal });
      info.canal = canal;
      body.innerHTML = "";
      toast(canal === "beta" ? "Canal bêta activé : vérifie les mises à jour pour installer la dernière bêta." : "Retour au canal stable.");
      refreshUpdateAlert();  // l'alerte du haut suit le nouveau canal
    } catch (err) {
      event.target.checked = !event.target.checked;
      toast(err.message, { error: true });
    }
  });
  if (info.mode === "exe") wireToken(box, info, { toast, refresh: () => updatesPanel(box, boot, { toast }) });

  const noAnswer = noUpdateAnswer(info.mode);

  async function install() {
    button.disabled = true;
    body.innerHTML = `<p class="computed" data-maj-progress>Demande envoyée…</p>`;
    const progress = body.querySelector("[data-maj-progress]");
    try {
      const failed = await installUpdate({ mode: info.mode, boot, onProgress: (s) => { progress.textContent = s.message; } });
      if (failed) {
        progress.textContent = `✗ ${failed.message}`;
        button.disabled = false;
      }
    } catch (err) {
      progress.textContent = `✗ ${err.message}`;
      button.disabled = false;
    }
  }

  button.addEventListener("click", async () => {
    button.disabled = true;
    body.innerHTML = `<p class="computed">Recherche sur GitHub…</p>`;
    try {
      const req = await api.post("/api/maj", { action: "verifier" });
      const st = await waitFor(req.horodatage, ["verifie", "erreur"], null, 90 * 1000);
      refreshUpdateAlert();
      if (!st) {
        body.innerHTML = `<p class="computed">${F.escape(noAnswer)}</p>`;
      } else if (st.statut === "erreur") {
        body.innerHTML = fail(st.message);
        if (/jeton/i.test(st.message)) box.querySelector("details.token")?.setAttribute("open", "");
      } else if (!st.retard) {
        body.innerHTML = `<p class="computed">${F.escape(st.message)}</p>`;
      } else {
        const news = st.nouveautes || [];
        body.innerHTML = `<p class="computed"><b>${F.escape(st.message)}</b>${news.length ? " Au programme :" : ""}</p>
          ${news.length ? `<ul class="maj-news">${news.map((n) => `<li>${F.escape(n)}</li>`).join("")}</ul>` : ""}
          <div class="inline-actions"><button class="btn btn-primary" type="button" data-maj-install>${icon("download")}Mettre à jour maintenant</button>
            <span class="hint">${info.mode === "exe" ? "Foulée se ferme une minute environ, puis se relance tout seul." : "L'interface redémarre ensuite, une minute environ."}</span></div>`;
        body.querySelector("[data-maj-install]").addEventListener("click", install);
      }
    } catch (err) {
      body.innerHTML = fail(err.message);
    }
    button.disabled = false;
  });
}

function tokenBlock(info) {
  return `<details class="token">
      <summary>Jeton GitHub ${info.jeton_github ? "(enregistré, plus utile)" : "(facultatif)"}</summary>
      <p class="hint">Le dépôt de Foulée est public : ses versions se lisent sans jeton. Si un jour il redevenait privé, GitHub en demanderait un : il se crée sur ${link(GITHUB_TOKEN_PAGE, "github.com")} (type « fine-grained », accès au seul dépôt <code>${F.escape(info.depot)}</code>, permission « Contents » en lecture seule) et se range dans le coffre de Windows, comme ta clé Garmin.</p>
      ${info.jeton_github
        ? `<div class="inline-actions"><span class="ok">${icon("check")}Jeton enregistré : il ne sert plus, tu peux le supprimer.</span><button class="btn btn-ghost btn-danger" type="button" data-token-forget>Supprimer le jeton</button></div>`
        : `<div class="key-row"><input type="password" data-token autocomplete="off" spellcheck="false" placeholder="github_pat_…" aria-label="Jeton GitHub">
            <button class="btn" type="button" data-token-save>${icon("check")}Vérifier et enregistrer</button></div>
          <p class="hint" data-token-status aria-live="polite"></p>`}
    </details>`;
}

function wireToken(box, info, { toast, refresh }) {
  box.querySelector("[data-token-forget]")?.addEventListener("click", async () => {
    try { await api.del("/api/github-jeton"); toast("Jeton GitHub supprimé."); refresh(); } catch (err) { toast(err.message, { error: true }); }
  });
  const input = box.querySelector("[data-token]");
  if (!input) return;
  const status = box.querySelector("[data-token-status]");
  const save = async () => {
    if (!input.value.trim()) { status.textContent = "Colle d'abord le jeton."; return; }
    status.textContent = "Vérification auprès de GitHub…";
    try {
      await api.put("/api/github-jeton", { jeton: input.value });
      input.value = "";
      toast("Jeton GitHub enregistré.");
      refresh();
    } catch (err) {
      status.textContent = err.message;
    }
  };
  box.querySelector("[data-token-save]").addEventListener("click", save);
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); save(); } });
}
