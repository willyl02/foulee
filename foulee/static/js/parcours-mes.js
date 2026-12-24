// « Mes parcours » : ceux que j'ai gardés, à rouvrir, renommer, ranger en favoris ou supprimer.
import * as api from "./api.js";
import * as E from "./editor.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { fichier } from "./parcours-course.js";
import { dplus, km, pct, shape } from "./parcours-outils.js";

const SORTS = [["date", "Les plus récents", (a, b) => (a.cree_le < b.cree_le ? 1 : -1)], ["court", "Du plus court au plus long", (a, b) => a.mesures.distance_m - b.mesures.distance_m],
  ["plat", "Du plus plat au plus vallonné", (a, b) => (a.mesures.dplus || 0) - (b.mesures.dplus || 0)], ["courus", "Les plus courus", (a, b) => (b.passages?.nombre || 0) - (a.passages?.nombre || 0)], ["nom", "Par nom", (a, b) => a.nom.localeCompare(b.nom, "fr")]];

export async function renderMesParcours(page, { toast }) {
  page.innerHTML = `<div class="pm"><p class="hint">Ouverture de tes parcours…</p></div>`;
  const root = page.firstElementChild;
  let list;
  try { list = (await api.get("/api/parcours", null, { fresh: true })).parcours; } catch (err) { root.innerHTML = `<p class="error">${F.escape(err.message)}</p>`; return; }
  let sort = "date"; let only = false;
  const say = (err) => toast(err.message, { error: true });
  const today = F.isoDate(new Date());

  function draw() {
    const shown = list.filter((p) => !only || p.favori).sort(SORTS.find(([k]) => k === sort)[2]);
    root.innerHTML = `<header class="pm-tete"><div><h1>Mes parcours</h1><a href="#/parcours">${icon("left")}Retour à la carte</a></div>
      <div class="pc-ligne pm-outils"><button type="button" class="btn" data-importer>${icon("upload")}Importer un GPX</button><button type="button" class="btn" data-favoris aria-pressed="${only}">${icon("star")}Favoris</button>
      <select data-tri aria-label="Ordre">${SORTS.map(([k, label]) => `<option value="${k}" ${k === sort ? "selected" : ""}>${label}</option>`).join("")}</select></div></header>
      ${shown.length ? `<div class="pm-liste">${shown.map((p) => `<article class="pm-item" data-id="${p.id}">
        <a href="#/parcours?id=${p.id}" class="pm-ouvre">${shape(p.forme, 84)}<span><b>${F.escape(p.nom)}</b><span>${km(p.mesures.distance_m)} · ${dplus(p.mesures.dplus)} D+ · ${pct(p.mesures.chemin)} chemin</span>
          ${p.date_prevue && p.date_prevue >= today ? `<small>${icon("calendar")}Prévu ${F.escape(F.dateLong(p.date_prevue).toLowerCase())}</small>` : ""}${p.infos?.course ? `<small>${icon("flag")}${F.escape(p.infos.course.nom)}</small>` : ""}${p.passages ? `<small>${icon("sync")}${p.passages.nombre > 1 ? `Couru ${p.passages.nombre} fois, au mieux en ${F.chrono(p.passages.meilleur_s)}` : `Couru une fois, en ${F.chrono(p.passages.meilleur_s)}`}</small>` : ""}${p.envoi ? `<small>${icon("watch")}Sur ta montre</small>` : ""}${p.note ? `<small class="pm-note">${F.escape(p.note)}</small>` : ""}</span></a>
        <span class="pm-actions"><button type="button" class="btn btn-ghost icon-btn pc-etoile" data-etoile aria-pressed="${p.favori}" title="Favori" aria-label="Favori">${icon("star")}</button>
          <a class="btn btn-ghost icon-btn" href="#/parcours?id=${p.id}&retoucher=1" title="Retoucher" aria-label="Retoucher">${icon("edit")}</a>
          <a class="btn btn-ghost icon-btn" href="/api/parcours/mes/${p.id}/gpx" download title="Fichier GPX" aria-label="Fichier GPX">${icon("download")}</a>
          <button type="button" class="btn btn-ghost icon-btn" data-supprimer title="Supprimer" aria-label="Supprimer">${icon("trash")}</button></span></article>`).join("")}</div>`
    : `<p class="pm-rien">${only ? "Aucun favori pour l'instant : touche l'étoile d'un parcours." : "Rien pour l'instant. Cherche des parcours sur la carte, puis « Enregistrer » sur celui qui te plaît."}</p>`}`;
  }
  root.onchange = (e) => { if (e.target.matches("[data-tri]")) { sort = e.target.value; draw(); } };
  root.onclick = async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if ("favoris" in b.dataset) { only = !only; draw(); return; }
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
        const ok = await E.confirm("Supprimer ce parcours ?", `« ${p.nom} » quittera ta liste${p.date_prevue ? ", ton calendrier" : ""}${p.envoi ? " et ta montre" : ""}.`, "Supprimer");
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
    list.forEach((p) => { p.passages = found.parcours[p.id]; });
    draw();
    if (found.complet) return;
  }
}
