// Page d'administration, rubrique « Serveur » : le schéma de qui parle à qui. Trois dispositions des mêmes boîtes, avec les
// mêmes identifiants : en panorama (grand écran), en largeur, et en hauteur (téléphone). Une seule est dans la page à la fois,
// choisie sur la place qu'elle a ; les pastilles suivent les vérifications (admin-etat.js).
import { count, int } from "./format.js";
import { bytes, duration, moment, percent, worst } from "./admin-etat.js";

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const C = { membre: "#3b82f6", claude: "#d97757", cf: "#f48120", vm: "#d3263a", gh: "#9aa4ad", px: "#1fae7b",
  garmin: "#1aa0dc", coros: "#f2555f", mail: "#0b996e", ntfy: "#3fae9a", wi: "#a3adb8" };

function node(id, x, y, w, h, color, title, lines = [], status = true) {
  const r = 14;
  return `<g class="sc-node" id="nd-${id}">
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" class="sc-box" style="--c:${color}"/>
    <path d="M${x} ${y + r} A${r} ${r} 0 0 1 ${x + r} ${y} H${x + w - r} A${r} ${r} 0 0 1 ${x + w} ${y + r}" fill="none"
      stroke="${color}" stroke-width="3"/>
    <text x="${x + 16}" y="${y + 30}" class="sc-title">${esc(title)}</text>
    ${status ? `<circle cx="${x + w - 18}" cy="${y + 25}" r="6" class="st unknown" id="st-${id}"><title>état inconnu</title></circle>` : ""}
    ${lines.map((l, i) => `<text x="${x + 16}" y="${y + 51 + i * 17}" class="sc-line"${l.id ? ` id="${l.id}"` : ""}>${esc(l.t ?? l)}</text>`).join("")}
  </g>`;
}
function flow(d, cls = "", label = "", lx = 0, ly = 0, anchor = "middle") {
  return `<path d="${d}" class="sc-flow ${cls}"/>${label ? `<text x="${lx}" y="${ly}" text-anchor="${anchor}" class="sc-label">${label}</text>` : ""}`;
}
const zone = (x, y, text) => `<text x="${x}" y="${y}" text-anchor="middle" class="sc-zone">${text}</text>`;
const MARKER = `<defs><marker id="ar" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7"
  orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10z" class="sc-arrow"/></marker></defs>`;

// Les boîtes, communes aux trois dispositions (position et taille à part)
const NODES = {
  web: [C.membre, "Foulée en ligne", ["navigateur, téléphone", "app.foulee-coach.com"], false],
  claude: [C.claude, "Claude", ["claude.ai, appli, téléphone", "connecteur Foulée (/mcp)"], false],
  montre: [C.garmin, "Montre Garmin", ["séances, sommeil, santé", "→ Garmin Connect"], false],
  montrecoros: [C.coros, "Montre COROS", ["séances, sommeil, santé", "→ l'appli COROS"], false],
  cloudflare: [C.cf, "Cloudflare", [{ t: "protège www, app et relais", id: "cf-l1" }, { t: "HTTPS, contre les attaques", id: "cf-l2" },
    { t: "le tunnel arrive ici : aucun port ouvert", id: "cf-l3" }]],
  vm: [C.vm, "Oracle Cloud : le serveur", [{ t: "Machine « Always Free »", id: "vm-l1" },
    "Relais : comptes, coachs, séances, messages", "Foulée en ligne : l'espace de chacun", "Site vitrine, parcours, sauvegardes",
    { t: "…", id: "vm-live" }, { t: "", id: "vm-up" }]],
  github: [C.gh, "GitHub", ["les versions de Foulée", { t: "mise à jour chaque nuit", id: "gh-l2" }]],
  drive: [C.px, "Google Drive", ["copie chiffrée, la nuit", { t: "…", id: "drive-l2" }]],
  brevo: [C.mail, "Brevo : e-mails", [{ t: "inscriptions, notifications", id: "mail-l1" }]],
  ntfy: [C.ntfy, "Notifications", ["Google, Apple, Mozilla… ou ntfy"], false],
  withings: [C.wi, "Withings", ["balance, tension, sommeil"], false],
  garmin: [C.garmin, "Garmin", ["les données arrivent (push)", "les séances partent aux montres", { t: "", id: "garmin-l3" }]],
  // COROS ne prévient pas : c'est le serveur qui va lire, puis qui dépose les séances
  coros: [C.coros, "COROS", ["Foulée va lire, toutes les 20 min", "les séances partent aux montres", { t: "", id: "coros-l3" }]],
};
const box = (id, x, y, w, h) => { const [color, title, lines, status] = NODES[id]; return node(id, x, y, w, h, color, title, lines, status); };
const svg = (w, h, cls, body) => `<svg viewBox="0 0 ${w} ${h}" class="sc ${cls}" role="img"
  aria-label="Schéma : les membres, Cloudflare, le serveur de Foulée et les services qu'il appelle">${MARKER}${body}</svg>`;

