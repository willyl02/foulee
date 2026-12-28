// « Mes parcours » : ceux que j'ai gardés, à rouvrir, renommer, ranger en favoris ou supprimer.
import * as api from "./api.js";
import * as E from "./editor.js";
import * as F from "./format.js";
import { icon, retour } from "./icons.js";
import { fichier } from "./parcours-course.js";
import { dplus, km, leJour, pct, shape } from "./parcours-outils.js";

const SORTS = [["date", "Les plus récents", (a, b) => (a.cree_le < b.cree_le ? 1 : -1)], ["court", "Du plus court au plus long", (a, b) => a.mesures.distance_m - b.mesures.distance_m],
  ["plat", "Du plus plat au plus vallonné", (a, b) => (a.mesures.dplus || 0) - (b.mesures.dplus || 0)], ["courus", "Les plus courus", (a, b) => (b.passages?.nombre || 0) - (a.passages?.nombre || 0)], ["nom", "Par nom", (a, b) => a.nom.localeCompare(b.nom, "fr")]];

const EMPTY = { tous: "Rien pour l'instant. Cherche des parcours sur la carte, puis « Enregistrer » sur celui qui te plaît.", favoris: "Aucun favori pour l'instant : touche l'étoile d'un parcours.",
  courus: "Aucun de tes parcours n'a encore été couru.", nouveaux: "Tu les as tous courus !" };
const FILTERS = [["tous", "Tous", () => true], ["favoris", "Favoris", (p) => p.favori], ["courus", "Déjà courus", (p) => p.passages], ["nouveaux", "Pas encore courus", (p) => !p.passages]];

