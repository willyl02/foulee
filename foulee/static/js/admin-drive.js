// Page d'administration, rubrique « Sauvegardes », carte « Copie sur ton Google Drive » : la mise en place en quatre étapes, puis où en est
// la copie de chaque nuit. La clé de secours se crée et se contrôle dans ce navigateur (cle-secours.js) : elle ne part jamais au
// serveur, qui n'en reçoit que la moitié qui ferme. API : /api/en-ligne/admin/drive (enligne_drive.py).
import { createKey, findKey, keyFile, publicHalf } from "./cle-secours.js";

const API = "/api/en-ligne/admin/drive";
const CONSOLE = "https://console.cloud.google.com";
const box = document.querySelector("#drive");
const badge = document.querySelector('[data-count-of="sauvegardes"]');
const $ = (s, root = box) => root.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const say = (text, ok) => window.say(text, ok);
const number = (n) => n.toLocaleString("fr-FR", { maximumFractionDigits: n < 10 ? 1 : 0 });
const size = (n) => n >= 1e9 ? `${number(n / 1e9)} Go` : n >= 1e6 ? `${number(n / 1e6)} Mo` : `${number(n / 1e3)} ko`;
const count = (n, one, many = `${one}s`) => `${n} ${n >= 2 ? many : one}`;

let state = null;    // ce que sait le serveur
let there = null;    // ce qui est vraiment sur le Drive, demandé à Google
let told = null;     // ce que le retour de Google avait à dire
let made = null;     // la clé toute neuve : ici seulement, tant qu'elle n'est pas rangée puis redonnée
let poll = null;

