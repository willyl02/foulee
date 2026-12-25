// « Organigramme » (coach) : le coach en tête, ses groupes de niveau et, sous chacun, ses élèves rangés par VMA.
// Au-dessus, la règle des VMA : les bandes des groupes et un point par élève, à sa VMA. Mêmes données que
// « Groupes et séances types » (relais : club.level_page) ; la VMA retenue est celle du test au club, sinon celle que
// l'élève partage.
import * as F from "./format.js";
import { icon } from "./icons.js";
import { avatar, fail, initials, loading, rget } from "./coach-ui.js";
import { levelRange } from "./coach-reglages.js";

const vmaText = (s) => (F.isNum(s.vma_kmh) ? `${F.dec1(s.vma_kmh)} km/h` : "VMA inconnue");
const byVma = (a, b) => (b.vma_kmh || 0) - (a.vma_kmh || 0) || a.nom.localeCompare(b.nom, "fr");
const color = (level) => `lv-${F.escape(level?.couleur || "gris")}`;

function studentNode(s) {
  const tags = [
    s.vma_source === "test" ? '<span class="oc-tag" title="VMA de ton test au club">test</span>' : "",
    s.niveau_force ? '<span class="oc-tag" title="Placé à la main dans ce groupe">à la main</span>' : "",
    s.actif ? "" : '<span class="oc-tag off">désactivé</span>',
  ].join("");
  return `<a class="oc-node oc-kid${s.actif ? "" : " off"}" href="#/coach/eleve/${s.id}" title="Ouvrir la fiche ${F.de(s.nom)}${F.escape(s.nom)}">
    ${avatar(s.nom, { size: "sm" })}<span><b>${F.escape(s.nom)}</b><small>${F.escape(vmaText(s))}${tags}</small></span></a>`;
}

function branch(level, members) {
  const vmas = members.map((m) => m.vma_kmh).filter(F.isNum);
  const head = level
    ? `<div class="oc-node oc-group ${color(level)}"><span><b>${F.escape(level.nom)}</b>
        <small>${F.escape(levelRange(level))}</small>
        <small>${members.length} élève${members.length > 1 ? "s" : ""}${vmas.length ? ` · moyenne ${F.dec1(vmas.reduce((a, v) => a + v, 0) / vmas.length)} km/h` : ""}</small></span>
        <a class="oc-send" href="#/coach/proposer?groupe=${level.id}" title="Proposer une séance à ce groupe">${icon("plus")}</a></div>`
    : `<div class="oc-node oc-group oc-none"><span><b>Sans groupe</b><small>VMA inconnue ou hors des bornes</small>
        <small>${members.length} élève${members.length > 1 ? "s" : ""}</small></span></div>`;
  const kids = members.length
    ? `<div class="oc-kids">${[...members].sort(byVma).map(studentNode).join("")}</div>`
    : '<p class="oc-empty">Personne pour l\'instant.</p>';
  return `<div class="oc-col ${level ? color(level) : "oc-none"}">${head}${kids}</div>`;
}

