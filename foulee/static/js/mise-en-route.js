// Foulée en ligne : la mise en route, une étape à la fois (« Suivant » ou « Passer, je le ferai plus tard »).
// Elle s'ouvre juste après l'inscription, reprend où on s'est arrêté, et se relance depuis Réglages → Connexions → Mon
// compte. Un coach dit d'abord s'il a une montre Garmin : sinon, elle s'arrête là. Cinq étapes : le coach (et ce qu'on partage avec lui), la montre, le coureur, le calendrier Garmin,
// l'objectif. Le reste (l'historique, les horaires) attend dans « À compléter », sur l'accueil : « ?seule=horaires »
// ouvre une étape seule.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { appIconSVG } from "./logos.js";
import { setOnboardingReturn, watchPanel } from "./en-ligne.js";
import { corosOpen } from "./marques.js";
import { corosPanel } from "./montre-coros.js";
import { scheduleEditor } from "./settings-schedule.js";
import { keyPanel } from "./system.js";
import { installPanel } from "./installer.js";
import { alertsPanel } from "./avertir.js";
import { calendarPanel } from "./settings-calendrier.js";
import { choicesHTML, readChoices, wireChoices } from "./coach-eleve.js";
import { vmaHelpHTML, wireVmaHelp } from "./vma.js";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const SINCE = [[182, "6 mois"], [365, "1 an"], [730, "2 ans (conseillé)"], [1825, "5 ans"], ["date", "Depuis une date précise…"]];
const STEPS = [
  { id: "bienvenue", titre: "Bienvenue" },
  { id: "coach", titre: "Ton coach", icone: "club" },
  { id: "montre", titre: "Ta montre Garmin", icone: "watch" },
  { id: "coureur", titre: "Toi, le coureur", icone: "user" },
  { id: "calendrier", titre: "Ton calendrier Garmin", icone: "calendar" },
  { id: "objectif", titre: "Ton objectif", icone: "flag" },
  { id: "fin", titre: "C'est prêt" },
];
const ALONE = [...STEPS.slice(1, -1),
  { id: "historique", titre: "Tes anciennes séances", icone: "download" },
  { id: "horaires", titre: "Tes horaires de travail", icone: "clock" }];
// Le rappel de « À compléter » (accueil-en-ligne.js) qui correspond à chaque étape
const REMINDERS = { coach: ["coach", "partage"], montre: ["montre", "donnees"], coureur: ["vma"], calendrier: ["calendrier"], objectif: ["objectif"] };
const hide = (item) => api.put("/api/en-ligne/a-completer", { masquer: item });
const WORDS = ["", "Une petite étape", "Deux petites étapes", "Trois petites étapes", "Quatre petites étapes", "Cinq petites étapes"];

