"""La page d'administration (/admin) : son HTML, ses scripts et l'état du serveur qu'elle affiche. Ses adresses sont dans
enligne_admin_api.py."""

from __future__ import annotations

import os
from urllib.parse import quote

from fastapi.responses import HTMLResponse

from . import __version__, statique
from .enligne_compte import PREVIEW_LABELS
from .enligne_pages import LOGO, STYLE, esc
from .francais import spaces
from .relais import service, store


def server_state() -> dict:
    """Les comptes, les montres et la version, pour la page d'administration (la machine : relais/supervision.py)."""
    from datetime import timedelta

    with store.session() as conn:
        def count(sql: str, *args) -> int:
            return conn.execute(sql, args).fetchone()[0]
        six_months = (store.local_now() - timedelta(days=183)).isoformat(sep=" ")
        accounts = {
            "total": count("SELECT COUNT(*) FROM comptes"),
            "actifs": count("SELECT COUNT(*) FROM comptes WHERE actif = 1"),
            "coachs": count("SELECT COUNT(*) FROM comptes WHERE role = 'coach'"),
            "eleves": count("SELECT COUNT(*) FROM comptes WHERE role != 'solo' AND coach_id IS NOT NULL"),   # un coach peut l'être aussi
            "a_valider": count("SELECT COUNT(*) FROM comptes WHERE a_valider = 1"),
            "parents": count("SELECT COUNT(*) FROM accords_parentaux WHERE accepte_le IS NULL"),
            "endormis": count("SELECT COUNT(*) FROM comptes WHERE COALESCE(derniere_connexion, cree_le) < ?", six_months),
        }
        watches = {"reliees": count("SELECT COUNT(*) FROM (SELECT compte_id FROM garmin_liens UNION SELECT compte_id FROM coros_liens)"),
                   "donnees": count("SELECT COUNT(*) FROM (SELECT compte_id FROM garmin_liens WHERE donnees = 1 "
                                    "UNION SELECT compte_id FROM coros_liens)"),
                   "coros": count("SELECT COUNT(*) FROM coros_liens")}
        settings = service.get(conn)
    channel, source = service.server_channel(settings)
    return {"version": __version__, "canal": channel, "canal_choisi": source == "administration", "comptes": accounts, "montres": watches}


