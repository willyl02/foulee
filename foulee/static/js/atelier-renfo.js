// L'Atelier, côté renfo : le catalogue d'exercices (la base de Garmin en français, le matériel, les muscles), le
// sélecteur d'exercices (recherche, muscle, famille, mon matériel), et « Mon matériel ».
import * as api from "./api.js";
import { openDialog } from "./editor.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { gearOk, gearPicker, gearText } from "./renfo-materiel.js";

const fold = (text) => String(text || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
const MAX_SHOWN = 60;
// Les muscles qu'un coureur ne devrait jamais oublier (carte de l'Atelier : « à compléter »)
export const RUNNER_MUSCLES = ["fessiers", "ischios", "mollets", "quadriceps", "abdos", "lombaires"];

/** Le catalogue, chargé une fois : exercices, familles, muscles, objectifs des séances proposées. */
export async function loadCatalogue() {
  const cat = await api.get("/api/renfo/catalogue");
  cat.byKey = new Map(cat.exercices.filter((e) => e.cle).map((e) => [e.cle, e]));
  cat.byName = new Map(cat.exercices.map((e) => [fold(e.nom), e]));
  cat.labels = Object.fromEntries((cat.options?.materiel || []).map((g) => [g.cle, g.libelle]));
  cat.muscleNames = Object.fromEntries(cat.muscles.map((m) => [m.cle, m.nom]));
  cat.familyNames = Object.fromEntries(cat.familles.map((f) => [f.cle, f.nom]));
  return cat;
}

/** L'exercice du catalogue d'une ligne de séance : par sa clé Garmin, sinon par son nom. */
export function entryOf(cat, e) {
  if (!cat || !e) return null;
  const byKey = e.garmin && cat.byKey.get(e.garmin);
  if (byKey && fold(byKey.nom) === fold(e.nom)) return byKey;
  return cat.byName.get(fold(e.nom)) || null;
}

export const mainMuscles = (entry) => Object.entries(entry?.muscles || {}).filter(([, w]) => w >= 1).map(([m]) => m);
export const allMuscles = (entry) => Object.keys(entry?.muscles || {});

/** Les exercices qui passent les filtres, les conseillés et ceux qu'on peut faire d'abord. */
export function search(cat, f, gear) {
  const words = fold(f.q).split(/\s+/).filter(Boolean);
  const out = cat.exercices.filter((e) => {
    if (!f.mobilite && e.mobilite) return false;
    if (f.famille && e.famille !== f.famille) return false;
    if (f.muscle && !((e.muscles[f.muscle] || 0) >= (f.secondaires ? 0.5 : 1))) return false;
    if (f.mine && gear != null && !gearOk(e.materiel, gear)) return false;
    if (words.length) {
      const hay = fold(`${e.nom} ${gearText(e.materiel, cat.labels)} ${Object.keys(e.muscles).map((m) => cat.muscleNames[m]).join(" ")} ${cat.familyNames[e.famille] || ""}`);
      if (!words.every((w) => hay.includes(w))) return false;
    }
    return true;
  });
  // le nom qui contient la recherche d'abord, puis les conseillés, ceux qu'on peut faire, le muscle en principal
  const inName = (e) => (words.length && words.every((w) => fold(e.nom).includes(w)) ? 0 : 3);
  const rank = (e) => inName(e) + (e.conseille ? 0 : 2) + (gearOk(e.materiel, gear) ? 0 : 4) + (f.muscle ? 1 - (e.muscles[f.muscle] || 0) : 0);
  return out.sort((a, b) => rank(a) - rank(b) || a.niveau - b.niveau || a.nom.localeCompare(b.nom, "fr"));
}

/** Le panneau « Ajouter un exercice ». f : filtres (modifiés sur place). onAdd(entry | null) ; onPreview(entry | null). */
export function drawPicker(box, cat, f, gear, { onAdd, onPreview, onFilters, onClose }) {
  box.innerHTML = `<div class="xp-bar">
      <label class="xp-search">${icon("search")}<input type="search" data-xq placeholder="Chercher : squat, élastique, fessiers…" value="${F.escape(f.q)}" aria-label="Chercher un exercice"></label>
      <select data-xmuscle aria-label="Muscle"><option value="">Tous les muscles</option>${cat.muscles.map((m) => `<option value="${m.cle}" ${f.muscle === m.cle ? "selected" : ""}>${F.escape(m.nom)}</option>`).join("")}</select>
      <select data-xfam aria-label="Famille de mouvement"><option value="">Toutes les familles</option>${cat.familles.map((x) => `<option value="${x.cle}" ${f.famille === x.cle ? "selected" : ""}>${F.escape(x.nom)}</option>`).join("")}</select>
    </div>
    <div class="xp-opts">
      ${gear != null ? `<label class="check"><input type="checkbox" data-xmine ${f.mine ? "checked" : ""}>Avec mon matériel seulement</label>` : ""}
      <label class="check"><input type="checkbox" data-xmob ${f.mobilite ? "checked" : ""}>Échauffement, mobilité, étirements</label>
      ${f.muscle ? `<label class="check"><input type="checkbox" data-xsec ${f.secondaires ? "checked" : ""}>Muscle secondaire aussi</label>` : ""}
    </div>
    <div class="xp-list" data-xlist></div>
    <div class="xp-foot"><button type="button" class="btn btn-ghost btn-small" data-xfree>${icon("edit")}Un autre exercice, à écrire</button>
      <button type="button" class="btn btn-ghost btn-small" data-xclose>${icon("close")}Fermer</button></div>`;
  const list = box.querySelector("[data-xlist]");
  let found = [];
  const results = () => {
    found = search(cat, f, gear);
    const shown = found.slice(0, MAX_SHOWN);
    list.innerHTML = shown.length ? shown.map((e, i) => {
      const ok = gearOk(e.materiel, gear);
      const main = mainMuscles(e).map((m) => cat.muscleNames[m]).join(", ");
      return `<button type="button" class="xp-item${ok ? "" : " xp-nogear"}" data-xi="${i}">
        <span class="xp-name">${e.conseille ? `<b class="xp-star" title="Conseillé pour les coureurs">${icon("star")}</b>` : ""}<b>${F.escape(e.nom)}</b><i class="xp-lvl" title="Niveau ${e.niveau} sur 3">${"●".repeat(e.niveau)}${"○".repeat(3 - e.niveau)}</i></span>
        <small>${main ? `${F.escape(main)} · ` : ""}${F.escape(e.materiel_texte && e.conseille ? e.materiel_texte : gearText(e.materiel, cat.labels))}${ok ? "" : " · matériel manquant"}</small>
        <span class="xp-add" aria-hidden="true">${icon("plus")}</span></button>`;
    }).join("") + (found.length > MAX_SHOWN ? `<p class="hint">${found.length - MAX_SHOWN} autres : précise ta recherche.</p>` : "")
      : `<p class="hint">Aucun exercice avec ces filtres${f.mine && gear != null ? " et ton matériel" : ""}.</p>`;
  };
  results();
  const refilter = () => { onFilters?.(f); results(); };
  box.querySelector("[data-xq]").addEventListener("input", (e) => { f.q = e.target.value; refilter(); });
  box.querySelector("[data-xmuscle]").addEventListener("change", (e) => { f.muscle = e.target.value; drawPicker(box, cat, f, gear, { onAdd, onPreview, onFilters, onClose }); onFilters?.(f); });
  box.querySelector("[data-xfam]").addEventListener("change", (e) => { f.famille = e.target.value; refilter(); });
  box.querySelector("[data-xmine]")?.addEventListener("change", (e) => { f.mine = e.target.checked; refilter(); });
  box.querySelector("[data-xmob]").addEventListener("change", (e) => { f.mobilite = e.target.checked; refilter(); });
  box.querySelector("[data-xsec]")?.addEventListener("change", (e) => { f.secondaires = e.target.checked; refilter(); });
  list.addEventListener("click", (e) => {
    const item = e.target.closest("[data-xi]");
    if (item) onAdd(found[Number(item.dataset.xi)]);
  });
  list.addEventListener("mouseover", (e) => { const item = e.target.closest("[data-xi]"); onPreview?.(item ? found[Number(item.dataset.xi)] : null); });
  list.addEventListener("mouseleave", () => onPreview?.(null));
  box.querySelector("[data-xfree]").addEventListener("click", () => onAdd(null));
  box.querySelector("[data-xclose]").addEventListener("click", () => onClose?.());
  return { focus: () => box.querySelector("[data-xq]").focus() };
}

/** « Mon matériel » : le choix dans une fenêtre, enregistré dans Réglages → Renfo. onSaved(conf). */
export function gearDialog(cat, conf, { toast, onSaved }) {
  const dialog = openDialog(`<div class="dlg dlg-gear">
      <div class="dlg-head"><h2>Mon matériel</h2><p>Coche ce que tu as sous la main : le catalogue, les séances toutes faites et les séances proposées s'y adaptent. Le même réglage que Réglages → Renfo.</p></div>
      <div class="dlg-body" data-gp></div>
      <div class="dlg-foot"><button type="button" class="btn" data-cancel>Annuler</button><button type="button" class="btn btn-primary" data-ok>${icon("check")}Enregistrer</button></div>
    </div>`);
  const picker = gearPicker(dialog.querySelector("[data-gp]"), cat.options, conf.materiel, null);
  dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
  dialog.querySelector("[data-ok]").addEventListener("click", async (e) => {
    const button = e.currentTarget;  // plus là après l'attente
    button.disabled = true;
    try {
      const res = await api.put("/api/settings", { renfo: { ...conf, materiel: picker.value() } });
      api.clearCache();
      onSaved(res.reglages?.renfo || { ...conf, materiel: picker.value() }, res);
      dialog.close();
    } catch (err) {
      toast(err.message, { error: true });
      button.disabled = false;
    }
  });
}
