// Page d'administration : « Réglages du club pour tous ». Ce que l'administrateur diffuse (application partenaire,
// sites externes, club, logos), lesquels (sites et logos choisis un par un), comment (fusionner avec les réglages de
// chacun, ou les remplacer) et à qui (tous les comptes, ou ceux choisis). API : /api/en-ligne/admin/club (enligne.py).
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function call(method, url, body) {
  const res = await fetch(url, { method, headers: { "X-Foulee": "1", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}
const say = (text, ok) => (typeof window.say === "function" ? window.say(text, ok) : alert(text));

let m = null;                         // ce que l'administrateur peut diffuser, et les comptes
let mode = "fusion";
let who = "tous";
const parts = () => $$("[data-part]").filter((x) => x.checked).map((x) => x.dataset.part);

function uses(logoId) {               // à quoi sert ce logo chez l'administrateur
  const out = [];
  if (m.choix.club === logoId) out.push("logo du club");
  if (m.choix.partenaire === logoId) out.push("application partenaire");
  for (const [site, id] of Object.entries(m.choix.sites || {})) {
    if (id === logoId) out.push(m.sites.find((x) => x.id === site)?.nom || "un site");
  }
  return out;
}

function pickList(kind, items, chosen, label) {
  const all = chosen == null;
  return `<div class="cd-list" data-kind="${kind}">${items.map((x) => `<label class="cd-item${kind === "logos" ? " is-logo" : ""}">
      <input type="checkbox" data-pick="${kind}" value="${esc(x.id)}" ${all || chosen.includes(x.id) ? "checked" : ""}>
      ${kind === "logos" ? `<img src="/api/logos/${encodeURIComponent(x.id)}/image?v=${esc(x.v || "")}" alt="" loading="lazy">` : ""}
      <span><b>${esc(x.nom)}</b>${label(x) ? `<small>${esc(label(x))}</small>` : ""}</span></label>`).join("")}</div>`;
}

function accountsList() {
  const coaches = m.comptes.filter((c) => c.role === "coach");
  const students = m.comptes.filter((c) => c.role !== "coach");
  const groups = [
    ...(coaches.length ? [{ titre: "Les coachs", gens: coaches }] : []),
    ...coaches.map((c) => ({ titre: `Les élèves de ${c.nom}`, gens: students.filter((e) => e.coach_id === c.id) })),
    { titre: "Sans coach", gens: students.filter((e) => !coaches.some((c) => c.id === e.coach_id)) },
  ].filter((g) => g.gens.length);
  return `<div class="cd-who" ${who === "tous" ? "hidden" : ""}>${groups.map((g, n) => `<fieldset class="cd-group">
      <legend><label class="cd-all"><input type="checkbox" data-group="${n}"> ${esc(g.titre)} <small>(${g.gens.length})</small></label></legend>
      ${g.gens.map((c) => `<label class="cd-person"><input type="checkbox" data-account="${c.id}" data-in="${n}"> ${esc(c.nom)} <small>${esc(c.identifiant)}</small></label>`).join("")}
    </fieldset>`).join("")}</div>`;
}

function render() {
  const box = $("#club-detail");
  const on = parts();
  const choice = m.diffusion_choix || {};
  const imported = m.logos.filter((x) => !x.integre);
  const builtin = m.logos.filter((x) => x.integre);
  box.innerHTML = `
    ${on.includes("sites_externes") ? `<section class="cd-sec"><h3>Quels sites externes</h3>
      ${m.sites.length ? pickList("sites", m.sites, choice.sites, (x) => (x.adresse || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""))
        : `<p class="hint">Aucun site externe dans ton Foulée (Réglages → Club et coach).</p>`}</section>` : ""}
    ${on.includes("logos") ? `<section class="cd-sec"><h3>Quels logos</h3>
      ${imported.length ? pickList("logos", imported, choice.logos, (x) => uses(x.id).join(", ")) : `<p class="hint">Aucun logo importé dans ta logothèque.</p>`}
      ${builtin.length ? `<p class="hint">Livrés avec Foulée, déjà chez chacun : ${builtin.map((x) => esc(x.nom)).join(", ")}. Leurs choix (logo du club, des sites) partent avec le reste.</p>` : ""}</section>` : ""}
    ${on.length ? `<section class="cd-sec"><h3>Comment</h3>
      <div class="cd-modes">
        <label class="cd-mode"><input type="radio" name="cd-mode" value="fusion" ${mode === "fusion" ? "checked" : ""}>
          <span><b>Fusionner</b><small>Ajoute tes réglages à ceux de chacun : ses sites et ses logos restent, un même site n'est pas doublé.</small></span></label>
        <label class="cd-mode"><input type="radio" name="cd-mode" value="ecraser" ${mode === "ecraser" ? "checked" : ""}>
          <span><b>Écraser</b><small>Ce qui est coché devient exactement le tien : ses autres sites et ses logos importés partent (sa licence reste la sienne).</small></span></label>
      </div></section>
    <section class="cd-sec"><h3>À qui</h3>
      <div class="cd-modes">
        <label class="cd-mode"><input type="radio" name="cd-who" value="tous" ${who === "tous" ? "checked" : ""}><span><b>Tous les comptes</b><small>${m.comptes.length} compte(s), coachs et élèves.</small></span></label>
        <label class="cd-mode"><input type="radio" name="cd-who" value="choix" ${who === "choix" ? "checked" : ""}><span><b>Certains comptes</b><small>Un seul, plusieurs, un groupe d'élèves…</small></span></label>
      </div>
      ${accountsList()}</section>
    <div class="cd-send"><button type="button" class="primary" style="width:auto" id="cd-go">Diffuser</button><span class="hint" id="cd-sum"></span></div>`
    : `<p class="hint">Coche au moins un réglage à diffuser.</p>`}`;
  summary();
}

function picked(kind) {          // null quand tout est coché : les sites et logos ajoutés plus tard suivent
  const boxes = $$(`[data-pick="${kind}"]`);
  if (!boxes.length) return (m.diffusion_choix || {})[kind] ?? null;
  const on = boxes.filter((b) => b.checked).map((b) => b.value);
  return on.length === boxes.length ? null : on;
}
function chosenAccounts() { return $$("[data-account]").filter((b) => b.checked).map((b) => Number(b.dataset.account)); }

function summary() {
  const sum = $("#cd-sum");
  if (!sum) return;
  const n = who === "tous" ? m.comptes.length : chosenAccounts().length;
  const labels = $$("[data-part]").filter((x) => x.checked).map((x) => x.dataset.label.toLowerCase());
  sum.textContent = n ? `${mode === "ecraser" ? "Remplacera" : "Ajoutera"} ${labels.join(", ")} chez ${n} compte${n > 1 ? "s" : ""}.` : "Choisis au moins un compte.";
  $("#cd-go").disabled = !n;
  $$(".cd-group").forEach((g, i) => {            // la case du groupe suit ses membres
    const all = $$(`[data-in="${i}"]`, g);
    const box = $(`[data-group="${i}"]`, g);
    box.checked = all.length && all.every((b) => b.checked);
    box.indeterminate = !box.checked && all.some((b) => b.checked);
  });
}

async function saveChoice() {    // le choix des sites et logos vaut aussi pour les nouveaux comptes
  try {
    const res = await call("PUT", "/api/en-ligne/admin/service", { diffusion_choix: { sites: picked("sites"), logos: picked("logos") } });
    m.diffusion_choix = res.service.diffusion_choix;
  } catch (err) { say(err.message); }
}

async function send() {
  const ids = who === "tous" ? "tous" : chosenAccounts();
  const labels = $$("[data-part]").filter((x) => x.checked).map((x) => x.dataset.label);
  const n = ids === "tous" ? m.comptes.length : ids.length;
  const question = mode === "ecraser"
    ? `Remplacer ${labels.join(", ")} de ${n} compte(s) par les tiens ? Leurs autres sites et leurs logos importés partiront.`
    : `Ajouter ${labels.join(", ")} aux réglages de ${n} compte(s) ?`;
  if (!confirm(question)) return;
  try {
    const res = await call("POST", "/api/en-ligne/admin/club", { quoi: parts(), sites: picked("sites"), logos: picked("logos"), mode, comptes: ids });
    say(`Réglages du club ${res.mode === "ecraser" ? "remplacés" : "ajoutés"} chez ${res.comptes} compte(s).`, true);
  } catch (err) { say(err.message); }
}

function wire() {
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (el.dataset?.part !== undefined) { if (m) render(); return; }
    if (!el.closest?.("#club-detail")) return;
    if (el.dataset.pick) { saveChoice(); return; }
    if (el.name === "cd-mode") { mode = el.value; summary(); return; }
    if (el.name === "cd-who") { who = el.value; $(".cd-who").hidden = who === "tous"; summary(); return; }
    if (el.dataset.group !== undefined) { $$(`[data-in="${el.dataset.group}"]`).forEach((b) => { b.checked = el.checked; }); }
    summary();
  });
  document.addEventListener("click", (e) => { if (e.target.id === "cd-go") send(); });
}

(async () => {
  wire();
  try { m = await call("GET", "/api/en-ligne/admin/club"); render(); }
  catch (err) { $("#club-detail").innerHTML = `<p class="msg">${esc(err.message)}</p>`; }
})();
