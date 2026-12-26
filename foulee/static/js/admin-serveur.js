// Page d'administration de Foulée en ligne : « Serveur » (l'état d'ensemble, la machine en direct avec ses dernières 24 heures,
// le schéma) et « Sauvegardes » (manuelles, téléchargeables ; restauration complète ou partielle). Les textes et les calculs
// sont dans admin-etat.js, le schéma dans admin-schema.js. Données : /api/en-ligne/admin/supervision, son historique, et
// /api/en-ligne/admin/sauvegardes (enligne_admin_api.py).
import { count, int, isNum } from "./format.js";
import { bytes, ceiling, checks, duration, hours, mean, merge, moment, nearest, peak, percent, rate, trace, verdict, whoLines, windowOf } from "./admin-etat.js";
import { paintSchema, startSchema } from "./admin-schema.js";
import { watchTypography } from "./typographie.js";

const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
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
function say(text, ok) {      // le même message flottant que le reste de la page (enligne_admin.py, ADMIN_SCRIPT)
  if (typeof window.say === "function") { window.say(text, ok); return; }
  const m = $("#msg"); if (!m) return;
  m.textContent = text; m.className = ok ? "msg toast ok" : "msg toast"; m.hidden = !text;
}

// ------------------------------------------------------------------ l'état d'ensemble
// La page est dessinée une fois ; les relectures (toutes les 5 secondes) ne changent que ce qui a changé. Une sélection, une
// info-bulle ou un lien visé ne s'en vont plus au milieu du geste.
const said = new Map();
function put(key, html) {
  if (said.get(key) === html) return;
  said.set(key, html);
  $$(`[data-v="${key}"]`).forEach((el) => { el.innerHTML = html; });
}
const glyph = (path) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
// un dessin par état, pas seulement une couleur
const MARKS = { ok: glyph('<path d="M5 12.5l4.5 4.5L19 7.5"/>'), warn: glyph('<path d="M12 5v9M12 18.5h.01"/>'), bad: glyph('<path d="M7 7l10 10M17 7L7 17"/>'),
  unknown: glyph('<path d="M7 12h10"/>') };
const SPOKEN = { ok: "en ordre", warn: "à surveiller", bad: "en panne", unknown: "pas d'information" };

function frameHealth(list) {
  $("#sante").innerHTML = `<h2 class="sr">État du serveur</h2>
    <div class="sh-head"><span class="sh-mark" data-v="mark"></span><div role="status"><p class="sh-title" data-v="verdict"></p><p class="hint" data-v="detail"></p></div></div>
    <ul class="sh-list">${list.map((c) => { const tag = c.go ? "a" : "div";
      return `<li><${tag}${c.go ? ` href="#/${c.go}"` : ""} data-check="${c.id}"><span class="sh-mark" data-v="mark-${c.id}"></span><b>${esc(c.name)}</b><span data-v="text-${c.id}"></span></${tag}></li>`; }).join("")}</ul>`;
}
function paintHealth(list, lost = "") {
  const box = $("#sante"), v = lost ? { level: "bad", title: "Le serveur ne répond pas", text: lost.replace(/\.$/, "") } : verdict(list);
  box.dataset.level = v.level;
  box.classList.toggle("stale", Boolean(lost));
  put("mark", MARKS[v.level]);
  put("verdict", esc(v.title));
  put("detail", esc(v.text ? `${v.text}.` : v.level === "ok" ? `${count(list.filter((c) => c.level === "ok").length, "vérification")}, à l'instant.` : "Les vérifications se rempliront à mesure que tout se relie."));
  const alerts = list.filter((c) => c.level === "bad" || c.level === "warn").length + (lost ? 1 : 0);
  const badge = $('[data-count-of="serveur"]');
  if (badge) { badge.textContent = alerts; badge.hidden = !alerts; badge.dataset.level = v.level; }
  for (const c of list) {
    const el = $(`[data-check="${c.id}"]`);
    el.dataset.level = c.level;
    el.title = [SPOKEN[c.level], c.more].filter(Boolean).join(" : ");
    put(`mark-${c.id}`, MARKS[c.level]);
    put(`text-${c.id}`, esc(c.text));
  }
}