function panoSchema() {
  return svg(1560, 512, "pano", `
  ${zone(123, 18, "LES MEMBRES")}${zone(757, 18, "INTERNET")}${zone(1424, 18, "LES SERVICES")}
  <rect x="318" y="30" width="878" height="364" rx="18" class="sc-cloud"/>
  ${box("web", 8, 40, 230, 88)}${box("claude", 8, 152, 230, 88)}${box("montre", 8, 298, 230, 88)}${box("montrecoros", 8, 404, 230, 88)}
  ${box("cloudflare", 340, 82, 330, 110)}${box("vm", 790, 44, 384, 164)}
  ${box("github", 790, 294, 184, 84)}${box("drive", 990, 294, 184, 84)}
  ${box("brevo", 1296, 40, 256, 68)}${box("ntfy", 1296, 122, 256, 68)}${box("withings", 1296, 204, 256, 68)}${box("garmin", 1296, 286, 256, 100)}${box("coros", 1296, 400, 256, 100)}
  <g class="sc-flows">
    ${flow("M238 84 C288 84 288 120 340 120", "both", "HTTPS", 293, 90)}
    ${flow("M238 196 C288 196 288 158 340 158", "", "MCP", 293, 198)}
    ${flow("M670 137 H790", "tunnel both", "tunnel chiffré", 730, 124)}
    ${flow("M882 294 V208", "", "mise à jour", 890, 256, "start")}
    ${flow("M1082 208 V294", "", "sauvegardes", 1090, 256, "start")}
    ${flow("M1174 70 H1296", "", "e-mails", 1235, 62)}
    ${flow("M1174 96 C1240 96 1240 156 1296 156")}
    ${flow("M1174 120 C1240 120 1240 238 1296 238", "both")}
    ${flow("M1296 312 C1240 312 1240 144 1174 144", "", "données", 1254, 276, "start")}
    ${flow("M1174 168 C1236 168 1236 340 1296 340", "", "séances", 1240, 330, "end")}
    ${flow("M1174 194 C1216 194 1216 432 1296 432", "both")}
    ${flow("M238 342 H278 V410 H1262 V368 H1296", "", "synchro de la montre (Bluetooth, téléphone)", 560, 404)}
    ${flow("M238 466 H1296", "", "synchro de la montre (Bluetooth, téléphone)", 560, 460)}
  </g>`);
}

function wideSchema() {
  return svg(1136, 632, "", `
  ${zone(135, 18, "LES MEMBRES")}${zone(550, 18, "INTERNET")}${zone(975, 18, "LES SERVICES")}
  <rect x="300" y="28" width="500" height="546" rx="18" class="sc-cloud"/>
  ${box("web", 20, 40, 230, 92)}${box("claude", 20, 160, 230, 88)}${box("montre", 20, 360, 230, 86)}${box("montrecoros", 20, 476, 230, 86)}
  ${box("cloudflare", 330, 40, 440, 112)}${box("vm", 330, 214, 440, 170)}
  ${box("github", 330, 470, 205, 88)}${box("drive", 565, 470, 205, 88)}
  ${box("brevo", 850, 40, 250, 72)}${box("ntfy", 850, 130, 250, 72)}${box("withings", 850, 220, 250, 72)}
  ${box("garmin", 850, 330, 250, 104)}${box("coros", 850, 454, 250, 104)}
  <g class="sc-flows">
    ${flow("M250 86 H330", "both", "HTTPS", 290, 78)}
    ${flow("M250 204 C292 204 292 124 330 124", "", "MCP", 284, 172)}
    ${flow("M550 152 V214", "tunnel both", "tunnel chiffré", 560, 187, "start")}
    ${flow("M432 470 V384", "", "mise à jour", 440, 432, "start")}
    ${flow("M668 384 V470", "", "sauvegardes", 676, 432, "start")}
    ${flow("M770 238 C812 238 812 76 850 76", "", "e-mails", 818, 160)}
    ${flow("M770 258 C820 258 820 166 850 166")}
    ${flow("M770 278 C826 278 826 256 850 256", "both")}
    ${flow("M850 356 C814 356 814 304 770 304", "", "données", 812, 318, "start")}
    ${flow("M770 334 C810 334 810 392 850 392", "", "séances", 846, 449, "end")}
    ${flow("M770 362 C800 362 800 486 850 486", "both")}
    ${flow("M250 519 H276 V592 H975 V558", "", "synchro des montres (Bluetooth, téléphone)", 620, 586)}
    ${flow("M20 403 H8 V618 H1126 V382 H1100")}
  </g>`);
}

