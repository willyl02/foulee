// Foulée en ligne : la mise en route, une étape à la fois (« Suivant » ou « Passer, je le ferai plus tard »).
// Elle s'ouvre d'elle-même à la première connexion et se relance depuis Réglages → Connexions → Mon compte en ligne.
// Étapes : la montre Garmin, l'historique (clé personnelle, une seule fois), le coureur, les horaires, l'objectif.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { appIconSVG } from "./logos.js";
import { setOnboardingReturn, watchPanel } from "./en-ligne.js";
import { keyPanel } from "./system.js";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const SINCE = [[182, "6 mois"], [365, "1 an"], [730, "2 ans (conseillé)"], [1825, "5 ans"], ["date", "Depuis une date précise…"]];
const STEPS = [
  { id: "bienvenue", titre: "Bienvenue" },
  { id: "montre", titre: "Ta montre Garmin", icone: "watch" },
  { id: "historique", titre: "Ton historique Garmin", icone: "download", facultatif: true },
  { id: "coureur", titre: "Toi, le coureur", icone: "user" },
  { id: "horaires", titre: "Tes horaires de travail", icone: "clock", facultatif: true },
  { id: "objectif", titre: "Ton objectif", icone: "flag", facultatif: true },
  { id: "fin", titre: "C'est prêt" },
];

export function renderOnboarding(page, boot, { toast, params, onDone, refreshBoot }) {
  // Sans la clé API Garmin personnelle (retirée par l'administrateur du club), pas d'étape « historique »
  const steps = STEPS.filter((s) => s.id !== "historique" || boot.en_ligne?.fonctions?.cle_garmin !== false);
  let index = 0;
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
      <ol class="mer-dots" aria-hidden="true">${steps.slice(1, -1).map((s, i) => `<li class="${i + 1 < index ? "done" : i + 1 === index ? "now" : ""}">${icon(s.icone)}</li>`).join("")}</ol>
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
    const save = BODIES[step.id](body, { boot, toast, index, refreshBoot }) || (async () => true);
    page.querySelector("[data-next]").addEventListener("click", async (e) => {
      const button = e.currentTarget;
      if (step.id === "fin") { finish(); return; }
      button.disabled = true;
      let ok = false;
      try { ok = await save(); } catch (err) { toast(err.message, true); }
      button.disabled = false;
      if (ok !== false) { index += 1; show(); }
    });
    page.querySelector("[data-skip]")?.addEventListener("click", () => { index += 1; show(); });
    page.querySelector("[data-back]")?.addEventListener("click", () => { index -= 1; show(); });
    page.querySelector("[data-skip-all]")?.addEventListener("click", () => finish());
    window.scrollTo({ top: 0 });
  };
  show();
}

const BODIES = {
  bienvenue(body, { boot }) {
    const name = boot.en_ligne?.compte?.nom?.split(" ")[0] || "";
    body.innerHTML = `<p class="mer-lead">${name ? `Bonjour ${F.escape(name)} ! ` : ""}Quelques minutes pour tout brancher : ta montre, ${boot.en_ligne?.fonctions?.cle_garmin === false ? "" : "ton historique, "}ton profil de coureur, tes horaires et ton objectif.</p>
      <p class="hint">Chaque étape peut se passer et se faire plus tard. Tu retrouveras cette mise en route dans Réglages → Connexions → Mon compte en ligne.</p>`;
  },

  montre(body, { toast, refreshBoot }) {
    body.innerHTML = `<p class="mer-lead">Relie ta montre une fois : Garmin enverra ensuite tes séances, ton sommeil et ta forme à chaque synchro, sans rien faire.</p><div data-watch></div>`;
    watchPanel(body.querySelector("[data-watch]"), { toast, onChange: refreshBoot });
  },

  historique(body, { boot, toast }) {
    body.innerHTML = `<p class="mer-lead">Garmin n'envoie que ce qui arrive après la liaison de ta montre. Pour nourrir Foulée dès le début, importe ton historique avec ta clé de l'API personnelle de Garmin.</p>
      <p class="hint">Foulée récupère ton historique et la photo de ton compte Garmin. Garde ta clé pour lancer une synchro manuelle complète (bouton « Synchroniser »), ou fais-la effacer du serveur juste après l'import : la suite arrive de toute façon par la liaison de ta montre.</p>
      <div data-key></div><div data-import></div>`;
    const importBox = body.querySelector("[data-import]");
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
          keyPanel(body.querySelector("[data-key]"), boot, { toast, compact: true, onSaved: (info) => { ready = info.enregistree; paintImport(); } });
          ready = true;
          importBox.insertAdjacentHTML("beforeend", `<div class="inline-actions"><button class="btn" type="button" data-retry>${icon("reset")}Réessayer</button></div>`);
          importBox.querySelector("[data-retry]").addEventListener("click", paintImport);
        }
        return;
      }
    };
    api.get("/api/sync", null, { fresh: true }).then((st) => {
      if (st.job?.en_cours) { follow(); return; }
      keyPanel(body.querySelector("[data-key]"), boot, { toast, compact: true, onSaved: (info) => { ready = info.enregistree; paintImport(); } });
      paintImport();
    }).catch(() => paintImport());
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

  horaires(body, { index }) {
    body.innerHTML = `<p class="mer-lead">Tu travailles en horaires décalés, en 2x8, 3x8 ? Foulée en tient compte pour te proposer tes séances au bon moment et comparer ta forme selon tes postes.</p>
      <div class="inline-actions"><button class="btn" type="button" data-go>${icon("clock")}Régler mes horaires</button></div>
      <p class="hint">La page des Réglages s'ouvre ; un bouton t'y ramène ensuite ici.</p>`;
    body.querySelector("[data-go]").addEventListener("click", () => {
      setOnboardingReturn(index);
      location.hash = "#/reglages?section=horaires";
    });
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
      if (!v("nom")) return true;  // rien de rempli : on passe
      await api.post("/api/objectifs", { nom: v("nom"), date: v("date") || null,
        distance_km: v("distance_km") ? Number(v("distance_km")) : null, principal: true });
      return true;
    };
  },

  fin(body) {
    body.innerHTML = `<p class="mer-lead">Tout est en place. Tes données arrivent à chaque synchro de ta montre ; tes vues se composent comme tu veux (« Modifier la vue »).</p>
      <p class="hint">Ce qui a été passé se règle quand tu veux, dans les Réglages.</p>`;
  },
};