export async function renderMesParcours(page, { toast }) {
  page.innerHTML = `<div class="pm"><p class="hint">Ouverture de tes parcours…</p></div>`;
  const root = page.firstElementChild;
  let list;
  try { list = (await api.get("/api/parcours", null, { fresh: true })).parcours; } catch (err) { root.innerHTML = `<p class="error">${F.escape(err.message)}</p>`; return; }
  let sort = "date"; let only = "tous";
  let searched = false;  // toutes mes sorties ont-elles été regardées ? avant, « pas encore couru » ne se dit pas
  const say = (err) => toast(err.message, { error: true });
  const today = F.isoDate(new Date());

  /** « Couru le 12 novembre, en 51:30 », « Couru 8 fois, la dernière hier » : ce qu'on cherche d'abord sur un parcours gardé. */
  function run(p) {
    const r = p.passages;
    if (!r) return searched ? `<small class="pm-neuf">${icon("run")}Pas encore couru</small>` : "";
    return r.nombre > 1 ? `<small class="pm-fait">${icon("check")}Couru ${r.nombre} fois, la dernière ${leJour(r.dernier)}</small><small>${icon("trophy")}Au mieux en ${F.chrono(r.meilleur_s)}</small>`
      : `<small class="pm-fait">${icon("check")}Couru ${leJour(r.dernier)}, en ${F.chrono(r.meilleur_s)}</small>`;
  }
  const planned = (p) => p.date_prevue >= today && !(p.passages?.dernier >= p.date_prevue);

  function draw() {
    const shown = list.filter(FILTERS.find(([k]) => k === only)[2]).sort(SORTS.find(([k]) => k === sort)[2]);
    const runs = list.reduce((n, p) => n + (p.passages?.nombre || 0), 0);
    root.innerHTML = `<header class="pm-tete"><div>${retour("#/parcours", "Parcours")}<h1>Mes parcours</h1>${list.length ? `<p>${list.length} parcours${runs ? `, courus ${runs} fois` : ""}</p>` : ""}</div>
      <div class="pc-ligne pm-outils"><a class="btn btn-primary" href="#/parcours">${icon("map")}Trouver un parcours</a><button type="button" class="btn" data-importer>${icon("upload")}Importer un GPX</button></div></header>
      ${list.length > 1 ? `<div class="pc-ligne pm-tri"><div class="pc-puces" role="group" aria-label="Lesquels montrer">${FILTERS.map(([k, label, keep]) => `<button type="button" class="pc-puce" data-filtre="${k}" aria-pressed="${k === only}">${label} <small>${list.filter(keep).length}</small></button>`).join("")}</div>
      <select data-tri aria-label="Ordre">${SORTS.map(([k, label]) => `<option value="${k}" ${k === sort ? "selected" : ""}>${label}</option>`).join("")}</select></div>` : ""}
      ${shown.length ? `<div class="pm-liste">${shown.map((p) => `<article class="pm-item" data-id="${p.id}">
        <a href="#/parcours?id=${p.id}" class="pm-ouvre">${shape(p.forme, 84)}<span><b>${F.escape(p.nom)}</b><span>${km(p.mesures.distance_m)} · ${dplus(p.mesures.dplus)} D+ · ${pct(p.mesures.chemin)} chemin</span>
          ${planned(p) ? `<small class="pm-prevu">${icon("calendar")}Prévu ${p.date_prevue === today ? "aujourd'hui" : F.escape(F.dateLong(p.date_prevue).toLowerCase())}</small>` : ""}${run(p)}${p.infos?.course ? `<small>${icon("flag")}${F.escape(p.infos.course.nom)}</small>` : ""}${p.envoi ? `<small>${icon("watch")}Sur ta montre</small>` : ""}${p.note ? `<small class="pm-note">${F.escape(p.note)}</small>` : ""}</span></a>
        <span class="pm-actions"><button type="button" class="btn btn-ghost icon-btn pc-etoile" data-etoile aria-pressed="${p.favori}" title="Favori" aria-label="Favori">${icon("star")}</button>
          <a class="btn btn-ghost icon-btn" href="#/parcours?id=${p.id}&retoucher=1" title="Retoucher" aria-label="Retoucher">${icon("edit")}</a>
          <a class="btn btn-ghost icon-btn" href="/api/parcours/mes/${p.id}/gpx" download title="Fichier GPX" aria-label="Fichier GPX">${icon("download")}</a>
          <button type="button" class="btn btn-ghost icon-btn" data-supprimer title="Supprimer" aria-label="Supprimer">${icon("trash")}</button></span></article>`).join("")}</div>`
    : `<p class="pm-rien">${EMPTY[list.length ? only : "tous"]}</p>`}`;
  }
  root.onchange = (e) => { if (e.target.matches("[data-tri]")) { sort = e.target.value; draw(); } };
  root.onclick = async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.filtre) { only = b.dataset.filtre; draw(); return; }
    if ("importer" in b.dataset) {
      const found = await fichier(toast);
      if (!found) return;
      try {
        const kept = await api.post("/api/parcours/mes", { nom: found.nom, points: found.points, sol: found.sol, traits: found.traits, infos: { source: "gpx" } });
        location.hash = `#/parcours?id=${kept.id}`; toast("Importé dans tes parcours.");
      } catch (err) { say(err); }
      return;
    }
    const p = list.find((x) => x.id === b.closest("[data-id]")?.dataset.id); if (!p) return;
    try {
      if ("etoile" in b.dataset) { const kept = await api.put(`/api/parcours/mes/${p.id}`, { favori: !p.favori }); p.favori = kept.favori; draw(); } else if ("supprimer" in b.dataset) {
        const stays = p.envoi?.marque === "coros";  // COROS ne laisse pas Foulée le retirer
        const ok = await E.confirm("Supprimer ce parcours ?", `« ${p.nom} » quittera ta liste${p.date_prevue ? `${p.envoi && !stays ? "," : " et"} ton calendrier` : ""}${p.envoi && !stays ? " et ta montre" : ""}.${stays ? " Dans ton appli COROS, il reste : supprime-le là-bas si tu n'en veux plus." : ""}`, "Supprimer");
        if (!ok) return;
        await api.del(`/api/parcours/mes/${p.id}`); list = list.filter((x) => x !== p); draw(); toast("Parcours supprimé.");
      }
    } catch (err) { say(err); }
  };
  draw();
  // combien de fois chacun a été couru : cherché dans les sorties, par petits bouts, pendant que la liste s'affiche déjà
  for (let turn = 0; turn < 20 && list.length && root.isConnected; turn += 1) {
    let found;
    try { found = await api.get("/api/parcours/passages", null, { fresh: true }); } catch { return; }
    if (!root.isConnected) return;
    list.forEach((p) => { p.passages = found.parcours[p.id] || null; });
    searched = found.complet;
    draw();
    if (searched) return;
  }
}
