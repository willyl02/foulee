// Foulée en ligne : la mise en route, une étape à la fois (« Suivant » ou « Passer, je le ferai plus tard »).
// Elle s'ouvre juste après l'inscription, reprend où on s'est arrêté (aussi au retour de Garmin ou de COROS), et se relance
// depuis Réglages → Connexions → Mon compte. Un coach dit d'abord quelle montre il a : sans, elle s'arrête là. Les étapes : le
// coach (et ce qu'on partage avec lui), la montre, l'historique chez l'autre marque (quelle-montre.js), le coureur, le calendrier
// Garmin, l'objectif ; celles qui ne le concernent pas s'effacent d'après ses réponses. Le reste attend dans « À compléter », sur
// l'accueil : « ?seule=horaires » ouvre une étape seule.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { appIconSVG } from "./logos.js";
import { corosOpen } from "./marques.js";
import { brandCards, pastBrand, pastStep, watchOf, watchStep } from "./quelle-montre.js";
import { scheduleEditor } from "./settings-schedule.js";
import { installPanel } from "./installer.js";
import { alertsPanel } from "./avertir.js";
import { calendarPanel } from "./settings-calendrier.js";
import { choicesHTML, readChoices, wireChoices } from "./coach-eleve.js";
import { vmaHelpHTML, wireVmaHelp } from "./vma.js";

const STEPS = [
  { id: "bienvenue", titre: "Bienvenue" },
  { id: "coach", titre: "Ton coach", icone: "club" },
  { id: "montre", titre: "Ta montre", icone: "watch" },
  { id: "historique", titre: "Tes anciennes séances", icone: "download" },
  { id: "coureur", titre: "Toi, le coureur", icone: "user" },
  { id: "calendrier", titre: "Ton calendrier Garmin", icone: "calendar" },
  { id: "objectif", titre: "Ton objectif", icone: "flag" },
  { id: "fin", titre: "C'est prêt" },
];
const ALONE = [...STEPS.slice(1, -1), { id: "horaires", titre: "Tes horaires de travail", icone: "clock" }];
// Le rappel de « À compléter » (accueil-en-ligne.js) qui correspond à chaque étape
const REMINDERS = { coach: ["coach", "partage"], montre: ["montre", "donnees"], historique: ["historique"], coureur: ["vma"], calendrier: ["calendrier"], objectif: ["objectif"] };
const hide = (item) => api.put("/api/en-ligne/a-completer", { masquer: item });
const WORDS = ["", "Une petite étape", "Deux petites étapes", "Trois petites étapes", "Quatre petites étapes", "Cinq petites étapes", "Six petites étapes"];
const HERE = "#/mise-en-route";
const rank = (id) => STEPS.findIndex((s) => s.id === id);

/** Les étapes qui le concernent. ``watch`` : sa montre. ``ahead`` : la question ne lui a pas encore été posée, on compte celle qui
 *  l'attend sans doute après. */
export function stepsFor(boot, watch = watchOf(boot), ahead = false) {
  const says = boot.en_ligne || {};
  const kept = {
    coach: boot.coach?.role !== "coach",                               // un coach n'a pas à en choisir un
    historique: watch ? Boolean(pastBrand(boot, watch)) : ahead && corosOpen(boot),
    // celui de Garmin Connect : une COROS apporte le sien, et l'administrateur du club peut le retirer
    calendrier: says.fonctions?.calendrier !== false && watch !== "autre" && (watch !== "coros" || Boolean(says.garmin?.relie)),
  };
  return STEPS.filter((s) => kept[s.id] !== false);
}

/** Ses réponses sur sa montre : ce qu'il vient de dire passe avant ce qui est déjà relié, et reste sur le serveur. */
function answersOf(boot) {
  let told = null;
  return { mine: () => told || watchOf(boot.now),
    say: async (values) => {
      told = values.montre || told;
      boot.now.en_ligne.reponses = { ...boot.now.en_ligne.reponses, ...values };
      await api.put("/api/en-ligne/mise-en-route", values);
    } };
}