function tallSchema() {
  return svg(440, 1100, "tall", `
  ${zone(220, 16, "LES MEMBRES")}
  ${box("web", 10, 26, 205, 92)}${box("claude", 225, 26, 205, 92)}
  <rect x="4" y="140" width="424" height="508" rx="16" class="sc-cloud"/>
  ${zone(220, 160, "INTERNET")}
  ${box("cloudflare", 16, 174, 400, 112)}${box("vm", 16, 328, 400, 172)}
  ${box("github", 16, 548, 190, 86)}${box("drive", 226, 548, 190, 86)}
  ${zone(220, 676, "LES SERVICES")}
  ${box("brevo", 10, 688, 205, 72)}${box("ntfy", 225, 688, 205, 72)}
  ${box("withings", 10, 770, 420, 72)}
  ${box("garmin", 10, 854, 205, 106)}${box("coros", 225, 854, 205, 106)}
  ${box("montre", 10, 1000, 205, 92)}${box("montrecoros", 225, 1000, 205, 92)}
  <g class="sc-flows">
    ${flow("M112 118 V174", "both", "HTTPS", 120, 152, "start")}
    ${flow("M327 118 V174", "", "MCP", 335, 152, "start")}
    ${flow("M216 286 V328", "tunnel both", "tunnel chiffré", 234, 311, "start")}
    ${flow("M111 548 V500", "", "mise à jour", 119, 528, "start")}
    ${flow("M321 500 V548", "", "sauvegardes", 329, 528, "start")}
    ${flow("M416 420 H433 V688", "both", "e-mails, données, séances", 426, 664, "end")}
    ${flow("M112 1000 V960", "", "synchro", 120, 985, "start")}
    ${flow("M327 1000 V960", "", "synchro", 335, 985, "start")}
  </g>`);
}

let shape = null, last = null;
const place = () => document.querySelector("#schema");

/** La disposition qui tient dans la place donnée ; rien tant que la rubrique est fermée. */
function draw() {
  const width = place().clientWidth;
  if (!width) return;
  const next = width < 760 ? "tall" : width < 1240 ? "wide" : "pano";
  if (next === shape) return;
  shape = next;
  place().innerHTML = { tall: tallSchema, wide: wideSchema, pano: panoSchema }[next]();
  if (last) paintSchema(...last);
}

function dot(id, level, title) {
  const el = document.getElementById(`st-${id}`);
  if (!el) return;
  el.setAttribute("class", `st ${level}`);
  el.querySelector("title").textContent = title;
}
const write = (id, text) => { const el = document.getElementById(id); if (el && text) el.textContent = text; };

export function paintSchema(d, list) {
  last = [d, list];
  const m = d.machine, cf = d.cloudflare, by = Object.fromEntries(list.map((c) => [c.id, c]));
  const seen = cf.exterieur || [];
  const disk = m.disques?.[0], share = (v) => (v == null ? "—" : `${Math.round(v)} %`);
  dot("cloudflare", by.exterieur.level, by.exterieur.text);
  if (seen.length) write("cf-l2", seen.map((c) => `${c.adresse.split(".")[0]} ${c.joignable ? `✓ ${int(c.delai_ms)} ms` : "✗"}`).join("   "));
  if (cf.tunnel) write("cf-l3", `tunnel : ${count(cf.tunnel.connexions ?? 0, "connexion")}, aucun port ouvert`);
  dot("vm", worst(by.relais.level, by.machine.level), `${by.relais.text} ; ${by.machine.text}`);
  write("vm-l1", [m.systeme, m.architecture, m.coeurs && `${m.coeurs} cœur${m.coeurs > 1 ? "s" : ""}`].filter(Boolean).join(", "));
  write("vm-live", `processeur ${share(m.cpu_pct)}   mémoire ${share(percent(m.memoire.utilisee, m.memoire.total))}   disque ${share(disk && percent(disk.utilise, disk.utilise + disk.libre))}`);
  write("vm-up", `allumé depuis ${duration(m.depuis_s)}, ${bytes(disk?.libre)} libres`);
  dot("github", by.maj.level, by.maj.text);
  if (d.voisins.mise_a_jour) write("gh-l2", moment(d.voisins.mise_a_jour.horodatage));
  dot("drive", by.copie.level, by.copie.text);
  write("drive-l2", d.voisins.drive?.dernier ? moment(d.voisins.drive.dernier) : by.copie.text);
  dot("brevo", by.courriel.level, by.courriel.text);
  if (!d.voisins.courriel) write("mail-l1", "pas encore configuré");
  dot("garmin", by.garmin.level, by.garmin.text);
  if (d.voisins.garmin_dernier_envoi?.le) write("garmin-l3", moment(d.voisins.garmin_dernier_envoi.le));
  const { relies = 0, refus = 0 } = d.voisins.coros || {};
  const linked = relies ? `${count(relies, "compte relié", "comptes reliés")}${refus ? `, ${refus} à relier de nouveau` : ""}` : "aucun compte relié";
  dot("coros", !relies ? "unknown" : refus ? "warn" : "ok", linked);
  write("coros-l3", linked);
}

export function startSchema() {
  draw();
  if ("ResizeObserver" in window) new ResizeObserver(draw).observe(place());
}