ADMIN_SCRIPT = """<script>
const H = { "X-Foulee": "1", "Content-Type": "application/json" };
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
// « d'Alex Moreau », « de Camille Roux » (francais.py fait de même pour les textes du serveur)
const of = (name) => `${/^(?:[aeiou]|y[^aeiouy])/.test(String(name).toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "")) ? "d'" : "de "}${esc(name)}`;
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// Les 30 jours de l'appareil sont passés (enligne_admin_code.py) : la page rechargée demande un code
window.askCode = (res) => { if (res.headers.get("X-Foulee-Code")) location.reload(); };
async function call(method, url, body) {
  const res = await fetch(url, { method, headers: H, body: body ? JSON.stringify(body) : undefined });
  window.askCode(res);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}
// Le message flotte en bas de l'écran, sans faire remonter la page ; il s'en va seul (un clic le ferme aussi).
let sayTimer = null;
function say(text, ok) {
  const m = $("#msg"); m.textContent = text; m.className = ok ? "msg toast ok" : "msg toast"; m.hidden = !text;
  clearTimeout(sayTimer); if (text) sayTimer = setTimeout(() => { m.hidden = true; }, ok ? 5000 : 10000);
}
document.addEventListener("click", (e) => { if (e.target.id === "msg") e.target.hidden = true; });
// Un mot de passe ne se montre qu'une fois : une fenêtre qui attend qu'on l'ait noté, pas un message qui s'efface.
function showOnce(who, value) {
  const d = document.createElement("dialog"); d.className = "once";
  d.innerHTML = `<h2>Nouveau mot de passe${who ? ` pour ${esc(who)}` : ""}</h2><p class="hint">Transmets-le-lui : il ne s'affichera plus. Il pourra le changer dans ses Réglages.</p>
    <p><code>${esc(value)}</code></p><div class="actions"><button type="button" data-once="copier">Copier</button><button type="button" class="primary" data-once="ok">C'est noté</button></div>`;
  d.addEventListener("click", async (e) => {
    const act = e.target.closest("button")?.dataset.once; if (!act) return;
    e.stopPropagation();
    if (act === "ok") { d.close(); d.remove(); return; }
    try { await navigator.clipboard.writeText(value); e.target.textContent = "Copié"; } catch (err) { e.target.textContent = "Copie-le à la main"; }
  });
  d.addEventListener("cancel", (e) => e.preventDefault());   // Échap ne le fait pas disparaître
  document.body.append(d); d.showModal();
}
// « Repasser élève » : qui le suivra, et qui reprend ses élèves s'il en a. Rend ce qu'il faut envoyer, ou null.
function askDemote(c) {
  const others = state.comptes.filter((x) => x.role === "coach" && x.actif && x.id !== c.id);
  const count = state.comptes.filter((x) => x.role !== "solo" && x.coach?.identifiant === c.identifiant).length;
  const options = (known) => others.map((x) => `<option value="${x.id}"${x.id === known ? " selected" : ""}>${esc(x.nom)}${x.id === known ? " (son ancien coach)" : ""}</option>`).join("");
  const d = document.createElement("dialog"); d.className = "once ask";
  d.innerHTML = `<form><h2>Repasser ${esc(c.nom)} élève</h2>
    <p class="hint">Ses séances, ses plans et ses parcours à lui ne bougent pas. Ses codes d'invitation encore ouverts ne marcheront plus.</p>
    <label>Qui le suivra ?<select name="coach"><option value="">Sans coach</option>${options(c.ancien_coach)}</select></label><p class="hint" data-his></p>
    ${count ? `<label>Qui reprend ${count > 1 ? `ses ${count} élèves` : "son élève"} ?<select name="eleves" required><option value="">Choisir…</option>${options(null)}<option value="personne">Personne pour l'instant</option></select></label><p class="hint" data-theirs></p>` : ""}
    <div class="actions"><button type="button" data-no>Annuler</button><button class="primary">Repasser élève</button></div></form>`;
  const form = d.querySelector("form"), who = esc(c.nom);
  const explain = () => {
    const next = form.coach.value;
    d.querySelector("[data-his]").textContent = !next ? "Il pourra demander un coach depuis son Accueil."
      : Number(next) === c.ancien_coach ? "Chez son ancien coach, tout revient comme avant : séances, conversation et partage." : "Il dira d'abord ce qu'il partage avec lui.";
    if (!count) return;
    const heir = form.eleves.value;
    d.querySelector("[data-theirs]").innerHTML = !heir ? "" : heir === "personne"
      ? `Ils gardent leur compte et leurs données, sans coach. Les séances proposées et les conversations avec ${who} sont effacées.`
      : `Ils gardent les séances déjà proposées. Leurs conversations avec ${who} sont effacées, et chacun redira ce qu'il partage.`;
  };
  return new Promise((done) => {
    const close = (value) => { d.close(); d.remove(); done(value); };
    form.addEventListener("change", explain);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const heir = count ? { eleves: form.eleves.value === "personne" ? null : Number(form.eleves.value) } : {};
      close({ role: "eleve", coach_id: form.coach.value ? Number(form.coach.value) : null, ...heir });
    });
    d.querySelector("[data-no]").addEventListener("click", () => close(null));
    d.addEventListener("cancel", (e) => { e.preventDefault(); close(null); });
    document.body.append(d); explain(); d.showModal();
  });
}
const days = (n) => `${n} jour${n > 1 ? "s" : ""}`;
const dateOnly = (iso) => new Date(iso.slice(0, 10) + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });
const day = (iso) => iso ? new Date(iso.replace(" ", "T")).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "jamais";
let state = null;
// Un coach peut avoir un coach, lui aussi : ses deux rôles se disent l'un après l'autre
const studentsOf = (c) => state.comptes.filter((x) => x.role !== "solo" && x.coach?.identifiant === c.identifiant);
const shortList = (names) => names.length > 3 ? `de ${names.length} élèves` : names.map(of).join(names.length === 2 ? " et " : ", ").replace(/, (?=[^,]*$)/, " et ");
function rolesOf(c) {
  const line = (role, hint) => `${role}${hint ? ` <span class="hint" data-sans-logo>${hint}</span>` : ""}`;
  const his = c.coach ? line("élève", of(c.coach.nom)) : "";
  if (c.role === "coach") { const group = studentsOf(c); return line("coach", group.length ? shortList(group.map((x) => x.nom)) : "") + (his ? `<br>${his}` : ""); }
  return c.role === "solo" ? "sans coach" : his || "élève";
}
function paintService(sv) {
  $$("[data-svc]").forEach((el) => {
    const key = el.dataset.svc;
    if (el.type === "checkbox") el.checked = Boolean(sv[key]);
    else if (el.tagName === "SELECT") el.value = String(sv[key]);
    else if (document.activeElement !== el) el.value = sv[key] ?? "";
  });
  $$("[data-part]").forEach((el) => { el.checked = sv.diffusion.includes(el.dataset.part); });
  const a = sv.annonce;
  if (document.activeElement?.closest?.("#annonce") == null) {
    $("#an-texte").value = a?.texte || ""; $("#an-lien").value = a?.lien || ""; $("#an-fin").value = a?.jusqu_au || "";
  }
  $("#an-etat").innerHTML = a ? `<span class="chip good">publiée</span> ${a.jusqu_au ? `jusqu'au ${esc(dateOnly(a.jusqu_au))}` : "sans date de fin"}` : '<span class="chip">aucune annonce</span>';
  $("#an-retirer").hidden = !a;
  $("#mt-etat").innerHTML = sv.maintenance ? '<span class="chip bad">fermé : seul l\\'administrateur entre</span>' : '<span class="chip good">ouvert à tous</span>';
  $("#days").textContent = days(sv.codes_jours);
}
function paintState(e) {
  const c = e.comptes, w = e.montres, waiting = c.a_valider + c.parents, many = (n) => (n > 1 ? "s" : "");
  $("#etat").innerHTML = [
    ["Comptes", `${c.actifs} actif${many(c.actifs)} sur ${c.total}`, `${c.coachs} coach${many(c.coachs)}, ${c.eleves} élève${many(c.eleves)}`],
    ["En attente", waiting || "personne", waiting ? [c.a_valider && `${c.a_valider} à valider`, c.parents && `${c.parents} accord${many(c.parents)} parental${c.parents > 1 ? "aux" : ""}`].filter(Boolean).join(", ") : "aucun compte à valider, aucun accord parental", waiting],
    ["Montres", `${w.reliees} reliée${many(w.reliees)}`, `${w.donnees} avec l'accord pour les données${w.coros ? `, dont ${w.coros} COROS` : ""}`],
    ["Sans connexion depuis 6 mois", c.endormis || "personne", c.endormis ? "à relancer, ou à supprimer (RGPD : ne garder que l'utile)" : "tout le monde est passé récemment"],
  ].map(([t, v, h, todo]) => `<div class="stat${todo ? " todo" : ""}"><small>${t}</small><b>${v}</b><span>${h}</span></div>`).join("");
  const badge = $('[data-count-of="comptes"]');
  badge.textContent = waiting; badge.hidden = !waiting;
  $("#version").innerHTML = `Foulée ${esc(e.version)} <span class="chip">${e.canal === "beta" ? "bêta" : "stable"}</span>`;
}
// Le code général : son lien, son QR code, où il en est. Un seul à la fois.
function paintGeneral(g) {
  const button = $("#gen-creer");
  button.textContent = g ? "Remplacer par un nouveau code" : "Créer le code général";
  if (!$("#gen-fin").value) $("#gen-fin").value = new Date(Date.now() + 30 * 864e5).toLocaleDateString("sv-SE");
  if (!g) { $("#general").innerHTML = ""; return; }
  const full = g.utilisations >= g.places;
  $("#general").innerHTML = `<div class="general"><img src="/api/en-ligne/qr/${esc(g.code)}.svg" alt="QR code du lien d'inscription" width="168" height="168">
    <div><p><code>${esc(g.code)}</code> ${g.ouvert ? '<span class="chip good">ouvert</span>' : `<span class="chip bad">${full ? "complet" : "terminé"}</span>`}</p>
    <p><b>${g.utilisations}</b> inscrit${g.utilisations > 1 ? "s" : ""} sur ${g.places} places, jusqu'au ${esc(new Date(g.expire_le.slice(0, 10) + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }))}</p>
    <div class="actions"><button class="small" data-copy="${esc(g.lien)}">Copier le lien</button>
    <a class="small btn" href="/api/en-ligne/qr/${esc(g.code)}.svg" download="foulee-inscription.svg">Télécharger le QR code</a>
    <button class="small danger" data-stop="${esc(g.code)}">Arrêter ce code</button></div></div></div>`;
}
async function load() {
  state = await call("GET", "/api/en-ligne/admin");
  paintService(state.service);
  paintState(state.etat);
  const coachs = state.comptes.filter((c) => c.role === "coach");
  $("#coach").innerHTML = coachs.map((c) => `<option value="${c.id}">${esc(c.nom)} (${esc(c.identifiant)})</option>`).join("");
  $("#codes").innerHTML = state.codes.length ? state.codes.map((c) => `<tr><td><code>${esc(c.code)}</code></td>
    <td>${c.role === "coach" ? '<span class="chip warn">coach</span>' : c.role === "solo" ? "coureur, choisira son coach" : `élève ${of(c.coach || "?")}`}</td>
    <td data-l="Jusqu'au">${esc(dateOnly(c.expire_le))}</td><td><div class="actions"><button class="small" data-copy="${esc(c.lien)}">Copier le lien</button>
    <button class="small danger" data-drop="${esc(c.code)}">Annuler</button></div></td></tr>`).join("")
    : `<tr><td colspan="4" class="hint">Aucun code en attente.</td></tr>`;
  paintGeneral(state.code_general);
  $("#comptes").innerHTML = state.comptes.map((c) => `<tr id="compte-${c.id}"><td><b data-sans-logo>${esc(c.nom)}</b><br><span class="hint">${esc(c.identifiant)}</span></td>
    <td>${c.admin ? '<span class="chip warn">admin</span> ' : ""}${rolesOf(c)}</td>
    <td>${c.actif ? '<span class="chip good">actif</span>' : c.efface_le ? `<span class="chip warn" title="Supprimé par son membre, qui peut encore le garder en se reconnectant">s'efface le ${esc(dateOnly(c.efface_le))}</span>` : c.a_valider ? '<span class="chip warn">à valider</span>' : c.parent_en_attente ? '<span class="chip warn">accord parental attendu</span>' : '<span class="chip bad">bloqué</span>'}${c.a_valider && c.parent_en_attente ? '<br><span class="chip warn">accord parental attendu</span>' : ""}</td>
    <td${c.garmin || c.coros ? "" : ' class="none"'}>${c.garmin ? `<span class="chip good">montre reliée</span>${c.donnees ? ' <span class="chip good">données reçues</span>' : ""}` : ""}${c.coros ? ` <span class="chip good">COROS reliée</span>` : ""}${c.garmin || c.coros ? "" : '<span class="hint">—</span>'}</td>
    <td>${c.admin ? '<span class="chip good">bêta</span><br><span class="hint">toujours</span>' : c.testeur ? '<span class="chip good">bêta</span>' : '<span class="hint">stable</span>'}</td>
    <td class="hint" data-l="Dernière connexion">${esc(day(c.derniere_connexion))}</td>
    <td><div class="actions">${c.moi ? '<span class="hint">toi</span>' : `
      ${c.a_valider ? `<button class="small" data-validate="${c.id}">Valider</button>` : `<button class="small" data-active="${c.id}" data-value="${c.actif ? 0 : 1}">${c.actif ? "Bloquer" : "Rouvrir"}</button>`}
      ${c.efface_le ? "" : c.role !== "coach" ? `<button class="small" data-role="${c.id}" data-value="coach">Passer coach</button>` : c.admin ? "" : `<button class="small" data-demote="${c.id}">Repasser élève</button>`}
      <button class="small" data-tester="${c.id}" data-value="${c.testeur ? 0 : 1}">${c.testeur ? "Repasser en stable" : "Passer en bêta"}</button>
      <button class="small" data-password="${c.id}">Nouveau mot de passe</button>
      <button class="small danger" data-delete="${c.id}" data-name="${esc(c.nom)}">Supprimer</button>`}</div></td></tr>`).join("");
  paintOrg(state.comptes);
  paintCommandAccounts(state.comptes);
}
// L'organigramme : chaque coach et ses élèves ; les coureurs sans coach à part. Un coach qui a un coach y est deux fois : en tête
// de son groupe, et parmi les élèves de son coach
function paintOrg(list) {
  const coachs = list.filter((c) => c.role === "coach");
  const kids = new Map(coachs.map((c) => [c.identifiant, []]));
  const alone = [];
  list.forEach((c) => {
    if (c.role !== "solo" && kids.has(c.coach?.identifiant)) kids.get(c.coach.identifiant).push(c);
    else if (c.role !== "coach") alone.push(c);
  });
  const status = (c) => c.actif ? ["on", "actif"] : c.efface_le ? ["wait", `s'efface le ${dateOnly(c.efface_le)}`] : (c.a_valider || c.parent_en_attente) ? ["wait", c.a_valider ? "à valider" : "accord parental attendu"] : ["off", "bloqué"];
  const node = (c, kind) => {
    const [cls, label] = status(c);
    const also = c.role !== "coach" || !c.coach ? "" : kind === "kid" ? "et coach" : `et élève ${of(c.coach.nom)}`;
    const tags = [c.admin ? '<span class="chip warn">admin</span>' : "", c.testeur || c.admin ? '<span class="chip good">bêta</span>' : "",
      c.garmin ? `<span class="chip good" title="${c.donnees ? "montre reliée, données reçues" : "montre reliée"}">montre</span>` : "",
      c.coros ? `<span class="chip good" title="montre COROS reliée">COROS</span>` : ""].join("");
    return `<button type="button" class="node ${kind}${kind === "kid" && c.role === "coach" ? " twice" : ""} ${cls}" data-goto="${c.id}" title="${esc(label)} · dernière connexion : ${esc(day(c.derniere_connexion))}">
      <i class="dot"></i><span><b data-sans-logo>${esc(c.nom)}</b><small>${esc(c.identifiant)}${c.moi ? " · toi" : ""}</small>${also ? `<small class="also" data-sans-logo>${also}</small>` : ""}${tags ? `<em>${tags}</em>` : ""}</span></button>`;
  };
  const column = (head, members, empty) => `<div class="org-col">${head}
    ${members.length ? `<div class="org-kids">${members.map((k) => node(k, "kid")).join("")}</div>` : `<p class="hint org-empty">${empty}</p>`}</div>`;
  const cols = coachs.map((c) => column(node(c, "coach"), kids.get(c.identifiant), "Aucun élève pour l'instant."));
  if (alone.length) cols.push(column('<div class="node group"><span><b>Sans coach</b><small>coureurs qui n\\'ont pas encore choisi</small></span></div>', alone, ""));
  const students = list.filter((c) => c.role !== "solo" && c.coach).length;
  $("#org").innerHTML = `<div class="org-tree"><div class="org-root"><b>Foulée</b><small>${coachs.length} coach${coachs.length > 1 ? "s" : ""} · ${students} élève${students > 1 ? "s" : ""}${alone.length ? ` · ${alone.length} sans coach` : ""}</small></div>
    <div class="org-cols ${cols.length === 1 ? "single" : ""}">${cols.join("")}</div></div>`;
}
function showTab(name) {
  $$("[data-tab]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === name)));
  $$("[data-pane]").forEach((p) => { p.hidden = p.dataset.pane !== name; });
  try { localStorage.setItem("foulee-admin-comptes", name); } catch (e) { /* navigation privée */ }
}
// Les commandes du serveur : IDENTIFIANT remplacé par le compte choisi
function paintCommandAccounts(list) {
  const select = $("#cmd-compte"); if (!select) return;
  const kept = select.value;
  select.innerHTML = '<option value="">IDENTIFIANT (choisis un compte)</option>' + list.map((c) => `<option value="${esc(c.identifiant)}">${esc(c.nom)} (${esc(c.identifiant)})</option>`).join("");
  select.value = kept; paintCommands();
}
function paintCommands() {
  const who = $("#cmd-compte")?.value || "IDENTIFIANT";
  $$("[data-cmd]").forEach((el) => { el.textContent = el.dataset.cmd.replaceAll("IDENTIFIANT", who); });
}
async function saveService(change, done) {
  try {
    const res = await call("PUT", "/api/en-ligne/admin/service", change);
    state.service = res.service; paintService(res.service); say(done || "Enregistré.", true);
  } catch (err) { say(err.message); paintService(state.service); }
}
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.dataset.part) {
    const parts = $$("[data-part]").filter((x) => x.checked).map((x) => x.dataset.part);
    saveService({ diffusion: parts }, "Enregistré : les nouveaux comptes recevront ces réglages du club.");
    return;
  }
  const key = el.dataset.svc;
  if (!key || el.dataset.manual) return;
  if (key === "maintenance" && el.checked && !confirm("Fermer Foulée en ligne à tous sauf toi ? La réception des données Garmin continue.")) { el.checked = false; return; }
  if (key === "cle_garmin" && !el.checked && !confirm("Retirer la clé API Garmin personnelle ? Les clés enregistrées sont effacées des espaces à leur prochaine visite.")) { el.checked = true; return; }
  const value = el.type === "checkbox" ? el.checked : el.tagName === "SELECT" ? (el.dataset.text ? el.value : Number(el.value)) : el.value;
  saveService({ [key]: value });
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.tab) { showTab(b.dataset.tab); return; }
  if (b.dataset.goto) {
    showTab("liste");
    const row = document.getElementById(`compte-${b.dataset.goto}`);
    if (row) { row.scrollIntoView({ block: "center", behavior: "smooth" }); row.classList.remove("flash"); void row.offsetWidth; row.classList.add("flash"); }
    return;
  }
  if (b.dataset.copyCmd !== undefined) {
    const text = b.closest(".cmd").querySelector("[data-cmd]").textContent;
    try { await navigator.clipboard.writeText(text); say("Commande copiée : colle-la dans ta session SSH.", true); }
    catch (err) { say("Copie impossible : sélectionne la commande à la main."); }
    return;
  }
  try {
    if (b.id === "an-publier") {
      await saveService({ annonce: { texte: $("#an-texte").value, lien: $("#an-lien").value, jusqu_au: $("#an-fin").value || null } },
        "Annonce publiée : elle s'affiche en haut de l'Accueil de chacun (qui peut la fermer).");
      return;
    } else if (b.id === "an-retirer") { await saveService({ annonce: null }, "Annonce retirée."); return; }
    else if (b.id === "mt-message") { await saveService({ message_maintenance: $("#mt-texte").value }, "Message enregistré."); return; }
    else if (b.id === "gen-creer") {
      if (state.code_general?.ouvert && !confirm("Remplacer le code général ? L'ancien lien et son QR code ne marcheront plus.")) return;
      await call("POST", "/api/en-ligne/admin/code-general", { places: Number($("#gen-places").value), jusqu_au: $("#gen-fin").value });
      await load(); say("Le code général est prêt : copie le lien, ou télécharge le QR code.", true);
    }
    else if (b.dataset.stop) {
      if (!confirm("Arrêter le code général ? Le lien et le QR code ne marcheront plus. Les comptes déjà créés restent.")) return;
      await call("DELETE", `/api/en-ligne/admin/codes/${encodeURIComponent(b.dataset.stop)}`); await load(); say("Code général arrêté.", true);
    }
    else if (b.id === "new-code") {
      const role = $("#kind").value;
      const res = await call("POST", "/api/en-ligne/admin/codes", { role, coach_id: role === "eleve" ? Number($("#coach").value) : null });
      say(`Code ${res.code} créé : valable ${days(state.service.codes_jours)}, une seule fois. Lien d'inscription : ${res.lien}`, true);
    } else if (b.dataset.copy) { await navigator.clipboard.writeText(b.dataset.copy); say("Lien copié.", true); return; }
    else if (b.dataset.drop) { await call("DELETE", `/api/en-ligne/admin/codes/${b.dataset.drop}`); say("Code annulé.", true); }
    else if (b.dataset.validate) { const r = await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.validate}`, { valider: true }); say(r.ouvert ? "Compte validé et ouvert." : "Compte validé : il s'ouvrira avec l'accord de son parent.", true); }
    else if (b.dataset.active) {
      const found = state.comptes.find((c) => String(c.id) === b.dataset.active), who = found?.nom || "ce compte";
      if (found?.efface_le && !confirm(`Garder le compte de ${who} ? Il l'a supprimé lui-même : ne le rouvre que s'il te le demande.`)) return;
      if (b.dataset.value === "0" && !confirm(`Bloquer ${who} ? Ses sessions se ferment et il ne peut plus entrer. Ses données restent ; « Rouvrir » le remet comme avant.`)) return;
      await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.active}`, { actif: b.dataset.value === "1" }); say(b.dataset.value === "1" ? "Compte rouvert." : "Compte bloqué.", true);
    }
    else if (b.dataset.tester) { await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.tester}`, { testeur: b.dataset.value === "1" }); say(b.dataset.value === "1" ? "En bêta : il voit les nouveautés en test (il peut changer d\\'avis dans ses Réglages)." : "En stable : il ne voit plus les nouveautés en test.", true); }
    else if (b.dataset.demote) {
      const c = state.comptes.find((x) => String(x.id) === b.dataset.demote), wanted = await askDemote(c);
      if (!wanted) return;
      await call("PUT", `/api/en-ligne/admin/comptes/${c.id}`, wanted); say(`${c.nom} est de nouveau un compte d'élève.`, true);
    }
    else if (b.dataset.role) { if (!confirm("En faire un compte coach ? Il quitte son groupe ; il pourra reprendre un coach, dans ses Réglages. Une erreur ? « Repasser élève » le remet comme avant, pendant une semaine.")) return; await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.role}`, { role: "coach" }); say("C'est un compte coach.", true); }
    else if (b.dataset.password) { if (!confirm("Lui donner un nouveau mot de passe ? Ses sessions se ferment.")) return; const r = await call("POST", `/api/en-ligne/admin/comptes/${b.dataset.password}/mot-de-passe`);
      showOnce(state.comptes.find((c) => String(c.id) === b.dataset.password)?.nom || "", r.mot_de_passe); }
    else if (b.dataset.delete) { if (!confirm(`Supprimer le compte de ${b.dataset.name} et tout ce qu'il contient ? C'est définitif.`)) return; await call("DELETE", `/api/en-ligne/admin/comptes/${b.dataset.delete}`); say("Compte supprimé.", true); }
    else return;
    await load();
  } catch (err) { say(err.message); }
});
$("#kind").addEventListener("change", () => { $("#coach-field").hidden = $("#kind").value !== "eleve"; });
$("#cmd-compte")?.addEventListener("change", paintCommands);
// Chercher une commande : ce qu'elle fait, ou ce qu'elle contient. Vide, chaque groupe redevient comme avant.
const plain = (t) => t.toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "");
$("#cmd-chercher").addEventListener("input", (e) => {
  const words = plain(e.target.value).split(/\\s+/).filter(Boolean), groups = $$(".term details");
  if (words.length && !groups[0].dataset.was) groups.forEach((g) => { g.dataset.was = g.open ? "1" : "0"; });
  groups.forEach((g) => {
    const cmds = [...g.querySelectorAll(".cmd")];
    cmds.forEach((c) => { const text = plain([...c.querySelectorAll("code, p")].map((x) => x.textContent).join(" ")); c.hidden = !words.every((w) => text.includes(w)); });
    g.hidden = cmds.every((c) => c.hidden);
    if (words.length) g.open = !g.hidden; else if (g.dataset.was) { g.open = g.dataset.was === "1"; delete g.dataset.was; }
  });
  $("#cmd-rien").hidden = groups.some((g) => !g.hidden);
});
try { showTab(localStorage.getItem("foulee-admin-comptes") === "org" ? "org" : "liste"); } catch (e) { showTab("liste"); }
load().catch((err) => say(err.message));
// « Revenir en haut » : le même bouton rond que dans l'appli, dès qu'on a bien descendu
(() => {
  const up = document.createElement("button");
  up.type = "button"; up.className = "to-top"; up.hidden = true;
  up.title = "Revenir en haut de la page"; up.setAttribute("aria-label", "Revenir en haut de la page");
  up.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg>';
  up.addEventListener("click", () => window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }));
  document.body.append(up);
  let ticking = false;
  window.addEventListener("scroll", () => {
    if (ticking) return; ticking = true;
    requestAnimationFrame(() => { ticking = false; up.hidden = window.scrollY < 700; });
  }, { passive: true });
})();
</script>"""

