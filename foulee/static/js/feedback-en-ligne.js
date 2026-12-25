// « Un bug, une idée ? Parles-en ! » dans Foulée en ligne : le membre écrit, ajoute ses captures et touche « Envoyer ».
// L'administrateur le lit dans /admin et répond ; la réponse arrive ici, sous « Tes messages ». Personne d'autre ne les
// lit (enligne_retours.py). La version installée garde feedback.js.
import * as api from "./api.js";
import { ask } from "./fenetres.js";
import { KINDS, browserName, currentShots, pageName, preciseWindows, shotsHTML, suggestions, systemName, themeName, wireShots } from "./feedback.js";
import * as F from "./format.js";
import { icon } from "./icons.js";

const DRAFT_KEY = "foulee-retour-en-ligne";
const MAX_SIDE = 2000;  // une capture de téléphone en fait autant : le texte reste lisible

/** « Corrigé » pour un bug ; une idée est faite, une question a sa réponse. */
export const stateLabel = (state, kind) =>
  (state === "recu" ? "Reçu" : state === "prevu" ? "Prévu" : { idee: "C'est fait", question: "Répondu" }[kind] || "Corrigé");

function draft(value) {
  try {
    if (value === undefined) return JSON.parse(localStorage.getItem(DRAFT_KEY) || "null");
    if (value === null) localStorage.removeItem(DRAFT_KEY); else localStorage.setItem(DRAFT_KEY, JSON.stringify(value));
  } catch (e) { /* stockage indisponible : le brouillon vit le temps de la page */ }
  return null;
}

/** Une capture allégée avant l'envoi. Une photo y perd aussi le lieu où elle a été prise. */
async function light(shot) {
  let bitmap;
  try { bitmap = await createImageBitmap(shot.blob); } catch (e) { throw new Error(`« ${shot.name} » ne s'ouvre pas ici : fais-en une capture d'écran, et ajoute-la à la place.`); }
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ink = canvas.getContext("2d");
  ink.fillStyle = "#fff";
  ink.fillRect(0, 0, canvas.width, canvas.height);  // un fond transparent deviendrait noir en JPEG
  ink.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close?.();
  return canvas.toDataURL("image/jpeg", 0.85);
}

function mineHTML(item) {
  const kind = KINDS[item.genre] || KINDS.bug;
  const shots = Array.from({ length: item.captures }, (_, i) => `/api/en-ligne/retours/${item.id}/captures/${i + 1}`);
  return `<article class="fb-mine ${item.nouveau ? "is-new" : ""}">
      <div class="fb-mine-head">${icon(kind.icone)}<div><b>${F.escape(item.titre)}</b><small>${kind.label.replace(/^Une? /, "").replace(/^./, (c) => c.toUpperCase())}, envoyé${item.genre === "bug" ? "" : "e"} ${F.escape(F.relative(item.cree_le))}</small></div>
        <span class="fb-state is-${F.escape(item.statut)}">${stateLabel(item.statut, item.genre)}</span></div>
      ${item.reponse ? `<div class="fb-answer"><b>La réponse</b><p>${F.escape(item.reponse)}</p></div>` : ""}
      <details><summary>Ton message</summary><p class="fb-text">${F.escape(item.message)}</p>
        ${shots.length ? `<div class="fb-thumbs">${shots.map((url, i) => `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="Capture ${i + 1}" loading="lazy"></a>`).join("")}</div>` : ""}
        <button class="btn btn-ghost btn-small" type="button" data-forget="${item.id}">${icon("trash")}Effacer ce message</button></details>
    </article>`;
}

/**
 * @param {HTMLElement} page
 * @param {object} boot état de /api/bootstrap
 * @param {{ toast: Function, from?: string, kind?: string, keep: Function, onSeen?: Function }} ctx
 */
