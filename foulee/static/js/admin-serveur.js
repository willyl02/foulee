// Page d'administration de Foulée en ligne : « Le serveur » (le schéma de tout ce qui s'enchaîne, la supervision en
// direct de la VM et de Cloudflare) et « Sauvegardes » (manuelles, téléchargeables ; restauration complète ou
// partielle). Données : /api/en-ligne/admin/supervision et /api/en-ligne/admin/sauvegardes (enligne_admin_api.py).
import { watchTypography } from "./typographie.js";

const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const bytes = (n) => n == null ? "—" : n >= 1e12 ? `${(n / 1e12).toFixed(1)} To` : n >= 1e9 ? `${(n / 1e9).toFixed(1)} Go`
  : n >= 1e6 ? `${(n / 1e6).toFixed(1)} Mo` : n >= 1e3 ? `${Math.round(n / 1e3)} ko` : `${n} o`;
const rate = (n) => n == null ? "—" : `${bytes(n)}/s`;
const pct = (a, b) => (a == null || !b ? null : Math.round((100 * a) / b));
const fr = (n, d = 0) => n == null ? "—" : Number(n).toLocaleString("fr-FR", { maximumFractionDigits: d, minimumFractionDigits: d });
const duration = (s) => {
  if (s == null) return "—";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d} j ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
};
const ago = (iso) => {
  if (!iso) return null;
  const t = typeof iso === "number" ? iso * 1000 : Date.parse(String(iso).replace(" ", "T"));
  return Number.isFinite(t) ? Math.max(0, (Date.now() - t) / 1000) : null;
};
const when = (iso) => iso ? new Date(typeof iso === "number" ? iso * 1000 : String(iso).replace(" ", "T"))
  .toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "jamais";

async function call(method, url, body, raw) {
  const headers = { "X-Foulee": "1" };
  if (body !== undefined && !raw) headers["Content-Type"] = "application/json";
  const res = await fetch(url, { method, headers, body: raw ? body : body === undefined ? undefined : JSON.stringify(body) });
  window.askCode(res);
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) throw Object.assign(new Error("Session terminée : reconnecte-toi (une restauration de la base du relais remet les sessions d'alors)."), { session: true });
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}
const count = (n, one, many = `${one}s`) => `${n} ${n >= 2 ? many : one}`;
function say(text, ok) {      // le même message flottant que le reste de la page (enligne_admin.py, ADMIN_SCRIPT)
  if (typeof window.say === "function") { window.say(text, ok); return; }
  const m = $("#msg"); if (!m) return;
  m.textContent = text; m.className = ok ? "msg toast ok" : "msg toast"; m.hidden = !text;
}

// ------------------------------------------------------------------ le schéma
// Deux dispositions : en largeur (ordinateur) et en hauteur (téléphone), avec les mêmes identifiants : une seule
// est dans la page à la fois.
const C = { membre: "#3b82f6", claude: "#d97757", cf: "#f48120", vm: "#d3263a", gh: "#9aa4ad", px: "#1fae7b",
  garmin: "#1aa0dc", mail: "#0b996e", ntfy: "#3fae9a", wi: "#a3adb8", old: "#6b7480" };

function node(id, x, y, w, h, color, title, lines = [], opts = {}) {
  const dash = opts.dashed ? ' stroke-dasharray="6 5"' : "";
  const r = 14;
  const badgeW = opts.badge ? opts.badge.length * 6 + 14 : 0;
  return `<g class="sc-node${opts.faded ? " faded" : ""}" id="nd-${id}">
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" class="sc-box" style="--c:${color}"${dash}/>
    <path d="M${x} ${y + r} A${r} ${r} 0 0 1 ${x + r} ${y} H${x + w - r} A${r} ${r} 0 0 1 ${x + w} ${y + r}" fill="none"
      stroke="${color}" stroke-width="3"${dash}/>
    <text x="${x + 16}" y="${y + 30}" class="sc-title">${esc(title)}</text>
    ${opts.status === false ? "" : `<circle cx="${x + w - 18}" cy="${y + 25}" r="6" class="st unknown" id="st-${id}"><title>état inconnu</title></circle>`}
    ${lines.map((l, i) => `<text x="${x + 16}" y="${y + 51 + i * 17}" class="sc-line"${l.id ? ` id="${l.id}"` : ""}>${esc(l.t ?? l)}</text>`).join("")}
    ${opts.badge ? `<g transform="translate(${x + w - 12 - badgeW},${y + h - 30})"><rect width="${badgeW}" height="19" rx="9.5" class="sc-badge"/>
      <text x="${badgeW / 2}" y="13.5" text-anchor="middle" class="sc-badge-t">${esc(opts.badge)}</text></g>` : ""}
  </g>`;
}
function flow(d, cls = "", label = "", lx = 0, ly = 0, anchor = "middle") {
  return `<path d="${d}" class="sc-flow ${cls}"/>${label ? `<text x="${lx}" y="${ly}" text-anchor="${anchor}" class="sc-label">${label}</text>` : ""}`;
}
const MARKER = `<defs><marker id="ar" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7"
  orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10z" class="sc-arrow"/></marker></defs>`;