ADMIN_STYLE = """<style>
.stats { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }
@media (min-width: 1240px) { .stats { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
.stat { display: grid; gap: 2px; align-content: start; padding: 14px 16px; border: 1px solid var(--hair); border-radius: 12px; background: var(--surface); }
.stat small { color: var(--muted); font-size: 13.5px; } .stat b { font-size: 20px; font-weight: 600; } .stat span { color: var(--ink-2); font-size: 13.5px; }
.stat.todo { border-color: color-mix(in srgb, var(--warn) 60%, var(--hair)); }
.sw { display: flex; gap: 12px; align-items: flex-start; padding: 10px 0; border-top: 1px solid var(--hair); margin: 0; color: var(--ink); }
.sw:first-of-type { border-top: 0; }
.sw input[type=checkbox] { margin-top: 4px; width: 18px; height: 18px; accent-color: var(--good); flex: none; }
.sw b { display: block; font-weight: 600; } .sw span { color: var(--muted); font-size: 13.5px; }
.sw select { width: auto; margin: 0 0 0 auto; padding: 6px 10px; flex: none; }
.parts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 330px), 1fr)); gap: 0 28px; margin-top: 6px; }
textarea { width: 100%; margin-top: 6px; padding: 11px 12px; border-radius: 10px; border: 1px solid var(--hair);
  background: var(--surface-2); color: var(--ink); font: inherit; resize: vertical; min-height: 70px; }
input[type=date], input[type=url], input[type=number] { width: 100%; margin-top: 6px; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--hair);
  background: var(--surface-2); color: var(--ink); font: inherit; color-scheme: dark; }
.inline { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.inline button { margin-top: 12px; }
.general { display: flex; gap: 18px; flex-wrap: wrap; align-items: center; margin: 12px 0; }
.general img { border: 1px solid var(--hair); border-radius: 12px; background: #fff; } .general p { margin: 0 0 8px; }
.general > div { flex: 1 1 260px; } .general code { font-size: 20px; }
h2 .hint { font-weight: 400; font-size: 13px; margin-left: 6px; }
.tabs-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.tabs-head h2 { margin: 0; }
.seg { display: inline-flex; border: 1px solid var(--hair); border-radius: 10px; overflow: hidden; }
.seg button { width: auto; margin: 0; border: 0; border-radius: 0; padding: 7px 14px; background: transparent; color: var(--ink-2); font-size: 14px; }
.seg button[aria-pressed="true"] { background: var(--surface-2); color: var(--ink); font-weight: 600; }
tr.flash td { animation: flash 1.6s ease-out; }
@keyframes flash { from { background: rgba(31, 174, 123, .22); } to { background: transparent; } }
/* organigramme */
.org { overflow-x: auto; padding: 4px 2px 12px; }
.org-tree { display: flex; flex-direction: column; align-items: center; min-width: max-content; margin: 0 auto; }
.org-root { position: relative; display: grid; justify-items: center; gap: 2px; padding: 10px 18px; border-radius: 12px;
  background: var(--red); color: #fff; }
.org-root small { color: rgba(255, 255, 255, .85); font-size: 12.5px; }
.org-root::after { content: ""; position: absolute; left: 50%; bottom: -22px; height: 22px; border-left: 2px solid var(--hair); }
.org-cols { display: flex; gap: 22px; align-items: flex-start; }
.org-col { position: relative; padding-top: 44px; min-width: 200px; max-width: 260px; }
.org-col::before { content: ""; position: absolute; top: 22px; left: -11px; right: -11px; border-top: 2px solid var(--hair); }
.org-col:first-child::before { left: 50%; } .org-col:last-child::before { right: 50%; }
.org-cols.single .org-col::before { display: none; }
.org-col::after { content: ""; position: absolute; top: 22px; left: 50%; height: 22px; border-left: 2px solid var(--hair); }
.org-cols.single .org-col::after { top: 0; height: 44px; }
.node { display: flex; gap: 9px; align-items: flex-start; justify-content: flex-start; width: 100%; margin: 0; padding: 9px 11px; text-align: left; border-radius: 11px;
  border: 1px solid var(--hair); background: var(--surface-2); color: var(--ink); font-size: 14px; cursor: pointer; }
.node:hover { border-color: #3a4743; }
.node span { display: grid; gap: 1px; min-width: 0; } .node b { font-weight: 600; overflow-wrap: anywhere; }
.node small { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; } .node em { font-style: normal; display: flex; gap: 4px; flex-wrap: wrap; margin-top: 3px; }
.node .chip { font-size: 11px; padding: 0 6px; }
.node.coach { border-color: #3a4743; background: var(--surface); box-shadow: inset 3px 0 0 var(--good); }
.node.group { border-style: dashed; cursor: default; background: transparent; justify-content: center; text-align: center; }
.node small.also { color: var(--ink-2); }
.node.twice { border-style: dashed; }
.node .dot { width: 9px; height: 9px; border-radius: 50%; margin-top: 5px; flex: none; background: var(--good); }
.node.wait .dot { background: var(--warn); } .node.off .dot { background: var(--bad); } .node.off b { color: var(--muted); }
.org-kids { display: flex; flex-direction: column; gap: 8px; margin-left: 20px; padding: 8px 0 0 18px; }
.org-kids .node { position: relative; }
.org-kids .node::before { content: ""; position: absolute; left: -19px; top: -9px; height: calc(50% + 9px); width: 15px;
  border-left: 2px solid var(--hair); border-bottom: 2px solid var(--hair); border-bottom-left-radius: 7px; }
.org-kids .node:not(:last-child)::after { content: ""; position: absolute; left: -19px; top: 50%; bottom: -9px; border-left: 2px solid var(--hair); }
.org-empty { margin: 8px 0 0 20px; font-size: 13px; }
.org-legend { display: flex; gap: 14px; flex-wrap: wrap; color: var(--muted); font-size: 13px; margin-top: 6px; }
.org-legend i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; background: var(--good); }
.org-legend i.wait { background: var(--warn); } .org-legend i.off { background: var(--bad); }
@media (max-width: 700px) {  /* au téléphone : les coachs l'un sous l'autre, reliés à gauche */
  .org-tree { align-items: stretch; min-width: 0; }
  .org-root { justify-self: start; align-self: flex-start; justify-items: start; }
  .org-root::after { left: 13px; bottom: -14px; height: 14px; }
  .org-cols { flex-direction: column; gap: 14px; padding: 14px 0 0 18px; margin-left: 14px; }
  .org-col { padding-top: 0; max-width: none; min-width: 0; }
  .org-col::before, .org-col:first-child::before, .org-col:last-child::before, .org-cols.single .org-col::before {
    display: block; left: -19px; right: auto; top: -15px; height: 37px; width: 15px; border-top: 0;
    border-left: 2px solid var(--hair); border-bottom: 2px solid var(--hair); border-bottom-left-radius: 7px; }
  .org-col::after, .org-cols.single .org-col::after { left: -19px; top: 22px; bottom: -14px; height: auto; }
  .org-col:last-child::after { display: none; }
}
/* les retours des membres */
.adm-count { margin-left: auto; min-width: 20px; padding: 0 6px; border-radius: 99px; background: var(--red); color: #fff; font-size: 12px; line-height: 20px; text-align: center; }
.adm-count[hidden] { display: none; } .adm-count[data-level="bad"] { background: var(--bad); } .adm-count[data-level="warn"] { background: var(--warn); color: #15201b; }
.rt-item header { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; } .rt-item h2 { margin: 0; font-size: 18px; overflow-wrap: anywhere; }
.rt-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.rt-shots { display: flex; flex-wrap: wrap; gap: 10px; margin: 0 0 12px; } .rt-shots img { display: block; height: 130px; max-width: 240px; object-fit: cover; border-radius: 10px; border: 1px solid var(--hair); }
.rt-item pre { margin: 6px 0 0; padding: 10px 12px; border-radius: 10px; background: var(--surface-2); color: var(--ink-2); font-size: 13px; white-space: pre-wrap; }
.rt-item details { margin-bottom: 12px; } .rt-item summary { cursor: pointer; color: var(--ink-2); font-size: 14px; }
.rt-actions { align-items: center; margin-top: 10px; } .rt-space { flex: 1; } .rt-send { font-weight: 600; }
/* un mot de passe montré une seule fois */
dialog.once { width: min(440px, calc(100vw - 32px)); padding: 22px; border: 1px solid var(--hair); border-radius: 14px; background: var(--surface); color: var(--ink); }
dialog.once::backdrop { background: rgba(0, 0, 0, .55); }
dialog.once h2 { margin: 0 0 6px; } dialog.once code { display: block; padding: 12px; border-radius: 10px; background: var(--surface-2); font-size: 20px; text-align: center; overflow-wrap: anywhere; }
dialog.ask select { width: 100%; margin-top: 6px; } dialog.ask label { display: block; margin-top: 14px; } dialog.ask .actions { margin-top: 18px; }
dialog.once .actions { justify-content: flex-end; } dialog.once .actions button { width: auto; margin: 0; }
/* sans la place d'un tableau : un compte (ou un code) l'un sous l'autre, ses boutons dessous */
@media (max-width: 1240px) {
  #carte-comptes table, #carte-comptes tbody { display: block; }
  #carte-comptes thead { display: none; }
  #carte-comptes tr { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px; padding: 14px 0; border-top: 1px solid var(--hair); }
  #carte-comptes td { padding: 0; border: 0; }
  #carte-comptes td:first-child { flex: 1 1 240px; } #carte-comptes td:last-child { flex: 1 1 100%; }
  #carte-comptes td.none { display: none; }
  #carte-comptes td br { display: none; } #carte-comptes td:first-child br { display: inline; }
  #carte-comptes td[data-l]::before { content: attr(data-l) " : "; color: var(--muted); }
}
@media (max-width: 760px) {
  #carte-codes table, #carte-codes tbody { display: block; }
  #carte-codes thead { display: none; }
  #carte-codes tr { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding: 14px 0; border-top: 1px solid var(--hair); }
  #carte-codes td { padding: 0; border: 0; }
  #carte-comptes td:first-child, #carte-codes td:last-child { flex: 1 1 100%; }
  #carte-codes td[data-l]::before { content: attr(data-l) " : "; color: var(--muted); }
}
/* commandes du serveur */
.term { background: #0b0f0e; border: 1px solid var(--hair); border-radius: 12px; padding: 4px 0; margin-top: 10px;
  font-family: ui-monospace, "Cascadia Mono", Consolas, "SF Mono", monospace; }
.term details { border-top: 1px solid #1c2422; } .term details:first-child { border-top: 0; }
.term summary { cursor: pointer; padding: 10px 14px; color: var(--ink); font-family: inherit; font-weight: 600; font-size: 14px; }
.term summary span { color: var(--muted); font-weight: 400; margin-left: 8px; font-size: 12.5px; }
.cmds { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 560px), 1fr)); gap: 0 24px; }
.cmd { display: flex; flex-wrap: wrap; align-items: center; align-content: start; gap: 5px 10px; padding: 10px 14px 12px; border-top: 1px dashed #1c2422; }
.cmd code { color: #7fe3b4; font-size: 13.5px; overflow-wrap: anywhere; } .cmd code::before { content: "$ "; color: var(--muted); }
.cmd button { width: auto; margin: 0; padding: 4px 10px; font-size: 12.5px; }
.cmd p { flex: 1 1 100%; max-width: none; margin: 0; color: var(--ink-2); font-family: system-ui, sans-serif; font-size: 13px; }
.cmd p b { color: var(--ink); font-weight: 600; }
.cmd-for { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.cmd-for select { width: auto; margin: 0; } .cmd-for input { flex: 1 1 260px; max-width: 460px; margin: 0; }
.to-top { position: fixed; right: 22px; bottom: 22px; z-index: 40; display: grid; place-items: center; width: 44px; height: 44px;
  margin: 0; padding: 0; border-radius: 50%; border: 0; background: #e8efec; color: #111615; box-shadow: 0 6px 18px rgba(0, 0, 0, .35); cursor: pointer; }
.to-top svg { width: 20px; height: 20px; }
.to-top:hover { opacity: .9; }
.to-top[hidden] { display: none; }
@media (max-width: 640px) { .to-top { right: 14px; bottom: 14px; width: 40px; height: 40px; } }
</style>"""