export function renderOnlineFeedback(page, boot, { toast, from = "", kind: wantedKind = "", keep, onSeen }) {
  const saved = draft() || {};
  const first = KINDS[wantedKind] ? wantedKind : KINDS[saved.kind] ? saved.kind : "bug";
  const origin = pageName(from, boot);
  let system = systemName();

  page.innerHTML = `
    <header class="head"><div><h1 data-short="Un bug, une idée ?">Un bug, une idée ? Parles-en !</h1>
      <div class="head-sub">Quelques lignes suffisent. L'administrateur de Foulée lit ton message, et sa réponse arrive ici.</div></div></header>
    <div class="fb">
      <section class="fb-card" data-mine hidden><h2>Tes messages</h2><div data-list></div></section>
      <form class="fb-card fb-form" data-form novalidate>
        <fieldset class="fb-kinds">
          <legend>De quoi s'agit-il ?</legend>
          ${Object.entries(KINDS).map(([id, k]) => `<label class="fb-kind"><input class="sr-only" type="radio" name="kind" value="${id}" ${id === first ? "checked" : ""}>
            ${icon(k.icone)}<b>${k.label}</b><span>${k.aide}</span></label>`).join("")}
        </fieldset>
        <label class="field"><span>Titre</span>
          <input type="text" name="titre" maxlength="120" autocomplete="off" value="${F.escape(saved.titre || "")}"></label>
        <div class="fb-suggest" data-suggest aria-live="polite"></div>
        <label class="field"><span>Message</span>
          <textarea name="message" rows="7" maxlength="6000">${F.escape(saved.message || "")}</textarea></label>
        ${shotsHTML()}
        <details class="fb-tech"><summary>Foulée joint la page d'où tu viens, ton navigateur et sa version</summary>
          <pre data-tech-text></pre></details>
        <p class="fb-error" data-error role="alert" hidden></p>
        <div class="fb-actions">
          <button class="btn btn-primary" type="submit" data-send>${icon("check")}Envoyer</button>
          <span class="spacer"></span>
          <button class="btn btn-ghost" type="button" data-clear>${icon("trash")}Effacer</button>
        </div>
      </form>
      <p class="fb-privacy">${icon("lock")}<span>Seul l'administrateur de Foulée lit ton message et tes captures. Une capture montre souvent ta santé : recadre-la si tu préfères. Les captures s'effacent un mois après la réponse.</span></p>
    </div>`;

  const form = page.querySelector("[data-form]");
  const { titre: titleInput, message: messageInput } = form.elements;
  const errorBox = page.querySelector("[data-error]");
  const mine = page.querySelector("[data-mine]");
  const captures = wireShots(page, { toast, keep });
  const kind = () => form.elements.kind.value || "bug";
  const infos = () => [`Foulée en ligne ${boot.version}`, `${system}, ${browserName()}`,
    `Écran ${screen.width} × ${screen.height}, fenêtre ${innerWidth} × ${innerHeight}, thème ${themeName()}`,
    ...(origin ? [`Page : ${origin}`] : [])].join("\n");
  const paint = () => {
    titleInput.placeholder = KINDS[kind()].titre;
    messageInput.placeholder = KINDS[kind()].message;
    page.querySelector("[data-tech-text]").textContent = infos();
  };
  paint();
  preciseWindows().then((precise) => { if (precise) { system = precise; paint(); } });

  // ------------------------------------------------- ses messages, et les réponses
  const showMine = (items) => {
    mine.hidden = !items.length;
    mine.querySelector("[data-list]").innerHTML = items.map(mineHTML).join("");
    // une réponse à lire passe avant le formulaire ; sinon, écrire d'abord
    form.before(mine);
    if (!items.some((item) => item.nouveau)) form.after(mine);
  };
  api.get("/api/en-ligne/retours", null, { fresh: true }).then(({ retours }) => {
    if (!page.contains(form)) return;
    showMine(retours);
    if (retours.some((item) => item.nouveau)) api.put("/api/en-ligne/retours/lus", {}).then(() => onSeen?.()).catch(() => { /* la pastille reste */ });
  }).catch((err) => toast(err.message, { error: true }));
  mine.addEventListener("click", async (e) => {
    const id = e.target.closest("[data-forget]")?.dataset.forget;
    if (!id || !(await ask("Effacer ce message ? Il disparaît aussi chez l'administrateur, avec ses captures.", "Effacer"))) return;
    try { showMine((await api.del(`/api/en-ligne/retours/${id}`)).retours); } catch (err) { toast(err.message, { error: true }); }
  });

  // ------------------------------------------------------------- écrire
  let timer = null;
  titleInput.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => suggestions(page.querySelector("[data-suggest]"), titleInput.value, boot, "Déjà dans l'aide, peut-être :"), 250);
  });
  form.addEventListener("input", () => {
    paint();
    errorBox.hidden = true;
    draft({ kind: kind(), titre: titleInput.value, message: messageInput.value });
  });
  const clear = () => {
    draft(null);
    titleInput.value = "";
    messageInput.value = "";
    page.querySelector("[data-suggest]").innerHTML = "";
    errorBox.hidden = true;
    captures.clear();
  };
  page.querySelector("[data-clear]").addEventListener("click", async () => {
    if ((titleInput.value || messageInput.value || currentShots().length)
      && !(await ask("Effacer ce brouillon ? Le titre, le message et les captures disparaissent.", "Effacer"))) return;
    clear();
    titleInput.focus();
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const missing = [];
    if (titleInput.value.trim().length < 5) missing.push("un titre (5 caractères au moins)");
    if (messageInput.value.trim().length < 10) missing.push("quelques mots dans le message");
    if (missing.length) {
      errorBox.textContent = `Il manque ${missing.join(" et ")}.`;
      errorBox.hidden = false;
      (titleInput.value.trim().length < 5 ? titleInput : messageInput).focus();
      return;
    }
    const button = form.querySelector("[data-send]");
    button.disabled = true;
    button.textContent = "Envoi…";
    try {
      const shots = await Promise.all(currentShots().map(light));
      const { retours } = await api.post("/api/en-ligne/retours", { genre: kind(), titre: titleInput.value, message: messageInput.value, infos: infos(), captures: shots });
      clear();
      showMine(retours);
      toast("Merci ! Ton message est arrivé. La réponse viendra ici.");
      mine.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.hidden = false;
    }
    button.disabled = false;
    button.innerHTML = `${icon("check")}Envoyer`;
  });
}
