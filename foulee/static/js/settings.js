// Page « Réglages » : profil et logo, utilisateurs, mon club, application partenaire, sites externes, coureur, objectifs, horaires, zones FC et d'allure,
// synchro, vues, sauvegarde ; puis l'installation (clé Garmin, dossier, Claude Desktop, mises à jour :
// voir system.js).
import { vmaHelpHTML, wireVmaHelp } from "./vma.js";
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { goalManager } from "./goals.js";
import { partnerPanel, sitesPanel } from "./appli-externe.js";
import { clubPanel } from "./settings-club.js";
import { logoLibrary } from "./logo-choice.js";
import { profilePanel, transferPanel } from "./settings-profile.js";
import { scheduleEditor } from "./settings-schedule.js";
import { settingsShell } from "./settings-shell.js";
import { canSync } from "./en-ligne.js";
import { hrZonesEditor, paceZonesEditor, zoneColorsEditor } from "./settings-zones.js";
import { renfoEditor } from "./settings-renfo.js";
import { systemSections, wireSystem } from "./system.js";
import { accessPanel, usersPanel } from "./users.js";
import { appearancePanel } from "./settings-apparence.js";

export function renderSettings(page, boot, { onSaved, onProfile, refreshBoot, toast, resetViews, startSync, getTheme, setTheme, section = null }) {
  const s = structuredClone(boot.reglages);
  const hr = boot.profil_fc || {};
  const principal = boot.utilisateur?.principal !== false;
  const users = boot.utilisateurs || [];
  const me = users.find((u) => u.courant);
  // en ligne, seule la clé Garmin va chercher les fichiers FIT : sans elle, ce réglage ne ferait rien (il garde sa valeur)
  const fitNeedsKey = boot.machine === "en_ligne" && !boot.cle;
  page.innerHTML = `
    <header class="head"><div><h1>Réglages</h1>
      <div class="head-sub"><span>${users.length > 1 && me ? `Profil de <b>${F.escape(me.prenom)}</b> : ces réglages ne concernent que ce profil. ` : ""}Chaque changement s'enregistre tout de suite.</span></div></div>
      <span class="st-status" data-status role="status" aria-live="polite"></span></header>
    <div class="st-shell" data-mode="detail">
    <aside class="st-side" data-side></aside>
    <div class="st-main" data-main>
    <button class="btn btn-ghost st-back" type="button" data-back>${icon("left")}Réglages</button>
    <h2 class="st-title" data-theme-title></h2>
    <p class="st-empty" data-empty hidden>Aucune rubrique ne contient ces mots. Essaie un autre terme (« VMA », « Strava », « mise à jour »…).</p>
    <div class="settings settings-system">
      <section data-section="profil">
        <h2>Profil et logo</h2>
        <p class="intro">Ton prénom et ta photo s'affichent sur l'accueil ; le logo choisi s'affiche à côté de « Foulée », en haut de la colonne (l'icône de l'application reste celle de Foulée). Chaque choix s'enregistre tout de suite.</p>
        <div data-profile></div>
        <div class="access" data-access></div>
      </section>
      ${principal ? `<section data-section="utilisateurs">
        <h2>Gestion des utilisateurs</h2>
        <p class="intro">Un profil par personne : chacun a ses données Garmin (avec sa propre clé), ses vues, ses réglages et sa synchro. Tu es l'utilisateur principal : toi seul ajoutes ou retires des profils et règles l'installation (mises à jour, dossier des données${boot.machine === "serveur" ? ", accès par le réseau local" : ""}…). On passe d'un profil à l'autre avec son prénom, en haut à droite de l'Accueil.</p>
        <div data-users></div>
      </section>` : ""}
      <section data-section="club">
        <h2>Mon club</h2>
        <p class="intro">Licencié dans un club d'athlétisme ? Coche la case : Foulée t'ajoute une vue « Mon club » avec ses coordonnées, ta licence et, en un clic, le classement du club sur le site de la FFA.</p>
        <div data-club></div>
      </section>
      <section data-section="partenaire">
        <h2>Application partenaire</h2>
        <p class="intro">Le site de ton club (par défaut Club en ligne : entraînements, compétitions, annuaire…) directement dans Foulée, avec son entrée dans la colonne de gauche.</p>
        <div data-partner></div>
      </section>
      <section data-section="sites">
        <h2>Sites externes</h2>
        <p class="intro">D'autres sites dans Foulée (la FFA, ta ligue, un site de course…), chacun avec son entrée dans la colonne de gauche, sous l'application partenaire, et son logo si tu veux.</p>
        <div data-sites></div>
      </section>
    </div>
    <form class="settings" id="settings-form" novalidate>
      <section data-section="coureur">
        <h2>Profil de coureur</h2>
        <p class="intro">La VMA cale tes allures et tes fractions rapides. Laisse les fréquences cardiaques vides pour utiliser tes zones Garmin et ta FC de repos mesurée.</p>
        <div class="form-grid">
          <label class="field"><span>VMA (km/h)</span><input type="number" step="0.1" min="8" max="30" name="vma_kmh" value="${F.escape(s.vma_kmh ?? "")}" placeholder="pas encore donnée"></label>
          <label class="field"><span>FC max (bpm)</span><input type="number" min="120" max="230" name="fc_max" value="${F.escape(s.fc_max ?? "")}" placeholder="${F.int(hr.max)} (${F.escape(hr.source_max || "auto")})"></label>
          <label class="field"><span>FC de repos (bpm)</span><input type="number" min="30" max="100" name="fc_repos" value="${F.escape(s.fc_repos ?? "")}" placeholder="${F.int(hr.rest)} (${F.escape(hr.source_rest || "auto")})"></label>
          <label class="field"><span>Formule du TRIMP</span><select name="sexe"><option value="H" ${s.sexe !== "F" ? "selected" : ""}>Homme (coefficient 1,92)</option><option value="F" ${s.sexe === "F" ? "selected" : ""}>Femme (coefficient 1,67)</option></select></label>
        </div>
        ${vmaHelpHTML()}
      </section>

      <section data-section="objectif">
        <h2>Objectifs</h2>
        <p class="intro">Ton objectif principal alimente le compte à rebours, l'allure cible et la tuile des fractions rapides ; les objectifs secondaires (courses de préparation…) s'affichent dessous, sur l'Accueil. Chaque changement s'enregistre tout de suite.</p>
        <div data-goals></div>
      </section>

      <section data-section="horaires">
        <h2>Horaires de travail</h2>
        <p class="intro">Foulée s'en sert pour comparer ta récupération d'un poste à l'autre, colorer tes courbes et t'afficher ton poste du jour.</p>
        <div data-schedule></div>
      </section>

      <section data-section="zones-fc">
        <h2>Zones de fréquence cardiaque</h2>
        <p class="intro">Elles comptent ton temps par zone dans chaque séance : soit celles de ta montre, soit les tiennes, réglées ici.</p>
        <div data-hr-zones></div>
        <h3>Couleurs des zones</h3>
        <div data-zone-colors></div>
      </section>

      <section data-section="zones">
        <h2>Zones d'allure et fractions</h2>
        <p class="intro">Cinq zones d'allure pour la course à pied. Garmin ne donne pas à Foulée les zones d'allure de ta montre : elles se règlent ici, depuis ta VMA (les allures du club), ta vitesse au seuil ou à la main. Le seuil des fractions décide quels tours comptent comme rapides.</p>
        <div data-pace-zones></div>
        <div class="form-grid" style="margin-top:12px">
          <label class="field"><span>Fractions rapides (% VMA)</span><input type="number" min="60" max="120" step="1" name="fractions" value="${F.escape(s.fractions_seuil_pct_vma)}"></label>
        </div>
        <p class="computed" data-fractions></p>
      </section>

      <section data-section="renfo">
        <h2>Renfo</h2>
        <p class="intro">Ce qui guide les tuiles Renfo et l'Atelier : ton objectif de la semaine, l'équilibre avant / arrière que tu vises, ton niveau et ce que tu as sous la main.</p>
        <div data-renfo></div>
      </section>

      <section data-section="synchro">
        <h2>Synchro et calculs</h2>
        <div class="form-grid">
          <label class="field" ${fitNeedsKey ? "hidden" : ""}><span>Fichiers FIT téléchargés d'office</span><select name="fit_auto_jours">${[[0, "Aucun (à la demande)"], [90, "3 derniers mois"], [180, "6 derniers mois"], [365, "Dernière année"], [730, "Deux dernières années"], [3660, "Tous"]].map(([v, l]) => `<option value="${v}" ${Number(s.fit_auto_jours) === v ? "selected" : ""}>${l}</option>`).join("")}</select>
            <span class="hint">Les plus anciens se téléchargent quand tu ouvres la séance. Si tu en demandes plus, ils arrivent au fil des synchros.</span></label>
          <label class="field"><span>Charge d'une séance</span><select name="charge_source"><option value="garmin" ${s.charge_source !== "trimp" ? "selected" : ""}>Celle de Garmin</option><option value="trimp" ${s.charge_source === "trimp" ? "selected" : ""}>Le TRIMP de Foulée</option></select>
            <span class="hint">Le TRIMP, tiré de ta fréquence cardiaque, sert aussi quand Garmin n'en donne pas.</span></label>
          <label class="field"><span>Fond de carte</span><select name="carte_fond">${[["osm", "OpenStreetMap"], ["ign", "Plan IGN"], ["aucun", boot.machine === "en_ligne" ? "Aucun (le tracé seul)" : "Aucun (tracé seul, rien ne sort du PC)"]].map(([v, l]) => `<option value="${v}" ${s.carte_fond === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        </div>
        ${syncRhythm(s, boot)}
      </section>

      <section data-section="vues">
        <h2>Vues</h2>
        <p class="intro">Restaure les vues d'origine (dont l'Accueil) si tu les as trop modifiées. Tes vues personnelles sont conservées.</p>
        <button class="btn" type="button" data-reset-views>${icon("reset")}Restaurer les vues d'origine</button>
      </section>

    </form>
    <div class="settings settings-system">
      <section data-section="apparence">
        <h2>Thème et styles</h2>
        <p class="intro">Un style pour le thème clair, un autre pour le thème sombre : parmi ceux de Foulée, ou à tes couleurs. Chaque choix s'applique et s'enregistre tout de suite.</p>
        <div data-apparence></div>
      </section>
    </div>
    <div class="settings settings-system" id="settings-system">
      <section data-section="sauvegarde">
        <h2>Sauvegarde des réglages</h2>
        <p class="intro">${boot.machine === "en_ligne" ? "Tes réglages et tes vues dans un fichier : pour les mettre de côté, ou les reprendre dans un autre compte." : "Chaque installation (ce PC, ton serveur) garde ses propres réglages. Exporte-les dans un fichier pour les reprendre ailleurs, ou les mettre de côté."}</p>
        <div data-transfer></div>
      </section>
      ${systemSections(boot)}
      <section data-section="apropos">
        <h2>À propos</h2>
        <dl class="about">
          <dt>Version</dt><dd>Foulée ${F.escape(boot.version)}${boot.demo ? " (mode démo)" : ""}</dd>
          <dt>Installation</dt><dd>${{ exe: "application Windows (Foulee-Setup.exe)", serveur: "serveur", dev: "dossier décompressé (installation manuelle)", en_ligne: "Foulée en ligne (rien d'installé sur cet appareil)" }[boot.installation] || F.escape(boot.installation)}</dd>
          <dt>${boot.machine === "en_ligne" ? "Tes données" : "Clé API Garmin"}</dt><dd>${boot.machine === "en_ligne" ? [boot.en_ligne?.montre !== "coros" || boot.en_ligne?.garmin?.relie ? "envoyées par Garmin à chaque synchro de ta montre" : "", boot.en_ligne?.coros?.relie ? "lues chez COROS au fil de la journée" : ""].filter(Boolean).join(", et ") : boot.demo ? "Inutile en mode démo" : boot.cle ? (boot.machine === "serveur" ? "Enregistrée sur le serveur" : "Enregistrée sur ce PC") : "Absente : ajoute-la dans la rubrique « Clé API Garmin »"}</dd>
          ${boot.dossier_donnees ? `<dt>Données</dt><dd>${F.escape(boot.dossier_donnees)}</dd>` : ""}
          <dt>Contenu</dt><dd>${F.int(boot.volumes.activities)} séances, ${F.int(boot.volumes.daily)} valeurs quotidiennes, ${F.int(boot.volumes.streams)} séances avec courbes</dd>
          <dt>Depuis le</dt><dd>${boot.premiere_date ? F.dateLong(boot.premiere_date, { year: true }) : "–"}</dd>
        </dl>
        <div class="inline-actions">
          <a class="btn" href="#/aide">${icon("help")}Aide et questions fréquentes</a>
          <a class="btn" href="#/retours">${icon("feedback")}Un bug, une idée ? Parles-en !</a>
        </div>
        ${boot.acces === "local" && !boot.demo ? `<p class="hint"><a href="#/bienvenue">Revoir la page d'accueil</a> (clé, premier import, Claude Desktop).</p>` : ""}
      </section>
    </div>
    </div></div>`;

  const form = page.querySelector("#settings-form");
  const val = (name) => form.elements[name]?.value;
  const num = (name) => { const v = val(name); return v === "" || v === undefined ? null : Number(v); };
  const vma = () => num("vma_kmh");  // null tant qu'elle n'est pas donnée : aucune allure ne s'invente
  const profile = () => ({ max: num("fc_max") || hr.max || 190, rest: num("fc_repos") || hr.rest || 50 });

  profilePanel(page.querySelector("[data-profile]"), boot, { toast, onProfile });
  accessPanel(page.querySelector("[data-access]"), boot, { toast, onChange: () => refreshBoot() });
  if (principal) usersPanel(page.querySelector("[data-users]"), boot, { toast, onChange: () => refreshBoot() });
  const logos = logoLibrary(boot);  // une seule liste pour le logo du club, de l'application partenaire et des sites
  clubPanel(page.querySelector("[data-club]"), boot, { toast, onChange: () => refreshBoot(), logos });
  partnerPanel(page.querySelector("[data-partner]"), boot, { toast, onChange: () => refreshBoot(), logos });
  sitesPanel(page.querySelector("[data-sites]"), boot, { toast, onChange: () => refreshBoot(), logos });
  const schedule = scheduleEditor(page.querySelector("[data-schedule]"), s.horaires);
  const hrZones = hrZonesEditor(page.querySelector("[data-hr-zones]"), boot, profile);
  const paceZones = paceZonesEditor(page.querySelector("[data-pace-zones]"), boot, vma);
  const renfoSettings = renfoEditor(page.querySelector("[data-renfo]"), boot);
  const zoneColors = zoneColorsEditor(page.querySelector("[data-zone-colors]"), boot, {
    onApply: () => { hrZones.refresh(); paceZones.refresh(); },
  });
  goalManager(page.querySelector("[data-goals]"), {
    toast,
    vma,
    onChange: (res) => { boot.reglages = res.reglages; boot.objectif = res.objectif; },
  }).catch((err) => { page.querySelector("[data-goals]").innerHTML = `<p class="hint">${F.escape(err.message)}</p>`; });
  appearancePanel(page.querySelector("[data-apparence]"), boot, { getTheme, setTheme, toast, onSaved });
  transferPanel(page.querySelector("[data-transfer]"), boot, {
    toast,
    onImported: () => refreshBoot("sauvegarde"),
  });

  const refresh = (event) => {
    form.querySelector("[data-fractions]").innerHTML = !vma() ? "Donne ta VMA pour repérer tes fractions rapides." : `Fractions rapides : plus rapides que <b>${F.pace((vma() * (num("fractions") || 85)) / 100 / 3.6)} /km</b>.`;
    const name = event?.target?.name;
    if (name === "fc_max" || name === "fc_repos") hrZones.refresh();
    if (name === "vma_kmh") paceZones.refresh();
  };
  form.addEventListener("input", refresh);
  wireVmaHelp(form, form.elements.vma_kmh);
  refresh();

  form.querySelector("[data-reset-views]").addEventListener("click", resetViews);
  wireSyncRhythm(form);
  // Withings connecté ou déconnecté : la colonne (vue « Withings ») et le bandeau suivent, la page reste en place
  wireSystem(page.querySelector("#settings-system"), boot, { toast, startSync, section, onWithings: () => refreshBoot() });
  settingsShell(page.querySelector(".st-shell"), { section });
  if (section) {
    const target = page.querySelector(`[data-section="${CSS.escape(section)}"]`);
    if (target) keepInView(page, target);
  }

  // Enregistrement immédiat : après chaque changement (frappe, liste, curseur des zones, bouton d'un éditeur),
  // Foulée compare avec ce qui est enregistré et n'envoie que s'il y a du nouveau.
  const status = page.querySelector("[data-status]");
  const payloadNow = () => {
    const pace = paceZones.value();
    const payload = {
      vma_kmh: vma(),
      fc_max: num("fc_max"),
      fc_repos: num("fc_repos"),
      sexe: val("sexe"),
      horaires: schedule.value(),
      zones_fc: hrZones.value(),
      zones_allure: pace,
      couleurs_zones: zoneColors.value(),
      renfo: renfoSettings.value(),
      fractions_seuil_pct_vma: num("fractions") || 85,
      fit_auto_jours: Number(val("fit_auto_jours")),
      synchro_auto: syncRhythmValue(form, s),
      charge_source: val("charge_source"),
      carte_fond: val("carte_fond"),
    };
    if (pace.methode === "pct_vma" && pace.pct) payload.zones_allure_pct_vma = pace.pct;  // réglage historique
    return payload;
  };
  let saved = JSON.stringify(payloadNow());
  let timer = null;
  let running = false;
  const save = async () => {
    const payload = payloadNow();
    const text = JSON.stringify(payload);
    if (text === saved || running) return;
    running = true;
    status.className = "st-status busy";
    status.innerHTML = `<span class="spinner" aria-hidden="true"></span>Enregistrement…`;
    try {
      const res = await api.put("/api/settings", payload);
      saved = text;
      status.className = "st-status ok";
      status.innerHTML = `${icon("check")}Enregistré`;
      if (res.recalcul) toast("Enregistré : zones et charge sont en cours de recalcul.");
      onSaved(res);
    } catch (err) {
      status.className = "st-status error";
      status.innerHTML = `${icon("warning")}<span>${F.escape(err.message)}</span>`;
    }
    running = false;
    if (JSON.stringify(payloadNow()) !== saved) queue(600);  // changé pendant l'envoi
  };
  const queue = (delay = 700) => { clearTimeout(timer); timer = setTimeout(save, delay); };
  form.addEventListener("input", () => queue(900));
  form.addEventListener("change", () => queue(300));
  form.addEventListener("pointerup", () => queue(400));
  form.addEventListener("click", (e) => { if (e.target.closest("button")) queue(400); });
  form.addEventListener("submit", (e) => { e.preventDefault(); queue(0); });
}

// ---------------------------------------------------------------- rythme de la synchro automatique
// De 30 minutes à 12 heures (bornes vérifiées par le serveur, voir sync.py), 3 heures conseillées.
const RHYTHMS = [30, 60, 120, 180, 240, 360, 480, 720];
const DEFAULT_RHYTHM = 180;

/** « 30 minutes », « 1 heure », « 8 heures », « 1 h 30 ». */
function span(minutes) {
  if (minutes < 60) return `${minutes} minutes`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${String(m).padStart(2, "0")}` : `${h} heure${h > 1 ? "s" : ""}`;
}
const every = (minutes) => (minutes === 60 ? "toutes les heures" : `toutes les ${span(minutes)}`);
const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function rhythmSelect(name, label, minutes) {
  const chosen = Math.min(720, Math.max(30, Math.round(Number(minutes) || DEFAULT_RHYTHM)));
  // un délai réglé ailleurs (par Claude : 90 minutes…) reste proposé, pour ne pas être remplacé à l'enregistrement
  const values = [...new Set([...RHYTHMS, chosen])].sort((a, b) => a - b);
  return `<label class="field"><span>${label}</span><select name="${name}" data-rhythm>${values.map((v) =>
    `<option value="${v}" ${v === chosen ? "selected" : ""}>${cap(every(v))}${v === DEFAULT_RHYTHM ? " (conseillé)" : ""}</option>`).join("")}</select></label>`;
}