def _switch(key: str, title: str, hint: str) -> str:
    return f"""<label class="sw"><input type="checkbox" data-svc="{key}"><div><b>{title}</b><span>{hint}</span></div></label>"""


def _select(key: str, title: str, hint: str, options: list[tuple[int | str, str]]) -> str:
    choices = "".join(f'<option value="{v}">{esc(label)}</option>' for v, label in options)
    text = ' data-text="1"' if any(isinstance(v, str) for v, _ in options) else ""
    return f"""<label class="sw"><div><b>{title}</b><span>{hint}</span></div><select data-svc="{key}"{text}>{choices}</select></label>"""


def _journal_card() -> str:
    """Ce qui se passe dans Foulée (relais/journal.py) ; les lignes viennent de static/js/admin-journal.js."""
    def choices(key: str, items: tuple, label: str) -> str:
        return (f'<div class="seg" role="group" aria-label="{label}">' + "".join(
            f'<button type="button" data-jr="{key}" data-valeur="{value}" aria-pressed="{"false" if value else "true"}">{esc(text)}</button>'
            for value, text in items) + "</div>")

    kinds = choices("genre", (("", "Tout"), ("utilisateur", "Membres"), ("admin", "Admin"), ("connexion", "Connexions"),
                              ("service", "Montres et services"), ("systeme", "Système")), "Quoi montrer")
    levels = choices("niveau", (("", "Tous"), ("alerte", "Alertes et erreurs")), "Niveau")
    return f"""<div class="card" id="carte-journal"><div class="jr-f">{kinds}{levels}
<input type="text" id="jr-chercher" autocomplete="off" placeholder="Chercher : un nom, un mot…" aria-label="Chercher dans le journal"></div>
<p class="hint" id="jr-etat" role="status">lecture…</p><div id="jr-lignes"></div>
<button type="button" id="jr-plus" hidden>Voir plus ancien</button></div>"""