/** La règle des VMA : une bande par groupe, un point par élève (empilés quand ils se touchent). */
function ruler(levels, students, width) {
  const known = students.filter((s) => F.isNum(s.vma_kmh));
  if (!known.length) return "";
  const bounds = levels.flatMap((g) => [g.vma_min, g.vma_max]).filter(F.isNum);
  const all = [...known.map((s) => s.vma_kmh), ...bounds];
  let lo = Math.floor(Math.min(...all) - 0.5);
  let hi = Math.ceil(Math.max(...all) + 0.5);
  if (hi - lo < 6) { const pad = (6 - (hi - lo)) / 2; lo = Math.floor(lo - pad); hi = Math.ceil(hi + pad); }
  const x = (v) => ((Math.min(Math.max(v, lo), hi) - lo) / (hi - lo)) * 100;
  const bands = levels.map((g) => {
    const a = x(F.isNum(g.vma_min) ? g.vma_min : lo);
    const b = x(F.isNum(g.vma_max) ? g.vma_max : hi);
    return b > a ? `<div class="oc-band ${color(g)}" style="left:${a.toFixed(2)}%;width:${(b - a).toFixed(2)}%" title="${F.escape(`${g.nom} : ${levelRange(g)}`)}"><span>${F.escape(g.nom)}</span></div>` : "";
  }).join("");
  // Points de gauche à droite ; un point qui toucherait le précédent de sa ligne passe à la ligne du dessous
  const gap = Math.max(2.2, (30 / Math.max(width, 320)) * 100);
  const rows = [];
  const dots = [...known].sort((a, b) => a.vma_kmh - b.vma_kmh).map((s) => {
    const left = x(s.vma_kmh);
    let row = rows.findIndex((last) => left - last >= gap);
    if (row < 0) { rows.push(left); row = rows.length - 1; } else rows[row] = left;
    return `<a class="oc-dot ${color(s.niveau)}${s.actif ? "" : " off"}" href="#/coach/eleve/${s.id}" style="left:${left.toFixed(2)}%;top:${row * 32}px"
      title="${F.escape(`${s.nom} · ${vmaText(s)}${s.vma_source === "test" ? " (test)" : ""} · ${s.niveau ? s.niveau.nom : "sans groupe"}`)}">${F.escape(initials(s.nom))}</a>`;
  }).join("");
  const step = hi - lo > 12 ? 2 : 1;
  const ticks = [];
  for (let v = lo; v <= hi; v += 1) {
    ticks.push(`<span class="oc-tick${(v - lo) % step ? " minor" : ""}" style="left:${x(v).toFixed(2)}%">${(v - lo) % step ? "" : `<i>${v}</i>`}</span>`);
  }
  const unknown = students.length - known.length;
  return `<section class="coach-card oc-ruler-card">
    <div class="co-card-head"><h2>${icon("gauge")}La règle des VMA</h2><span class="hint">${known.length} élève${known.length > 1 ? "s" : ""} placé${known.length > 1 ? "s" : ""}${unknown ? ` · ${unknown} sans VMA` : ""}</span></div>
    <div class="oc-ruler"><div class="oc-bands">${bands}</div>
      <div class="oc-dots" style="height:${rows.length * 32 + 4}px">${dots}</div>
      <div class="oc-axis">${ticks.join("")}</div></div>
    <p class="hint">km/h · chaque point est un élève, à sa VMA (celle de ton test au club, sinon celle qu'il partage) ; un clic ouvre sa fiche.</p>
  </section>`;
}

export async function renderOrgChart(ctx) {
  const { page, me } = ctx;
  page.innerHTML = `${ctx.head("<h1>Organigramme</h1>", "<span>Ton groupe, rangé par niveau de VMA</span>")}${ctx.tabs("organigramme")}<div class="co-page wide">${loading()}</div>`;
  const box = page.querySelector(".co-page");
  let data;
  try { data = await rget("niveaux"); } catch (err) { box.innerHTML = fail(err.message); return; }
  const levels = data.niveaux || [];
  const students = data.eleves || [];
  const sections = levels.map((g) => [g, students.filter((s) => s.niveau?.id === g.id)]);
  const alone = students.filter((s) => !s.niveau || !levels.some((g) => g.id === s.niveau.id));
  if (alone.length || !levels.length) sections.push([null, alone]);
  const shown = sections.filter(([g, members]) => g || members.length);
  box.innerHTML = `
    ${ruler(levels, students, box.clientWidth)}
    <section class="coach-card oc-card">
      <div class="oc-scroll"><div class="oc-tree">
        <div class="oc-node oc-root">${avatar(me.nom, { size: "lg" })}<span><b>${F.escape(me.nom)}</b>
          <small>Coach · ${students.length} élève${students.length > 1 ? "s" : ""}${levels.length ? ` · ${levels.length} groupe${levels.length > 1 ? "s" : ""}` : ""}</small></span></div>
        ${shown.length ? `<div class="oc-cols${shown.length === 1 ? " single" : ""}">${shown.map(([g, m]) => branch(g, m)).join("")}</div>` : ""}
      </div></div>
      ${students.length ? "" : `<p class="computed">${icon("club")}<span>Pas encore d'élève : invite-les depuis « Mes élèves », avec un code.</span></p>`}
      ${levels.length ? "" : `<p class="hint">Crée tes groupes de niveau dans <a href="#/coach/reglages">Groupes et séances types</a> (ou « Proposer des groupes ») : tes élèves s'y rangent ici, par VMA.</p>`}
    </section>`;
}
