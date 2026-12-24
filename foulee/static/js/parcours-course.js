// Autour d'un parcours : le plan d'allure d'une course (et des boucles qui lui ressemblent), mes passages, et ce qui vient
// d'ailleurs (un fichier GPX, une de mes sorties).
import * as api from "./api.js";
import { openDialog } from "./editor.js";
import * as F from "./format.js";
import { effort, km } from "./parcours-outils.js";

/** « 1:35:00 », « 48:30 », « 1 h 35 » → des secondes (null si illisible). ``near`` départage « 1:35 » : des heures, ou des minutes. */
export function seconds(text, near = 0) {
  const t = String(text || "").trim().toLowerCase();
  const hours = /^(\d{1,2})\s*h\s*(\d{1,2})?$/.exec(t);
  if (hours) return Number(hours[1]) * 3600 + Number(hours[2] || 0) * 60;
  const parts = t.split(":").map(Number);
  if (!/^\d{1,3}(:\d{1,2}){1,2}$/.test(t) || parts.slice(1).some((x) => x > 59)) return null;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  const [a, b] = parts;
  return near > 3600 && Math.abs(a * 3600 + b * 60 - near) < Math.abs(a * 60 + b - near) ? a * 3600 + b * 60 : a * 60 + b;
}

const mark = (v) => (Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : F.dec1(v));      // « 7 », et « 20,4 » pour la fin