def _commands_card() -> str:
    """Les commandes usuelles du serveur, expliquées et à copier (relais/commandes.py). Rien ne s'exécute d'ici."""
    from .relais import commandes

    groups = "".join(f"""<details{' open' if i == 0 else ''}><summary>{esc(g['titre'])}<span>{esc(g['aide'])}</span></summary>
<div class="cmds">{''.join(f'<div class="cmd"><code data-cmd="{esc(c["commande"])}">{esc(c["commande"])}</code><button type="button" data-copy-cmd>Copier</button><p><b>{esc(c["titre"])}.</b>{(" " + esc(c["aide"])) if c["aide"] else ""}</p></div>' for c in g['commandes'])}</div></details>"""
                     for i, g in enumerate(commandes.groups()))
    return f"""<div class="card" id="carte-commandes"><h2>Commandes du serveur</h2>
<p class="hint">Les commandes usuelles de la VM du relais, à taper dans une session SSH (ou la console de la VM chez
Oracle Cloud). La page ne les exécute pas : un terminal dans le navigateur donnerait la main sur le serveur à quiconque
volerait ta session. « Copier », puis colle dans ta session (clic droit, ou Ctrl+Maj+V).</p>
<div class="cmd-for"><input type="text" id="cmd-chercher" autocomplete="off" placeholder="Chercher : sauvegarde, journal, mot de passe…" aria-label="Chercher une commande">
<label for="cmd-compte" class="hint" style="margin:0">Pour le compte :</label><select id="cmd-compte"></select></div>
<div class="term">{groups}</div><p class="hint" id="cmd-rien" hidden>Aucune commande ne dit ça.</p></div>"""