// ------------------------------------------------------------------ la machine
const row = (label, key, help = "") => `<dt${help ? ` title="${esc(help)}"` : ""}>${label}</dt><dd data-v="${key}">—</dd>`;
const tile = (id, title, body, cls = "") => `<section class="sv-tile ${cls}" data-tile="${id}"><header><h3>${title}</h3><span data-v="${id}-of"></span></header>${body}</section>`;
const figure = (id) => `<p class="sv-big"><b data-v="${id}">—</b><span data-v="${id}-more"></span></p>`;
const chart = (id) => `<figure class="ch" data-chart="${id}"><div class="ch-plot"><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${CHARTS[id].cols.map(([, tone]) =>
  `<path class="ch-area ${tone}"/><path class="ch-line ${tone}"/>`).join("")}</svg><span class="ch-top" data-v="${id}-top"></span><i class="ch-cross" hidden></i><div class="ch-tip" hidden></div></div>
  <div class="ch-hours" data-v="${id}-hours"></div></figure>`;
const key = (tone, label, id) => `<p><i class="key ${tone}"></i>${label} <b data-v="${id}">—</b></p>`;

// Une mesure : [heure, processeur %, mémoire %, reçu o/s, envoyé o/s]
const share = (v) => (isNum(v) ? `${int(v)} %` : "—");
const CHARTS = {
  cpu: { cols: [[1, "s1"]], top: () => 100, label: share, name: "Processeur" },
  mem: { cols: [[2, "s1"]], top: () => 100, label: share, name: "Mémoire" },
  net: { cols: [[3, "s1", "reçu"], [4, "s2", "envoyé"]], label: rate, name: "Réseau",
    top: (points, from) => ceiling(Math.max(peak(points, 3, from)?.[1] ?? 0, peak(points, 4, from)?.[1] ?? 0)) },
};
const STATES = { active: "en marche", inactive: "arrêté", failed: "en panne", activating: "démarre", deactivating: "s'arrête" };
const pill = (level, text) => `<span class="pill ${level}"><i></i>${text}</span>`;
const service = (state) => pill(state === "active" ? "ok" : state ? "bad" : "unknown", esc(STATES[state] || state || "inconnu"));

function frameMachine() {
  $("#supervision").innerHTML = [
    tile("cpu", "Processeur", `${figure("cpu")}${chart("cpu")}<dl class="kv">${row("Au plus haut", "cpu-peak", "La plus forte moyenne sur cinq minutes")}
      ${row("Charge (1, 5, 15 min)", "load", "Combien de tâches attendent le processeur : au-dessus du nombre de cœurs, il ne suit plus")}
      ${row("Pris par d'autres", "steal", "« Volé par l'hyperviseur » : le temps de processeur qu'Oracle donne à d'autres machines que la tienne")}</dl>`),
    tile("mem", "Mémoire", `${figure("mem")}${chart("mem")}<dl class="kv">${row("Disponible", "mem-free")}${row("Au plus haut", "mem-peak")}
      ${row("Secours (swap)", "swap", "Le bout de disque qui sert de mémoire quand elle est pleine")}</dl>`),
    tile("disk", "Disque", `${figure("disk")}<div data-v="disks"></div><dl class="kv">${row("Libre", "disk-free")}${row("Sauvegardes", "backups")}
      ${row("Espaces des membres", "spaces")}${row("Base du relais", "base")}</dl>`),
    tile("net", "Réseau", `<div class="sv-nets">${key("s1", "reçu", "rx")}${key("s2", "envoyé", "tx")}</div>${chart("net")}<dl class="kv">${row("Reçu, au plus haut", "rx-peak")}${row("Envoyé, au plus haut", "tx-peak")}</dl>`),
    tile("relay", "Relais Foulée", `<dl class="kv">${row("Service", "relay")}${row("S'en servent", "relay-who", "Qui a fait un geste dans Foulée ces cinq dernières minutes, toi à part : la mise à jour attend que ce soit fini")}
      ${row("Démarré", "relay-age")}${row("Mémoire", "relay-mem")}
      ${row("Tâches", "relay-threads", "Les fils d'exécution du programme")}${row("Fichiers ouverts", "relay-files")}</dl>`),
    tile("cloudflare", "Cloudflare", `<div class="sv-two"><dl class="kv">${row("Service", "cf-service", "Le programme cloudflared, sur le serveur")}${row("Tunnel", "cf-tunnel")}</dl><ul class="checks" data-v="cf-hosts"></ul></div>
      <p class="hint" data-v="cf-hint"></p>`, "wide"),
    tile("host", "Machine", `<dl class="kv">${row("Nom", "host")}${row("Système", "os")}${row("Noyau", "kernel")}${row("Architecture", "arch")}${row("Allumée depuis", "uptime")}</dl>`),
  ].join("");
  wireCharts();
}

const live = [];           // les lectures depuis que la page est ouverte : dix minutes, à la suite de l'historique
let kept = [];             // l'historique du serveur : une mesure toutes les cinq minutes, sur 24 heures
const at = (p, text) => (p ? `${text(p[1])}, ${moment(p[0])}` : "—");