export function renderOnboarding(page, boot, { toast, params, onDone, refreshBoot }) {
  // Un compte coach n'a pas l'étape « Ton coach » ; le calendrier peut être retiré par l'administrateur du club
  const named = (s) => (s.id === "montre" && corosOpen(boot) ? { ...s, titre: "Ta montre" } : s);
  const steps = STEPS.filter((s) => (s.id !== "calendrier" || boot.en_ligne?.fonctions?.calendrier !== false)
    && (s.id !== "coach" || boot.coach?.role !== "coach")).map(named);
  setOnboardingReturn(null);
  const only = ALONE.map(named).find((s) => s.id === params.get("seule"));
  if (only) { renderAlone(page, boot, only, { toast, onDone, refreshBoot }); return; }

  let index = 0;
  const done = {};  // par étape : « fait » ou « passe » (les ronds du haut)
  const wanted = params.get("etape");
  if (wanted !== null && steps[Number(wanted) + 1]) index = Number(wanted) + 1;  // retour des Réglages : l'étape d'après
  else if (params.get("depuis") !== "debut") index = Math.max(0, steps.findIndex((s) => s.id === boot.en_ligne?.mise_en_route_etape));

  const finish = async (where = "#/") => {
    try { await api.put("/api/en-ligne/mise-en-route", {}); } catch (e) { /* tant pis : elle se rouvrira */ }
    onDone?.(where);
  };

  const show = () => {
    const step = steps[index];
    const asksCoach = step.id === "bienvenue" && boot.coach?.role === "coach";  // sa réponse tient lieu de « Commencer »
    const count = steps.length - 2;  // ni l'accueil ni la fin
    // L'étape en cours est gardée sur le serveur : il reprendra ici, même depuis un autre appareil
    if (index > 0) api.put("/api/en-ligne/mise-en-route", { etape: step.id }).catch(() => { /* il repartira du début */ });
    page.innerHTML = `<div class="welcome mer">
      <header class="welcome-head"><span class="welcome-logo">${appIconSVG(46)}</span>
        <div><h1 data-title>${step.id === "bienvenue" ? "Bienvenue dans Foulée" : F.escape(step.titre)}</h1>
        ${index > 0 && index <= count ? `<p class="mer-count">Étape ${index} sur ${count}</p>` : ""}</div></header>
      ${asksCoach ? "" : `<ol class="mer-dots" aria-hidden="true">${steps.slice(1, -1).map((s, i) => `<li class="${i + 1 === index ? "now" : done[s.id] === "fait" ? "done" : ""}">${icon(s.icone)}</li>`).join("")}</ol>`}
      <div class="mer-body" data-body></div>
      <div class="mer-foot">
        ${index > 0 && index < steps.length - 1 ? `<button class="btn btn-ghost" type="button" data-back>${icon("left")}Précédent</button>` : "<span></span>"}
        <div class="inline-actions">
          ${step.id === "bienvenue" ? `<button class="btn btn-ghost" type="button" data-skip-all>Passer la mise en route</button>`
            : step.id !== "fin" ? `<button class="btn btn-ghost" type="button" data-skip>Passer, je le ferai plus tard</button>` : ""}
          ${asksCoach ? "" : `<button class="btn btn-primary" type="button" data-next>${step.id === "bienvenue" ? `Commencer${icon("right")}` : step.id === "fin" ? `${icon("chart")}Ouvrir ${boot.coach?.role === "coach" ? "Foulée" : "mon tableau de bord"}` : `Suivant${icon("right")}`}</button>`}
        </div>
      </div></div>`;
    const body = page.querySelector("[data-body]");
    // une COROS apporte son calendrier : l'étape de celui de Garmin Connect n'a plus lieu d'être
    const drop = (id) => { const at = steps.findIndex((s) => s.id === id); if (at > index) steps.splice(at, 1); };
    const save = BODIES[step.id](body, { boot, toast, refreshBoot, steps, finish, drop, title: page.querySelector("[data-title]"),
      next: () => { index += 1; show(); } }) || (async () => true);
    page.querySelector("[data-next]")?.addEventListener("click", async (e) => {
      const button = e.currentTarget;
      if (step.id === "fin") { finish(); return; }
      const ok = await attempt(button, save, toast);
      if (ok !== false) { done[step.id] = ok === "rien" ? "passe" : "fait"; index += 1; show(); }
    });
    page.querySelector("[data-skip]")?.addEventListener("click", () => { done[step.id] = "passe"; index += 1; show(); });
    page.querySelector("[data-back]")?.addEventListener("click", () => { index -= 1; show(); });
    page.querySelector("[data-skip-all]")?.addEventListener("click", () => finish());
    window.scrollTo({ top: 0 });
  };
  show();
}

/** « Suivant » ou « Enregistrer » : false si l'étape refuse (un message dit pourquoi). */
async function attempt(button, save, toast) {
  button.disabled = true;
  let ok = false;
  try { ok = await save(); } catch (err) { toast(err.message, { error: true }); }
  button.disabled = false;
  return ok;
}

/** Une étape seule, ouverte depuis « À compléter » : on l'enregistre et on revient à l'accueil. */
function renderAlone(page, boot, step, { toast, onDone, refreshBoot }) {
  page.innerHTML = `<div class="welcome mer">
    <header class="welcome-head"><span class="welcome-logo">${appIconSVG(46)}</span><div><h1 data-title>${F.escape(step.titre)}</h1></div></header>
    <div class="mer-body" data-body></div>
    <div class="mer-foot"><a class="btn btn-ghost" href="#/">${icon("left")}Retour à l'accueil</a>
      <button class="btn btn-primary" type="button" data-next>${icon("check")}C'est bon</button></div></div>`;
  const save = BODIES[step.id](page.querySelector("[data-body]"), { boot, toast, refreshBoot, title: page.querySelector("[data-title]") }) || (async () => true);
  page.querySelector("[data-next]").addEventListener("click", async (e) => {
    const button = e.currentTarget;
    if (await attempt(button, save, toast) !== false) onDone?.("#/");
  });
  window.scrollTo({ top: 0 });
}