# Les rubriques de l'administration, dans l'ordre de la colonne : (clé, titre, icône). Une seule rubrique à la fois,
# comme les Réglages de Foulée : la page reste lisible quand on y ajoute des réglages.
ADMIN_SECTIONS = (
    ("serveur", "Serveur", '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>'),
    ("retours", "Retours", '<path d="M4.5 5.5h15a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H12l-4.5 3.8v-3.8h-3a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1z"/><path d="M12 8.5v3M12 14h.01"/>'),
    ("inscriptions", "Inscriptions", '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>'),
    ("club", "Club", '<path d="M4 22V4a1 1 0 0 1 1-1h12l-2 4 2 4H5"/>'),
    ("fonctions", "Fonctions", '<rect x="2" y="5" width="20" height="14" rx="7"/><circle cx="15" cy="12" r="3"/>'),
    ("beta", "Bêta et version", '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3"/><path d="M7 15h10"/>'),
    ("maintenance", "Maintenance", '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.2L3 17.8V21h3.2l6.3-6.3a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>'),
    ("sauvegardes", "Sauvegardes", '<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9M10 13h4"/>'),
    ("securite", "Sécurité", '<path d="M12 3l7 3v5c0 4.6-2.9 8-7 10-4.1-2-7-5.4-7-10V6z"/><path d="M9 12l2.2 2.2L15.2 10"/>'),
    ("comptes", "Comptes", '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>'),
    ("commandes", "Commandes", '<path d="M4 17l6-5-6-5M12 19h8"/>'),
    ("journal", "Journal", '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>'),
)


def _icon(path: str) -> str:
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{path}</svg>')


def _section(key: str, title: str, desc: str, aside: str = "") -> str:
    """Ouvre une rubrique (fermée par </section>) ; le script n'en montre qu'une à la fois. ``aside`` se place à droite du titre."""
    return (f'<section class="adm-sec" id="sec-{key}" data-sec="{key}" aria-labelledby="titre-{key}">'
            f'<header class="adm-head"><div><h1 id="titre-{key}">{esc(title)}</h1><p class="hint">{esc(desc)}</p></div>{aside}</header>')


# Passe d'une rubrique à l'autre : l'adresse garde la rubrique (#/comptes), les anciens liens (#sauvegardes,
# #carte-comptes…) mènent à la rubrique qui contient la carte, et la page rouvre la dernière rubrique vue.
ADMIN_NAV_SCRIPT = """<script>
(() => {
  const secs = [...document.querySelectorAll(".adm-sec")];
  const items = [...document.querySelectorAll(".adm-rail .nav-item[data-go]")];
  const rail = document.querySelector(".adm-rail"), toggle = document.getElementById("adm-menu");
  const fromHash = () => {
    const h = decodeURIComponent(location.hash.replace(/^#\\/?/, ""));
    if (!h) return null;
    if (secs.some((s) => s.dataset.sec === h)) return h;
    const el = document.getElementById(h);
    return el?.closest(".adm-sec")?.dataset.sec || null;
  };
  const show = (key, push) => {
    if (!secs.some((s) => s.dataset.sec === key)) key = secs[0].dataset.sec;
    secs.forEach((s) => { s.hidden = s.dataset.sec !== key; });
    items.forEach((a) => { if (a.dataset.go === key) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    const title = items.find((a) => a.dataset.go === key)?.querySelector("span").textContent.trim();
    if (title) document.title = `${title} · Administration · Foulée`;
    if (push && location.hash !== `#/${key}`) history.pushState(null, "", `#/${key}`);
    try { localStorage.setItem("foulee-admin-rubrique", key); } catch (e) {}
    rail.classList.remove("open"); toggle?.setAttribute("aria-expanded", "false");
    window.scrollTo(0, 0);
  };
  let first = fromHash();
  if (!first) { try { first = localStorage.getItem("foulee-admin-rubrique"); } catch (e) {} }
  show(first, false);
  items.forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); show(a.dataset.go, true); }));
  window.addEventListener("popstate", () => show(fromHash(), false));
  window.addEventListener("hashchange", () => { const k = fromHash(); if (k) show(k, false); });
  toggle?.addEventListener("click", () => { const open = rail.classList.toggle("open"); toggle.setAttribute("aria-expanded", String(open)); });
  document.addEventListener("click", (e) => { if (rail.classList.contains("open") && !rail.contains(e.target) && !toggle.contains(e.target)) { rail.classList.remove("open"); toggle.setAttribute("aria-expanded", "false"); } });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && rail.classList.contains("open")) { rail.classList.remove("open"); toggle?.setAttribute("aria-expanded", "false"); } });
})();
</script>"""

# Le thème de Foulée (même adresse, même navigateur) : clair, sombre ou automatique (bouton ◐), et le style choisi
# dans Réglages → Apparence, dont static/js/apparence.js garde les jetons calculés dans le navigateur.
ADMIN_THEME_SCRIPT = """<script>
(() => {
  const root = document.documentElement;
  const paint = () => {
    let choice = null, cache = null;
    try { choice = localStorage.getItem("foulee-theme"); cache = JSON.parse(localStorage.getItem("foulee-apparence-jetons") || "null"); } catch (e) {}
    const dark = choice === "light" ? false : choice === "dark" ? true : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "dark" : "light";
    const set = cache && cache[dark ? "dark" : "light"];
    for (const k of ["--page", "--surface", "--surface-2", "--ink", "--ink-2", "--muted", "--hair", "--base", "--red"]) root.style.removeProperty(k);
    if (set) { for (const k in set) root.style.setProperty(k, set[k]); if (set["--gr-red"]) root.style.setProperty("--red", set["--gr-red"]); }
  };
  paint();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paint);
  addEventListener("storage", paint);
})();
</script>"""