function paintMachine(d) {
  const m = d.machine, cf = d.cloudflare, v = d.voisins, mem = m.memoire, data = m.donnees;
  const memory = percent(mem.utilisee, mem.total), now = Date.now() / 1000;
  live.push([now, m.cpu_pct, memory, m.rx_bps, m.tx_bps]);
  while (live.length && live[0][0] < now - 600) live.shift();
  const points = merge(kept, live);
  put("cpu", share(m.cpu_pct));
  put("cpu-of", m.coeurs ? count(m.coeurs, "cœur") : "");
  put("cpu-more", kept.length > 12 ? `${share(mean(kept, 1))} en moyenne` : "");
  put("cpu-peak", at(peak(points, 1), share));
  put("load", m.charge ? m.charge.map((x) => x.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })).join(" · ") : "—");
  put("steal", isNum(m.steal_pct) ? `${m.steal_pct.toLocaleString("fr-FR")} %` : "—");
  put("mem", share(memory));
  put("mem-more", mem.total ? `${bytes(mem.utilisee)} sur ${bytes(mem.total)}` : "");
  put("mem-free", bytes(mem.disponible));
  put("mem-peak", at(peak(points, 2), share));
  put("swap", mem.swap_total ? `${bytes(mem.swap_utilisee)} sur ${bytes(mem.swap_total)}` : "aucun");
  // plusieurs disques : le plus plein en grand, et chacun sa ligne
  const disks = m.disques.map((k) => ({ ...k, full: percent(k.utilise, k.utilise + k.libre) })), worstDisk = disks.reduce((a, b) => (b.full > (a?.full ?? -1) ? b : a), null);
  const tone = (p) => (p >= 95 ? "bad" : p >= 85 ? "warn" : "ok");
  put("disk", share(worstDisk?.full));
  put("disk-more", worstDisk ? `${bytes(worstDisk.utilise)} sur ${bytes(worstDisk.total)}` : "");
  put("disks", disks.map((k) => `${disks.length > 1 ? `<p class="meter-name"><b>${esc(k.chemin)}</b> ${share(k.full)}, ${bytes(k.libre)} libres</p>` : ""}<div class="meter ${tone(k.full)}"><i style="width:${Math.max(1, k.full || 0).toFixed(1)}%"></i></div>`).join(""));
  put("disk-free", bytes(worstDisk?.libre));
  put("backups", bytes(data.sauvegardes_taille));
  put("spaces", `${bytes(data.espaces_taille)}, ${count(data.espaces, "espace")}`);
  put("base", bytes(data.base_relais));
  put("rx", rate(m.rx_bps));
  put("tx", rate(m.tx_bps));
  put("rx-peak", at(peak(points, 3), rate));
  put("tx-peak", at(peak(points, 4), rate));
  put("relay", service(v.relais));
  put("relay-who", whoLines(d.presents).map(esc).join("<br>"));
  put("relay-age", isNum(m.processus.depuis_s) ? `il y a ${duration(m.processus.depuis_s)}` : "—");
  put("relay-mem", bytes(m.processus.memoire));
  put("relay-threads", int(m.processus.fils));
  put("relay-files", int(m.processus.fichiers_ouverts));
  put("cf-service", service(cf.service));
  put("cf-tunnel", cf.tunnel ? pill(cf.tunnel.pret ? "ok" : "bad", count(cf.tunnel.connexions ?? 0, "connexion")) : pill("unknown", "pas de mesure"));
  const seen = cf.exterieur || [];
  put("cf-hosts", seen.map((c) => `<li>${pill(c.joignable ? "ok" : "bad", esc(c.adresse))}<span>${c.joignable ? `${int(c.delai_ms)} ms${c.code === 200 ? "" : `, code ${c.code}`}` : esc(c.erreur || `code ${c.code}`)}</span></li>`).join(""));
  put("cf-hint", seen.length ? `Vu d'Internet, comme un membre : il y a ${int(cf.verifie_il_y_a_s)} s, puis chaque minute.` : "Les adresses se vérifient quand le domaine du club est connu.");
  put("host", esc(m.nom)); put("os", esc(m.systeme)); put("kernel", esc(m.noyau)); put("arch", esc(m.architecture));
  put("uptime", `${duration(m.depuis_s)}${isNum(m.temperature) ? `, ${int(m.temperature)} °C` : ""}`);
  drawCharts(points, now);
}