// Les boîtes, communes aux deux dispositions (position et taille à part)
const NODES = {
  web: [C.membre, "Foulée en ligne", ["navigateur, téléphone", "app.foulee-coach.com"], { status: false }],
  claude: [C.claude, "Claude", ["claude.ai, appli, téléphone", "connecteur Foulée (/mcp)"], { status: false }],
  local: [C.old, "Version installée", ["PC Windows, Mac"], { status: false, dashed: true, faded: true, badge: "fin de vie prochaine" }],
  montre: [C.garmin, "Montre Garmin", ["séances, sommeil, santé", "→ Garmin Connect"], { status: false }],
  cloudflare: [C.cf, "Cloudflare", [{ t: "www · app · relais .foulee-coach.com", id: "cf-l1" },
    { t: "HTTPS, protection contre les attaques", id: "cf-l2" }, { t: "le tunnel arrive ici : aucun port ouvert", id: "cf-l3" }]],
  vm: [C.vm, "Oracle Cloud · serveur du relais", [{ t: "Machine « Always Free »", id: "vm-l1" },
    "Relais Foulée : comptes, coachs, séances, messages", "Appli en ligne : l'espace de chaque membre", "Site vitrine, sauvegardes",
    { t: "…", id: "vm-live" }, { t: "", id: "vm-up" }]],
  github: [C.gh, "GitHub", ["les versions de Foulée", { t: "mise à jour chaque nuit", id: "gh-l2" }]],
  drive: [C.px, "Google Drive", ["copie chiffrée, chaque nuit", { t: "…", id: "drive-l2" }]],
  brevo: [C.mail, "Brevo · e-mails", [{ t: "inscriptions, notifications", id: "mail-l1" }]],
  ntfy: [C.ntfy, "Notifications", ["Google, Apple, Mozilla… ou ntfy"], { status: false }],
  withings: [C.wi, "Withings", ["balance, tension, sommeil"], { status: false }],
  garmin: [C.garmin, "Garmin", ["Garmin Connect, API santé", "les données arrivent (push)", "séances → montres (Training)"]],
};
const box = (id, x, y, w, h) => { const [c, t, l, o] = NODES[id]; return node(id, x, y, w, h, c, t, l, o); };

function wideSchema() {
  return `<svg viewBox="0 0 1120 640" class="sc" role="img" aria-label="Schéma : les membres, Cloudflare, le serveur du relais et ses voisins">
  ${MARKER}
  <text x="135" y="18" text-anchor="middle" class="sc-zone">LES MEMBRES</text>
  <text x="550" y="18" text-anchor="middle" class="sc-zone">INTERNET</text>
  <text x="975" y="18" text-anchor="middle" class="sc-zone">LES SERVICES</text>
  <rect x="300" y="28" width="500" height="600" rx="18" class="sc-cloud"/>
  ${box("web", 20, 40, 230, 112)}${box("claude", 20, 176, 230, 86)}${box("local", 20, 286, 230, 112)}
  ${box("montre", 20, 532, 230, 84)}
  ${box("cloudflare", 330, 40, 440, 118)}${box("vm", 330, 214, 440, 180)}
  ${box("github", 330, 476, 205, 86)}${box("drive", 565, 476, 205, 86)}
  ${box("brevo", 850, 40, 250, 72)}${box("ntfy", 850, 130, 250, 72)}${box("withings", 850, 220, 250, 72)}
  ${box("garmin", 850, 400, 250, 120)}
  <g class="sc-flows">
    ${flow("M250 96 H330", "both", "HTTPS", 290, 88)}
    ${flow("M250 219 C292 219 292 130 330 130", "", "MCP", 284, 182)}
    ${flow("M250 342 C300 342 300 145 330 145", "faded")}
    ${flow("M550 158 V214", "tunnel both", "tunnel sortant, chiffré", 560, 190, "start")}
    ${flow("M432 476 V394", "", "mise à jour", 440, 440, "start")}
    ${flow("M668 394 V476", "", "sauvegardes", 676, 440, "start")}
    ${flow("M770 262 C812 262 812 76 850 76", "", "e-mails", 818, 160)}
    ${flow("M770 282 C820 282 820 166 850 166")}
    ${flow("M770 302 C826 302 826 256 850 256", "both")}
    ${flow("M850 440 C808 440 808 350 770 350", "", "données", 806, 336, "middle")}
    ${flow("M770 372 C820 372 820 492 850 492", "", "séances", 806, 512, "middle")}
    ${flow("M250 586 H975 V520", "", "synchro de la montre (Bluetooth, téléphone)", 640, 608)}
  </g>
</svg>`;
}

