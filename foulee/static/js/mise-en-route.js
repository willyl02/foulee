// Foulée en ligne : la mise en route, une étape à la fois (« Suivant » ou « Passer, je le ferai plus tard »).
// Elle s'ouvre d'elle-même à la première connexion et se relance depuis Réglages → Connexions → Mon compte en ligne.
// Étapes : la montre Garmin, l'historique (clé personnelle, une seule fois), le calendrier Garmin, le coureur, les
// horaires, l'objectif.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { appIconSVG } from "./logos.js";
import { setOnboardingReturn, watchPanel } from "./en-ligne.js";
import { scheduleEditor } from "./settings-schedule.js";
import { keyPanel } from "./system.js";
import { installPanel } from "./installer.js";
import { calendarPanel } from "./settings-calendrier.js";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const SINCE = [[182, "6 mois"], [365, "1 an"], [730, "2 ans (conseillé)"], [1825, "5 ans"], ["date", "Depuis une date précise…"]];
const STEPS = [
  { id: "bienvenue", titre: "Bienvenue" },
  { id: "montre", titre: "Ta montre Garmin", icone: "watch" },
  { id: "historique", titre: "Ton historique Garmin", icone: "download", facultatif: true },
  { id: "calendrier", titre: "Ton calendrier Garmin", icone: "calendar", facultatif: true },
  { id: "coureur", titre: "Toi, le coureur", icone: "user" },
  { id: "coach", titre: "Ton coach", icone: "club", facultatif: true },
  { id: "horaires", titre: "Tes horaires de travail", icone: "clock", facultatif: true },
  { id: "objectif", titre: "Ton objectif", icone: "flag", facultatif: true },
  { id: "fin", titre: "C'est prêt" },
];

export function renderOnboarding(page, boot, { toast, params, onDone, refreshBoot }) {
  // Sans la clé API Garmin personnelle (retirée par l'administrateur du club), pas d'étape « historique »
  // Un compte coach n'a pas l'étape « Ton coach »
  // Sans le calendrier (retiré par l'administrateur), pas d'étape « calendrier »
  const steps = STEPS.filter((s) => (s.id !== "historique" || boot.en_ligne?.fonctions?.cle_garmin !== false)
    && (s.id !== "calendrier" || boot.en_ligne?.fonctions?.calendrier !== false)
    && (s.id !== "coach" || boot.coach?.role !== "coach"));
  let index = 0;
  const done = {};  // par étape : « fait » ou « passe » (le récapitulatif de la fin)
  const wanted = params.get("etape");
  if (wanted !== null && steps[Number(wanted) + 1]) index = Number(wanted) + 1;  // retour des Réglages : l'étape d'après
  setOnboardingReturn(null);

  const finish = async (where = "#/") => {
    try { await api.put("/api/en-ligne/mise-en-route", {}); } catch (e) { /* tant pis : elle se rouvrira */ }
    onDone?.(where);
  };

  const show = () => {
    const step = steps[index];
    const count = steps.length - 2;  // ni l'accueil ni la fin
    page.innerHTML = `<div class="welcome mer">
      <header class="welcome-head"><span class="welcome-logo">${appIconSVG(46)}</span>
        <div><h1>${step.id === "bienvenue" ? "Bienvenue dans Foulée" : F.escape(step.titre)}</h1>
        ${index > 0 && index <= count ? `<p class="mer-count">Étape ${index} sur ${count}${step.facultatif ? " · facultative" : ""}</p>` : ""}</div></header>
      <ol class="mer-dots" aria-hidden="true">${steps.slice(1, -1).map((s, i) => `<li class="${i + 1 === index ? "now" : done[s.id] === "fait" ? "done" : ""}">${icon(s.icone)}</li>`).join("")}</ol>
      <div class="mer-body" data-body></div>
      <div class="mer-foot">
        ${index > 0 && index < steps.length - 1 ? `<button class="btn btn-ghost" type="button" data-back>${icon("left")}Précédent</button>` : "<span></span>"}
        <div class="inline-actions">
          ${step.id === "bienvenue" ? `<button class="btn btn-ghost" type="button" data-skip-all>Passer la mise en route</button>`
            : step.id !== "fin" ? `<button class="btn btn-ghost" type="button" data-skip>Passer, je le ferai plus tard</button>` : ""}
          <button class="btn btn-primary" type="button" data-next>${step.id === "bienvenue" ? `Commencer${icon("right")}` : step.id === "fin" ? `${icon("chart")}Ouvrir mon tableau de bord` : `Suivant${icon("right")}`}</button>
        </div>
      </div></div>`;
    const body = page.querySelector("[data-body]");
    const save = BODIES[step.id](body, { boot, toast, index, refreshBoot, done, steps }) || (async () => true);
    page.querySelector("[data-next]").addEventListener("click", async (e) => {
      const button = e.currentTarget;
      if (step.id === "fin") { finish(); return; }
      button.disabled = true;
      let ok = false;
      try { ok = await save(); } catch (err) { toast(err.message, true); }
      button.disabled = false;
      if (ok !== false) { done[step.id] = ok === "rien" ? "passe" : "fait"; index += 1; show(); }
    });
    page.querySelector("[data-skip]")?.addEventListener("click", () => { done[step.id] = "passe"; index += 1; show(); });
    page.querySelector("[data-back]")?.addEventListener("click", () => { index -= 1; show(); });
    page.querySelector("[data-skip-all]")?.addEventListener("click", () => finish());
    window.scrollTo({ top: 0 });
  };
  show();
}