/** Le plan d'allure : le même effort partout, donc plus lent dans les montées. */
export function allures(ctx, item) {
  const { data, toast, say } = ctx;
  const size = item.mesures.distance_m;
  const usual = Math.round((effort(item.points, data.pentes) / 1000) * ctx.pace());
  let race = item.kept?.infos?.course || item.course || null;
  let target = race?.secondes || usual;
  let rows = [];
  const races = data.courses.some((c) => c.id === race?.id) || !race ? data.courses : [race, ...data.courses];
  const dlg = openDialog(`<div class="dlg"><div class="dlg-head"><h2>Plan d'allure</h2><p>Le même effort du début à la fin : plus lent dans les montées, plus vite dans les descentes, d'après tes sorties.</p></div>
    <div class="dlg-body">
      ${races.length ? `<label class="field"><span>C'est le parcours de</span><select data-course><option value="">Aucune course</option>${races.map((c) => `<option value="${F.escape(c.id)}" ${c.id === race?.id ? "selected" : ""}>${F.escape(`${c.nom} (${F.dateLong(c.date).toLowerCase()})`)}</option>`).join("")}</select></label><p class="hint pc-note" data-ecart hidden></p>` : ""}
      <label class="field"><span>Temps visé</span><input type="text" data-temps inputmode="text"></label>
      <div class="pc-plan" data-plan><p class="hint">Calcul…</p></div>
      <p class="hint pc-note">Pour t'y préparer : <button type="button" class="pc-lien" data-comme>chercher des boucles qui lui ressemblent</button>, avec autant de chemin et de dénivelé au kilomètre.</p></div>
    <div class="dlg-foot"><button type="button" class="btn" data-copier>Copier</button><button type="button" class="btn btn-primary" data-ok>Fermer</button></div></div>`);
  const field = dlg.querySelector("[data-temps]"); const box = dlg.querySelector("[data-plan]"); const gap = dlg.querySelector("[data-ecart]");
  /** La distance de la course, quand ce parcours n'a pas la même (à 5 % près) ; sinon 0. */
  const apart = (c) => { const known = data.courses.find((x) => x.id === c?.id)?.distance_m; return known && Math.abs(size / known - 1) > 0.05 ? known : 0; };
  const draw = async () => {
    field.value = F.chrono(target);
    if (gap) { gap.hidden = !apart(race); gap.textContent = apart(race) ? `Ce parcours fait ${km(size)}, ta course ${km(apart(race))} : est-ce bien le bon ?` : ""; }
    try {
      rows = await api.post("/api/parcours/allures", { points: item.points, sol: item.sol, traits: item.traits || "", secondes: target });
      box.innerHTML = `<table class="table"><thead><tr><th>Km</th><th class="num">Allure</th><th class="num">D+</th><th class="num">D−</th><th class="num">Passage</th></tr></thead><tbody>${rows.map((r) =>
        `<tr><td>${mark(r.km)}</td><td class="num"><b>${F.chrono(r.allure_s)}</b></td><td class="num">${r.plus >= 3 ? `${r.plus} m` : ""}</td><td class="num">${r.moins >= 3 ? `${r.moins} m` : ""}</td><td class="num">${F.chrono(r.cumul)}</td></tr>`).join("")}</tbody></table>`;
    } catch (err) { box.innerHTML = `<p class="hint error">${F.escape(err.message)}</p>`; }
  };
  field.addEventListener("change", () => {
    const n = seconds(field.value, usual);
    if (n && n >= 60) target = n; else toast("Écris un temps, par exemple 1:35:00 ou 48:30.", { error: true });
    keep(); draw();
  });
  /** La course et son temps se gardent avec le parcours. */
  const keep = async () => {
    if (!race && !item.kept?.infos?.course && !item.course) return;
    const course = race ? { id: race.id, nom: race.nom, date: race.date, secondes: target } : null;
    item.course = course;
    if (!item.kept || item.change) { ctx.redraw(); return; }
    try { ctx.kept(item, await api.put(`/api/parcours/mes/${item.kept.id}`, { infos: { course } })); } catch (err) { say(err); }
  };
  dlg.querySelector("[data-course]")?.addEventListener("change", (e) => {
    race = races.find((c) => c.id === e.target.value) || null;
    target = race?.secondes && !apart(race) ? race.secondes : usual;
    keep(); draw();
  });
  dlg.querySelector("[data-ok]").onclick = () => dlg.close();
  dlg.querySelector("[data-comme]").onclick = () => { dlg.close(); ctx.like(item, race?.nom); };
  dlg.querySelector("[data-copier]").onclick = async () => {
    const text = [`${race?.nom || item.kept?.nom || item.nom || "Parcours"} : ${km(size)} en ${F.chrono(target)}`, ...rows.map((r) => `km ${mark(r.km)} : ${F.chrono(r.allure_s)} (${F.chrono(r.cumul)})`)].join("\n");
    try { await navigator.clipboard.writeText(text); toast("Plan d'allure copié."); } catch { toast("Ce navigateur ne permet pas de copier.", { error: true }); }
  };
  draw();
}

/** Deux courbes l'une sous l'autre, dans le temps : l'allure (plus haut : plus vite) et le cœur. */
function chart(list) {
  const old = [...list].reverse(); const W = 340;
  const x = (i) => 8 + (i / Math.max(1, old.length - 1)) * (W - 16);
  const band = (key, top, height, sign, cls) => {
    const pts = old.map((p, i) => [x(i), p[key]]).filter((p) => F.isNum(p[1]));
    if (pts.length < 2) return "";
    const values = pts.map((p) => p[1]); const low = Math.min(...values); const span = Math.max(...values) - low || 1;
    const at = pts.map(([a, v]) => [a, top + height * (sign > 0 ? 1 - (v - low) / span : (v - low) / span)]);
    return `<path class="${cls}" d="M${at.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join("L")}"/>${at.map((p) => `<circle class="${cls}" cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="3"/>`).join("")}`;
  };
  return `<svg class="pc-courbes" viewBox="0 0 ${W} 112" role="img" aria-label="Mon allure et mon cœur, passage après passage">${band("allure_s", 8, 46, -1, "allure")}${band("fc", 72, 32, 1, "fc")}</svg>
    <p class="pc-legende"><i class="allure"></i>allure (plus haut : plus vite)<i class="fc"></i>fréquence cardiaque</p>`;
}

/** « 1:20 plus vite que d'habitude ici, avec 4 battements de moins » */
function lately(list) {
  if (list.length < 3) return "";
  const [last, ...before] = list; const mean = (key) => { const v = before.map((p) => p[key]).filter(F.isNum); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  const time = Math.round(last.allure_s - mean("allure_s")); const heart = F.isNum(last.fc) && mean("fc") ? Math.round(last.fc - mean("fc")) : null;
  const pace = Math.abs(time) < 3 ? "à ton allure habituelle ici" : `${Math.abs(time)} s au km plus ${time < 0 ? "vite" : "lentement"} que d'habitude ici`;
  return `Le dernier : ${pace}${heart == null ? "" : Math.abs(heart) < 2 ? ", au même cœur" : `, avec ${Math.abs(heart)} battements de ${heart < 0 ? "moins" : "plus"}`}.`;
}

/** Chaque fois que j'ai couru ce parcours. */
export function passages(item) {
  const list = item.passages; const best = Math.min(...list.map((p) => p.secondes));
  const dlg = openDialog(`<div class="dlg"><div class="dlg-head"><h2>Mes passages</h2><p>« ${F.escape(item.kept.nom)} », couru ${list.length > 1 ? `${list.length} fois` : "une fois"}. ${F.escape(lately(list))}</p></div>
    <div class="dlg-body">${list.length > 2 ? chart(list) : ""}
      <table class="table"><thead><tr><th>Date</th><th class="num">Temps</th><th class="num">Allure</th><th class="num">FC</th><th></th></tr></thead><tbody>${list.map((p) => `<tr><td>${F.escape(F.dateShort(p.date))}${p.sens < 0 ? " <small>à l'envers</small>" : ""}</td>
        <td class="num">${p.secondes === best ? `<b>${F.chrono(p.secondes)}</b>` : F.chrono(p.secondes)}</td><td class="num">${F.chrono(p.allure_s)}</td><td class="num">${F.int(p.fc)}</td><td class="num"><a href="#/seance?id=${encodeURIComponent(p.activite)}" data-voir>Voir</a></td></tr>`).join("")}</tbody></table>
      <p class="hint pc-note">Le temps du parcours seul, pauses de la montre retirées : ce que tu cours avant et après ne compte pas.</p></div>
    <div class="dlg-foot"><button type="button" class="btn btn-primary" data-ok>Fermer</button></div></div>`);
  dlg.addEventListener("click", (e) => { if (e.target.closest("[data-ok], [data-voir]")) dlg.close(); });
}

/** Choisir un fichier GPX : son tracé posé sur la carte, ou null si on renonce. */
export function fichier(toast) {
  return new Promise((ok) => {
    const input = document.createElement("input");
    input.type = "file"; input.accept = ".gpx,application/gpx+xml,application/xml,text/xml";
    input.oncancel = () => ok(null);
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) { ok(null); return; }
      toast("Lecture du tracé…");
      try {
        const found = await api.post("/api/parcours/importer", { gpx: await file.text() });
        ok({ ...found, nom: found.nom || file.name.replace(/\.gpx$/i, "").slice(0, 80) });
      } catch (err) { toast(err.message, { error: true }); ok(null); }
    };
    input.click();
  });
}
