// L'Atelier, côté renfo : le catalogue d'exercices (la base de Garmin en français, le matériel, les muscles), le
// sélecteur d'exercices (recherche, muscle, famille, mon matériel), et « Mon matériel ».
import * as api from "./api.js";
import { openDialog } from "./editor.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { animButton, drawThumbs, thumbHTML } from "./renfo-anim.js";
import { gearOk, gearPicker, gearText } from "./renfo-materiel.js";

const fold = (text) => String(text || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
const MAX_SHOWN = 60;
// Les muscles qu'un coureur ne devrait jamais oublier (carte de l'Atelier : « à compléter »)
export const RUNNER_MUSCLES = ["fessiers", "ischios", "mollets", "quadriceps", "abdos", "lombaires"];

/** Le catalogue, chargé une fois : exercices, familles, muscles, objectifs des séances proposées. */
export async function loadCatalogue() {
  const cat = await api.get("/api/renfo/catalogue");
  cat.byKey = new Map(cat.exercices.filter((e) => e.cle && !e.cle_partagee).map((e) => [e.cle, e]));
  cat.byName = new Map(cat.exercices.map((e) => [fold(e.nom), e]));
  cat.labels = Object.fromEntries((cat.options?.materiel || []).map((g) => [g.cle, g.libelle]));
  cat.muscleNames = Object.fromEntries(cat.muscles.map((m) => [m.cle, m.nom]));
  cat.familyNames = Object.fromEntries(cat.familles.map((f) => [f.cle, f.nom]));
  return cat;
}

/** Ce qui désigne un exercice dans les réglages (favoris, écartés) : sa clé Garmin, ou son nom s'il la partage avec un autre. */
export const refOf = (e) => (e.cle_partagee ? e.nom : e.cle || e.nom);

/** L'exercice du catalogue d'une ligne de séance : par sa clé Garmin, sinon par son nom. */
export function entryOf(cat, e) {
  if (!cat || !e) return null;
  const byKey = e.garmin && cat.byKey.get(e.garmin);
  if (byKey && fold(byKey.nom) === fold(e.nom)) return byKey;
  return cat.byName.get(fold(e.nom)) || null;
}

export const mainMuscles = (entry) => Object.entries(entry?.muscles || {}).filter(([, w]) => w >= 1).map(([m]) => m);
export const allMuscles = (entry) => Object.keys(entry?.muscles || {});

/** Ce que j'ai demandé d'éviter (Réglages → Renfo) : un mouvement, ou cet exercice écarté. */
export function avoided(e, limits) {
  const tags = (e.eviter || []).filter((t) => (limits?.eviter || []).includes(t));
  const out = (limits?.exclus || []).some((x) => x.toLowerCase() === refOf(e).toLowerCase() || x.toLowerCase() === e.nom.toLowerCase());
  return tags.length || out ? { tags, exclu: out } : null;
}

/** Un exercice est-il dans mes favoris (clé Garmin ou nom, comme les exercices écartés) ? */
export function isFavorite(e, favorites) {
  return (favorites || []).some((x) => x.toLowerCase() === refOf(e).toLowerCase() || x.toLowerCase() === e.nom.toLowerCase());
}

/** Les exercices qui passent les filtres, les conseillés et ceux qu'on peut faire d'abord. */
export function search(cat, f, gear, limits = null) {
  const words = fold(f.q).split(/\s+/).filter(Boolean);
  const out = cat.exercices.filter((e) => {
    if (!f.mobilite && e.mobilite) return false;
    if (f.famille && e.famille !== f.famille) return false;
    if (f.muscle && !((e.muscles[f.muscle] || 0) >= (f.secondaires ? 0.5 : 1))) return false;
    if (f.mine && gear != null && !gearOk(e.materiel, gear)) return false;
    if (f.limites !== false && avoided(e, limits)) return false;
    if (f.favoris && !isFavorite(e, limits?.favoris)) return false;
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
export function drawPicker(box, cat, f, gear, { onAdd, onPreview, onFilters, onClose, onFavorite, limits = null }) {
  const hasLimits = Boolean(limits?.eviter?.length || limits?.exclus?.length);
  box.innerHTML = `<div class="xp-bar">
      <label class="xp-search">${icon("search")}<input type="search" data-xq placeholder="Chercher : squat, élastique, fessiers…" value="${F.escape(f.q)}" aria-label="Chercher un exercice"></label>
      <select data-xmuscle aria-label="Muscle"><option value="">Tous les muscles</option>${cat.muscles.map((m) => `<option value="${m.cle}" ${f.muscle === m.cle ? "selected" : ""}>${F.escape(m.nom)}</option>`).join("")}</select>
      <select data-xfam aria-label="Famille de mouvement"><option value="">Toutes les familles</option>${cat.familles.map((x) => `<option value="${x.cle}" ${f.famille === x.cle ? "selected" : ""}>${F.escape(x.nom)}</option>`).join("")}</select>
    </div>
    <div class="xp-opts">
      ${gear != null ? `<label class="check"><input type="checkbox" data-xmine ${f.mine ? "checked" : ""}>Avec mon matériel seulement</label>` : ""}
      ${hasLimits ? `<label class="check"><input type="checkbox" data-xlim ${f.limites !== false ? "checked" : ""}>Sans ce que j'évite</label>` : ""}
      ${onFavorite ? `<label class="check"><input type="checkbox" data-xfav ${f.favoris ? "checked" : ""}>Mes favoris seulement</label>` : ""}
      <label class="check"><input type="checkbox" data-xmob ${f.mobilite ? "checked" : ""}>Échauffement, mobilité, étirements</label>
      ${f.muscle ? `<label class="check"><input type="checkbox" data-xsec ${f.secondaires ? "checked" : ""}>Muscle secondaire aussi</label>` : ""}
    </div>
    <div class="xp-list" data-xlist></div>
    <div class="xp-foot"><button type="button" class="btn btn-ghost btn-small" data-xfree>${icon("edit")}Un autre exercice, à écrire</button>
      <button type="button" class="btn btn-ghost btn-small" data-xclose>${icon("close")}Fermer</button></div>`;
  const list = box.querySelector("[data-xlist]");
  let found = [];
  const results = () => {
    // mes favoris d'abord, sous leur titre (ceux qui passent les filtres), puis tous les autres
    const all = search(cat, f, gear, limits);
    const favs = onFavorite ? all.filter((e) => isFavorite(e, limits?.favoris)) : [];
    found = [...favs, ...all.filter((e) => !favs.includes(e))];
    const shown = found.slice(0, MAX_SHOWN + favs.length);
    const head = (i) => !favs.length || f.favoris ? "" : i === 0 ? `<p class="xp-sec">${icon("star")}Mes favoris</p>` : i === favs.length ? `<p class="xp-sec">Tous les exercices</p>` : "";
    list.innerHTML = shown.length ? shown.map((e, i) => {
      const fav = i < favs.length;
      const ok = gearOk(e.materiel, gear);
      const main = mainMuscles(e).map((m) => cat.muscleNames[m]).join(", ");
      const avoid = avoided(e, limits);
      const avoidText = avoid ? ` · à éviter${avoid.tags.length ? ` (${avoid.tags.map((t) => (cat.options.eviter || []).find((x) => x.cle === t)?.libelle.toLowerCase() || t).join(", ")})` : " (écarté)"}` : "";
      return `${head(i)}<button type="button" class="xp-item${ok ? "" : " xp-nogear"}" data-xi="${i}">${thumbHTML(e)}
        <span class="xp-name">${onFavorite ? `<span class="xp-fav${fav ? " on" : ""}" data-fav="${i}" role="button" title="${fav ? "Retirer de mes favoris" : "Ajouter à mes favoris"}">${icon("star")}</span>` : ""}${e.conseille ? `<b class="xp-reco" title="Conseillé pour les coureurs">${icon("run")}</b>` : ""}<b>${F.escape(e.nom)}</b><i class="xp-lvl" title="Niveau ${e.niveau} sur 3">${"●".repeat(e.niveau)}${"○".repeat(3 - e.niveau)}</i>${animButton(e, { inside: true })}</span>
        <small>${main ? `${F.escape(main)} · ` : ""}${F.escape(e.materiel_texte && e.conseille ? e.materiel_texte : gearText(e.materiel, cat.labels))}${ok ? "" : " · matériel manquant"}${avoid ? `<b class="xp-avoid">${F.escape(avoidText)}</b>` : ""}</small>
        <span class="xp-add" aria-hidden="true">${icon("plus")}</span></button>`;
    }).join("") + (found.length > shown.length ? `<p class="hint">${found.length - shown.length} autres : précise ta recherche.</p>` : "")
      : `<p class="hint">${f.favoris ? "Aucun favori avec ces filtres : touche l'étoile d'un exercice pour l'ajouter." : `Aucun exercice avec ces filtres${f.mine && gear != null ? " et ton matériel" : ""}.`}</p>`;
    drawThumbs(list, { lazy: true });
  };
  results();
  const refilter = () => { onFilters?.(f); results(); };
  box.querySelector("[data-xq]").addEventListener("input", (e) => { f.q = e.target.value; refilter(); });
  box.querySelector("[data-xmuscle]").addEventListener("change", (e) => { f.muscle = e.target.value; drawPicker(box, cat, f, gear, { onAdd, onPreview, onFilters, onClose, onFavorite, limits }); onFilters?.(f); });
  box.querySelector("[data-xlim]")?.addEventListener("change", (e) => { f.limites = e.target.checked; refilter(); });
  box.querySelector("[data-xfam]").addEventListener("change", (e) => { f.famille = e.target.value; refilter(); });
  box.querySelector("[data-xmine]")?.addEventListener("change", (e) => { f.mine = e.target.checked; refilter(); });
  box.querySelector("[data-xmob]").addEventListener("change", (e) => { f.mobilite = e.target.checked; refilter(); });
  box.querySelector("[data-xfav]")?.addEventListener("change", (e) => { f.favoris = e.target.checked; refilter(); });
  box.querySelector("[data-xsec]")?.addEventListener("change", (e) => { f.secondaires = e.target.checked; refilter(); });
  list.addEventListener("click", async (e) => {
    // l'étoile : favori ou pas, sans ajouter l'exercice à la séance
    const star = e.target.closest("[data-fav]");
    if (star) {
      e.preventDefault();
      const entry = found[Number(star.dataset.fav)];
      const favorites = await onFavorite(entry, !isFavorite(entry, limits?.favoris));
      if (favorites) { limits = { ...(limits || {}), favoris: favorites }; results(); }
      return;
    }
    const item = e.target.closest("[data-xi]");
    if (item) onAdd(found[Number(item.dataset.xi)]);
  });
  list.addEventListener("mouseover", (e) => { const item = e.target.closest("[data-xi]"); onPreview?.(item ? found[Number(item.dataset.xi)] : null); });
  list.addEventListener("mouseleave", () => onPreview?.(null));
  box.querySelector("[data-xfree]").addEventListener("click", () => onAdd(null));
  box.querySelector("[data-xclose]").addEventListener("click", () => onClose?.());
  return { focus: () => box.querySelector("[data-xq]").focus() };
}

/** Ce que j'évite, en clair : « Genoux très pliés, au sol · 2 exercices écartés ». */
export function limitsSummary(limits, opts) {
  const names = (limits?.eviter || []).map((k) => (opts?.eviter || []).find((x) => x.cle === k)?.libelle || k);
  const out = limits?.exclus?.length ? `${limits.exclus.length} exercice${limits.exclus.length > 1 ? "s" : ""} écarté${limits.exclus.length > 1 ? "s" : ""}` : "";
  return [names.join(", "), out].filter(Boolean).join(" · ");
}

/** Ce qu'on évite : les mouvements (cases) et les exercices écartés un par un (à reprendre). */
export function limitsPicker(box, opts, conf, onChange) {
  const z = { eviter: [...(conf.eviter || [])], exclus: [...(conf.exclus || [])] };
  function render() {
    box.innerHTML = `<div class="lp-avoid">${(opts.eviter || []).map((a) => `<label class="gp-chip lp-chip"><input type="checkbox" data-av="${a.cle}" ${z.eviter.includes(a.cle) ? "checked" : ""}>
        <span><b>${F.escape(a.libelle)}</b><small>${F.escape(a.exemples)}</small></span></label>`).join("")}</div>
      ${z.exclus.length ? `<p class="co-lbl">Exercices écartés</p><div class="lp-out">${z.exclus.map((x, i) => `<span class="lp-tag">${F.escape(x.includes("/") ? x.split("/")[1].replaceAll("_", " ") : x)}<button type="button" data-unex="${i}" title="Le reprendre" aria-label="Reprendre ${F.escape(x)}">${icon("close")}</button></span>`).join("")}</div>` : ""}
      <p class="hint">Ces exercices ne sont plus proposés (séances toutes prêtes, « Remplacer », séance pour moi) ; dans le catalogue, une case les remontre. Une douleur qui dure : parles-en à ton kiné ou ton médecin.</p>`;
  }
  box.addEventListener("change", (e) => {
    if (!e.target.dataset.av) return;
    z.eviter = [...box.querySelectorAll("[data-av]:checked")].map((x) => x.dataset.av);
    onChange?.(z);
  });
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-unex]");
    if (!b) return;
    z.exclus.splice(Number(b.dataset.unex), 1);
    render();
    onChange?.(z);
  });
  render();
  return { value: () => z };
}

/** « Mon matériel et mes limites » : le choix dans une fenêtre, enregistré dans Réglages → Renfo. onSaved(conf). */
export function gearDialog(cat, conf, { toast, onSaved }) {
  const dialog = openDialog(`<div class="dlg dlg-gear">
      <div class="dlg-head"><h2>Mon matériel et mes limites</h2><p>Coche ce que tu as sous la main, et ce que tu préfères éviter : le catalogue, les séances toutes faites et les séances proposées s'y adaptent. Le même réglage que Réglages → Renfo.</p></div>
      <div class="dlg-body"><h3 class="dlg-sub">Mon matériel</h3><div data-gp></div><h3 class="dlg-sub">À éviter</h3><div data-lp></div></div>
      <div class="dlg-foot"><button type="button" class="btn" data-cancel>Annuler</button><button type="button" class="btn btn-primary" data-ok>${icon("check")}Enregistrer</button></div>
    </div>`);
  const picker = gearPicker(dialog.querySelector("[data-gp]"), cat.options, conf.materiel, null);
  const limits = limitsPicker(dialog.querySelector("[data-lp]"), cat.options, conf, null);
  dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
  dialog.querySelector("[data-ok]").addEventListener("click", async (e) => {
    const button = e.currentTarget;  // plus là après l'attente
    button.disabled = true;
    const next = { ...conf, materiel: picker.value(), ...limits.value() };
    try {
      const res = await api.put("/api/settings", { renfo: next });
      api.clearCache();
      onSaved(res.reglages?.renfo || next, res);
      dialog.close();
    } catch (err) {
      toast(err.message, { error: true });
      button.disabled = false;
    }
  });
}