# À droite du titre « Serveur » : l'heure de la dernière lecture, et de quoi s'arrêter pour lire
LIVE = ('<p class="sv-live"><span class="live" aria-hidden="true"></span><span class="hint" data-v="read">lecture…</span>'
        '<button type="button" class="small" id="sv-pause">Pause</button></p>')


def admin_shell(account: dict, body: str, *, script: str = "") -> HTMLResponse:
    """La page d'administration, bâtie comme l'appli : une colonne à gauche (rubriques, retour à Foulée) et une
    rubrique à la fois à droite."""
    nav = "".join(f'<a class="nav-item" href="#/{key}" data-go="{key}">{_icon(path)}<span>{esc(title)}</span>'
                  f'<b class="adm-count" data-count-of="{key}" hidden></b></a>' for key, title, path in ADMIN_SECTIONS)
    back = _icon('<path d="M19 12H5M11 6l-6 6 6 6"/>')
    text = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Administration · Foulée</title>
<meta name="theme-color" content="#101614"><link rel="icon" href="data:image/svg+xml,{quote(LOGO.format(s=32))}">
<style>{STYLE}</style>
<link rel="stylesheet" href="{statique.url("/static/css/admin-serveur.css")}"><link rel="stylesheet" href="{statique.url("/static/css/marques.css")}">{ADMIN_THEME_SCRIPT}</head><body>
<div class="adm">
<header class="adm-top"><button type="button" class="adm-menu" id="adm-menu" aria-controls="adm-rail" aria-expanded="false"
aria-label="Les rubriques">{_icon('<path d="M4 7h16M4 12h16M4 17h16"/>')}</button>
<span class="adm-brand">{LOGO.format(s=28)}<span>Foulée</span></span><small>Administration</small></header>
<aside class="adm-rail" id="adm-rail">
<div class="adm-brand">{LOGO.format(s=34)}<span>Foulée</span></div>
<p class="adm-kicker">Administration</p>
<nav class="adm-nav" aria-label="Rubriques de l'administration">{nav}</nav>
<div class="adm-foot">
<a class="btn primary adm-back" href="/">{back}Retour à Foulée</a>
<p class="adm-who">Connecté en tant que <b>{esc(account['nom'])}</b><br><a href="/deconnexion">Déconnexion</a></p>
<p class="adm-ver">Foulée {esc(__version__)} · <a href="/notice.pdf" target="_blank">La notice</a></p>
</div></aside>
<main class="adm-main"><p id="msg" class="msg" hidden></p>
{body}
</main></div>{ADMIN_NAV_SCRIPT}{script}</body></html>"""
    response = HTMLResponse(spaces(text))
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def admin_page(account: dict) -> HTMLResponse:
    parts = "".join(f"""<label class="sw"><input type="checkbox" data-part="{key}" data-label="{esc(label)}"><div><b>{label}</b>