async function call(method, url, body) {
  const res = await fetch(url, { method, headers: { "X-Foulee": "1", ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  window.askCode(res);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

/** « cette nuit à 4 h 31 », « hier à 18 h 05 », « le 23 décembre à 4 h 31 ». */
function moment(iso) {
  const at = new Date(iso.replace(" ", "T")), midnight = new Date().setHours(0, 0, 0, 0);
  const days = Math.round((midnight - new Date(at).setHours(0, 0, 0, 0)) / 864e5);
  const day = days === 0 ? (at.getHours() < 6 ? "cette nuit" : "aujourd'hui") : days === 1 ? "hier" : `le ${at.toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}`;
  return `${day} à ${at.getHours()} h ${String(at.getMinutes()).padStart(2, "0")}`;
}
const link = (href, text) => `<a href="${esc(href)}" target="_blank" rel="noopener">${text}</a>`;
const command = (text) => `<div class="dr-copy"><code>${esc(text)}</code><button type="button" class="small" data-copy="${esc(text)}">Copier</button></div>`;
const busy = () => state.travail?.etat === "en_cours";
const sending = () => busy() && state.travail.action === "envoi";

// ------------------------------------------------------------------ la mise en place
function step(rank, title, done, now, body) {
  return `<li class="${done ? "done" : now ? "now" : "later"}"><span class="dr-rank" aria-hidden="true">${done ? "✓" : rank}</span>
    <div><h3>${title}${done ? '<span class="sr"> (fait)</span>' : ""}</h3>${now && !done ? body : ""}</div></li>`;
}

function setup() {
  const app = Boolean(state.appli), key = Boolean(state.cle);
  return `<p>Chaque nuit, après la sauvegarde, une copie chiffrée part dans un dossier « Foulée » de ton Google Drive. Si le serveur disparaît,
      elle remet tout : les comptes, les séances, les montres reliées. Les ${state.garde} dernières nuits sont gardées.</p>
    <p class="hint">Il y a quatre étapes, une seule fois. Compte un quart d'heure.</p>
    <ol class="dr-steps">
    ${step(1, "Crée l'accès chez Google", app, true, `<p>${link(`${CONSOLE}/auth/overview/personal?clientType=web&isAgent=false`, "Ouvre la page de Google")}
        avec le compte où tu veux tes copies. C'est le « mode personnel » : pour toi seul, gratuit, sans validation de Google.</p>
      <ul><li>Projet : garde celui que Google propose, ou crées-en un.</li>
      <li>Type d'application : <b>Application Web</b>.</li>
      <li>Sous <b>URI de redirection autorisés</b>, ajoute un URI et colle-le tel quel :${command(state.retour)}</li>
      <li>Décoche « Utiliser ce client pour un agent basé sur l'IA ». Accepte les conditions, puis <b>Continuer</b>.</li>
      <li>Google affiche un <b>ID client</b> et un <b>code secret du client</b>. Laisse cette fenêtre ouverte : le secret ne se remontre pas.</li></ul>`)}
    ${step(2, "Donne-le au serveur", app, true, `<p>Dans ta session SSH, cette commande te demande l'ID client, puis son code secret. Ils vont droit
        au serveur, sans passer par cette page.</p>${command("sudo foulee relais drive")}
      <div class="actions"><button type="button" class="small" data-do="relire">C'est fait</button></div>`)}
    ${step(3, "Crée ta clé de secours", key, app, made ? keepIt() : `<p>Elle seule ouvre les copies. Elle naît dans ton navigateur et le serveur ne la
        reçoit pas. Si tu la perds, personne ne peut la refaire.</p>
      <div class="actions"><button type="button" class="primary" data-do="creer">Créer ma clé</button></div>`)}
    ${step(4, "Relie ton Google Drive", state.relie, app && key, `<p>D'abord, ${link(`${CONSOLE}/apis/library/drive.googleapis.com?project=${esc(state.projet)}`, "active l'API Google Drive")}
        dans le projet que tu viens de créer : un seul bouton, « Activer ».</p>
      <p>Ensuite, relie ton Drive, avec le même compte Google qu'à l'étape 1. Foulée n'y verra que les fichiers qu'il y met, rien d'autre.</p>
      <div class="actions"><button type="button" class="primary" data-do="relier">Relier mon Google Drive</button></div>`)}
    </ol>`;
}

/** La clé vient de naître : la ranger, puis la redonner. Sans cette preuve, on découvrirait le jour du sinistre qu'elle n'est nulle part. */
function keepIt() {
  return `<p><b>1. Range-la à deux endroits</b> : un gestionnaire de mots de passe, une clé USB, une feuille dans un tiroir. Pas dans ce compte
      Google, ni son Drive ni les mots de passe de Chrome : qui y entrerait aurait les copies et leur clé.</p>
    <div class="dr-key"><code>${esc(made.secrete)}</code></div>
    <div class="actions"><button type="button" class="primary" data-do="telecharger">Télécharger le fichier</button>
      <button type="button" data-copy="${esc(made.secrete)}">Copier la clé</button></div>
    <p><b>2. Redonne-la</b>, depuis l'endroit où tu l'as rangée : c'est la preuve que tu l'as bien.</p>
    ${giveBack()}`;
}
// Un champ de texte masqué, pas un champ « mot de passe » : le navigateur proposerait de la garder dans le compte Google
const giveBack = () => `<div class="dr-back"><label>Colle ta clé<input type="text" class="dr-hidden" data-key autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="AGE-SECRET-KEY-1…"></label>
  <span class="hint">ou</span><label class="btn small">Choisir le fichier…<input type="file" data-key-file accept=".txt,text/plain" hidden></label></div>
  <p class="dr-said" data-said aria-live="polite"></p>`;

// ------------------------------------------------------------------ une fois en place
function running() {
  const { dernier: last, erreur: failed, verifie_le: checked } = state.etat;
  const late = state.nuits_ratees > 0 && last;
  const level = failed || late ? (state.nuits_ratees > 1 ? "bad" : "warn") : last ? "ok" : "unknown";
  const nights = there?.nuits || [];
  const old = nights.filter((n) => !n.cle_actuelle).length;
  return `<p class="dr-last"><span class="pill ${level}"><i></i></span><b>${last ? `Dernière copie : ${esc(moment(last.le))}` : "Pas encore de copie"}</b>${last ? ` (${size(last.taille)})` : ""}</p>
    <p class="hint">${state.compte ? `Sur le Drive du compte ${esc(state.compte)}. ` : ""}${there ? (nights.length ? `${count(nights.length, "copie gardée", "copies gardées")}${nights.length > 1 ? `, ${size(nights.reduce((n, x) => n + x.taille, 0))} en tout` : ""}. ` : "")
      + (there.place?.libre != null ? `Il reste ${size(there.place.libre)} de libre.` : "") : "Je demande à Google où ça en est…"}</p>
    ${state.prevenu ? '<p class="hint">Deux nuits manquées de suite, et tu reçois un e-mail.</p>'
      : `<p>Si les copies s'arrêtaient, personne ne serait prévenu : <a href="/#/reglages?section=notifications">confirme ton adresse e-mail</a>.</p>`}
    ${failed && !sending() ? trouble(failed.message, failed.lien, `Dernier essai ${moment(failed.le)}. ${state.nuits_ratees ? "Le serveur réessaie tout seul." : "La prochaine part cette nuit."}`) : ""}
    ${there?.erreur && !failed ? trouble(there.erreur.message, there.erreur.lien, "") : ""}
    ${checked || !last ? "" : `<div class="dr-todo"><p>Une chose reste à faire : t'assurer que ta clé ouvre bien une copie, de bout en bout. Sur le serveur, cette commande
      la rapatrie, l'ouvre et la lit, sans rien changer.</p>${command("sudo foulee relais drive verifier")}</div>`}
    <div id="dr-job"></div>
    <div class="actions"><button type="button" class="primary" data-do="envoyer" ${busy() ? "disabled" : ""}>Envoyer une copie maintenant</button>
      <button type="button" data-do="verifier">Vérifier ma clé</button>
      ${there?.dossier ? `<a class="btn" href="${esc(there.dossier)}" target="_blank" rel="noopener">Ouvrir le dossier</a>` : ""}
      <button type="button" class="danger" data-do="delier">Ne plus envoyer</button></div>
    ${nights.length ? `<details><summary>Les copies gardées</summary><ul class="dr-nights">${nights.map((n) => `<li><span>${esc(moment(n.le))}</span><span>${size(n.taille)}</span>
      ${n.cle_actuelle ? "" : '<span class="chip warn">s\'ouvre avec ta clé d\'avant</span>'}</li>`).join("")}</ul>
      <p class="hint">Une par jour, sur les ${state.garde} derniers jours. ${old ? "Garde ton ancienne clé tant que ses copies sont là." : ""}</p></details>` : ""}
    <details><summary>Le jour où il faut s'en servir</summary>
      <p>Cette commande te montre les copies, te demande ta clé, puis te laisse choisir : tout remettre, ou en ranger une ici pour n'en reprendre qu'une partie.</p>
      ${command("sudo foulee relais drive restaurer")}
      <p class="hint">Sur un serveur tout neuf, installe d'abord Foulée. Télécharge la dernière copie depuis ton Drive, envoie-la sur la machine, puis lance la même
        commande : elle dit où la poser.${checked ? ` Dernière copie relue avec ta clé : ${esc(moment(checked))}.` : ""}</p></details>`;
}
const trouble = (message, href, more) => `<div class="dr-trouble"><p><b>${esc(message)}</b> ${href ? link(href, "Ouvrir la page de Google") : ""}</p>
  ${more ? `<p class="hint">${esc(more)}</p>` : ""}
  ${/[Rr]elie/.test(message) ? '<div class="actions"><button type="button" class="small" data-do="relier">Relier mon Google Drive</button></div>' : ""}</div>`;

// ------------------------------------------------------------------ dessiner
function draw() {
  const ready = state.relie && state.cle;
  box.innerHTML = `<h2>Copie sur ton Google Drive</h2>${told && !told.bon ? trouble(told.texte, told.lien, "") : ""}${ready ? running() : setup()}`;
  drawJob();
  const stuck = ready && state.nuits_ratees > 0 && state.etat.erreur;
  badge.hidden = !stuck;
  badge.textContent = stuck ? "!" : "";
  badge.title = stuck ? "La copie sur ton Google Drive ne part plus" : "";
}

function drawJob() {
  const area = $("#dr-job"), job = state.travail || {};
  if (!area) return;
  area.innerHTML = sending() ? `<div class="bk-job en_cours"><b>Copie en cours…</b><span>${esc(job.message || "")}</span>
    ${job.total ? `<div class="bar"><i style="width:${Math.round((100 * job.fait) / job.total)}%"></i></div>` : ""}</div>` : "";
}

function watch() {
  clearTimeout(poll);
  if (!busy()) return;
  const mine = sending();
  poll = setTimeout(async () => {
    try {
      state = await call("GET", API);
      if (sending()) drawJob();
      else if (!busy()) {
        if (mine) say(state.travail.message, state.travail.etat === "termine");
        draw();
        if (mine) await askGoogle();
      }
    } catch (err) { say(err.message); }
    watch();
  }, 1500);
}

async function askGoogle() {
  if (!state.relie || !state.cle) return;
  try { there = await call("GET", `${API}/nuits`); } catch (err) { there = { nuits: [], erreur: { message: err.message } }; }
  draw();
}

async function load() {
  state = await call("GET", API);
  if (state.dit) { told = state.dit; if (told.bon) say(told.texte, true); }
  draw();
  watch();
  await askGoogle();
}

// ------------------------------------------------------------------ la clé
function download() {
  const day = new Date().toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
  const url = URL.createObjectURL(new Blob([keyFile(made, day, location.host)], { type: "text/plain" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: "cle-de-secours-foulee.txt" });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** La clé redonnée, collée ou relue dans son fichier. Pendant la mise en place, la bonne met le cadenas en service. */
async function given(text, area) {
  const said = area.querySelector("[data-said]"), key = findKey(text);
  const tell = (words, ok) => { said.textContent = words; said.className = `dr-said ${ok ? "ok" : "bad"}`; };
  if (!key) { tell("Ce n'est pas ta clé, ou il en manque un bout : elle commence par AGE-SECRET-KEY-1, et se copie en entier."); return; }
  if (made) {
    if (key !== made.secrete) { tell("Ce n'est pas celle que tu viens de créer : prends le dernier fichier téléchargé."); return; }
    state = await call("PUT", `${API}/cle`, { verrou: made.publique });
    made = null;
    area.closest("dialog")?.close();
    say("Ta clé est en service : range-la bien.", true);
    draw(); watch(); await askGoogle();
    return;
  }
  if (await publicHalf(key) === state.cle) tell("C'est la bonne : elle ouvre les copies d'aujourd'hui.", true);
  else tell("Cette clé n'ouvre pas les copies d'aujourd'hui. C'est peut-être une clé d'avant.");
}

/** « Vérifier ma clé », et de là, en refaire une. */
function keyWindow() {
  const d = document.createElement("dialog"); d.className = "once dr-window";
  const paint = () => {
    d.innerHTML = made ? `<h2>Ta nouvelle clé</h2>${keepIt()}<div class="actions"><button type="button" data-do="fermer">Annuler</button></div>`
      : `<h2>Vérifier ma clé</h2><p class="hint">Elle est lue dans ce navigateur : rien n'est envoyé.</p>${giveBack()}
        <p class="hint">Pour aller jusqu'au bout, <code>sudo foulee relais drive verifier</code> ouvre la dernière copie et la lit en entier.</p>
        <div class="actions"><button type="button" data-do="refaire">Je l'ai perdue</button><button type="button" class="primary" data-do="fermer">Fermer</button></div>`;
  };
  d.addEventListener("click", async (e) => {
    const act = e.target.closest("[data-do]")?.dataset.do;
    if (act === "fermer") d.close();
    if (act === "refaire") {
      if (!window.confirm("Créer une nouvelle clé ? Les prochaines copies s'ouvriront avec elle. Celles d'avant resteront illisibles sans l'ancienne.")) return;
      try { made = await createKey(); paint(); } catch (err) { say(err.message); }
    }
  });
  d.addEventListener("close", () => { made = null; d.remove(); });
  paint(); document.body.append(d); d.showModal();
}

// ------------------------------------------------------------------ les clics
const actions = {
  relire: async () => { await load(); if (state.appli) say(""); else say("Le serveur n'a pas encore reçu l'accès : la commande a-t-elle répondu « ✓ Accès enregistré » ?"); },
  creer: async () => { made = await createKey(); draw(); },
  relier: async () => { location.href = (await call("POST", `${API}/relier`)).adresse; },
  envoyer: async () => { told = null; state = await call("POST", `${API}/envoyer`); draw(); watch(); },
  verifier: keyWindow,
  delier: async () => {
    if (!window.confirm("Ne plus envoyer de copie sur ton Google Drive ? L'accès est rendu à Google. Les copies déjà là-bas y restent, et ta clé les ouvre toujours.")) return;
    state = await call("DELETE", API); there = null; told = null; draw();
    say("C'est fait : plus aucune copie ne part.", true);
  },
};

document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b || !b.closest("#drive, .dr-window")) return;
  try {
    if (b.dataset.do === "telecharger") download();
    else if (b.dataset.copy) {
      try { await navigator.clipboard.writeText(b.dataset.copy); say("Copié.", true); } catch { say("Copie impossible : sélectionne le texte à la main."); }
    } else if (b.closest("#drive")) await actions[b.dataset.do]?.();
  } catch (err) { say(err.message); }
});
document.addEventListener("input", (e) => {   // collée en entier : inutile de cliquer ailleurs pour le savoir
  if (e.target.matches?.("[data-key]") && findKey(e.target.value)) e.target.blur();
});
document.addEventListener("change", async (e) => {
  const area = e.target.closest?.("#drive li, .dr-window");
  if (!area) return;
  try {
    if ("key" in e.target.dataset) await given(e.target.value, area);
    if ("keyFile" in e.target.dataset && e.target.files[0]) { const text = await e.target.files[0].text(); e.target.value = ""; await given(text, area); }
  } catch (err) { say(err.message); }
});

load().catch((err) => { box.innerHTML = `<h2>Copie sur ton Google Drive</h2><p class="hint">${esc(err.message)}</p>`; });