/** Un délai par source branchée (Garmin, COROS, Withings, Strava), avec le conseil des 3 heures. */
function syncRhythm(s, boot) {
  const chosen = s.synchro_auto || {};
  const online = boot.machine === "en_ligne";
  if (!canSync(boot)) return `<p class="computed info">${icon("info")}<span>Rien à régler ici : ta montre envoie ses données toute seule, à chacune de ses synchros.</span></p>`;
  const coros = Boolean(boot.en_ligne?.coros?.relie && !boot.en_ligne.coros.fini);   // une montre d'avant, toute lue : plus rien à régler
  const where = online || boot.machine === "serveur" ? "sur le serveur, jour et nuit" : "sur ce PC, tant que Foulée est ouvert (son icône près de l'horloge)";
  return `<h3>Synchro automatique</h3>
    <p class="intro">Foulée récupère tout seul tes nouvelles données, au rythme choisi pour chaque source : ${where}.${online && boot.en_ligne?.garmin?.relie ? " Ce que Garmin envoie de ta montre n'attend pas ce délai." : ""}${coros ? " Une nouvelle séance COROS non plus : Foulée regarde toutes les 20 minutes, de 6 h à 23 h." : ""}</p>
    <div class="form-grid rhythm-grid">
      ${boot.cle || (!online && !(boot.withings?.connecte || boot.strava?.connecte)) ? rhythmSelect("synchro_garmin", "Garmin", chosen.garmin) : ""}
      ${coros ? rhythmSelect("synchro_coros", "COROS", chosen.coros) : ""}
      ${boot.withings?.connecte ? rhythmSelect("synchro_withings", "Withings", chosen.withings) : ""}
      ${boot.strava?.connecte && !boot.demo ? rhythmSelect("synchro_strava", "Strava", chosen.strava) : ""}
      ${(online ? boot.calendrier?.a_lien : boot.calendrier?.lie) && !boot.demo ? rhythmSelect("synchro_calendrier", "Calendrier", chosen.calendrier) : ""}
    </div>
    <p class="computed info">${icon("info")}<span><b>3 heures, c'est un bon compromis</b> : tes séances, tes nuits et tes pesées arrivent dans la journée sans solliciter Garmin et Withings pour rien. Plus rapproché, Foulée redemande sans cesse des données qui n'ont pas bougé. Besoin d'une donnée tout de suite (la séance de ce matin) ? «&nbsp;Synchroniser&nbsp;», dans la colonne de gauche, la récupère à l'instant.</span></p>
    <p class="computed" data-rhythm-note hidden></p>`;
}