function tallSchema() {
  return `<svg viewBox="0 0 440 1030" class="sc tall" role="img" aria-label="Schéma : les membres, Cloudflare, le serveur du relais et ses voisins">
  ${MARKER}
  <text x="220" y="16" text-anchor="middle" class="sc-zone">LES MEMBRES</text>
  ${box("web", 10, 26, 205, 92)}${box("claude", 225, 26, 205, 92)}
  <rect x="4" y="140" width="424" height="508" rx="16" class="sc-cloud"/>
  <text x="220" y="160" text-anchor="middle" class="sc-zone">INTERNET</text>
  ${box("cloudflare", 16, 174, 400, 104)}${box("vm", 16, 320, 400, 184)}
  ${box("github", 16, 548, 190, 86)}${box("drive", 226, 548, 190, 86)}
  <text x="220" y="676" text-anchor="middle" class="sc-zone">LES SERVICES</text>
  ${box("brevo", 10, 688, 205, 72)}${box("ntfy", 225, 688, 205, 72)}
  ${box("withings", 10, 770, 205, 72)}${box("garmin", 225, 770, 205, 106)}
  <text x="220" y="904" text-anchor="middle" class="sc-zone">LES APPAREILS</text>
  ${box("montre", 10, 916, 205, 92)}${box("local", 225, 916, 205, 104)}
  <g class="sc-flows">
    ${flow("M112 118 V174", "both", "HTTPS", 120, 152, "start")}
    ${flow("M327 118 V174", "", "MCP", 335, 152, "start")}
    ${flow("M216 278 V320", "tunnel both", "tunnel sortant, chiffré", 234, 303, "start")}
    ${flow("M111 548 V504", "", "mise à jour", 119, 530, "start")}
    ${flow("M321 504 V548", "", "sauvegardes", 329, 530, "start")}
    ${flow("M416 420 H433 V688", "both", "e-mails, notifications, Withings, Garmin", 426, 666, "end")}
    ${flow("M112 916 V890 H327 V876", "", "synchro de la montre", 220, 884)}
    ${flow("M430 968 H437 V226 H416", "faded")}
  </g>
</svg>`;
}

const narrow = window.matchMedia("(max-width: 640px)");
let lastData = null;
function drawSchema() {
  $("#schema").innerHTML = narrow.matches ? tallSchema() : wideSchema();
  if (lastData) paintSchema(lastData);
}
narrow.addEventListener?.("change", drawSchema);

function setStatus(id, level, title) {
  const dot = document.getElementById(`st-${id}`);
  if (!dot) return;
  dot.setAttribute("class", `st ${level}`);
  dot.querySelector("title").textContent = title;
}
function setText(id, text) { const el = document.getElementById(id); if (el) el.textContent = text; }
const UPDATE = { verifie: "vérifiée", termine: "faite", en_cours: "en cours", erreur: "en erreur" };

/** La copie de chaque nuit : sa pastille, et ce qu'on en dit. */
function driveState(d) {
  if (!d?.pret) return ["unknown", "pas encore en place"];
  if (d.nuits_ratees) return [d.nuits_ratees > 1 ? "bad" : "warn", d.dernier ? `dernière : ${when(d.dernier)}` : "la première n'est pas partie"];
  return ["ok", `partie ${when(d.dernier)}`];
}

function paintSchema(d) {
  const m = d.machine, cf = d.cloudflare, v = d.voisins;
  const out = cf.exterieur || [];
  const reachable = out.length ? out.every((c) => c.joignable) : null;
  const cfLevel = cf.service && cf.service !== "active" ? "bad" : reachable === false ? "bad"
    : cf.tunnel && !cf.tunnel.pret ? "warn" : reachable || cf.service === "active" ? "ok" : "unknown";
  setStatus("cloudflare", cfLevel, cfLevel === "ok" ? "tunnel actif, joignable de l'extérieur" : cfLevel === "bad" ? "injoignable ou arrêté" : "à vérifier");
  if (cf.tunnel) setText("cf-l3", `tunnel : ${count(cf.tunnel.connexions ?? "?", "connexion")} à Cloudflare · aucun port ouvert`);
  if (out.length) setText("cf-l2", out.map((c) => `${c.adresse.split(".")[0]} ${c.joignable ? `✓ ${c.delai_ms} ms` : "✗"}`).join(" · "));
  const mem = pct(m.memoire.utilisee, m.memoire.total);
  const disk = m.disques[0] ? pct(m.disques[0].utilise, m.disques[0].utilise + m.disques[0].libre) : null;
  const vmLevel = v.relais && v.relais !== "active" ? "bad" : (m.cpu_pct > 90 || mem > 92 || disk > 92) ? "warn" : "ok";
  setStatus("vm", vmLevel, vmLevel === "ok" ? "le relais tourne" : "à surveiller");
  setText("vm-l1", `${m.systeme || "Linux"} · ${m.architecture || ""} · ${m.coeurs || "?"} cœurs`);
  setText("vm-live", `processeur ${fr(m.cpu_pct)} % · mémoire ${mem ?? "—"} % · disque ${disk ?? "—"} %`);
  setText("vm-up", `allumée depuis ${duration(m.depuis_s)} · relais relancé il y a ${duration(m.processus.depuis_s)}`);
  const up = v.mise_a_jour;
  const ghLevel = !up ? "unknown" : up.statut === "erreur" ? "bad" : up.statut === "en_cours" ? "warn" : "ok";
  setStatus("github", ghLevel, up ? up.message : "pas encore de mise à jour notée");
  if (up) setText("gh-l2", `${UPDATE[up.statut] || up.statut} ${when(up.horodatage)}`);
  const lastPush = v.garmin_dernier_envoi?.le || null, since = ago(lastPush);
  setStatus("garmin", since == null ? "unknown" : since < 6 * 3600 ? "ok" : since < 48 * 3600 ? "warn" : "bad",
    since == null ? "aucune donnée reçue" : `dernières données reçues : ${when(lastPush)}`);
  setStatus("brevo", v.courriel ? "ok" : "unknown", v.courriel ? "service d'envoi configuré" : "pas de service d'envoi");
  setText("mail-l1", v.courriel ? "inscriptions, notifications" : "pas encore configuré");
  const [driveLevel, driveText] = driveState(v.drive);
  setStatus("drive", driveLevel, driveText);
  setText("drive-l2", driveText);
}