/** Le premier écran d'un coach : sans montre Garmin, il n'a rien à régler pour lui-même. « Mes élèves » l'attend. */
function coachWelcome(body, name, { boot, toast, next, finish, refreshBoot }) {
  body.innerHTML = `<p class="mer-lead">${name ? `Bonjour ${F.escape(name)} ! ` : ""}Tes élèves, leurs séances et leurs messages sont dans « Mes élèves ».</p>
    <h2 class="mer-sub">${corosOpen(boot) ? "Et toi, as-tu une montre Garmin ou COROS ?" : "Et toi, as-tu une montre Garmin ?"}</h2>
    <p class="hint">Foulée peut aussi suivre tes propres séances, ta forme et ton objectif. C'est facultatif, et tes élèves n'en voient rien.</p>
    <div class="inline-actions"><button class="btn btn-primary" type="button" data-watch="1">${icon("watch")}Oui, je la relie</button>
      <button class="btn" type="button" data-watch="0">${icon("club")}Non, ouvrir « Mes élèves »</button></div>
    <p class="hint">Tu changes d'avis quand tu veux : Réglages → Connexions → « Relancer la mise en route ».</p>`;
  body.querySelectorAll("[data-watch]").forEach((b) => b.addEventListener("click", async () => {
    const yes = b.dataset.watch === "1";
    try { await api.put("/api/en-ligne/a-completer", yes ? { remettre: "montre" } : { masquer: "montre" }); }
    catch (err) { toast(err.message, { error: true }); return; }
    if (!yes) { finish("#/coach"); return; }
    await refreshBoot?.();  // le bandeau « Relie ta montre » revient, s'il l'avait écarté
    next();
  }));
}