<span>{hint}</span></div></label>""" for key, label, hint in (
        ("partenaire", "L'application partenaire", "Club en ligne (ou l'appli du club), son nom, son adresse et son logo."),
        ("sites_externes", "Les sites externes", "La FFA, la ligue, un site de course… avec leur place dans la colonne."),
        ("club", "Le club", "Nom, adresse, contacts du club (« Mon club ») ; la licence de chacun ne bouge pas."),
        ("logos", "Les logos", "La logothèque : logos importés et choix du club, de l'application partenaire et des sites.")))
    levels = [("non", "Fermée"), ("admin", "Toi seulement"), ("testeurs", "Comptes en bêta seulement"), ("tous", "Ouverte à tous")]
    configured = os.environ.get("FOULEE_CANAL") if os.environ.get("FOULEE_CANAL") in service.CHANNELS else "stable"
    channels = [("", f"Selon le serveur ({'bêta' if configured == 'beta' else 'stable'})"), ("beta", "Bêta"),
                ("stable", "Stable")]
    previews = ("".join(_select(key, *PREVIEW_LABELS[key], levels) for key in service.PREVIEWS)
                or '<p class="hint"><b>Aucune nouveauté en test pour l’instant.</b></p>')
    sync_choices = [(30, "30 minutes"), (60, "1 heure"), (120, "2 heures"), (180, "3 heures"), (360, "6 heures"),
                    (720, "12 heures")]
    return admin_shell(account, f"""{ADMIN_STYLE}
{_section("serveur", "Serveur", "Ce qui va, ce qui ne va pas, la machine en direct, et qui parle à qui.", LIVE)}
<div id="serveur">
<div class="card sh" id="sante"><h2 class="sr">État du serveur</h2><p class="hint">Lecture du serveur…</p></div>
<h2 class="adm-h2">La machine</h2>
<div class="sv" id="supervision"></div>
<div class="card sc-card"><h2>Qui parle à qui</h2>
<div class="sc-wrap" id="schema"></div>
<p class="sc-legend"><span><i class="ok"></i>en marche</span><span><i class="warn"></i>à surveiller</span>
<span><i class="bad"></i>en panne ou injoignable</span><span><i class="unknown"></i>pas d'information</span></p></div>
</div>
</section>
{_section("retours", "Retours", "Ce que les membres écrivent dans « Un bug, une idée ? ». Ta réponse leur arrive dans Foulée.")}
<div id="retours-liste"><p class="hint">Chargement…</p></div>
</section>
{_section("inscriptions", "Inscriptions", "Les codes d'inscription, et qui peut s'inscrire.")}
<div class="adm-cols main"><div>
<div class="card" id="carte-general"><h2>Le code général du club</h2>
<p class="hint">Un seul lien pour inviter beaucoup de monde : à envoyer dans le groupe du club, ou à afficher avec son QR
code. Chacun choisit son coach à la première connexion, et le coach accepte ou non. Pour un élève précis, son coach crée
plutôt un code dans « Mes élèves » : l'élève arrive directement dans son groupe.</p>
<div id="general"></div>
<div class="row"><label>Nombre de places<input type="number" id="gen-places" min="2" max="300" value="50"></label>
<label>Jusqu'au<input type="date" id="gen-fin"></label>
<div><button class="primary" id="gen-creer" type="button">Créer le code général</button></div></div></div>
<div class="card" id="carte-codes"><h2>Créer un code d'inscription</h2>
<div class="row"><label>Sorte de compte<select id="kind"><option value="eleve">Élève (rejoint le groupe d'un coach)</option>
<option value="solo">Coureur qui choisira son coach (à la première connexion)</option>
<option value="coach">Coach</option></select></label>
<label id="coach-field">Groupe du coach<select id="coach"></select></label>
<div><button class="primary" id="new-code" type="button">Créer le code</button></div></div>
<p class="hint">Un code sert une seule fois, pendant <span id="days">7 jours</span>. La personne l'utilise sur la page
d'inscription (le lien copié l'y emmène, code rempli).</p>
<div class="scroll"><table><thead><tr><th>Code</th><th>Pour</th><th>Jusqu'au</th><th></th></tr></thead>
<tbody id="codes"></tbody></table></div></div>
</div>
<div class="card"><h2>Qui peut s'inscrire</h2>
{_switch("inscriptions", "Inscriptions ouvertes", "Avec un code, sur la page d'inscription. Fermées : plus aucun nouveau compte, même avec un code.")}
{_switch("validation", "Valider chaque nouveau compte", "Le compte reste fermé jusqu'à ce que tu cliques « Valider » dans la liste des comptes (en plus de l'accord parental avant 15 ans).")}
{_switch("coachs_invitent", "Les coachs créent les codes de leurs élèves", "Sinon, seul l'administrateur crée les codes (ici).")}
{_select("codes_jours", "Durée d'un code", "Les codes déjà créés gardent leur date.", [(1, "1 jour"), (3, "3 jours"), (7, "7 jours"), (14, "14 jours"), (30, "30 jours")])}
</div>
</div>
</section>
{_section("club", "Club", "Les réglages du club pour tous, et l'annonce en haut de l'Accueil.")}
<div class="adm-cols main">
<div class="card" id="carte-club"><h2>Réglages du club pour tous</h2>
<p class="hint">Ce que tu as réglé dans ton propre Foulée en ligne (Réglages → Club et coach). Ce qui est coché ici
(et les sites et logos choisis dessous) arrive de lui-même dans chaque nouveau compte, ajouté à ce qu'il a ; pour les
comptes existants, choisis comment et à qui l'envoyer, puis diffuse.</p>
<div class="parts">{parts}</div>
<div id="club-detail"><p class="hint">Chargement…</p></div></div>
<div class="card" id="annonce"><h2>Annonce du club <span class="hint" id="an-etat"></span></h2>
<p class="hint">Un bandeau en haut de l'Accueil de chacun : une séance de club, une course, un changement d'horaire…
Chacun peut le fermer ; une nouvelle annonce réapparaît.</p>
<label>Texte (300 caractères au plus)<textarea id="an-texte" maxlength="300" placeholder="Samedi 9 h : séance de côtes au parc, départ du stade."></textarea></label>
<div class="row"><label>Lien (facultatif)<input type="url" id="an-lien" placeholder="https://…"></label>
<label>Jusqu'au (facultatif)<input type="date" id="an-fin"></label></div>
<div class="inline"><button class="primary" style="width:auto" id="an-publier" type="button">Publier l'annonce</button>
<button id="an-retirer" type="button" hidden>Retirer l'annonce</button></div></div>
</div>
</section>
{_section("fonctions", "Fonctions", "Ce que Foulée en ligne propose à chacun, et la synchro automatique.")}
<div class="adm-cols main">
<div class="card"><h2>Fonctions proposées en ligne</h2>
<div class="sws">
{_switch("cle_garmin", "Clé API Garmin personnelle", "Pour importer tout son historique et compléter la synchro. Retirée : les clés enregistrées sont effacées des espaces.")}
{_switch("withings", "Withings", "Balance, tensiomètre, Sleep Analyzer : chacun relie son compte Withings.")}
{_switch("calendrier", "Calendrier d'entraînement", "Le calendrier Garmin Connect (ou un agenda) de chacun, relu à chaque synchro.")}
{_switch("claude", "Le connecteur Claude", "Claude (claude.ai, l'appli de bureau, le téléphone) lit les données Foulée de ceux qui l'autorisent, compte par compte. Retiré : plus aucune connexion de Claude ne passe.")}
{_switch("parcours", "Parcours", "Des boucles faites pour la séance de chacun, dans sa zone, à garder et à courir. Son moteur s'installe sur le serveur (rubrique « Commandes »). Retiré : la page disparaît, ce que chacun a gardé reste.")}
{_switch("coros", "Montres COROS", "Relier une montre COROS comme une Garmin : séances, sommeil et VFC, calendrier, envoi des séances et des parcours. Retirées : leur synchro s'arrête, ce qui est arrivé reste.")}
</div>
<p class="hint">Une fonction retirée disparaît des Réglages et de la mise en route de tous ; les montres continuent
d'envoyer leurs données.</p></div>
<div class="card"><h2>Synchro automatique</h2>
{_switch("synchro_auto", "Synchro automatique des comptes", "Withings, calendrier et clé Garmin gardée, au rythme choisi par chacun. Les données des montres arrivent de toute façon (Garmin les envoie).")}
{_select("synchro_min", "Délai minimal pour tous", "Ménage le serveur : personne ne synchronise plus souvent, quel que soit son réglage.", sync_choices)}
</div>
</div>
</section>
{_section("beta", "Bêta et version", "La version du serveur, et les nouveautés en test.")}
<div class="adm-cols">
<div class="card"><h2 id="version">Foulée</h2>
{_select("canal", "Version du serveur", "Pour tous les comptes.", channels)}
<p class="hint">Prise en compte à la mise à jour automatique (chaque nuit vers 4 h 45, après la sauvegarde), ou tout de suite avec
« Mettre à jour tout de suite » (section Commandes) : si un membre se sert de Foulée à ce moment-là, elle te prévient
avant de commencer, et celle de la nuit attend que ce soit fini. Foulée ne revient jamais en arrière : de bêta à
stable, le serveur garde sa version jusqu'à la version stable suivante.</p></div>
<div class="card"><h2>Nouveautés en test</h2>
{previews}
<p class="hint">Chaque compte choisit s'il reçoit les nouveautés en test (Réglages → Application → Version bêta) : son
choix est dans la colonne « Version » de la liste des comptes, où tu peux le changer. Une nouveauté réservée aux
testeurs n'apparaît que pour eux et pour toi ; ouverte à tous quand tu l'as validée, elle rejoint les fonctions
proposées en ligne.</p></div>
</div>
</section>
{_section("maintenance", "Maintenance", "Fermer Foulée en ligne le temps d'une intervention.")}
<div class="adm-cols">
<div class="card"><h2>Foulée en ligne <span id="mt-etat"></span></h2>
{_switch("maintenance", "Fermer Foulée en ligne pour maintenance", "Seul l'administrateur entre ; les autres voient ton message. La réception des données Garmin continue.")}
</div>
<div class="card"><h2>Le message affiché</h2>
<label>Ce que lisent les membres<textarea id="mt-texte" data-svc="message_maintenance" data-manual="1" maxlength="300" placeholder="Foulée en ligne est en maintenance : reviens dans un moment."></textarea></label>
<div class="inline"><button id="mt-message" type="button">Enregistrer le message</button></div></div>
</div>
</section>
{_section("sauvegardes", "Sauvegardes", "Ce qui reste si quelque chose casse, et comment le remettre.")}
<div class="adm-cols late">
<div class="card" id="drive"><h2>Copie sur ton Google Drive</h2><p class="hint">Chargement…</p></div>
<div class="card" id="sauvegardes"><h2>Sur le serveur</h2>
<p class="hint">Une sauvegarde complète, ou une partie seulement : la base du relais (comptes, coachs, codes,
messages), les réglages du service, les espaces des membres (leurs données), les secrets. Elle se télécharge chez toi ;
la restauration remet tout ou partie d'une sauvegarde, après en avoir fait une de sécurité.</p>
<p class="hint"><b>Chaque nuit à 4 h 30</b>, une sauvegarde automatique : tout, sauf les secrets. Seule la dernière est
gardée ; celles que tu fais à la main ne sont jamais effacées.</p>
<div id="bk"><p class="hint">Chargement…</p></div></div>
</div>
</section>
{_section("securite", "Sécurité", "Qui entre dans cette page : un code par e-mail sur chaque nouvel appareil.")}
<div class="adm-cols" id="acces"><p class="hint">Chargement…</p></div>
</section>
{_section("comptes", "Comptes", "Coachs et élèves, en liste ou en organigramme.")}
<div class="stats" id="etat"></div>
<div class="card" id="carte-comptes"><div class="tabs-head"><h2>Comptes</h2>
<div class="seg" role="group" aria-label="Affichage des comptes"><button type="button" data-tab="liste" aria-pressed="true">Liste</button>
<button type="button" data-tab="org" aria-pressed="false">Organigramme</button></div></div>
<div class="scroll" data-pane="liste"><table><thead><tr><th>Nom</th><th>Rôle</th><th>État</th>
<th>Montre</th><th>Version</th><th>Dernière connexion</th><th></th></tr></thead><tbody id="comptes"></tbody></table></div>
<div data-pane="org" hidden><div class="org" id="org"></div>
<p class="org-legend"><span><i></i>actif</span><span><i class="wait"></i>à valider ou accord parental attendu</span>
<span><i class="off"></i>bloqué</span><span>Un clic sur un compte l'ouvre dans la liste.</span></p></div></div>
</section>
{_section("commandes", "Commandes", "Les commandes usuelles du serveur, à copier dans une session SSH.")}
{_commands_card()}
</section>
{_section("journal", "Journal", "Ce qui se passe dans Foulée depuis sept jours : qui a fait quoi, et ce que fait le serveur. Jamais le contenu.")}
{_journal_card()}
</section>""",
                script=ADMIN_SCRIPT + f'<script type="module" src="{statique.url("/static/js/admin-serveur.js")}"></script>'
                f'<script type="module" src="{statique.url("/static/js/admin-drive.js")}"></script>'
                f'<script type="module" src="{statique.url("/static/js/admin-club.js")}"></script>'
                f'<script type="module" src="{statique.url("/static/js/admin-retours.js")}"></script>'
                f'<script type="module" src="{statique.url("/static/js/admin-securite.js")}"></script>'
                f'<script type="module" src="{statique.url("/static/js/admin-journal.js")}"></script>')