// ------------------------------------------------------------------ la supervision
const HISTORY = 72;      // 6 minutes à une lecture toutes les 5 s
const hist = { cpu: [], mem: [], rx: [], tx: [] };
const push = (list, v) => { list.push(v ?? null); if (list.length > HISTORY) list.shift(); };

function ring(value, color) {
  const p = Math.max(0, Math.min(100, value ?? 0)), r = 30, c = 2 * Math.PI * r;
  return `<svg viewBox="0 0 76 76" class="ring" aria-hidden="true"><circle cx="38" cy="38" r="${r}" class="ring-bg"/>
    <circle cx="38" cy="38" r="${r}" class="ring-fg" style="stroke:${color}" stroke-dasharray="${(c * p) / 100} ${c}" transform="rotate(-90 38 38)"/>
    <text x="38" y="43" text-anchor="middle" class="ring-t">${value == null ? "—" : `${Math.round(value)}%`}</text></svg>`;
}
// Une courbe des dernières minutes, calée à droite (la lecture la plus récente au bord droit)
function spark(list, color, max) {
  const step = 120 / (HISTORY - 1), offset = 120 - (list.length - 1) * step;
  const pts = list.map((v, i) => (v == null ? null : [offset + i * step, v])).filter(Boolean);
  const base = '<line x1="0" y1="29.5" x2="120" y2="29.5" class="spark-base"/>';
  if (pts.length < 2) return `<svg class="spark" viewBox="0 0 120 30" preserveAspectRatio="none" aria-hidden="true">${base}</svg>`;
  const top = max ?? Math.max(1, ...pts.map((p) => p[1])) * 1.15;
  const xy = pts.map(([x, v]) => `${x.toFixed(1)},${(29 - (v / top) * 27).toFixed(1)}`);
  return `<svg class="spark" viewBox="0 0 120 30" preserveAspectRatio="none" aria-hidden="true">${base}
    <polygon points="${pts[0][0].toFixed(1)},30 ${xy.join(" ")} ${pts.at(-1)[0].toFixed(1)},30" style="fill:${color}" class="spark-area"/>
    <polyline points="${xy.join(" ")}" style="stroke:${color}"/></svg>`;
}
const level = (v, warn, bad) => (v == null ? "" : v >= bad ? "bad" : v >= warn ? "warn" : "ok");
const tile = (title, body, cls = "") => `<section class="sv-tile ${cls}"><h4>${title}</h4>${body}</section>`;
const kv = (rows) => `<dl class="kv">${rows.filter(Boolean).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
const dot = (lvl, text) => `<span class="pill ${lvl}"><i></i>${text}</span>`;

function paintSupervision(d) {
  const m = d.machine, cf = d.cloudflare, v = d.voisins;
  const mem = m.memoire, memPct = pct(mem.utilisee, mem.total);
  push(hist.cpu, m.cpu_pct); push(hist.mem, memPct); push(hist.rx, m.rx_bps); push(hist.tx, m.tx_bps);
  const disks = m.disques.map((dk) => {
    const p = pct(dk.utilise, dk.utilise + dk.libre);
    return `<div class="bar-row"><span><b>${esc(dk.chemin)}</b> · ${p ?? "—"} % occupé</span><div class="bar ${level(p, 80, 92)}"><i style="width:${p ?? 0}%"></i></div>
      <span>${bytes(dk.utilise)} sur ${bytes(dk.total)} · ${bytes(dk.libre)} libres</span></div>`;
  }).join("");
  const out = cf.exterieur || [];
  const tunnel = cf.tunnel;
  const up = v.mise_a_jour;
  const data = m.donnees;
  const lastPush = v.garmin_dernier_envoi;
  $("#supervision").innerHTML = [
    tile("Processeur", `<div class="gauge">${ring(m.cpu_pct, "var(--good)")}${kv([
      ["Charge", m.charge ? m.charge.map((x) => fr(x, 2)).join(" · ") : "—"], ["Cœurs", m.coeurs ?? "—"],
      ["Volé (hyperviseur)", m.steal_pct == null ? "—" : `${fr(m.steal_pct, 1)} %`]])}</div>${spark(hist.cpu, "var(--good)", 100)}`, level(m.cpu_pct, 70, 90)),
    tile("Mémoire", `<div class="gauge">${ring(memPct, "#3b82f6")}${kv([
      ["Utilisée", `${bytes(mem.utilisee)} / ${bytes(mem.total)}`], ["Disponible", bytes(mem.disponible)],
      ["Échange (swap)", mem.swap_total ? `${bytes(mem.swap_utilisee)} / ${bytes(mem.swap_total)}` : "aucun"]])}</div>${spark(hist.mem, "#3b82f6", 100)}`, level(memPct, 80, 92)),
    tile("Réseau", `${kv([["Reçu", rate(m.rx_bps)], ["Envoyé", rate(m.tx_bps)]])}
      <div class="sparks"><span>reçu</span>${spark(hist.rx, "#1aa0dc")}<span>envoyé</span>${spark(hist.tx, "#f48120")}</div>`),
    tile("Disque", `${disks || "—"}${kv([["Base du relais", bytes(data.base_relais)],
      ["Espaces des membres", `${data.espaces} · ${bytes(data.espaces_taille)} · ${fr(data.espaces_fichiers)} fichiers`],
      ["Sauvegardes", bytes(data.sauvegardes_taille)]])}`, `wide ${level(pct(m.disques[0]?.utilise, m.disques[0]?.total), 80, 92)}`),
    tile("Relais Foulée", kv([["Service", dot(v.relais === "active" ? "ok" : v.relais ? "bad" : "unknown", esc(v.relais || "inconnu"))],
      ["Mémoire", bytes(m.processus.memoire)], ["Fils · fichiers", `${m.processus.fils ?? "—"} · ${m.processus.fichiers_ouverts ?? "—"}`],
      ["Relancé il y a", duration(m.processus.depuis_s)]]), v.relais && v.relais !== "active" ? "bad" : ""),
    tile("Cloudflare", `<p>${dot(cf.service === "active" ? "ok" : cf.service ? "bad" : "unknown", `service cloudflared : ${esc(cf.service || "inconnu")}`)}</p>
      <p>${tunnel ? dot(tunnel.pret ? "ok" : "bad", `tunnel : ${count(tunnel.connexions ?? 0, "connexion")} au réseau de Cloudflare`) : dot("unknown", "tunnel : cloudflared ne publie pas ses métriques sur la VM")}</p>
      ${out.length ? `<ul class="checks">${out.map((c) => `<li>${dot(c.joignable ? "ok" : "bad", esc(c.adresse))}<span>${c.joignable ? `${c.code} · ${c.delai_ms} ms` : esc(c.erreur || `code ${c.code}`)}</span></li>`).join("")}</ul>
        <p class="hint">Vu de l'extérieur (Internet → Cloudflare → tunnel → relais), il y a ${fr(cf.verifie_il_y_a_s)} s ; refait chaque minute.</p>`
        : '<p class="hint">Domaine pas encore connu : la vérification de l\'extérieur attend l\'appli Garmin du club.</p>'}`,
      `wide ${out.some((c) => !c.joignable) || (cf.service && cf.service !== "active") ? "bad" : ""}`),
    tile("Machine", kv([["Nom", esc(m.nom)], ["Système", esc(m.systeme)], ["Noyau", esc(m.noyau)],
      ["Architecture", esc(m.architecture)], ["Allumée depuis", duration(m.depuis_s)],
      ["Température", m.temperature == null ? "non mesurée (VM)" : `${fr(m.temperature, 1)} °C`]])),
    tile("Voisins", `<div class="nb">
      <div><b>Mise à jour (GitHub)</b>${up ? `${dot(up.statut === "erreur" ? "bad" : up.statut === "en_cours" ? "warn" : "ok", `${esc(UPDATE[up.statut] || up.statut)} · ${when(up.horodatage)}`)}<span class="hint">${esc(up.message)}</span>` : dot("unknown", "pas encore notée")}</div>
      <div><b>Garmin : dernières données</b>${lastPush?.le ? `${dot("ok", when(lastPush.le))}<span class="hint">${esc((lastPush.types || []).join(", "))}</span>` : dot("unknown", "aucune pour l'instant")}</div>
      <div><b>E-mails (Brevo)</b>${v.courriel ? dot("ok", "configurés") : dot("unknown", "pas configurés")}</div>
      <div><b>Copie sur Google Drive</b>${dot(...driveState(v.drive))}</div></div>`, "full"),
  ].join("");
  setText("sv-heure", `mis à jour à ${new Date().toLocaleTimeString("fr-FR")}`);
}

let paused = false, visible = true, busy = false;
async function refresh() {
  if (paused || busy || document.hidden || !visible) return;
  busy = true;
  try {
    lastData = await call("GET", "/api/en-ligne/admin/supervision");
    paintSchema(lastData); paintSupervision(lastData);
  } catch (err) { setText("sv-heure", err.message); }
  busy = false;
}
function startSupervision() {
  drawSchema();
  refresh();
  setInterval(refresh, 5000);
  const card = $("#serveur");
  if (card && "IntersectionObserver" in window) {
    new IntersectionObserver((entries) => { visible = entries.some((e) => e.isIntersecting); if (visible) refresh(); }).observe(card);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  $("#sv-pause")?.addEventListener("click", (e) => {
    paused = !paused; e.target.textContent = paused ? "Reprendre" : "Pause"; if (!paused) refresh();
  });
}

// ------------------------------------------------------------------ les sauvegardes
// Le formulaire est dessiné une fois ; les relectures (pendant un travail) ne touchent qu'à l'état du travail et à la
// liste, pour ne jamais effacer ce que l'administrateur est en train de taper.
let bk = null, poll = null, restoring = null;
const partName = (k) => bk?.parties.find((p) => p.cle === k)?.nom || k;
const partHelp = (k) => bk?.parties.find((p) => p.cle === k)?.aide || "";
const running = () => bk?.travail?.etat === "en_cours";

function drawBackupForm() {
  $("#bk").innerHTML = `
    <div class="bk-new">
      <div class="bk-presets"><span class="hint">Choix rapide :</span>
        <button type="button" class="small" data-preset="relais,reglages,espaces,secrets">Complète</button>
        <button type="button" class="small" data-preset="relais,reglages,espaces">Complète sans les secrets</button>
        <button type="button" class="small" data-preset="espaces">Données des membres</button>
        <button type="button" class="small" data-preset="reglages">Réglages seuls</button></div>
      <div class="bk-parts">${bk.parties.map((p) => `<label class="sw"><input type="checkbox" data-bk-part="${p.cle}" ${p.cle !== "secrets" ? "checked" : ""}>
        <div><b>${esc(p.nom)}</b><span>${esc(p.aide)}</span></div></label>`).join("")}</div>
      <div class="bk-secret" hidden><label>Mot de passe des secrets (${bk.mot_de_passe_min} caractères au moins)
        <input type="text" id="bk-pass" autocomplete="off" spellcheck="false" placeholder="garde-le précieusement"></label>
        <button type="button" class="small" id="bk-suggest">Proposer</button>
        <p class="hint">Sans lui, les secrets de l'archive sont illisibles, même pour toi : note-le ailleurs (gestionnaire de mots de passe).</p></div>
      <div class="inline"><button class="primary" style="width:auto" type="button" id="bk-go">Sauvegarder maintenant</button>
        <span class="hint" id="bk-libre"></span></div>
    </div>
    <div id="bk-job"></div>
    <div class="scroll"><table><thead><tr><th>Date</th><th>Contenu</th><th>Taille</th><th>Foulée</th><th></th></tr></thead>
      <tbody id="bk-rows"></tbody></table></div>
    <div id="bk-restore"></div>
    <div class="bk-upload"><label class="btn small">Envoyer une sauvegarde depuis cet ordinateur…
      <input type="file" id="bk-file" accept=".zip,application/zip" hidden></label>
      <span class="hint">Une archive téléchargée plus tôt, pour la restaurer (100 Mo au plus : la limite de Cloudflare).</span></div>
    <p class="hint">Les archives restent sur le serveur (<code>${esc(bk.dossier)}</code>) jusqu'à ce que tu les supprimes :
      télécharge-les chez toi de temps en temps. Seule l'automatique de la nuit remplace la précédente.</p>`;
  syncSecret();
}
function syncSecret() {
  const on = $('[data-bk-part="secrets"]')?.checked;
  $(".bk-secret").hidden = !on;
}

