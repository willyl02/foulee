// Page d'administration, rubrique « Retours » : ce que les membres écrivent dans « Un bug, une idée ? », avec leurs
// captures. On répond ici, le membre lit la réponse dans Foulée. API : /api/en-ligne/admin/retours (enligne_retours.py).
import { listen } from "./logos-marques.js";

const box = document.querySelector("#retours-liste");
const count = document.querySelector('[data-count-of="retours"]');
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const say = (text, ok) => window.say(text, ok);
const KINDS = { bug: ["Bug", "bad"], idee: ["Idée", "good"], question: ["Question", "warn"] };
const LAST = { bug: "Corrigé", idee: "C'est fait", question: "Répondu" };
const when = (iso) => new Date(iso.replace(" ", "T")).toLocaleString("fr-FR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

async function call(method, url, body) {
  const res = await fetch(url, { method, headers: { "X-Foulee": "1", ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  window.askCode(res);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return listen(data);
}

let items = [];
let shown = "attente";

const shotUrl = (item, n) => `/api/en-ligne/retours/${item.id}/captures/${n}`;

/** Tout d'un coup, pour le donner à corriger. Sans le nom du membre : il n'aide pas à trouver le bug. */
const copyText = (item) => [`${KINDS[item.genre][0]} : ${item.titre}`, "", item.message, "", ...(item.infos ? ["-- Informations techniques --", item.infos, ""] : []),
  ...(item.captures ? [`(${item.captures} capture${item.captures > 1 ? "s" : ""} à joindre, dans Administration → Retours)`] : [])].join("\n").trim();

function card(item) {
  const [kind, tone] = KINDS[item.genre] || KINDS.bug;
  const states = [["recu", "Reçu"], ["prevu", "Prévu"], ["corrige", LAST[item.genre] || "Corrigé"]];
  const shots = Array.from({ length: item.captures }, (_, i) => shotUrl(item, i + 1));
  return `<article class="card rt-item" data-item="${item.id}">
      <header><span class="chip ${tone}">${kind}</span><h2>${esc(item.titre)}</h2></header>
      <p class="hint">${esc(item.compte.nom)} (${esc(item.compte.identifiant)}) · ${esc(when(item.cree_le))}${item.repondu_le ? ` · dernière réponse le ${esc(when(item.repondu_le))}` : ""}</p>
      <p class="rt-text">${esc(item.message)}</p>
      ${shots.length ? `<div class="rt-shots">${shots.map((url, i) => `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="Capture ${i + 1}" loading="lazy"></a>`).join("")}</div>` : ""}
      ${item.infos ? `<details><summary>Page, navigateur, version</summary><pre>${esc(item.infos)}</pre></details>` : ""}
      <label>Ta réponse<textarea data-answer rows="3" maxlength="4000" placeholder="Le membre la lira dans Foulée.">${esc(item.reponse || "")}</textarea></label>
      <div class="actions rt-actions">
        <div class="seg" role="group" aria-label="Où ça en est">${states.map(([id, label]) => `<button type="button" data-state="${id}" aria-pressed="${id === item.statut}">${label}</button>`).join("")}</div>
        <button type="button" class="small rt-send" data-send>Enregistrer et prévenir</button>
        <span class="rt-space"></span>
        <button type="button" class="small" data-copy-item>Copier</button>
        <button type="button" class="small danger" data-remove>Effacer</button>
      </div></article>`;
}

function paint() {
  const waiting = items.filter((x) => !x.repondu_le);
  if (count) { count.textContent = waiting.length; count.hidden = !waiting.length; }
  const list = shown === "attente" ? waiting : items;
  box.innerHTML = `<div class="tabs-head"><div class="seg" role="group" aria-label="Quels messages">
      <button type="button" data-show="attente" aria-pressed="${shown === "attente"}">À traiter (${waiting.length})</button>
      <button type="button" data-show="tous" aria-pressed="${shown === "tous"}">Tous (${items.length})</button></div></div>
    ${list.length ? `<div class="rt-list">${list.map(card).join("")}</div>` : `<div class="card"><p class="hint">${items.length ? "Tout est traité." : "Aucun message pour l'instant. Les membres t'écrivent avec la bulle rouge, en bas de leur menu."}</p></div>`}`;
}

/** Ce qu'on a commencé à écrire ailleurs dans la liste ne se perd pas quand elle se redessine. */
function keepDrafts(run) {
  const drafts = new Map([...box.querySelectorAll("[data-item]")].map((el) => [el.dataset.item,
    [el.querySelector("[data-answer]").value, el.querySelector('[data-state][aria-pressed="true"]').dataset.state]]));
  run();
  box.querySelectorAll("[data-item]").forEach((el) => {
    const kept = drafts.get(el.dataset.item);
    if (!kept) return;
    el.querySelector("[data-answer]").value = kept[0];
    el.querySelectorAll("[data-state]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.state === kept[1])));
  });
}

box.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.show) { shown = b.dataset.show; keepDrafts(paint); return; }
  const el = b.closest("[data-item]");
  const item = items.find((x) => String(x.id) === el?.dataset.item);
  if (!item) return;
  if (b.dataset.state) { el.querySelectorAll("[data-state]").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); return; }
  try {
    if ("copyItem" in b.dataset) {
      await navigator.clipboard.writeText(copyText(item));
      say(item.captures ? "Copié. Ouvre les captures pour les joindre aussi." : "Copié.", true);
    } else if ("send" in b.dataset) {
      const reponse = el.querySelector("[data-answer]").value;
      const statut = el.querySelector('[data-state][aria-pressed="true"]').dataset.state;
      if (reponse.trim() === (item.reponse || "") && statut === item.statut) { say("Écris une réponse, ou change l'état."); return; }
      b.disabled = true;
      items = (await call("PUT", `/api/en-ligne/admin/retours/${item.id}`, { reponse, statut })).retours;
      el.remove();
      keepDrafts(paint);
      say(`${item.compte.nom} verra ta réponse dans Foulée.`, true);
    } else if ("remove" in b.dataset) {
      if (!confirm("Effacer ce message et ses captures ? Il disparaît aussi chez le membre.")) return;
      items = (await call("DELETE", `/api/en-ligne/admin/retours/${item.id}`)).retours;
      el.remove();
      keepDrafts(paint);
    }
  } catch (err) { b.disabled = false; say(err.message); }
});

call("GET", "/api/en-ligne/admin/retours").then((data) => { items = data.retours; paint(); }).catch((err) => { box.innerHTML = `<div class="card"><p class="hint">${esc(err.message)}</p></div>`; });