// ------------------------------------------------------------------ les courbes
let shown = { points: [], from: 0, to: 1 };
function drawCharts(points, now) {
  const [from, to] = windowOf(points, Math.max(now, points.at(-1)?.[0] ?? 0));
  shown = { points, from, to };
  const marks = hours(from, to), left = to - from < 5400 ? `il y a ${duration(to - from)}` : "";
  const axis = `${left ? `<span class="first">${left}</span>` : ""}${marks.map((h) => `<span style="left:${h.at.toFixed(1)}%">${h.text}</span>`).join("")}<span class="last">maintenant</span>`;
  for (const [id, c] of Object.entries(CHARTS)) {
    const box = $(`[data-chart="${id}"]`), top = c.top(points, from);
    c.cols.forEach(([col], i) => {
      const { line, area } = trace(points, col, { from, to, top });
      $$(".ch-area", box)[i].setAttribute("d", area);
      $$(".ch-line", box)[i].setAttribute("d", line);
    });
    put(`${id}-top`, c.label(top));
    put(`${id}-hours`, axis);
    const best = c.cols.map(([col, , name]) => `${name ? `${name} ` : ""}${at(peak(points, col, from), c.label)}`).join(" ; ");
    box.setAttribute("aria-label", `${c.name}, ${to - from > 80000 ? "24 dernières heures" : `${duration(to - from)} de mesures`}. Au plus haut : ${best}.`);
  }
}
/** Survoler (ou toucher) une courbe dit l'heure et la valeur. */
function wireCharts() {
  for (const box of $$("[data-chart]")) {
    const c = CHARTS[box.dataset.chart], plot = $(".ch-plot", box), cross = $(".ch-cross", box), tip = $(".ch-tip", box);
    const hide = () => { cross.hidden = tip.hidden = true; };
    const look = (e) => {
      const area = plot.getBoundingClientRect(), { points, from, to } = shown;
      const usable = points.filter((p) => p[0] >= from && c.cols.some(([col]) => isNum(p[col])));
      const p = nearest(usable, from + ((e.clientX - area.left) / area.width) * (to - from), Math.max(600, (to - from) / 40));
      if (!p) { hide(); return; }
      const x = (p[0] - from) / (to - from);
      cross.style.left = `${x * 100}%`;
      tip.innerHTML = `${c.cols.map(([col, tone, name]) => `<span>${name ? `<i class="key ${tone}"></i>` : ""}<b>${c.label(p[col])}</b>${name ? ` ${name}` : ""}</span>`).join("")}<small>${moment(p[0])}</small>`;
      cross.hidden = tip.hidden = false;
      tip.style.left = `${Math.min(Math.max(x * area.width, tip.offsetWidth / 2), area.width - tip.offsetWidth / 2)}px`;
    };
    plot.addEventListener("pointermove", look);
    plot.addEventListener("pointerdown", look);
    plot.addEventListener("pointerleave", hide);
  }
}

// ------------------------------------------------------------------ relire
let paused = false, visible = true, busy = false, readAt = 0, historyAt = 0, list = null;
async function refresh() {
  if (busy) return;
  busy = true;
  readAt = Date.now();
  try {
    if (readAt - historyAt > 3e5) { kept = (await call("GET", "/api/en-ligne/admin/supervision/historique")).points; historyAt = readAt; }
    const data = await call("GET", "/api/en-ligne/admin/supervision");
    const first = !list;
    list = checks(data);
    if (first) { frameHealth(list); frameMachine(); }
    paintHealth(list); paintMachine(data); paintSchema(data, list);
    put("read", `mis à jour à ${new Date().toLocaleTimeString("fr-FR")}`);
  } catch (err) {
    // « Failed to fetch » : le navigateur n'a pas eu de réponse du tout
    const why = err instanceof TypeError ? "Il redémarre peut-être, c'est l'affaire de quelques secondes" : err.message;
    if (list) paintHealth(list, why); else $("#sante").innerHTML = `<p class="hint">${esc(why)}</p>`;
  }
  busy = false;
}
/** Toutes les 5 secondes sous les yeux ; toutes les minutes depuis une autre rubrique, pour la pastille de la colonne. */
function tick() {
  if (paused || document.hidden || (!visible && Date.now() - readAt < 60000)) return;
  refresh();
}
function startSupervision() {
  startSchema();
  refresh();
  setInterval(tick, 5000);
  if ("IntersectionObserver" in window) {
    new IntersectionObserver((entries) => { visible = entries.some((e) => e.isIntersecting); if (visible) tick(); }).observe($("#serveur"));
  }
  document.addEventListener("visibilitychange", tick);
  $("#sv-pause").addEventListener("click", (e) => {
    paused = !paused;
    e.target.textContent = paused ? "Reprendre" : "Pause";
    $("#serveur").classList.toggle("paused", paused);
    if (!paused) refresh();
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