export function renderOnboarding(page, first, { toast, params, onDone, refreshBoot: reread }) {
  const boot = { now: first };  // ce que dit le serveur, relu après chaque réponse
  const refreshBoot = async () => { boot.now = (await reread?.()) || boot.now; return boot.now; };
  const { mine, say } = answersOf(boot);
  const only = ALONE.find((s) => s.id === params.get("seule"));
  if (only) { renderAlone(page, first, only, { toast, onDone, refreshBoot, mine, say }); return; }

  const done = {};  // par étape : « fait » ou « passe » (les ronds du haut)
  let at = params.get("depuis") === "debut" ? "bienvenue" : first.en_ligne?.mise_en_route_etape || "bienvenue";
  const move = (by) => {  // d'après la dernière réponse : l'étape suivante a pu s'effacer
    const others = stepsFor(boot.now, mine()).filter((s) => by * (rank(s.id) - rank(at)) > 0);
    at = (by > 0 ? others[0] : others.at(-1)).id;
    show();
  };

  const finish = async (where = "#/") => {
    try { await api.put("/api/en-ligne/mise-en-route", {}); } catch (e) { /* tant pis : elle se rouvrira */ }
    onDone?.(where);
  };

  /** Le rond d'une étape passe au vert : faite tout à l'heure, ou avant de partir chez Garmin ou COROS (plus rien à y rappeler). */
  const isDone = (id) => {
    if (done[id]) return done[id] === "fait";
    const waiting = (boot.now.en_ligne?.a_completer || []).map((item) => item.id);
    return rank(id) < rank(at) && !REMINDERS[id].some((item) => waiting.includes(item));
  };

  const show = () => {
    const list = stepsFor(boot.now, mine(), rank(at) <= rank("montre"));
    const index = Math.max(0, list.findIndex((s) => rank(s.id) >= rank(at)));   // celle d'où il revient a pu s'effacer
    const step = list[index];
    at = step.id;
    const asksCoach = step.id === "bienvenue" && boot.now.coach?.role === "coach";  // sa réponse tient lieu de « Commencer »
    const count = list.length - 2;  // ni l'accueil ni la fin
    // L'étape en cours est gardée sur le serveur : il reprendra ici, même depuis un autre appareil
    if (index > 0) {
      boot.now.en_ligne.mise_en_route_etape = step.id;
      api.put("/api/en-ligne/mise-en-route", { etape: step.id }).catch(() => { /* il repartira du début */ });
    }
    page.innerHTML = `<div class="welcome mer">
      <header class="welcome-head"><span class="welcome-logo">${appIconSVG(46)}</span>
        <div><h1 data-title>${step.id === "bienvenue" ? "Bienvenue dans Foulée" : F.escape(step.titre)}</h1>
        ${index > 0 && index <= count ? `<p class="mer-count">Étape ${index} sur ${count}</p>` : ""}</div></header>
      ${asksCoach ? "" : `<ol class="mer-dots" aria-hidden="true">${list.slice(1, -1).map((s, i) => `<li class="${i + 1 === index ? "now" : isDone(s.id) ? "done" : ""}">${icon(s.icone)}</li>`).join("")}</ol>`}
      <div class="mer-body" data-body></div>
      <div class="mer-foot">
        ${index > 0 && index < list.length - 1 ? `<button class="btn btn-ghost" type="button" data-back>${icon("left")}Précédent</button>` : "<span></span>"}
        <div class="inline-actions">
          ${step.id === "bienvenue" ? `<button class="btn btn-ghost" type="button" data-skip-all>Passer la mise en route</button>`
            : step.id !== "fin" ? `<button class="btn btn-ghost" type="button" data-skip>Passer, je le ferai plus tard</button>` : ""}
          ${asksCoach ? "" : `<button class="btn btn-primary" type="button" data-next>${step.id === "bienvenue" ? `Commencer${icon("right")}` : step.id === "fin" ? `${icon("chart")}Ouvrir ${boot.now.coach?.role === "coach" ? "Foulée" : "mon tableau de bord"}` : `Suivant${icon("right")}`}</button>`}
        </div>
      </div></div>`;
    const save = BODIES[step.id](page.querySelector("[data-body]"), { boot: boot.now, toast, refreshBoot, steps: list, finish, mine, say,
      retour: HERE, title: page.querySelector("[data-title]"), next: () => move(1) }) || (async () => true);
    page.querySelector("[data-next]")?.addEventListener("click", async (e) => {
      const button = e.currentTarget;
      if (step.id === "fin") { finish(); return; }
      const ok = await attempt(button, save, toast);
      if (ok !== false) { done[step.id] = ok === "rien" ? "passe" : "fait"; move(1); }
    });
    page.querySelector("[data-skip]")?.addEventListener("click", () => { done[step.id] = "passe"; move(1); });
    page.querySelector("[data-back]")?.addEventListener("click", () => move(-1));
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
function renderAlone(page, boot, step, { toast, onDone, refreshBoot, mine, say }) {
  page.innerHTML = `<div class="welcome mer">
    <header class="welcome-head"><span class="welcome-logo">${appIconSVG(46)}</span><div><h1 data-title>${F.escape(step.titre)}</h1></div></header>
    <div class="mer-body" data-body></div>
    <div class="mer-foot"><a class="btn btn-ghost" href="#/">${icon("left")}Retour à l'accueil</a>
      <button class="btn btn-primary" type="button" data-next>${icon("check")}C'est bon</button></div></div>`;
  const save = BODIES[step.id](page.querySelector("[data-body]"), { boot, toast, refreshBoot, mine, say, seule: true, retour: `${HERE}?seule=${step.id}`,
    title: page.querySelector("[data-title]") }) || (async () => true);
  page.querySelector("[data-next]").addEventListener("click", async (e) => {
    const button = e.currentTarget;
    if (await attempt(button, save, toast) !== false) onDone?.("#/");
  });
  window.scrollTo({ top: 0 });
}

/** Le premier écran d'un coach : sans montre, il n'a rien à régler pour lui-même. « Mes élèves » l'attend. */
function coachWelcome(body, name, { boot, toast, next, finish, refreshBoot, say }) {
  body.innerHTML = `<p class="mer-lead">${name ? `Bonjour ${F.escape(name)} ! ` : ""}Tes élèves, leurs séances et leurs messages sont dans « Mes élèves ».</p>
    <h2 class="mer-sub">Et toi, quelle montre as-tu ?</h2>
    <p class="hint">Foulée peut aussi suivre tes propres séances, ta forme et ton objectif. C'est facultatif, et tes élèves n'en voient rien.</p>
    ${brandCards(boot, { other: "Je n'en relie pas : ouvrir « Mes élèves »" })}
    <p class="hint">Tu changes d'avis quand tu veux : Réglages → Connexions → « Relancer la mise en route ». Tu as un coach, toi aussi ? Dis-le dans Réglages → Coach et élèves.</p>`;
  body.querySelectorAll("[data-brand]").forEach((card) => card.addEventListener("click", async () => {
    const brand = card.dataset.brand;
    try { await say({ montre: brand }); } catch (err) { toast(err.message, { error: true }); return; }
    if (brand === "autre") { finish("#/coach"); return; }
    await refreshBoot?.();  // le bandeau « Relie ta montre » revient, s'il l'avait écarté
    next();
  }));
}

const BODIES = {
  bienvenue(body, { boot, toast, steps, next, finish, refreshBoot, say }) {
    const name = boot.en_ligne?.compte?.nom?.split(" ")[0] || "";
    if (boot.coach?.role === "coach") { coachWelcome(body, name, { boot, toast, next, finish, refreshBoot, say }); return null; }
    const has = (id) => steps.some((s) => s.id === id);
    const mine = boot.coach?.role === "eleve" ? boot.coach?.coach : null;
    body.innerHTML = `<p class="mer-lead">${name ? `Bonjour ${F.escape(name)} ! ` : ""}${mine ? `Tu es dans le groupe ${F.de(mine)}<b>${F.escape(mine)}</b>. ` : ""}${WORDS[steps.length - 2]}, et Foulée est à toi.</p>
      <ul class="mer-plan">
        <li>${icon("club")}<span><b>Ton coach</b> : ${mine ? "ce que tu partages avec lui." : "qui te suit au club, et ce que tu partages avec lui."}</span></li>
        <li>${icon("watch")}<span><b>Ta montre</b> : ${corosOpen(boot) ? "Garmin ou COROS, deux clics sur leur site." : "deux clics chez Garmin, guidés en images."}</span></li>
        ${has("historique") ? `<li>${icon("download")}<span><b>Tes anciennes séances</b> : si tu courais avec une autre montre avant.</span></li>` : ""}
        <li>${icon("user")}<span><b>Toi</b> : ta VMA, pour tes allures. Tu ne la connais pas ? Foulée l'estime.</span></li>
        ${has("calendrier") ? `<li>${icon("calendar")}<span><b>Ton calendrier</b> : si tu te sers de celui de Garmin Connect.</span></li>` : ""}
        <li>${icon("flag")}<span><b>Ton objectif</b> : ta prochaine course, si tu en as une.</span></li>
      </ul>
      <p class="hint">Compte 5 minutes. Tu peux passer une étape : elle t'attendra sur ton accueil.</p>`;
  },

  montre: watchStep,
  historique: pastStep,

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
      const list = steps.slice(1, -1).map((s) => ({ ...s, ok: !REMINDERS[s.id].some((id) => waiting.has(id)),
        titre: s.id === "historique" && waiting.has(s.id) ? "Tes anciennes séances Garmin" : s.titre }));   // celles de l'autre marque, elles, sont réglées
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