const BODIES = {
  bienvenue(body, { boot }) {
    const name = boot.en_ligne?.compte?.nom?.split(" ")[0] || "";
    body.innerHTML = `<p class="mer-lead">${name ? `Bonjour ${F.escape(name)} ! ` : ""}Quelques minutes pour tout brancher : ta montre, ${boot.en_ligne?.fonctions?.cle_garmin === false ? "" : "ton historique, "}${boot.en_ligne?.fonctions?.calendrier === false ? "" : "ton calendrier, "}ton profil de coureur, tes horaires et ton objectif.</p>
      <ul class="mer-plan">
        <li>${icon("watch")}<span><b>Ta montre</b> : deux clics chez Garmin, guidés en images.</span></li>
        ${boot.en_ligne?.fonctions?.cle_garmin === false ? "" : `<li>${icon("download")}<span><b>Ton historique</b> : ta clé Garmin, pas à pas, pour retrouver tes anciennes séances.</span></li>`}
        ${boot.en_ligne?.fonctions?.calendrier === false ? "" : `<li>${icon("calendar")}<span><b>Ton calendrier</b> : tes séances programmées et tes courses de Garmin Connect, dans Foulée.</span></li>`}
        <li>${icon("user")}<span><b>Toi</b> : VMA et fréquences cardiaques, pour tes allures et tes zones.</span></li>
        ${boot.coach?.role === "coach" ? "" : `<li>${icon("club")}<span><b>Ton coach</b> : celui du club qui te suit, s'il y en a un.</span></li>`}
        <li>${icon("clock")}<span><b>Tes horaires</b> : si tu travailles en postes, réglés ici même.</span></li>
        <li>${icon("flag")}<span><b>Ton objectif</b> : ta prochaine course.</span></li>
      </ul>
      <p class="hint">Compte 5 à 10 minutes. Chaque étape peut se passer et se faire plus tard ; cette mise en route se relance depuis Réglages → Connexions → Mon compte en ligne.</p>`;
  },

  montre(body, { toast, refreshBoot }) {
    body.innerHTML = `<p class="mer-lead">Relie ta montre une fois : Garmin enverra ensuite tes séances, ton sommeil et ta forme à chaque synchro, sans rien faire.</p>
      <p class="hint">La page de Garmin s'ouvre dans un nouvel onglet ; les captures ci-dessous montrent quoi y faire. De retour ici, coche « Recevoir mes données Garmin » : c'est ton accord pour que tes données arrivent dans Foulée.</p>
      <div data-watch></div>`;
    watchPanel(body.querySelector("[data-watch]"), { toast, onChange: refreshBoot, guide: true });
    return async () => {  // « Suivant » sans montre reliée : l'étape reste à faire (récapitulatif)
      try { return (await api.get("/api/en-ligne/moi", null, { fresh: true })).garmin?.relie ? true : "rien"; } catch (e) { return "rien"; }
    };
  },

  historique(body, { boot, toast }) {
    body.innerHTML = `<p class="mer-lead">Garmin n'envoie que ce qui arrive après la liaison de ta montre. Pour nourrir Foulée dès le début, importe ton historique avec ta clé de l'API personnelle de Garmin.</p>
      <p class="hint">Foulée récupère ton historique et la photo de ton compte Garmin. Garde ta clé pour lancer une synchro manuelle complète (bouton « Synchroniser »), ou fais-la effacer du serveur juste après l'import : la suite arrive de toute façon par la liaison de ta montre.</p>
      <div data-key></div><div data-import></div>`;
    const importBox = body.querySelector("[data-import]");
    const guide = true;  // le pas-à-pas en images, déplié
    let started = false;  // clé enregistrée ou import lancé : l'étape compte comme faite
    let ready = false;
    const paintImport = () => {
      importBox.innerHTML = `<div class="inline-actions">
          <label class="inline-field"><span>Depuis</span><select data-since>${SINCE.map(([v, l]) => `<option value="${v}" ${v === 730 ? "selected" : ""}>${l}</option>`).join("")}</select></label>
          <input type="date" data-since-date hidden aria-label="Date de début" max="${F.isoDate(new Date())}">
          <button class="btn btn-primary" type="button" data-go ${ready ? "" : "disabled"}>${icon("download")}Importer mon historique</button></div>
        <label class="co-check"><input type="checkbox" data-forget><span>Effacer ma clé du serveur après l'import</span></label>
        <p class="hint" data-status>${ready ? "" : "Enregistre d'abord ta clé."}</p>`;
      const select = importBox.querySelector("[data-since]");
      const date = importBox.querySelector("[data-since-date]");
      select.addEventListener("change", () => { date.hidden = select.value !== "date"; });
      importBox.querySelector("[data-go]").addEventListener("click", async () => {
        const status = importBox.querySelector("[data-status]");
        const since = select.value === "date" ? date.value : F.isoDate(F.addDays(new Date(), -Number(select.value)));
        if (!since) { status.textContent = "Choisis une date de début."; return; }
        try {
          const res = await api.post("/api/sync", { depuis: since, oublier_cle: importBox.querySelector("[data-forget]").checked });
          if (!res.lance) { status.textContent = res.message; return; }
          started = true;
        } catch (err) { status.textContent = err.message; return; }
        follow();
      });
    };
    const follow = async () => {
      body.querySelector("[data-key]").innerHTML = "";
      importBox.innerHTML = `<p class="computed" data-msg>Démarrage…</p><div class="progress"><span></span></div>
        <p class="hint">Tu peux continuer la mise en route : l'import se poursuit sur le serveur.</p>`;
      const msg = importBox.querySelector("[data-msg]");
      const bar = importBox.querySelector(".progress > span");
      for (;;) {
        await sleep(1500);
        if (!importBox.isConnected) return;
        let status;
        try { status = await api.get("/api/sync", null, { fresh: true }); } catch (err) { continue; }
        const job = status.job || {};
        if (job.en_cours) { msg.textContent = job.message || "Import en cours…"; bar.style.width = `${Math.round((job.progression || 0) * 100)}%`; continue; }
        const garmin = job.resultat?.sources?.garmin || {};
        importBox.innerHTML = job.erreur || garmin.erreur
          ? `<p class="computed warn">${icon("warning")}<span>${F.escape(job.erreur || garmin.erreur)}</span></p>`
          : `<p class="computed ok">${icon("check")}<span>Historique importé : ${F.int(garmin.seances_nouvelles || 0)} séances.</span></p>`;
        if (job.erreur || garmin.erreur) {
          keyPanel(body.querySelector("[data-key]"), boot, { toast, compact: true, guide, onSaved: (info) => { ready = info.enregistree; paintImport(); } });
          ready = true;
          importBox.insertAdjacentHTML("beforeend", `<div class="inline-actions"><button class="btn" type="button" data-retry>${icon("reset")}Réessayer</button></div>`);
          importBox.querySelector("[data-retry]").addEventListener("click", paintImport);
        }
        return;
      }
    };
    api.get("/api/sync", null, { fresh: true }).then((st) => {
      if (st.job?.en_cours) { follow(); return; }
      keyPanel(body.querySelector("[data-key]"), boot, { toast, compact: true, guide, onSaved: (info) => { ready = info.enregistree; started = started || ready; paintImport(); } });
      paintImport();
    }).catch(() => paintImport());
    return async () => (started ? true : "rien");
  },

  // Le lien de publication du calendrier Garmin Connect : le même panneau que Réglages → Connexions → Calendrier
  calendrier(body, { boot, toast }) {
    body.innerHTML = `<p class="mer-lead">Tes séances programmées dans Garmin Connect (plans d'entraînement, séances prévues) et tes courses apparaissent dans Foulée, à côté de celles de ton coach : relie ton calendrier une fois, Foulée le relit tout seul.</p>
      <div data-cal></div>`;
    calendarPanel(body.querySelector("[data-cal]"), boot, { toast });
    return async () => {
      try {
        const info = await api.get("/api/calendrier/statut", null, { fresh: true });
        return info.masque || info.demo ? true : "rien";
      } catch (e) { return "rien"; }
    };
  },

  coureur(body, { boot, refreshBoot }) {
    const s = boot.reglages || {};
    body.innerHTML = `<p class="mer-lead">Ces valeurs règlent tes allures, tes zones et la charge de tes séances. Tu pourras les affiner dans les Réglages.</p>
      <div class="form-grid">
        <label class="field"><span>Prénom affiché</span><input type="text" data-f="prenom" value="${F.escape(s.profil?.prenom || "")}"></label>
        <label class="field"><span>Sexe (calcul de la charge)</span><select data-f="sexe"><option value="H" ${s.sexe !== "F" ? "selected" : ""}>Homme</option><option value="F" ${s.sexe === "F" ? "selected" : ""}>Femme</option></select></label>
        <label class="field"><span>VMA (km/h)</span><input type="number" min="8" max="30" step="0.1" data-f="vma_kmh" value="${F.escape(s.vma_kmh ?? "")}"></label>
        <label class="field"><span>FC max (laisser vide : celle de Garmin)</span><input type="number" min="120" max="230" data-f="fc_max" value="${F.escape(s.fc_max ?? "")}"></label>
        <label class="field"><span>FC de repos (vide : calculée)</span><input type="number" min="30" max="100" data-f="fc_repos" value="${F.escape(s.fc_repos ?? "")}"></label>
      </div>`;
    const v = (name) => body.querySelector(`[data-f="${name}"]`).value.trim();
    return async () => {
      const num = (name) => (v(name) === "" ? null : Number(v(name)));
      await api.put("/api/settings", { vma_kmh: num("vma_kmh") || s.vma_kmh, fc_max: num("fc_max"), fc_repos: num("fc_repos"),
        sexe: v("sexe"), profil: { ...(s.profil || {}), prenom: v("prenom") } });
      await refreshBoot?.();
      return true;
    };
  },

  // « As-tu un coach ? » : son coach s'il en a un ; sinon, la liste des coachs du club (sans les administrateurs) et
  // une demande que le coach accepte dans « Mes élèves »
  coach(body, { toast }) {
    body.innerHTML = `<p class="mer-lead">As-tu un coach au club ? Il te propose tes séances, les envoie sur ta montre et suit ce que tu choisis de partager avec lui.</p>
      <div data-coach><p class="computed">Chargement des coachs du club…</p></div>`;
    const box = body.querySelector("[data-coach]");
    let state = null;
    let wants = null;
    let chosen = null;
    const paint = () => {
      if (state.mon_coach) {
        box.innerHTML = `<div class="mer-coach-ok">${icon("check")}<span>Ton coach : <b>${F.escape(state.mon_coach.nom)}</b>. Tu choisiras ce que tu partages avec lui depuis la page « Mon coach » (colonne de gauche).</span></div>`;
        return;
      }
      if (state.demande) {
        box.innerHTML = `<div class="mer-coach-ok wait">${icon("clock")}<span>Demande envoyée à <b>${F.escape(state.demande.nom)}</b> : il l'accepte dans sa page « Mes élèves ». Dès qu'il aura accepté, la page « Mon coach » apparaîtra dans ta colonne.</span></div>
          <div class="inline-actions"><button class="btn btn-ghost" type="button" data-cancel>${icon("close")}Annuler la demande</button></div>`;
        box.querySelector("[data-cancel]").addEventListener("click", async () => {
          try { state = await api.del("/api/en-ligne/coachs/demande"); wants = null; chosen = null; paint(); }
          catch (err) { toast(err.message); }
        });
        return;
      }
      const list = state.coachs || [];
      box.innerHTML = `<div class="segmented mer-yesno" role="group" aria-label="As-tu un coach ?">
          <button type="button" data-yes="1" aria-pressed="${wants === true}">Oui, j'ai un coach</button>
          <button type="button" data-yes="0" aria-pressed="${wants === false}">Non, pas de coach</button></div>
        <div data-list ${wants === true ? "" : "hidden"}>
          ${list.length ? `<p class="hint">Choisis-le : il recevra ta demande et l'acceptera dans « Mes élèves ».</p>
            <div class="mer-coachs">${list.map((c) => `<button type="button" class="mer-coach ${c.id === chosen ? "on" : ""}" data-coach-id="${c.id}" aria-pressed="${c.id === chosen}">
              <span class="mer-coach-av">${F.escape((c.nom || "?").trim().charAt(0).toUpperCase())}</span><b>${F.escape(c.nom)}</b>${c.id === chosen ? icon("check") : ""}</button>`).join("")}</div>`
            : `<p class="computed">Aucun coach n'est encore inscrit sur Foulée en ligne. Passe l'étape : tu pourras le rejoindre plus tard avec son code d'invitation.</p>`}
        </div>
        ${wants === false ? `<p class="hint">Pas de souci : Foulée marche très bien sans coach. Si tu en trouves un, il te donnera un code pour rejoindre son groupe.</p>` : ""}`;
      box.querySelectorAll("[data-yes]").forEach((b) => b.addEventListener("click", () => { wants = b.dataset.yes === "1"; paint(); }));
      box.querySelectorAll("[data-coach-id]").forEach((b) => b.addEventListener("click", () => { chosen = Number(b.dataset.coachId); paint(); }));
    };
    api.get("/api/en-ligne/coachs", null, { fresh: true })
      .then((data) => { state = data; paint(); })
      .catch((err) => { box.innerHTML = `<p class="computed">${F.escape(err.message)}</p>`; });
    return async () => {
      if (!state) return "rien";
      if (state.mon_coach || state.demande) return true;
      if (wants !== true) return "rien";
      if (!chosen) { toast("Choisis ton coach dans la liste, ou réponds « Non, pas de coach »."); return false; }
      try {
        state = await api.post("/api/en-ligne/coachs/demande", { coach_id: chosen });
      } catch (err) { toast(err.message); return false; }
      toast(`Demande envoyée à ${state.demande?.nom || "ton coach"}.`);
      return true;
    };
  },

  // Les horaires se règlent ici même (le même éditeur que dans les Réglages) : on ne quitte pas la mise en route
  horaires(body, { boot, refreshBoot }) {
    body.innerHTML = `<p class="mer-lead">Tu travailles en horaires décalés (2x8, 3x8, 5x8…) ou de bureau ? Foulée compare ta récupération d'un poste à l'autre et t'affiche ton poste du jour.</p>
      <p class="hint">Choisis ton rythme, règle les heures de tes postes et la semaine en cours : l'aperçu en bas montre les prochaines semaines. Pas d'horaires à suivre ? Décoche la première case, ou passe l'étape. Tout se modifie ensuite dans Réglages → Moi → Horaires de travail.</p>
      <div class="mer-schedule" data-schedule></div>`;
    const current = boot.reglages?.horaires;
    if (!current) return null;
    const editor = scheduleEditor(body.querySelector("[data-schedule]"), current);
    return async () => {
      await api.put("/api/settings", { horaires: editor.value() });
      await refreshBoot?.();
      return true;
    };
  },

  objectif(body) {
    body.innerHTML = `<p class="mer-lead">Une course en vue ? Foulée compte les jours, suit ta préparation et te dit si tu arrives frais.</p>
      <div class="form-grid">
        <label class="field"><span>Course</span><input type="text" data-f="nom" placeholder="Semi de Paris"></label>
        <label class="field"><span>Date</span><input type="date" data-f="date" min="${F.isoDate(new Date())}"></label>
        <label class="field"><span>Distance (km)</span><input type="number" min="1" max="400" step="0.1" data-f="distance_km"></label>
      </div>`;
    const v = (name) => body.querySelector(`[data-f="${name}"]`).value.trim();
    return async () => {
      if (!v("nom")) return "rien";  // rien de rempli : on passe
      await api.post("/api/objectifs", { nom: v("nom"), date: v("date") || null,
        distance_km: v("distance_km") ? Number(v("distance_km")) : null, principal: true });
      return true;
    };
  },

  fin(body, { done, steps, toast }) {
    const where = { montre: "Réglages → Connexions", historique: "Réglages → Connexions → Clé API Garmin",
      calendrier: "Réglages → Connexions → Calendrier",
      coureur: "Réglages → Moi", coach: "Mise en route (Réglages → Connexions → Mon compte en ligne)", horaires: "Réglages → Moi → Horaires de travail", objectif: "Objectifs (colonne de gauche)" };
    const list = steps.slice(1, -1).map((s) => {
      const ok = done[s.id] === "fait";
      return `<li class="${ok ? "ok" : ""}">${icon(ok ? "check" : s.icone)}<span><b>${F.escape(s.titre)}</b>${ok ? "" : `<small>Plus tard : ${F.escape(where[s.id] || "les Réglages")}</small>`}</span></li>`;
    }).join("");
    body.innerHTML = `<p class="mer-lead">Tout est en place. Tes données arrivent à chaque synchro de ta montre ; tes vues se composent comme tu veux (« Modifier la vue »).</p>
      <ul class="mer-recap">${list}</ul>
      <div class="mer-install"><h3>${icon("laptop")}Foulée comme une application</h3>
        <p class="hint">Sa propre fenêtre, sans barre d'adresse, et son icône sur le bureau ou l'écran d'accueil.</p>
        <div data-install></div></div>`;
    installPanel(body.querySelector("[data-install]"), { toast, compact: true });
  },
};