function syncRhythmValue(form, s) {
  const out = { ...(s.synchro_auto || {}) };
  for (const name of ["garmin", "coros", "withings", "strava", "calendrier"]) {
    const value = form.elements[`synchro_${name}`]?.value;
    if (value) out[name] = Number(value);
  }
  return out;
}

/** Sous le choix : ce que coûte un rythme serré (des demandes pour rien) ou lâche (des données en retard). */
function wireSyncRhythm(form) {
  const note = form.querySelector("[data-rhythm-note]");
  if (!note) return;
  const update = () => {
    const values = [...form.querySelectorAll("[data-rhythm]")].map((el) => Number(el.value));
    const fast = Math.min(...values);
    const slow = Math.max(...values);
    let text = "";
    if (fast < DEFAULT_RHYTHM) {
      text = `${icon("warning")}<span>${cap(every(fast))} : environ ${Math.round(1440 / fast)} synchros par jour, la plupart sans rien de nouveau, et les services peuvent limiter les demandes trop fréquentes. Pour une donnée précise, «&nbsp;Synchroniser&nbsp;» au bon moment fait mieux.</span>`;
    } else if (slow > 360) {
      text = `${icon("info")}<span>${cap(every(slow))} : une nouvelle séance ou une pesée peut mettre jusqu'à ${span(slow)} à arriver dans Foulée.</span>`;
    }
    note.innerHTML = text;
    note.className = `computed ${fast < DEFAULT_RHYTHM ? "warn" : "info"}`;
    note.hidden = !text;
  };
  form.querySelectorAll("[data-rhythm]").forEach((el) => el.addEventListener("change", update));
  update();
}

/**
 * Amène une rubrique à l'écran (lien « …?section=maj ») et l'y garde pendant que les panneaux du dessus
 * finissent de se charger (clé, dossier, Claude…), tant que l'utilisateur ne fait pas défiler lui-même.
 */
function keepInView(page, target) {
  const events = ["wheel", "touchmove", "keydown", "mousedown"];
  const stop = () => {
    observer.disconnect();
    events.forEach((name) => removeEventListener(name, stop));
  };
  const jump = () => (target.isConnected ? target.scrollIntoView({ block: "start" }) : stop());
  const observer = new ResizeObserver(() => requestAnimationFrame(jump));
  observer.observe(page);
  events.forEach((name) => addEventListener(name, stop, { passive: true }));
  setTimeout(stop, 4000);
}