function paintBackups() {
  const job = bk.travail || {};
  $("#bk-libre").textContent = `Libre sur le serveur : ${bytes(bk.libre)}`;
  $("#bk-go").disabled = running();
  // une copie partie sur le Drive se dit dans sa carte ; ici, seulement tant qu'elle empêche d'autre chose
  $("#bk-job").innerHTML = job.etat && job.etat !== "libre" && (job.action !== "envoi" || running()) ? `<div class="bk-job ${job.etat}">
      <b>${{ restauration: "Restauration", envoi: "Copie sur ton Google Drive" }[job.action] || "Sauvegarde"} : ${job.etat === "en_cours" ? "en cours…" : job.etat === "termine" ? "terminée" : "erreur"}</b>
      <span>${esc(job.message || "")}</span>
      ${job.etat === "en_cours" && job.total ? `<div class="bar"><i style="width:${Math.round((100 * job.fait) / job.total)}%"></i></div>` : ""}</div>` : "";
  $("#bk-rows").innerHTML = bk.sauvegardes.length ? bk.sauvegardes.map((b) => `<tr${b.nom === restoring ? ' class="chosen"' : ""}>
      <td><b>${when(b.cree_le)}</b><br><span class="hint">${esc(b.nom)}</span></td>
      <td>${b.parties.map((p) => `<span class="chip ${p === "secrets" ? "warn" : "good"}">${esc(partName(p))}</span>`).join(" ")}
        ${/-auto(-\d+)?\.zip$/.test(b.nom) ? '<br><span class="hint">automatique, de la nuit : remplacée par la suivante</span>' : ""}
        ${b.origine === "securite" ? '<br><span class="hint">de sécurité, faite avant une restauration</span>' : ""}
        ${b.origine === "drive" ? '<br><span class="hint">revenue de ton Google Drive, ouverte : supprime-la quand tu as fini</span>' : ""}
        ${b.parties.includes("espaces") ? `<br><span class="hint">${count(b.espaces, "espace")} · ${count(b.comptes, "compte")}</span>` : ""}</td>
      <td class="nowrap">${bytes(b.taille)}</td><td class="hint">${esc(b.foulee || "")}</td>
      <td><div class="actions"><a class="btn small" href="/api/en-ligne/admin/sauvegardes/fichier/${encodeURIComponent(b.nom)}" download>Télécharger</a>
        <button type="button" class="small" data-restore="${esc(b.nom)}" ${running() ? "disabled" : ""}>Restaurer…</button>
        <button type="button" class="small danger" data-bk-delete="${esc(b.nom)}" ${running() ? "disabled" : ""}>Supprimer</button></div></td></tr>`).join("")
    : '<tr><td colspan="5" class="hint">Aucune sauvegarde pour l\'instant.</td></tr>';
  if (restoring && !bk.sauvegardes.some((b) => b.nom === restoring)) closeRestore();
  const go = $("#rs-go"); if (go) go.disabled = running();
}

