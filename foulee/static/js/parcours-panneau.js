// Les réglages de « Parcours ». La séance prévue en tête (elle règle la distance), les envies en une rangée de puces, les
// conditions du jour qui proposent de les cocher, le reste dans « Plus d'options » ; et des recettes pour n'y passer qu'une fois.
import * as api from "./api.js";
import { openDialog } from "./editor.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { inside } from "./parcours-carte.js";
import { CAPS, CHEMINS, CRANS, ENVIES, extras, formOf, NOUVEAU, request, TERRAINS, toggle, wants } from "./parcours-demande.js";
import { km, leJour, LIEUX, metres, minutes, parseMinutes, pct, shape } from "./parcours-outils.js";

const seg = (name, value, options) => `<div class="segmented pc-seg" role="group">${options.map(([k, label]) =>
  `<button type="button" data-${name}="${k}" aria-pressed="${k === value}">${label}</button>`).join("")}</div>`;
// Les glissières qui ont un cran « Libre », tout à droite
const PENTE = [4, 16]; const RAYON = [1, 15];

export function panneau(ctx, panel) {
  const { S, data, toast, say } = ctx;
  const f = S.form;
  let typing = 0;

  // ------------------------------------------------------------- les morceaux
  function recipes() {
    if (!data.recettes.length) return "";
    return `<div class="pc-puces" role="group" aria-label="Mes recettes">${data.recettes.map((r) => `<button type="button" class="pc-puce" data-recette="${r.id}" aria-pressed="${S.recette === r.id}">${F.escape(r.nom)}</button>`).join("")}</div>`;
  }

  /** Les parcours préparés la veille, pour la séance d'aujourd'hui ou de demain : en haut, prêts à choisir. */
  function ready() {
    const today = F.isoDate(new Date());
    return data.prets.map((x, i) => `<button type="button" class="pc-pret" data-pret="${i}" aria-pressed="${S.pret?.jour === x.jour && S.pret.seance === x.seance}">${icon("check")}<span><b>${x.nombre > 1 ? `${x.nombre} parcours prêts` : "Un parcours prêt"} pour ${x.jour === today ? "aujourd'hui" : "demain"}</b><small>${F.escape(x.titre)}</small></span></button>`).join("");
  }

  function place(key, label) {
    const p = f[key]; const name = f[`${key}_nom`];
    const known = p && data.lieux.some((x) => metres([x.lat, x.lon], p) < 30);
    return `<div class="pc-lieu" data-lieu="${key}">
      <span class="pc-lab">${label}</span>
      <button type="button" class="pc-champ" data-ouvrir="${key}" aria-expanded="${S.ouvert === key}"><span>${F.escape(p ? name || "Point sur la carte" : "Choisir")}</span><i>${p ? "Changer" : ""}</i></button>
      <div class="pc-choix" ${S.ouvert === key ? "" : "hidden"}>
        ${data.lieux.length ? `<div class="pc-puces">${data.lieux.map((x) => `<button type="button" class="pc-puce" data-place="${x.id}" data-pour="${key}">${F.escape(x.nom)}</button>`).join("")}</div>` : ""}
        <div class="pc-ligne"><button type="button" class="btn btn-small" data-ici="${key}">${icon("home")}Ma position</button><button type="button" class="btn btn-small" data-viser="${key}">${icon("map")}Sur la carte</button></div>
        <input type="search" data-adresse="${key}" placeholder="Ou une adresse, une ville…" autocomplete="off" aria-label="Chercher une adresse">
        <div class="pc-suggest" data-suggest="${key}"></div>
        ${p && !known ? `<button type="button" class="pc-lien" data-garder-lieu="${key}">Garder ce lieu sous un nom</button>` : ""}
        ${data.lieux.length ? `<button type="button" class="pc-lien" data-ranger="lieux">Ranger mes lieux</button>` : ""}
      </div></div>`;
  }

  /** Pour une séance du calendrier : sa durée ou sa distance quand il la donne, sinon un repère daté. Jamais un chiffre deviné. */
  function session() {
    if (!data.seances.length) return "";
    const s = data.seances[S.seance];
    const size = (x) => (x.distance_m ? km(x.distance_m) : x.minutes ? minutes(x.minutes) : "");
    const like = s && !size(s) ? s.repere : null;
    const text = !s ? "" : s.distance_m ? "Sa distance est reprise plus bas." : s.minutes ? "Sa durée est reprise plus bas."
      : like ? `Ton calendrier ne donne pas sa durée. La précédente du même nom, ${F.dateLong(like.date).toLowerCase()}, faisait ${minutes(like.minutes)}.`
        : "Ton calendrier ne donne pas sa durée : écris-la plus bas, dans « Temps ».";
    return `<div class="pc-lieu"><label class="pc-lieu"><span class="pc-lab">Pour</span><select data-seance><option value="">Une sortie libre</option>${data.seances.map((x, i) => `<option value="${i}" ${i === S.seance ? "selected" : ""}>${F.escape(`${F.dateLong(x.date)} : ${x.titre}${size(x) ? ` (${size(x)})` : ""}`)}</option>`).join("")}</select></label>
      ${s?.efforts ? efforts(s.efforts) : like && !(f.temps && f.minutes === like.minutes) ? `<p class="hint">${F.escape(text)}</p><button type="button" class="btn btn-small" data-repere>Prendre ${minutes(like.minutes)}</button>` : s ? `<p class="hint">${F.escape(like ? `Durée reprise de la précédente du même nom, ${F.dateLong(like.date).toLowerCase()}.` : text)}</p>` : ""}</div>`;
  }

  /** La porte de « Mes parcours », avec le plus utile de ce qu'il y a dedans : le prochain prévu, sinon le dernier couru. */
  function mine() {
    const all = data.parcours; const today = F.isoDate(new Date());
    const next = all.filter((p) => p.date_prevue >= today && !(p.passages?.dernier >= p.date_prevue)).sort((a, b) => (a.date_prevue < b.date_prevue ? -1 : 1))[0];
    const last = all.filter((p) => p.passages).sort((a, b) => (a.passages.dernier < b.passages.dernier ? 1 : -1))[0];
    const p = next || last || all[0];
    const said = next ? `Prévu ${leJour(next.date_prevue)}` : last ? `Couru ${leJour(last.passages.dernier)}` : p ? "Le dernier enregistré" : "";
    return `<a class="pc-mes" href="#/parcours/mes">${p ? shape(p.forme || p.points, 58) : icon("star")}<span><b>Mes parcours${all.length ? ` <i>${all.length}</i>` : ""}</b>
      ${p ? `<em>${F.escape(p.nom)}</em><small>${said}</small>` : "<small>Ceux que tu enregistres t'attendront ici.</small>"}</span>${icon("right")}</a>`;
  }

  /** Les efforts de la séance : où ils iront, et l'échauffement quand le calendrier ne le dit pas (à lui de le corriger). */
  function efforts(e) {
    const c = S.caler;
    return `<label class="check pc-caler"><input type="checkbox" data-caler ${c.actif ? "checked" : ""}><span>${e.cote ? `Trouver une côte pour <b>${F.escape(e.texte)}</b> <small>la boucle fait l'échauffement et le retour, les montées se font sur place</small>`
      : `Placer <b>${F.escape(e.texte)}</b> sur du plat, sans carrefour`}</span></label>
      ${c.actif && !e.complete ? `<div class="pc-deux"><label class="field"><span>Échauffement (min)</span><input type="number" data-bout="avant_min" min="0" max="120" value="${c.avant_min}"></label>
        <label class="field"><span>Retour au calme (min)</span><input type="number" data-bout="apres_min" min="0" max="120" value="${c.apres_min}"></label></div><p class="hint">Ton calendrier ne les donne pas : corrige-les.</p>` : ""}`;
  }
  const usual = (e) => { S.caler = { actif: true, avant_min: e.avant_min, apres_min: e.apres_min }; };
  /** La boucle qu'il faut pour cette séance, à 100 m près. */
  function sized(e) {
    const c = S.caler;
    const before = e.complete ? e.avant_m : c.avant_min * e.m_par_min[0]; const after = e.complete ? e.apres_m : c.apres_min * e.m_par_min[1];
    f.temps = false; f.distance_m = Math.max(1000, Math.round((before + (e.cote ? 0 : e.coeur_m) + after) / 100) * 100);
  }

  function zone() {
    const zones = data.zones; const guess = S.zone && !S.zone.id;
    return `<div class="pc-lieu"><span class="pc-lab">Zone</span>
        ${S.zone ? `<div class="pc-champ pc-zone">${zones.length > 1 ? `<select data-zone aria-label="Ma zone">${zones.map((z) => `<option value="${z.id}" ${z.id === S.zone.id ? "selected" : ""}>${F.escape(z.nom)}</option>`).join("")}</select>` : `<span>${F.escape(S.zone.nom)}</span>`}
          <span class="pc-ligne"><button type="button" class="pc-lien" data-zone-edit>Modifier</button>${S.zone.id ? `<button type="button" class="pc-lien" data-zone-new>Autre zone</button>` : ""}</span></div>
        ${guess ? `<p class="hint">Dessinée d'après tes sorties : corrige-la si tu veux, tes parcours n'en sortiront jamais.</p>` : explored()}`
    : `<button type="button" class="btn btn-primary btn-block" data-zone-new>${icon("edit")}Dessiner ma zone</button><p class="hint">Tes parcours resteront dedans : dessine le secteur où tu aimes courir.</p>`}</div>`;
  }

  /** « Tu as couru 57 % de ses chemins » : ce qu'OpenStreetMap en dit, dès que c'est lu (une minute, la première fois). */
  function explored() {
    const a = S.alentours;
    if (a?.bilan) {
      const { chemins, rues } = a.bilan; const part = (x) => (x.total_m ? pct(x.courus_m / x.total_m) : null);
      const said = [part(chemins) && `${part(chemins)} de ses chemins`, part(rues) && `${part(rues)} de ses rues`].filter(Boolean).join(" et ");
      return said ? `<p class="hint">Tu as couru ${said}. <button type="button" class="pc-lien" data-explorer>${S.explore ? "Cacher" : "Voir sur la carte"}</button></p>` : "";
    }
    if (a?.attente) return `<p class="hint">Je lis les chemins de ta zone sur OpenStreetMap, une fois pour toutes : ${a.faits} morceau${a.faits > 1 ? "x" : ""} sur ${a.total}…</p>`;
    return a && a.faits < a.total ? `<p class="hint">OpenStreetMap ne répond pas pour l'instant : les fontaines, les points de vue et « Explorer » reviendront. Le reste marche.</p>` : "";
  }

  /** Le nom d'un lieu où passer, s'il vient de la carte des alentours. */
  function stopName(p, i) {
    const known = (S.alentours?.points || []).find((x) => metres([x.lat, x.lon], p) < 20);
    return known ? F.escape(known.nom || LIEUX[known.genre][0]) : `Lieu ${i + 1}`;
  }

  /** « Aujourd'hui vers 18 h : il fera nuit, 14 mm de pluie en trois jours. » et de quoi cocher ce qui va avec. */
  function weather() {
    const c = S.conditions;
    if (!c) return "";
    const today = F.isoDate(new Date()); const tomorrow = F.isoDate(F.addDays(new Date(), 1));
    const day = c.jour === today ? "Aujourd'hui" : c.jour === tomorrow ? "Demain" : F.dateLong(c.jour);
    const hours = Array.from({ length: 19 }, (_, i) => i + 5);
    const todo = c.conseils.filter((x) => !wants(f, x.cle));
    return `<div class="pc-temps"><p>${F.escape(day)} vers <select data-heure aria-label="Heure de la sortie">${hours.map((h) => `<option value="${h}" ${h === c.heure ? "selected" : ""}>${h} h</option>`).join("")}</select>${c.conseils.length ? ` : ${F.escape(c.conseils.map((x) => x.texte).join(", "))}.` : ""}</p>
      ${todo.length ? `<button type="button" class="btn btn-small" data-adapter>Adapter le parcours</button>` : ""}</div>`;
  }

  const wishes = () => `<div class="pc-bloc"><span class="pc-lab">Envies</span><div class="pc-puces" role="group" aria-label="Envies">${ENVIES.map(([k, label, i, title]) =>
    `<button type="button" class="pc-puce" data-envie="${k}" aria-pressed="${wants(f, k)}" title="${title}">${icon(i)}${label}</button>`).join("")}</div>${weather()}</div>`;

  function options() {
    const n = extras(f);
    const slope = f.pente_max == null ? PENTE[1] : f.pente_max; const near = f.rayon_m == null ? RAYON[1] : f.rayon_m / 1000;
    return `<details class="pc-plus" ${S.plus ? "open" : ""}><summary>Plus d'options${n ? ` <span class="pc-nombre">${n}</span>` : ""}</summary><div class="pc-options">
        <div class="pc-lieu"><span class="pc-lab">Chemins</span>${seg("chemins", f.chemins, CHEMINS)}</div>
        <label class="pc-glisse"><span class="pc-lab">Nouveauté</span><b data-vu="nouveau">${NOUVEAU[f.nouveaute - 1]}</b><input type="range" data-nouveau min="1" max="5" step="1" value="${f.nouveaute}"></label>
        <label class="pc-glisse"><span class="pc-lab">Pente maximale</span><b data-vu="pente">${f.pente_max == null ? "Libre" : `${f.pente_max} %`}</b><input type="range" data-pente min="${PENTE[0]}" max="${PENTE[1]}" step="1" value="${slope}"></label>
        <label class="pc-glisse"><span class="pc-lab">Rester près du départ</span><b data-vu="rayon">${f.rayon_m == null ? "Libre" : `à ${near} km au plus`}</b><input type="range" data-rayon min="${RAYON[0]}" max="${RAYON[1]}" step="1" value="${near}"></label>
        <label class="field"><span>D+ visé (en mètres)</span><input type="number" data-dplus min="0" max="5000" step="10" placeholder="Laisse vide pour suivre le curseur" value="${f.dplus_m ?? ""}"></label>
        <label class="field"><span>Partir plutôt vers</span><select data-cap>${CAPS.map(([v, label]) => `<option value="${v ?? ""}" ${v === f.direction ? "selected" : ""}>${label}</option>`).join("")}</select></label>
        <div class="field"><span>Passer par</span>${f.passages.map((p, i) => `<span class="pc-ligne pc-passage">${stopName(p, i)}<button type="button" class="pc-lien" data-passage-non="${i}">Enlever</button></span>`).join("")}
          ${f.passages.length < 5 ? `<button type="button" class="btn btn-small" data-viser="passage">${icon("plus")}Un lieu sur la carte</button>` : ""}</div>
        <label class="check"><input type="checkbox" data-axes ${f.eviter_grands_axes ? "checked" : ""}><span>Éviter les grands axes <small>(en orange et en jaune sur la carte)</small></span></label>
        <label class="check"><input type="checkbox" data-doubles ${f.accepter_doubles ? "checked" : ""}>Accepter de repasser au même endroit</label>
        ${data.seances.length ? `<label class="check"><input type="checkbox" data-preparer ${data.preparer ? "checked" : ""}><span>Préparer trois parcours la veille de chaque séance <small>(avec tes derniers réglages)</small></span></label>` : ""}
        ${data.evites.length ? `<p class="hint">${data.evites.length} endroit${data.evites.length > 1 ? "s" : ""} où ne plus passer. <button type="button" class="pc-lien" data-evites-voir>Voir la liste</button></p>` : ""}
        <p class="pc-ligne pc-garde"><button type="button" class="pc-lien" data-garder-recette>Garder ces réglages en recette</button>${data.recettes.length ? `<button type="button" class="pc-lien" data-ranger="recettes">Ranger mes recettes</button>` : ""}</p>
      </div></details>`;
  }

  function draw() {
    panel.innerHTML = `
      <header class="pc-titre"><h1>Parcours</h1></header>
      ${mine()}
      ${ready()}
      ${recipes()}
      ${S.zone ? zone() : ""}
      ${place("depart", "Départ")}
      ${S.zone ? "" : zone()}
      ${session()}
      ${seg("forme", f.ab ? "ab" : "boucle", [["boucle", "Boucle"], ["ab", "De A à B"]])}
      ${f.ab ? place("arrivee", "Arrivée") : ""}
      <div class="pc-bloc">${seg("mode", f.temps ? "temps" : "distance", [["distance", "Distance"], ["temps", "Temps"]])}
        ${f.temps ? `<div class="pc-deux"><label><span class="sr-only">Durée</span><input type="text" data-minutes value="${minutes(f.minutes)}" inputmode="text"></label>
          <label class="pc-unite"><span class="sr-only">Allure</span><input type="text" data-allure value="${F.pace(1000 / ctx.pace())}" inputmode="numeric"><i>min/km</i></label></div>
          <p class="hint" data-soit>Soit ${km(ctx.distance())} à plat${f.allure_s ? "" : ", à ton allure habituelle"} ; un peu moins s'il y a des côtes.</p>`
    : `<label class="pc-glisse"><span class="pc-lab">Distance</span><b data-vu="distance">${km(f.distance_m)}</b><input type="range" data-distance min="2000" max="42000" step="500" value="${Math.min(42000, f.distance_m)}"></label>`}</div>
      <div class="pc-bloc"><span class="pc-lab">Terrain</span>${seg("terrain", f.terrain, Object.entries(TERRAINS).map(([k, [label]]) => [k, label]))}
        <label class="pc-glisse ${f.nuit ? "pc-pause" : ""}"><span class="pc-lab">Part de chemin</span><b data-vu="chemin">${f.nuit ? "Rues éclairées" : pct(f.part_chemin)}</b><input type="range" data-chemin min="0" max="100" step="5" value="${Math.round(f.part_chemin * 100)}" ${f.nuit ? "disabled" : ""}></label>
        <label class="pc-glisse"><span class="pc-lab">Dénivelé</span><b data-vu="cran">${f.dplus_m != null ? `${f.dplus_m} m` : CRANS[f.cran_dplus - 1]}</b><input type="range" data-cran min="1" max="5" step="1" value="${f.cran_dplus}" ${f.dplus_m != null ? "disabled" : ""}></label></div>
      ${wishes()}
      ${options()}
      <button type="button" class="btn btn-primary btn-block pc-go" data-go ${S.search ? "disabled" : ""}>${S.search ? "Je cherche…" : "Proposer des parcours"}</button>
      <button type="button" class="btn btn-block" data-tracer>Tracer à la main</button>
      <p class="pc-liens"><button type="button" class="pc-lien" data-importer>Importer un fichier GPX</button></p>
      ${data.moteur.repond ? "" : `<p class="hint error">Le calcul des parcours ne répond pas pour l'instant. Tes parcours gardés restent là.</p>`}`;
    ctx.drawResume([S.zone?.nom, f.temps ? minutes(f.minutes) : km(f.distance_m), f.nuit ? "de nuit" : `${TERRAINS[f.terrain][0].toLowerCase()} · ${pct(f.part_chemin)} chemin`].filter(Boolean).join(" · "));
  }

  // ------------------------------------------------------------- les conditions du jour
  let asked = 0;
  /** ``hour`` : celle qu'il choisit ; sinon le serveur prend celle de la séance, ou le meilleur créneau du jour. */
  async function conditions(hour = null) {
    const mine = (asked += 1);
    const s = data.seances[S.seance];
    const start = f.depart || S.zone?.depart;
    try {
      const c = await api.get("/api/parcours/conditions", { jour: s?.date || "", minutes: Math.min(1440, Math.round((ctx.distance() / 1000) * ctx.pace() / 60)) || 60,
        ...(hour != null ? { heure: hour } : {}), ...(start ? { lat: start[0].toFixed(1), lon: start[1].toFixed(1) } : {}) }, { fresh: true });
      if (mine !== asked || !ctx.alive()) return;
      S.conditions = c; draw();
    } catch { /* sans météo, la page vit très bien */ }
  }

  // ------------------------------------------------------------- ce qu'on touche
  const live = {
    distance: (v) => { f.distance_m = Number(v); return km(f.distance_m); },
    chemin: (v) => { f.part_chemin = Number(v) / 100; return pct(f.part_chemin); },
    cran: (v) => { f.cran_dplus = Number(v); return CRANS[f.cran_dplus - 1]; },
    nouveau: (v) => { f.nouveaute = Number(v); return NOUVEAU[f.nouveaute - 1]; },
    pente: (v) => { f.pente_max = Number(v) >= PENTE[1] ? null : Number(v); return f.pente_max == null ? "Libre" : `${f.pente_max} %`; },
    rayon: (v) => { f.rayon_m = Number(v) >= RAYON[1] ? null : Number(v) * 1000; return f.rayon_m == null ? "Libre" : `à ${v} km au plus`; },
  };
  const touched = () => { S.recette = null; };
  panel.addEventListener("input", (e) => {
    const t = e.target;
    const key = Object.keys(live).find((k) => t.matches(`[data-${k}]`));
    if (key) { touched(); panel.querySelector(`[data-vu="${key}"]`).textContent = live[key](t.value); if (key === "rayon") ctx.drawMap(); return; }
    if (t.matches("[data-adresse]")) {
      const mine = (typing += 1);
      setTimeout(() => { if (mine === typing && ctx.alive()) suggest(t.dataset.adresse, t.value); }, 350);
    }
  });
  panel.addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches("[data-heure]")) { conditions(Number(t.value)); return; }
    if (t.matches("[data-preparer]")) {
      data.preparer = t.checked;
      api.put("/api/settings", { parcours_prets: t.checked }).then(() => toast(t.checked ? "Trois parcours t'attendront la veille de chaque séance." : "D'accord, plus de parcours préparés d'avance.")).catch(say);
      return;
    }
    if (t.matches("[data-nouveau], [data-pente], [data-rayon]")) { S.plus = true; draw(); return; }
    touched();
    if (t.matches("[data-minutes]")) {
      const n = parseMinutes(t.value);
      if (n && n >= 5) f.minutes = n; else toast("Écris une durée, par exemple 1 h 05 ou 45 min.", { error: true });
      draw();
    } else if (t.matches("[data-allure]")) {
      const s = F.parsePace(t.value);
      if (s && s >= 150 && s <= 900) f.allure_s = s; else toast("Écris une allure, par exemple 5:30.", { error: true });
      draw();
    } else if (t.matches("[data-zone]")) {
      ctx.useZone(data.zones.find((z) => z.id === t.value));
    } else if (t.matches("[data-seance]")) {
      S.seance = t.value === "" ? null : Number(t.value);
      const s = data.seances[S.seance];
      if (s?.efforts) { usual(s.efforts); sized(s.efforts); }
      else if (s?.distance_m) { f.temps = false; f.distance_m = s.distance_m; } else if (s?.minutes) { f.temps = true; f.minutes = s.minutes; }
      draw(); conditions();
    } else if (t.matches("[data-caler]")) { S.caler.actif = t.checked; draw(); }
    else if (t.matches("[data-bout]")) { S.caler[t.dataset.bout] = Math.max(0, Math.min(120, Number(t.value) || 0)); sized(data.seances[S.seance].efforts); draw(); }
    else if (t.matches("[data-dplus]")) { f.dplus_m = t.value === "" ? null : Math.max(0, Math.min(5000, Number(t.value) || 0)); S.plus = true; draw(); } else if (t.matches("[data-cap]")) { f.direction = t.value === "" ? null : Number(t.value); draw(); }
    else if (t.matches("[data-axes]")) { f.eviter_grands_axes = t.checked; draw(); }
    else if (t.matches("[data-doubles]")) { f.accepter_doubles = t.checked; draw(); }
  });
  panel.addEventListener("toggle", (e) => { if (e.target.matches?.(".pc-plus")) S.plus = e.target.open; }, true);
  panel.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const d = b.dataset;
    if ("go" in d) ctx.search();
    else if (d.pret) ctx.ready(data.prets[Number(d.pret)]);
    else if (d.recette) apply(data.recettes.find((r) => r.id === d.recette));
    else if (d.envie) { touched(); toggle(f, d.envie); draw(); }
    else if ("adapter" in d) { touched(); S.conditions.conseils.forEach((c) => toggle(f, c.cle, true)); draw(); }
    else if (d.chemins) { touched(); f.chemins = d.chemins; draw(); }
    else if ("repere" in d) { f.temps = true; f.minutes = data.seances[S.seance].repere.minutes; draw(); conditions(); }
    else if ("explorer" in d) ctx.explorer();
    else if ("tracer" in d) ctx.trace(); else if ("importer" in d) ctx.importer();
    else if ("zoneEdit" in d) ctx.editZone(S.zone);
    else if ("zoneNew" in d) ctx.editZone(null);
    else if (d.forme) { touched(); f.ab = d.forme === "ab"; draw(); ctx.drawMap(); } else if (d.mode) { if (d.mode === "distance" && f.temps) f.distance_m = Math.round(ctx.distance() / 500) * 500; f.temps = d.mode === "temps"; draw(); } else if (d.terrain) { touched(); f.terrain = d.terrain; [, f.part_chemin] = TERRAINS[d.terrain]; f.allure_s = null; draw(); } else if (d.ouvrir) {
      const box = b.nextElementSibling; box.hidden = !box.hidden; b.setAttribute("aria-expanded", String(!box.hidden)); S.ouvert = box.hidden ? null : d.ouvrir;
      if (!box.hidden && !ctx.phone()) box.querySelector("input").focus();
    } else if (d.place) { const x = data.lieux.find((y) => y.id === d.place); setPlace(d.pour, [x.lat, x.lon], x.nom, true); }
    else if (d.ici) here(d.ici); else if (d.viser) ctx.aim(d.viser); else if (d.passageNon) { f.passages.splice(Number(d.passageNon), 1); S.plus = true; draw(); ctx.drawMap(); } else if ("evitesVoir" in d) ctx.avoided();
    else if (d.garderLieu) keepPlace(d.garderLieu); else if ("garderRecette" in d) keepRecipe(); else if (d.ranger) tidy(d.ranger);
  });

  // ------------------------------------------------------------- les départs
  /** ``saved`` : un de mes lieux. Hors de la zone affichée, on passe à celle qui le contient. */
  function setPlace(key, p, name, saved = false) {
    if (key === "passage") { f.passages.push(p); S.plus = true; } else { f[key] = p; f[`${key}_nom`] = name; S.ouvert = null; }
    const out = S.zone?.contour && !inside(p, S.zone.contour);
    const other = out && saved ? data.zones.find((z) => inside(p, z.contour)) : null;
    if (other) { S.zone = other; ctx.clear(); }
    draw(); ctx.drawMap();
    if (saved) ctx.look(p);
    if (out && !other) toast("Ce point est en dehors de ta zone : déplace-le, ou agrandis la zone.", { error: true });
  }

  async function suggest(key, q) {
    const box = panel.querySelector(`[data-suggest="${key}"]`);
    if (!box) return;
    if (q.trim().length < 3) { box.innerHTML = ""; return; }
    try {
      const c = ctx.center();
      const found = await api.get("/api/parcours/adresse", { q, lat: c[0].toFixed(1), lon: c[1].toFixed(1) });
      if (!box.isConnected) return;
      box.innerHTML = found.length ? found.map((x, i) => `<button type="button" data-i="${i}">${F.escape(x.nom)}</button>`).join("") : `<p class="hint">Aucune adresse trouvée.</p>`;
      box.querySelectorAll("[data-i]").forEach((btn) => btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const x = found[Number(btn.dataset.i)];
        setPlace(key, [x.lat, x.lon], x.nom); ctx.look([x.lat, x.lon]);
      }));
    } catch (err) { if (box.isConnected) box.innerHTML = `<p class="hint error">${F.escape(err.message)}</p>`; }
  }

  function here(key) {
    if (!navigator.geolocation) { toast("Ce navigateur ne donne pas la position : touche plutôt la carte.", { error: true }); return; }
    navigator.geolocation.getCurrentPosition(
      (pos) => { if (ctx.alive()) { const p = [pos.coords.latitude, pos.coords.longitude]; setPlace(key, p, "Ma position"); ctx.look(p); } },
      () => toast("Je n'ai pas eu ta position : autorise-la dans le navigateur, ou touche la carte.", { error: true }),
      { enableHighAccuracy: true, timeout: 12000 });
  }

  // ------------------------------------------------------------- mes lieux, mes recettes
  function ask(title, text, value, extra, send) {
    const dlg = openDialog(`<form class="dlg" method="dialog"><div class="dlg-head"><h2>${title}</h2><p>${text}</p></div><div class="dlg-body">
      <label class="field"><span>Nom</span><input type="text" name="nom" maxlength="40" required value="${F.escape(value)}"></label>${extra}</div>
      <div class="dlg-foot"><button type="button" class="btn" data-non>Annuler</button><button type="submit" class="btn btn-primary">Garder</button></div></form>`);
    dlg.querySelector("[data-non]").onclick = () => dlg.close();
    dlg.querySelector("input[name=nom]").select();
    dlg.querySelector("form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await send(new FormData(e.target)); dlg.close(); draw(); } catch (err) { say(err); }
    });
  }

  function keepPlace(key) {
    const guess = /^(Point sur la carte|Ma position|Départ habituel)$/.test(f[`${key}_nom`]) ? (data.lieux.length ? "" : "Maison") : f[`${key}_nom`].slice(0, 40);
    ask("Garder ce lieu", "Il s'ajoute à tes départs, en un clic.", guess, "", async (form) => {
      data.lieux = await api.put("/api/parcours/lieux", { nom: form.get("nom"), lat: f[key][0], lon: f[key][1] });
      f[`${key}_nom`] = form.get("nom"); S.ouvert = null; toast("Lieu gardé.");
    });
  }

  function keepRecipe() {
    ask("Garder ces réglages", "Un clic sur la recette, en haut de la page, les remet tous. Le même nom la remplace.",
      data.recettes.find((r) => r.id === S.recette)?.nom || "", `<label class="check"><input type="checkbox" name="depart">Toujours depuis ce départ et dans cette zone</label>`, async (form) => {
        const before = new Set(data.recettes.map((r) => r.id));
        data.recettes = await api.put("/api/parcours/recettes", { nom: form.get("nom"), depart: form.get("depart") === "on", reglages: request(f, S.zone, ctx.distance()) });
        S.recette = (data.recettes.find((r) => !before.has(r.id)) || data.recettes.find((r) => r.nom === form.get("nom").trim()))?.id || null;
        toast("Recette gardée.");
      });
  }

  function apply(recipe) {
    const old = { ...f };
    Object.assign(f, formOf(recipe.reglages));
    if (!recipe.reglages.depart) ["depart", "depart_nom", "arrivee", "arrivee_nom", "ab", "passages"].forEach((k) => { f[k] = old[k]; });
    S.recette = recipe.id;
    const zone_ = recipe.reglages.depart && data.zones.find((z) => z.id === recipe.reglages.zone_id);
    if (zone_ && zone_.id !== S.zone?.id) { S.zone = zone_; ctx.clear(); ctx.frame(); }
    draw(); ctx.drawMap();
  }

  function tidy(what) {
    const title = what === "lieux" ? "Mes lieux" : "Mes recettes";
    const dlg = openDialog(`<div class="dlg"><div class="dlg-head"><h2>${title}</h2></div>
      <div class="dlg-body pc-liste">${data[what].map((x) => `<div class="pc-ligne" data-id="${x.id}"><span>${F.escape(x.nom)}</span><button type="button" class="btn btn-small" data-non>Enlever</button></div>`).join("")}</div>
      <div class="dlg-foot"><button type="button" class="btn btn-primary" data-ok>Fermer</button></div></div>`);
    dlg.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if ("ok" in b.dataset) { dlg.close(); return; }
      const line = b.closest("[data-id]");
      try { data[what] = await api.del(`/api/parcours/${what}/${line.dataset.id}`); line.remove(); draw(); if (!data[what].length) dlg.close(); } catch (err) { say(err); }
    });
  }

  /** Reprend des réglages gardés (ceux qui ont fait les parcours de la veille), pour la séance ``rank``. */
  function adopt(settings, rank) {
    Object.assign(f, formOf(settings));
    S.recette = null; S.seance = rank >= 0 ? rank : null;
    const s = data.seances[S.seance];
    if (s?.efforts) usual(s.efforts);
    S.zone = data.zones.find((z) => z.id === settings.zone_id) || S.zone;
  }

  return { draw, conditions, setPlace, adopt };
}