const BODIES = {
  bienvenue(body, { boot, toast, steps, next, finish, refreshBoot }) {
    const name = boot.en_ligne?.compte?.nom?.split(" ")[0] || "";
    if (boot.coach?.role === "coach") { coachWelcome(body, name, { boot, toast, next, finish, refreshBoot }); return null; }
    const mine = boot.coach?.role === "eleve" ? boot.coach?.coach : null;
    body.innerHTML = `<p class="mer-lead">${name ? `Bonjour ${F.escape(name)} ! ` : ""}${mine ? `Tu es dans le groupe ${F.de(mine)}<b>${F.escape(mine)}</b>. ` : ""}${WORDS[steps.length - 2]}, et Foulée est à toi.</p>
      <ul class="mer-plan">
        <li>${icon("club")}<span><b>Ton coach</b> : ${mine ? "ce que tu partages avec lui." : "qui te suit au club, et ce que tu partages avec lui."}</span></li>
        <li>${icon("watch")}<span><b>Ta montre</b> : ${corosOpen(boot) ? "Garmin ou COROS, deux clics sur leur site." : "deux clics chez Garmin, guidés en images."}</span></li>
        <li>${icon("user")}<span><b>Toi</b> : ta VMA, pour tes allures. Tu ne la connais pas ? Foulée l'estime.</span></li>
        ${boot.en_ligne?.fonctions?.calendrier === false ? "" : `<li>${icon("calendar")}<span><b>Ton calendrier</b> : si tu te sers de celui de Garmin Connect.</span></li>`}
        <li>${icon("flag")}<span><b>Ton objectif</b> : ta prochaine course, si tu en as une.</span></li>
      </ul>
      <p class="hint">Compte 5 minutes. Tu peux passer une étape : elle t'attendra sur ton accueil.</p>`;
  },

  montre(body, { boot, toast, refreshBoot, drop }) {
    const both = corosOpen(boot);
    let coros = both && boot.en_ligne?.montre === "coros";
    const garminPart = `<p class="mer-lead">Relie ta montre une fois : Garmin enverra ensuite tes séances, ton sommeil et ta forme à chaque synchro, sans rien faire.</p>
      <p class="hint">La page de Garmin s'ouvre dans un nouvel onglet ; les captures ci-dessous montrent quoi y faire. De retour ici, coche « Recevoir mes données Garmin » : c'est ton accord pour que tes données arrivent dans Foulée.</p>
      <div data-watch></div>`;
    const paint = () => {
      body.innerHTML = `${both ? `<div class="segmented mer-yesno" role="group" aria-label="La marque de ta montre">
          <button type="button" data-brand="0" aria-pressed="${!coros}">J'ai une Garmin</button>
          <button type="button" data-brand="1" aria-pressed="${coros}">J'ai une COROS</button></div>` : ""}
        ${coros ? "<div data-watch></div>" : garminPart}`;
      const box = body.querySelector("[data-watch]");
      if (coros) corosPanel(box, boot, { toast, onChange: refreshBoot });
      else watchPanel(box, { toast, onChange: refreshBoot, guide: true });
      body.querySelectorAll("[data-brand]").forEach((b) => b.addEventListener("click", () => { coros = b.dataset.brand === "1"; paint(); }));
    };
    paint();
    return async () => {  // « Suivant » sans montre reliée : l'étape reste à faire (récapitulatif)
      try {
        const mine = await api.get("/api/en-ligne/moi", null, { fresh: true });
        if (mine.coros?.relie && !mine.garmin?.relie) drop?.("calendrier");
        return mine.garmin?.relie || mine.coros?.relie ? true : "rien";
      } catch (e) { return "rien"; }
    };
  },

  historique(body, { boot, toast }) {
    body.innerHTML = `<p class="mer-lead">Garmin n'envoie que ce qui arrive après la liaison de ta montre. Pour nourrir Foulée dès le début, importe ton historique avec ta clé de l'API personnelle de Garmin.</p>
      <p class="hint">Foulée récupère ton historique et la photo de ton compte Garmin. Garde ta clé si tes séances sont créées dans une autre appli (Campus, Nolio…) : Garmin n'en transmet pas les allures visées, elle les ramène. Sinon, tu peux la faire effacer du serveur juste après l'import : la suite arrive par la liaison de ta montre.</p>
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

  // « Utilises-tu le calendrier de Garmin Connect ? » : si oui, le pas-à-pas en images jusqu'au lien, que Foulée vérifie
  calendrier(body, { boot, toast }) {
    let uses = null;
    const paint = () => {
      body.innerHTML = `<p class="mer-lead">Utilises-tu le calendrier de Garmin Connect ? C'est là que se rangent les séances programmées d'un plan Garmin, et les courses que tu y ajoutes.</p>
        <div class="segmented mer-yesno" role="group" aria-label="Utilises-tu le calendrier de Garmin Connect ?">
          <button type="button" data-uses="1" aria-pressed="${uses === true}">Oui</button>
          <button type="button" data-uses="0" aria-pressed="${uses === false}">Non</button></div>
        ${uses === false ? `<p class="hint">Pas de souci. Les séances de ton coach arrivent de toute façon dans ton calendrier Foulée.</p>` : ""}
        ${uses ? `<p class="hint">Foulée y lira tes séances et tes courses, sans rien y changer. Tu es sur ton téléphone ? Passe l'étape : elle t'attendra sur ton accueil quand tu seras devant un ordinateur.</p><div data-cal></div>` : ""}`;
      body.querySelectorAll("[data-uses]").forEach((b) => b.addEventListener("click", () => { uses = b.dataset.uses === "1"; paint(); }));
      if (uses) calendarPanel(body.querySelector("[data-cal]"), boot, { toast });
    };
    paint();
    const linked = async () => {
      const info = await api.get("/api/calendrier/statut", null, { fresh: true });
      return Boolean(info.masque || info.demo);
    };
    linked().then((yes) => { if (yes && body.isConnected && uses === null) { uses = true; paint(); } }).catch(() => { /* la question reste */ });
    return async () => {
      if (uses === false) { await hide("calendrier"); return true; }
      if (uses === null) { toast("Réponds « Oui » ou « Non », ou passe l'étape."); return false; }
      if (await linked()) return true;
      toast("Il manque l'adresse de ton calendrier. Pas maintenant ? Passe l'étape.");
      return false;
    };
  },

  coureur(body, { boot, refreshBoot }) {
    const s = boot.reglages || {};
    const first = s.profil?.prenom || boot.en_ligne?.compte?.nom?.split(" ")[0] || "";
    const known = F.isNum(s.vma_kmh);  // déjà passé ici : son choix H / F est le sien, pas la valeur par défaut
    body.innerHTML = `<p class="mer-lead">Ta VMA règle tes allures : celles de tes séances, et celles que ton coach te propose.</p>
      <div class="form-grid">
        <label class="field"><span>Prénom affiché</span><input type="text" data-f="prenom" value="${F.escape(first)}"></label>
        <label class="field"><span>VMA (km/h)</span><input type="number" min="8" max="30" step="0.1" data-f="vma_kmh" value="${F.escape(s.vma_kmh ?? "")}" placeholder="ex. 14,5"></label>
        <label class="field"><span>Tu es (pour la charge)</span><select data-f="sexe">${known ? "" : `<option value="">Choisir…</option>`}<option value="H" ${known && s.sexe !== "F" ? "selected" : ""}>Un homme</option><option value="F" ${s.sexe === "F" ? "selected" : ""}>Une femme</option></select></label>
      </div>
      ${vmaHelpHTML()}
      <details class="vma-help" ${s.fc_max || s.fc_repos ? "open" : ""}><summary>Je connais mes fréquences cardiaques</summary>
        <p class="hint">Facultatif : sinon, Foulée prend celles de ta montre.</p>
        <div class="form-grid">
          <label class="field"><span>FC max</span><input type="number" min="120" max="230" data-f="fc_max" value="${F.escape(s.fc_max ?? "")}"></label>
          <label class="field"><span>FC de repos</span><input type="number" min="30" max="100" data-f="fc_repos" value="${F.escape(s.fc_repos ?? "")}"></label>
        </div></details>`;
    const v = (name) => body.querySelector(`[data-f="${name}"]`).value.trim();
    wireVmaHelp(body, body.querySelector('[data-f="vma_kmh"]'));
    return async () => {
      const num = (name) => (v(name) === "" ? null : Number(v(name)));
      const vma = num("vma_kmh");
      await api.put("/api/settings", { vma_kmh: vma, fc_max: num("fc_max"), fc_repos: num("fc_repos"),
        ...(v("sexe") ? { sexe: v("sexe") } : {}), profil: { ...(s.profil || {}), prenom: v("prenom") } });
      if (vma) await hide("vma");  // il l'a donnée lui-même, même si c'est 16
      await refreshBoot?.();
      return vma ? true : "rien";
    };
  },

  // Avec le code d'un coach, il est déjà là : il ne reste qu'à choisir ce qu'on partage. Avec le code général, « Qui est
  // ton coach ? » : la demande part avec ces choix, et le coach l'accepte dans « Mes élèves ».
  coach(body, { toast, refreshBoot }) {
    body.innerHTML = `<div data-coach><p class="computed">Chargement des coachs du club…</p></div>`;
    const box = body.querySelector("[data-coach]");
    let state = null;
    let share = null;   // { accord, defaut }
    let wants = null;
    let chosen = null;
    const sharing = (name) => `<h2 class="mer-sub">Ce que tu partages avec ${F.escape(name.split(" ")[0])}</h2>
      <p class="hint">Rien d'autre ne part, et tu changes d'avis quand tu veux dans « Mon coach ».</p>${choicesHTML({ ...share.defaut, ...(share.accord || {}) })}`;
    const paint = () => {
      if (state.mon_coach) {
        box.innerHTML = `<p class="mer-lead"><b>${F.escape(state.mon_coach.nom)}</b> est ton coach. Il te propose tes séances, les envoie sur ta montre et suit ce que tu partages avec lui.</p>${sharing(state.mon_coach.nom)}`;
        wireChoices(box);
        return;
      }
      if (state.demande) {
        box.innerHTML = `<div class="mer-coach-ok wait">${icon("clock")}<span>Ta demande est partie chez <b>${F.escape(state.demande.nom)}</b>. Il doit encore l'accepter : ton accueil te dira sa réponse.</span></div>
          <div class="inline-actions"><button class="btn btn-ghost" type="button" data-cancel>${icon("close")}Annuler la demande</button></div>`;
        box.querySelector("[data-cancel]").addEventListener("click", async () => {
          try { state = await api.del("/api/en-ligne/coachs/demande"); wants = null; chosen = null; paint(); }
          catch (err) { toast(err.message, { error: true }); }
        });
        return;
      }
      const list = state.coachs || [];
      const name = list.find((c) => c.id === chosen)?.nom;
      box.innerHTML = `<p class="mer-lead">Qui est ton coach ? Il te propose tes séances, les envoie sur ta montre et suit ce que tu partages avec lui.</p>
        ${list.length ? `<div class="mer-coachs">${list.map((c) => `<button type="button" class="mer-coach ${c.id === chosen ? "on" : ""}" data-coach-id="${c.id}" aria-pressed="${c.id === chosen}">
            <span class="mer-coach-av">${F.escape((c.nom || "?").trim().charAt(0).toUpperCase())}</span><b>${F.escape(c.nom)}</b>${c.id === chosen ? icon("check") : ""}</button>`).join("")}
          <button type="button" class="mer-coach ${wants === false ? "on" : ""}" data-none aria-pressed="${wants === false}"><span class="mer-coach-av">–</span><b>Je n'ai pas de coach</b>${wants === false ? icon("check") : ""}</button></div>`
        : `<p class="computed">Aucun coach n'est encore inscrit sur Foulée en ligne. Passe l'étape : tu pourras le rejoindre plus tard avec son code d'invitation.</p>`}
        ${wants === false ? `<p class="hint">Pas de souci : Foulée marche très bien sans coach. Si tu en trouves un, il te donnera un code pour rejoindre son groupe.</p>` : ""}
        ${name ? `<p class="hint">${F.escape(name.split(" ")[0])} recevra ta demande et devra l'accepter. D'ici là, rien ne part.</p>${sharing(name)}` : ""}`;
      if (name) wireChoices(box);
      box.querySelector("[data-none]")?.addEventListener("click", () => { wants = false; chosen = null; paint(); });
      box.querySelectorAll("[data-coach-id]").forEach((b) => b.addEventListener("click", () => {
        if (chosen) share.accord = readChoices(box);  // changer de coach ne perd pas les cases déjà choisies
        wants = true; chosen = Number(b.dataset.coachId); paint();
      }));
    };
    Promise.all([api.get("/api/en-ligne/coachs", null, { fresh: true }), api.get("/api/coach/accord", null, { fresh: true })])
      .then(([data, accord]) => { state = data; share = accord; paint(); })
      .catch((err) => { box.innerHTML = `<p class="computed">${F.escape(err.message)}</p>`; });
    return async () => {
      if (!state) return "rien";
      if (state.mon_coach) {
        await api.put("/api/coach/accord", readChoices(box));
        await refreshBoot?.();
        return true;
      }
      if (state.demande) return true;
      if (wants === false) { await hide("coach"); return true; }
      if (!chosen) {
        if (!state.coachs?.length) return "rien";
        toast("Choisis ton coach, ou « Je n'ai pas de coach »."); return false;
      }
      state = await api.post("/api/en-ligne/coachs/demande", { coach_id: chosen, partage: readChoices(box) });
      toast(`Demande envoyée à ${state.demande?.nom || "ton coach"}.`);
      await refreshBoot?.();
      return true;
    };
  },

  // Les horaires se règlent ici même (le même éditeur que dans les Réglages) : on ne quitte pas la mise en route
  horaires(body, { boot, refreshBoot }) {
    body.innerHTML = `<p class="mer-lead">Tu travailles en horaires décalés (2x8, 3x8, 5x8…) ou de bureau ? Foulée compare ta récupération d'un poste à l'autre et t'affiche ton poste du jour.</p>
      <p class="hint">Choisis ton rythme, règle les heures de tes postes et la semaine en cours : l'aperçu en bas montre les prochaines semaines. Tout se modifie ensuite dans Réglages → Moi → Horaires de travail.</p>
      <div class="mer-schedule" data-schedule></div>`;
    const current = boot.reglages?.horaires;
    if (!current) return null;
    // il vient ici pour les régler : la case « Tenir compte de mes horaires » est déjà cochée
    const editor = scheduleEditor(body.querySelector("[data-schedule]"), { ...current, actif: true });
    return async () => {
      await api.put("/api/settings", { horaires: editor.value() });
      await refreshBoot?.();
      return true;
    };
  },

  // Tout le monde n'a pas de course en vue : « pas pour le moment » est une vraie réponse, le rappel de l'accueil s'en va
  objectif(body, { toast }) {
    let has = null;
    body.innerHTML = `<p class="mer-lead">As-tu une course en vue ? Foulée compte les jours, suit ta préparation et te dit si tu arrives frais.</p>
      <div class="segmented mer-yesno" role="group" aria-label="As-tu une course en vue ?">
        <button type="button" data-has="1" aria-pressed="false">Oui, j'ai un objectif</button>
        <button type="button" data-has="0" aria-pressed="false">Pas pour le moment</button></div>
      <p class="hint" data-none hidden>Pas de souci. Le jour où tu en as un, ajoute-le dans « Objectifs », dans la colonne de gauche.</p>
      <div class="form-grid" data-goal hidden>
        <label class="field"><span>Course</span><input type="text" data-f="nom" placeholder="Semi de Paris"></label>
        <label class="field"><span>Date</span><input type="date" data-f="date" min="${F.isoDate(new Date())}"></label>
        <label class="field"><span>Distance (km)</span><input type="number" min="1" max="400" step="0.1" data-f="distance_km"></label>
      </div>`;
    const v = (name) => body.querySelector(`[data-f="${name}"]`).value.trim();
    body.querySelectorAll("[data-has]").forEach((b) => b.addEventListener("click", () => {
      has = b.dataset.has === "1";
      body.querySelectorAll("[data-has]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      body.querySelector("[data-goal]").hidden = !has;
      body.querySelector("[data-none]").hidden = has;
      if (has) body.querySelector('[data-f="nom"]').focus();
    }));
    return async () => {
      if (has === null) { toast("Réponds « Oui » ou « Pas pour le moment », ou passe l'étape."); return false; }
      if (!has) { await hide("objectif"); return true; }
      if (!v("nom")) { toast("Donne au moins le nom de ta course, ou réponds « Pas pour le moment »."); return false; }
      if (v("date") && v("date") < F.isoDate(new Date())) { toast("Cette date est déjà passée : donne celle de ta prochaine course."); return false; }
      await api.post("/api/objectifs", { nom: v("nom"), date: v("date") || null,
        distance_km: v("distance_km") ? Number(v("distance_km")) : null, principal: true });
      return true;
    };
  },

  // La fin dit ce qui est fait et ce qui reste, d'après le serveur (« À compléter »), pas d'après les clics
  fin(body, { boot: first, steps, toast, refreshBoot, title }) {
    body.innerHTML = `<div data-recap><p class="computed">Un instant…</p></div>
      <div class="mer-install"><h3>${icon("laptop")}Foulée comme une application</h3>
        <p class="hint">Sa propre fenêtre, sans barre d'adresse, et son icône sur le bureau ou l'écran d'accueil.</p>
        <div data-install></div></div>
      <div class="mer-alerts" data-alerts-here></div>`;
    const recap = body.querySelector("[data-recap]");
    refreshBoot().then((boot) => {
      const waiting = new Set((boot.en_ligne?.a_completer || []).map((item) => item.id));
      const list = steps.slice(1, -1).map((s) => ({ ...s, ok: !REMINDERS[s.id].some((id) => waiting.has(id)) }));
      const left = list.filter((s) => !s.ok).length;
      const asked = boot.en_ligne?.coach?.demande;
      if (left) title.textContent = left > 1 ? `Il te reste ${left} choses à faire` : "Il te reste une chose à faire";
      recap.innerHTML = `<p class="mer-lead">${left ? `Rien ne presse : tu ${left > 1 ? "les retrouveras" : "la retrouveras"} en haut de ton accueil, dans « À compléter ».` : "Tout est en place."}${asked ? ` ${F.escape(asked.nom)} doit encore accepter ta demande.` : ""}</p>
        <ul class="mer-recap">${list.map((s) => `<li class="${s.ok ? "ok" : ""}">${icon(s.ok ? "check" : s.icone)}<span><b>${F.escape(s.titre)}</b>${s.ok ? "" : "<small>À faire</small>"}</span></li>`).join("")}</ul>`;
    }).catch(() => { recap.innerHTML = `<p class="mer-lead">Tu peux ouvrir ton tableau de bord.</p>`; });
    installPanel(body.querySelector("[data-install]"), { toast, compact: true });
    alertsPanel(body.querySelector("[data-alerts-here]"), first, { toast });
  },
};