function closeRestore() { restoring = null; $("#bk-restore").innerHTML = ""; $$("#bk-rows tr.chosen").forEach((r) => r.classList.remove("chosen")); }
function openRestore(name) {
  const b = bk.sauvegardes.find((x) => x.nom === name);
  if (!b) return;
  restoring = name;
  const parts = b.parties.filter((p) => p !== "secrets" || b.origine !== "drive");   // la clé de secours ne se tape pas dans une page
  $$("#bk-rows tr").forEach((r) => r.classList.toggle("chosen", !!r.querySelector(`[data-restore="${CSS.escape(name)}"]`)));
  const area = $("#bk-restore");
  area.innerHTML = `<div class="bk-restore-card"><h3>Restaurer la sauvegarde du ${esc(when(b.cree_le))}</h3>
    <p class="warn-box">Ce que tu restaures <b>remplace l'état actuel</b>. Avant, une sauvegarde de sécurité est faite, et
      Foulée en ligne passe en maintenance le temps de la restauration (la réception des données Garmin continue).</p>
    <div class="bk-parts">${parts.map((p) => `<label class="sw"><input type="checkbox" data-rs-part="${p}" ${p !== "secrets" ? "checked" : ""}>
      <div><b>${esc(partName(p))}</b><span>${esc(partHelp(p))}</span></div></label>`).join("")}</div>
    ${parts.length < b.parties.length ? `<p class="hint">« ${esc(partName("secrets"))} » demande ta clé de secours : cette partie se remet sur le serveur, avec <code>sudo foulee relais drive restaurer</code>.</p>` : ""}
    ${b.parties.includes("espaces") ? `<div class="rs-members"><label class="check"><input type="radio" name="rs-who" value="tous" checked> Les données de tous les membres de la sauvegarde (${b.membres.length})</label>
      <label class="check"><input type="radio" name="rs-who" value="certains"> Seulement celles de certains membres</label>
      <div class="rs-list" hidden>${b.membres.map((mb) => `<label class="check"><input type="checkbox" data-rs-member="${mb.id}"> ${esc(mb.nom)} <span class="hint">(${esc(mb.identifiant)})</span></label>`).join("")}</div>
      <p class="hint">Un membre supprimé depuis n'est pas recréé par ses données seules : restaure aussi « ${esc(partName("relais"))} ».</p></div>` : ""}
    ${parts.includes("secrets") ? `<label class="rs-pass" hidden>Mot de passe des secrets (celui donné à la sauvegarde)<input type="password" id="rs-pass" autocomplete="off"></label>` : ""}
    ${b.parties.includes("relais") ? `<p class="hint">« ${esc(partName("relais"))} » remet aussi les sessions de l'époque : tu devras peut-être te reconnecter.</p>` : ""}
    <label>Pour confirmer, tape RESTAURER<input type="text" id="rs-confirm" autocomplete="off" spellcheck="false"></label>
    <div class="inline"><button type="button" class="danger" style="width:auto" id="rs-go" ${running() ? "disabled" : ""}>Restaurer</button>
      <button type="button" style="width:auto" id="rs-cancel">Annuler</button></div></div>`;
  const syncPass = () => { const pass = $(".rs-pass", area); if (pass) pass.hidden = !$('[data-rs-part="secrets"]', area)?.checked; };
  const syncWho = () => { const list = $(".rs-list", area); if (list) list.hidden = !$('[name="rs-who"][value="certains"]', area).checked; };
  $$("[data-rs-part]", area).forEach((c) => c.addEventListener("change", syncPass));
  $$('[name="rs-who"]', area).forEach((r) => r.addEventListener("change", syncWho));
  syncPass(); syncWho();
  area.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

async function loadBackups() {
  try { bk = await call("GET", "/api/en-ligne/admin/sauvegardes"); } catch (err) { $("#bk").innerHTML = `<p class="msg">${esc(err.message)}</p>`; return; }
  drawBackupForm(); paintBackups(); watchJob();
}
function watchJob() {
  clearTimeout(poll);
  if (!running()) return;
  poll = setTimeout(async () => {
    try {
      const before = bk.travail;
      bk = await call("GET", "/api/en-ligne/admin/sauvegardes");
      paintBackups();
      if (!running()) {
        say(bk.travail.message, bk.travail.etat === "termine");
        if (before.action === "restauration" && bk.travail.etat === "termine") closeRestore();
      }
      watchJob();
    } catch (err) { say(err.message); if (!err.session) watchJob(); }
  }, 1500);
}

function wireBackups() {
  const area = $("#bk");
  area.addEventListener("change", (e) => { if (e.target.matches?.("[data-bk-part]")) syncSecret(); });
  area.addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b || b.disabled) return;
    try {
      if (b.dataset.preset) {
        const wanted = b.dataset.preset.split(",");
        $$("[data-bk-part]", area).forEach((c) => { c.checked = wanted.includes(c.dataset.bkPart); });
        syncSecret();
      } else if (b.id === "bk-suggest") {
        $("#bk-pass").value = bk.suggestion;
        $("#bk-pass").select();
      } else if (b.id === "bk-go") {
        const parts = $$("[data-bk-part]", area).filter((c) => c.checked).map((c) => c.dataset.bkPart);
        bk = await call("POST", "/api/en-ligne/admin/sauvegardes", { parties: parts, mot_de_passe: parts.includes("secrets") ? $("#bk-pass").value : null });
        say("Sauvegarde lancée.", true); paintBackups(); watchJob();
      } else if (b.dataset.bkDelete) {
        if (!window.confirm(`Supprimer la sauvegarde ${b.dataset.bkDelete} du serveur ? (Une copie téléchargée chez toi ne bouge pas.)`)) return;
        bk = await call("DELETE", `/api/en-ligne/admin/sauvegardes/fichier/${encodeURIComponent(b.dataset.bkDelete)}`);
        say("Sauvegarde supprimée du serveur.", true); paintBackups();
      } else if (b.dataset.restore) {
        openRestore(b.dataset.restore);
      } else if (b.id === "rs-cancel") {
        closeRestore();
      } else if (b.id === "rs-go") {
        const card = $("#bk-restore");
        const parts = $$("[data-rs-part]", card).filter((c) => c.checked).map((c) => c.dataset.rsPart);
        const some = $('[name="rs-who"][value="certains"]', card)?.checked && parts.includes("espaces");
        const members = some ? $$("[data-rs-member]", card).filter((c) => c.checked).map((c) => Number(c.dataset.rsMember)) : null;
        if (some && !members.length) { say("Coche au moins un membre, ou choisis « tous »."); return; }
        bk = await call("POST", `/api/en-ligne/admin/sauvegardes/fichier/${encodeURIComponent(restoring)}/restaurer`, {
          parties: parts, comptes: members, mot_de_passe: parts.includes("secrets") ? $("#rs-pass").value : null,
          confirmation: $("#rs-confirm").value.trim() });
        say("Restauration lancée : Foulée en ligne est en maintenance le temps qu'elle se fasse.", true);
        paintBackups(); watchJob();
      }
    } catch (err) { say(err.message); if (err.session) clearTimeout(poll); }
  });
  area.addEventListener("change", async (e) => {
    if (e.target.id !== "bk-file" || !e.target.files.length) return;
    const file = e.target.files[0];
    e.target.value = "";
    if (file.size > 100 * 1024 * 1024) { say("Plus de 100 Mo : Cloudflare refuserait l'envoi. Restaure plutôt une sauvegarde gardée sur le serveur, ou passe par SSH (commandes du serveur)."); return; }
    try {
      say(`Envoi de ${file.name}…`, true);
      bk = await call("PUT", `/api/en-ligne/admin/sauvegardes/envoi?nom=${encodeURIComponent(file.name)}`, file, true);
      say(`Sauvegarde reçue : ${bk.recue}. « Restaurer… » sur sa ligne pour la remettre.`, true);
      paintBackups();
    } catch (err) { say(err.message); }
  });
}

startSupervision();
wireBackups();
loadBackups();
watchTypography();
