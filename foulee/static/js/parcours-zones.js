// Dessiner ou corriger une zone : son contour, son nom, et les secteurs à éviter dedans.
import * as F from "./format.js";
import { icon } from "./icons.js";
import { circle } from "./parcours-carte.js";

const RADII = [2, 3, 5, 8, 12];

export function zoneEditor({ carte, bar, toast, depart, draft, count, onSave, onCancel, onDelete }) {
  const center = () => { const c = carte.map.getCenter(); return [c.lat, c.lng]; };
  const start = depart || draft.depart || null;
  const D = { id: draft.id, nom: draft.nom || "", depart: draft.depart || null, contour: draft.contour || circle(start || center(), 3000), interdits: (draft.interdits || []).map((a) => a.map((p) => [...p])) };
  let at = -1;       // -1 : le contour ; sinon, le secteur à éviter en cours
  let corner = -1;
  let handle = null;
  let busy = false;
  let cancelPick = null;
  if (!draft.contour && !start && carte.map.getZoom() < 9) toast("Rapproche-toi de chez toi sur la carte, puis choisis un cercle pour commencer.");

  function open() {
    handle?.stop();
    corner = -1;
    carte.zone(at < 0 ? null : D.contour, D.interdits.filter((_, i) => i !== at));
    handle = carte.edit(at < 0 ? D.contour : D.interdits[at], (pts) => { if (at < 0) D.contour = pts; else D.interdits[at] = pts; }, { onCorner: (i) => { corner = i; draw(); } });
    draw();
  }

  function draw() {
    const name = bar.querySelector("[name=nom]");
    if (name) D.nom = name.value;
    bar.hidden = false;
    bar.innerHTML = `<div class="pc-ligne pc-compte"><input type="text" name="nom" maxlength="40" placeholder="Nom de la zone" aria-label="Nom de la zone" value="${F.escape(D.nom)}">
        <span>${at < 0 ? "Tire les coins. Une petite poignée entre deux coins en ajoute un." : "Dessine le secteur à éviter."}</span></div>
      <div class="pc-ligne pc-outils">
        ${D.interdits.length ? `<div class="segmented pc-seg"><button type="button" data-z="part" data-i="-1" aria-pressed="${at < 0}">Contour</button>${D.interdits.map((_, i) => `<button type="button" data-z="part" data-i="${i}" aria-pressed="${at === i}">Secteur ${i + 1}</button>`).join("")}</div>` : ""}
        ${corner >= 0 ? `<button type="button" class="btn btn-small btn-danger" data-z="corner">Enlever ce coin</button>` : ""}
        ${at < 0 ? `<select data-z-cercle aria-label="Repartir d'un cercle"><option value="">Repartir d'un cercle…</option>${RADII.map((r) => `<option value="${r}">${r} km autour ${start ? "du départ" : "du centre"}</option>`).join("")}</select>` : `<button type="button" class="btn btn-small btn-danger" data-z="drop">Supprimer ce secteur</button>`}
        <button type="button" class="btn btn-small" data-z="avoid">${icon("plus")}Secteur à éviter</button>
        <span class="pc-fin">${D.id && count > 1 ? `<button type="button" class="btn btn-small btn-ghost btn-danger" data-z="delete">Supprimer la zone</button>` : ""}<button type="button" class="btn btn-small btn-ghost" data-z="cancel">Annuler</button><button type="button" class="btn btn-small btn-primary" data-z="save" ${busy ? "disabled" : ""}>Enregistrer la zone</button></span></div>`;
  }

  async function send(action) {
    busy = true; draw();
    let done = true;
    try { done = await action(); } catch (err) { toast(err.message, { error: true }); done = false; }
    if (done === false) { busy = false; draw(); }  // refusé, ou on a renoncé : l'édition continue
  }

  bar.onchange = (e) => {
    if (e.target.matches("[data-z-cercle]") && e.target.value) {
      D.contour = circle(start || center(), Number(e.target.value) * 1000);
      open(); carte.fit(D.contour);
    }
  };
  bar.onclick = (e) => {
    const b = e.target.closest("[data-z]"); if (!b || busy) return;
    const what = b.dataset.z;
    if (what === "part") { at = Number(b.dataset.i); open(); } else if (what === "corner") handle.removeSelected();
    else if (what === "drop") { D.interdits.splice(at, 1); at = -1; open(); } else if (what === "avoid") {
      cancelPick?.();
      toast("Touche la carte au milieu du secteur à éviter.");
      cancelPick = carte.pick((c) => {
        cancelPick = null;
        const box = carte.map.getBounds();
        const h = (box.getNorth() - box.getSouth()) / 11; const w = (box.getEast() - box.getWest()) / 15;
        D.interdits.push([[c[0] - h, c[1] - w], [c[0] - h, c[1] + w], [c[0] + h, c[1] + w], [c[0] + h, c[1] - w]]);
        at = D.interdits.length - 1; open();
      });
    } else if (what === "cancel") onCancel(); else if (what === "delete") send(onDelete); else if (what === "save") { D.nom = bar.querySelector("[name=nom]").value; send(() => onSave({ ...D })); }
  };
  open();
  carte.fit(D.contour, [30, 30, 30, 30]);
  return { stop() { cancelPick?.(); handle?.stop(); bar.onclick = null; bar.onchange = null; } };
}
