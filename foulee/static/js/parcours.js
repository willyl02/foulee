// La page « Parcours » : des boucles variées qui ne sortent jamais de ma zone. À gauche les réglages, au milieu la carte,
// en dessous les propositions ; sur le téléphone, les réglages d'abord, puis la carte et une proposition à la fois.
// Le calcul se fait sur le serveur (foulee/parcours/) ; ici on demande, on montre, on retouche et on garde.
import * as api from "./api.js";
import { confirm, openDialog } from "./editor.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { Carte, inside } from "./parcours-carte.js";
import { formOf, kept as keptWishes, request } from "./parcours-demande.js";
import { renderMesParcours } from "./parcours-mes.js";
import { dplus, drawProfile, effort, ground, km, mesurer, minutes, pct, shape } from "./parcours-outils.js";
import { panneau } from "./parcours-panneau.js";
import { Tracer } from "./parcours-tracer.js";
import { zoneEditor } from "./parcours-zones.js";

const LEVERS = { grands_axes: "Accepter les grands axes", doubles: "Accepter de repasser" };
const PACE = 330;  // 5:30 au km, tant qu'aucune sortie ne dit mieux
const phone = () => window.matchMedia("(max-width: 900px)").matches;

export async function renderParcours(page, boot, { toast, params = new URLSearchParams(), keep }) {
  page.innerHTML = `<div class="pc pc-attente"><p class="hint">Ouverture de la carte…</p></div>`;
  const waiting = page.firstElementChild;  // disparu : parti sur une autre page pendant l'ouverture, on ne revient pas dessus
  let data;
  let state;
  try {
    [data, state] = await Promise.all([api.get("/api/parcours", null, { fresh: true }), api.get("/api/parcours/recherche", null, { fresh: true })]);
  } catch (err) {
    waiting.innerHTML = `<p class="error">${F.escape(err.message)}</p>`;
    return;
  }
  if (!waiting.isConnected) return;
  if (!data.moteur.installe) { page.innerHTML = missingEngine(boot.en_ligne?.compte?.admin); return; }

  const last = data.derniere || {};
  const usual = data.habituelle;
  const S = {
    zone: data.zones.find((z) => z.id === last.zone_id) || data.zones[0] || (usual?.contour ? { ...usual } : null),
    props: [], manuel: null, sel: 0, constat: null, tracer: null, cancel: null, plus: false,
    seance: null,  // le parcours est pour cette séance du calendrier (son rang dans data.seances)
    caler: { actif: true, avant_min: 20, apres_min: 10 },  // placer ses efforts au bon endroit
    recette: null, conditions: null, ouvert: null,  // la recette suivie, le temps qu'il fera, le départ en train d'être choisi
    pret: null,  // la séance ({ jour, seance }) dont on regarde les parcours préparés la veille
    form: formOf(last),
  };
  const f = S.form;
  if (!f.depart) { f.depart = S.zone?.depart || usual?.depart || null; f.depart_nom = f.depart ? "Départ habituel" : ""; }
  const usualPace = () => data.allures[f.terrain === "trail" ? "trail" : "course"] || data.allures.course || PACE;
  const pace = () => f.allure_s || usualPace();
  const distance = () => (f.temps ? Math.round((f.minutes * 60 / pace()) * 1000) : f.distance_m);
  const items = () => [...(S.manuel ? [S.manuel] : []), ...S.props];
  const current = () => items()[S.sel];

  page.innerHTML = `<div class="pc" data-vue="reglages">
    <section class="pc-panneau" aria-label="Réglages du parcours"></section>
    <section class="pc-scene">
      <div class="pc-map" aria-label="Carte"></div>
      <button type="button" class="pc-resume" hidden></button>
      <div class="pc-avance" hidden><span></span></div>
      <div class="pc-barre" hidden></div>
      <div class="pc-fiche" hidden></div>
    </section>
    <section class="pc-bas" hidden></section>
  </div>`;
  const $ = (sel) => page.querySelector(sel);
  const root = $(".pc"); const panel = $(".pc-panneau"); const bar = $(".pc-barre"); const sheet = $(".pc-fiche"); const strip = $(".pc-bas");
  const fond = boot.reglages?.carte_fond || "osm";
  const carte = new Carte($(".pc-map"), fond);
  let alive = true;
  keep?.({ dispose() { alive = false; watchTop.disconnect(); S.tracer?.stop(); carte.dispose(); } });
  // la page tient dans l'écran, sous ce qui la précède (un bandeau de l'administrateur, la barre du téléphone)
  const measure = () => { const top = root.getBoundingClientRect().top + window.scrollY; root.style.setProperty("--pc-haut", `${Math.round(top)}px`); };
  measure();
  const watchTop = new ResizeObserver(measure);
  watchTop.observe(document.getElementById("demo-strip")); watchTop.observe(document.body);
  const show = (vue) => {
    const before = root.dataset.vue;
    root.dataset.vue = vue; carte.map.invalidateSize();
    if (vue === "carte") window.scrollTo(0, 0);
    if (vue === "carte" && before !== vue && phone()) frame();  // cachée, la carte n'avait pas de taille où se cadrer
  };
  const say = (err) => { if (alive) toast(err.message, { error: true }); };
  if (fond === "aucun") toast("Le fond de carte est coupé dans tes Réglages : ici, il aide bien.");

  // =============================================================== la carte
  function drawMap() {
    carte.zone(S.zone?.contour, S.zone?.interdits, data.evites, f.rayon_m && f.depart ? [f.depart, f.rayon_m] : null);
    if (S.tracer) { carte.points({}); return; }
    carte.points({ depart: f.depart, arrivee: f.ab ? f.arrivee : null, passages: f.passages }, (key, p) => {
      if (key === "depart") { f.depart = p; f.depart_nom = "Point sur la carte"; } else if (key === "arrivee") { f.arrivee = p; f.arrivee_nom = "Point sur la carte"; } else f.passages[Number(key.split("-")[1])] = p;
      drawPanel(); drawMap();
    });
    carte.routes(items(), S.sel, (i) => select(i), touchRoute);
  }

  function frame() {
    const item = current();
    const wide = !phone();
    if (item) carte.fit(item.points, wide ? [40, 40, 40, 340] : [70, 24, 30, 24]);
    else if (S.zone?.contour) carte.fit(S.zone.contour);
    else if (f.depart) carte.map.setView(f.depart, 13);
  }

  /** Toucher le parcours choisi : « Ne plus passer ici ». */
  function touchRoute(p) {
    const box = document.createElement("div");
    box.className = "pc-bulle";
    box.innerHTML = `<button type="button" class="btn btn-small">Ne plus passer ici</button>`;
    const popup = L.popup({ closeButton: false, offset: [0, -4] }).setLatLng(p).setContent(box).openOn(carte.map);
    box.querySelector("button").addEventListener("click", async () => {
      popup.remove();
      try {
        const place = await api.post("/api/parcours/evites", { lat: p[0], lon: p[1] });
        if (!data.evites.some((e) => e.id === place.id)) data.evites.push(place);
        drawMap(); drawPanel();
        toast("Retenu : les prochaines recherches n'y passeront plus.");
      } catch (err) { say(err); }
    });
  }

  function select(i) {
    const n = items().length;
    if (!n) return;
    S.sel = (i + n) % n;
    drawMap(); drawSheet(); drawStrip(); frame();
  }

  // =============================================================== les réglages
  const ctx = {
    S, data, toast, say, phone, pace, distance, alive: () => alive, drawMap: () => drawMap(), frame: () => frame(), clear: () => clear(),
    search: () => search(), ready: (which) => ready(which), trace: () => trace(), editZone: (z) => editZone(z), aim: (key) => aim(key), avoided: () => avoided(),
    look: (p) => carte.map.setView(p, 14), center: () => { const c = carte.map.getCenter(); return [c.lat, c.lng]; },
    useZone(zone) {
      S.zone = zone;
      if (zone.depart && !(f.depart && inside(f.depart, zone.contour))) { f.depart = zone.depart; f.depart_nom = "Départ habituel"; }
      clear(); drawPanel(); drawMap(); frame();
    },
    drawResume(text) { $(".pc-resume").innerHTML = `<span>${F.escape(text)}</span><i>Modifier</i>`; },
  };
  const settings = panneau(ctx, panel);
  const drawPanel = () => settings.draw();
  const { setPlace } = settings;
  $(".pc-resume").addEventListener("click", () => show("reglages"));

  function aim(key) {
    S.cancel?.();
    show("carte");
    sheet.hidden = true;
    const names = { depart: "ton départ", arrivee: "ton arrivée", passage: "le lieu où passer" };
    const off = carte.pick((p) => { end(); setPlace(key, p, "Point sur la carte"); });
    const end = () => { off(); S.cancel = null; bar.hidden = true; drawSheet(); if (phone()) show("reglages"); };
    S.cancel = end; drawSheet();
    bar.innerHTML = `<span>Touche la carte pour placer ${names[key]}.</span><button type="button" class="btn btn-small">Annuler</button>`;
    bar.hidden = false;
    bar.querySelector("button").onclick = end;
  }

  function avoided() {
    const dlg = openDialog(`<div class="dlg"><div class="dlg-head"><h2>Où ne plus passer</h2><p>Touche un parcours sur la carte pour en ajouter.</p></div>
      <div class="dlg-body pc-liste">${data.evites.map((x, i) => `<div class="pc-ligne" data-id="${x.id}"><span>Endroit ${i + 1}</span><span class="pc-ligne"><button type="button" class="btn btn-small" data-voir>Voir</button><button type="button" class="btn btn-small" data-non>Y repasser</button></span></div>`).join("")}</div>
      <div class="dlg-foot"><button type="button" class="btn btn-primary" data-ok>Fermer</button></div></div>`);
    dlg.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if ("ok" in b.dataset) { dlg.close(); return; }
      const line = b.closest("[data-id]"); const x = data.evites.find((y) => y.id === line.dataset.id);
      if ("voir" in b.dataset) { dlg.close(); show("carte"); carte.map.setView([x.lat, x.lon], 16); return; }
      try { await api.del(`/api/parcours/evites/${x.id}`); data.evites = data.evites.filter((y) => y !== x); line.remove(); drawMap(); drawPanel(); if (!data.evites.length) dlg.close(); } catch (err) { say(err); }
    });
  }

  // =============================================================== la zone
  function editZone(zone) {
    S.cancel?.(); stopTrace();
    show("carte"); root.classList.add("pc-edite");
    carte.routes([], 0); carte.points({}); carte.zone(null, [], data.evites);
    sheet.hidden = true;
    const first = !zone && !S.zone;
    const end = () => { S.cancel = null; editor.stop(); root.classList.remove("pc-edite"); bar.hidden = true; drawPanel(); drawMap(); drawSheet(); frame(); if (phone()) show("reglages"); };
    const editor = zoneEditor({ carte, bar, toast, depart: f.depart, draft: zone || { nom: first ? "Ma zone" : "", contour: null, interdits: [] }, count: data.zones.length,
      onCancel: () => end(),
      onDelete: async () => {
        if (!await confirm("Supprimer cette zone ?", `« ${zone.nom} » et ses secteurs à éviter seront effacés. Tes parcours enregistrés restent.`, "Supprimer")) return false;
        await api.del(`/api/parcours/zones/${zone.id}`); data.zones = data.zones.filter((z) => z.id !== zone.id); S.zone = data.zones[0] || null; clear(); end(); toast("Zone supprimée.");
        return true;
      },
      onSave: async (draft) => {
        const start = f.depart && inside(f.depart, draft.contour) ? f.depart : draft.depart && inside(draft.depart, draft.contour) ? draft.depart : null;
        const saved = await keepZone({ ...draft, depart: start });
        S.zone = saved;
        if (start && !f.depart) { f.depart = start; f.depart_nom = "Départ habituel"; }
        clear(); end(); toast("Zone enregistrée.");
      } });
    S.cancel = end; drawSheet();
  }

  async function keepZone(draft) {
    const saved = await api.put("/api/parcours/zones", draft);
    const i = data.zones.findIndex((z) => z.id === saved.id);
    if (i >= 0) data.zones[i] = saved; else data.zones.push(saved);
    return saved;
  }

  // =============================================================== la recherche
  function clear() { S.props = []; S.constat = null; S.sel = 0; S.pret = null; drawSheet(); drawStrip(); }

  /** Les parcours préparés la veille, avec les réglages qui les ont faits : « Encore » en cherche d'autres du même genre. */
  async function ready({ jour, seance }, n = 0) {
    S.cancel?.(); stopTrace();
    try {
      const found = await api.get(`/api/parcours/prets/${encodeURIComponent(jour)}`, { seance: seance || "" }, { fresh: true });
      if (!alive) return;
      settings.adopt(found.reglages, data.seances.findIndex((s) => s.cle === found.seance));
      if (S.manuel && !S.manuel.change) S.manuel = null;
      state = { ...found, en_cours: false };
      show("carte"); receive();
      S.pret = { jour, seance: found.seance };
      if (S.props[n]) select(items().indexOf(S.props[n]));
      drawPanel(); settings.conditions();
    } catch (err) { say(err); }
  }

  async function search(again = false) {
    if (S.search) return;
    S.cancel?.(); stopTrace();
    if (!S.zone) { if (f.depart) { toast("D'abord ta zone : tes parcours resteront dedans."); editZone(null); } else toast("Dis d'abord d'où tu pars : la zone se dessinera autour.", { error: true }); return; }
    if (!f.depart) { toast("Choisis d'abord ton point de départ.", { error: true }); return; }
    if (f.ab && !f.arrivee) { toast("Choisis ton arrivée, ou reviens à une boucle.", { error: true }); return; }
    try {
      if (!S.zone.id) S.zone = await keepZone({ ...S.zone, depart: S.zone.depart && inside(S.zone.depart, S.zone.contour) ? S.zone.depart : null });  // chercher dedans, c'est l'accepter
      S.search = true; if (again !== true) clear(); drawMap(); drawPanel(); drawStrip();
      state = await api.post("/api/parcours/recherche", {
        ...request(f, S.zone, distance()), ...forSession(), zone: { contour: S.zone.contour, interdits: S.zone.interdits }, encore: again, ...(again === true && S.pret ? { pret: S.pret } : {}) });
      if (!alive) return;
      show("carte");
      await follow();
    } catch (err) { say(err); } finally { S.search = false; if (alive) { $(".pc-avance").hidden = true; drawPanel(); drawStrip(); } }
  }

  /** La séance choisie, et ses efforts à placer. L'échauffement n'est envoyé que si le calendrier ne le donne pas. */
  function forSession() {
    const s = data.seances[S.seance];
    if (!s) return {};
    return { seance: s.cle, caler: S.caler.actif, ...(s.efforts && !s.efforts.complete ? { avant_min: S.caler.avant_min, apres_min: S.caler.apres_min } : {}) };
  }

  async function follow() {
    const progress = $(".pc-avance");
    while (alive && state.en_cours) {
      progress.hidden = false;
      progress.firstElementChild.style.width = `${Math.round(8 + state.progression * 92)}%`;
      await new Promise((ok) => { setTimeout(ok, 450); });
      state = await api.get("/api/parcours/recherche", null, { fresh: true });
    }
    if (!alive) return;
    progress.hidden = true;
    if (state.erreur) { toast(state.erreur, { error: true }); show("reglages"); return; }
    receive();
  }

  function receive() {
    if (state.propositions.length || state.constat?.quoi !== "fini") {
      S.props = state.propositions;
      if (S.manuel?.kept && !S.manuel.change) S.manuel = null;  // enregistré, il se retrouve ; sinon il reste là, en tête
      S.sel = S.manuel && S.props.length ? 1 : 0;
    }
    S.constat = state.constat;
    drawMap(); drawSheet(); drawStrip(); frame();
  }

  // =============================================================== les propositions
  function verdict() {
    const c = S.constat;
    if (!c) return "";
    const accept = { temps: () => `Accepter ${minutes(c.valeur)}`, distance: () => `Accepter ${km(c.valeur)}`, chemin: () => `Accepter ${pct(c.valeur)}`, dplus: () => `Accepter ${c.valeur} m`, pente: () => `Accepter ${c.valeur} %`, doubles: () => "Accepter les passages en double" }[c.quoi];
    const enough = c.quoi === "distance" && c.valeur < 1000;
    const levers = c.leviers || [];  // ce qui bloque vraiment : le proposer avant de baisser la demande
    return `<div class="pc-constat" role="status"><p>${icon("info")}<span>${F.escape(c.texte)}</span></p><span class="pc-ligne">
      ${levers.map((x, i) => `<button type="button" class="btn btn-small ${i ? "" : "btn-primary"}" data-levier="${x.quoi}">${LEVERS[x.quoi]}</button>`).join("")}
      ${accept && !enough ? `<button type="button" class="btn btn-small ${levers.length ? "" : "btn-primary"}" data-accepter>${accept()}</button>` : ""}
      ${c.quoi === "fini" ? "" : f.rayon_m && ["distance", "temps"].includes(c.quoi) ? `<button type="button" class="btn btn-small" data-loin>Aller plus loin</button>` : `<button type="button" class="btn btn-small" data-agrandir>Agrandir la zone</button>`}</span></div>`;
  }

  function drawStrip() {
    const list = items();
    strip.hidden = !list.length && !S.constat;
    root.classList.toggle("pc-vide", strip.hidden);
    if (strip.hidden) { carte.map.invalidateSize(); return; }
    const n = S.props.length;
    strip.innerHTML = `${verdict()}
      <div class="pc-ligne pc-tete"><b>${n ? `${n} proposition${n > 1 ? "s" : ""} dans ta zone` : list.length ? "Mon tracé" : "Pas de proposition"}</b>${n ? `<button type="button" class="btn btn-small" data-encore ${S.search ? "disabled" : ""}>${icon("sync")}Encore</button>` : ""}</div>
      <div class="pc-cartes">${list.map((p, i) => `<button type="button" class="pc-carte" data-i="${i}" aria-pressed="${i === S.sel}">
        <span class="pc-haut"><b>${km(p.mesures.distance_m)}</b>${shape(p.points, 48)}</span>
        <span>${dplus(p.mesures.dplus)} D+</span><span>${pct(p.mesures.chemin)} chemin</span>${keptWishes(f, p.mesures).slice(0, 2).map((x) => `<span class="pc-tenu">${x}</span>`).join("")}
        ${p.fraicheur != null ? `<span class="pc-frais"><em>Fraîcheur ${pct(p.fraicheur)}</em><i><u style="width:${Math.round(p.fraicheur * 100)}%"></u></i></span>` : `<span class="pc-frais"><em>${p.kept ? F.escape(p.kept.nom) : "Mon tracé"}</em></span>`}</button>`).join("")}</div>`;
    carte.map.invalidateSize();
  }
  strip.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.i) select(Number(b.dataset.i));
    else if ("encore" in b.dataset) search(true);
    else if ("agrandir" in b.dataset) editZone(S.zone);
    else if ("loin" in b.dataset) { f.rayon_m = null; drawPanel(); drawMap(); search(); }
    else if (b.dataset.levier) {
      if (b.dataset.levier === "grands_axes") f.eviter_grands_axes = false; else f.accepter_doubles = true;
      S.plus = true; drawPanel(); search();
    }
    else if ("accepter" in b.dataset) {
      const c = S.constat;
      if (c.quoi === "temps") f.minutes = Math.max(5, c.valeur); else if (c.quoi === "distance") { f.temps = false; f.distance_m = Math.max(1000, Math.floor(c.valeur / 100) * 100); } else if (c.quoi === "chemin") f.part_chemin = c.valeur; else if (c.quoi === "dplus") f.dplus_m = c.valeur; else if (c.quoi === "pente") f.pente_max = c.valeur > 15 ? null : c.valeur; else f.accepter_doubles = true;
      search();
    }
  });

  /** « 3 × 10 min, du km 2,9 au km 8,1 : pente 1 %, sans carrefour » */
  function blocks(c) {
    if (!c) return "";
    const [from, to] = [c.blocs[0][0], c.blocs[c.blocs.length - 1][1]];
    const cross = c.carrefours ? `${c.carrefours} carrefour${c.carrefours > 1 ? "s" : ""}` : "sans carrefour";
    return `<p class="pc-blocs"><span>${c.cote ? `<b>${c.montees} montées</b> de ${Math.round(to - from)} m à ${F.dec1(c.pente)} %, au km ${F.dec1(from / 1000)}` : `<b>${F.escape(c.texte || c.titre)}</b>, du km ${F.dec1(from / 1000)} au km ${F.dec1(to / 1000)} : pente ${F.dec1(c.pente)} %, ${cross}`}</span></p>`;
  }

  /** Le temps qu'il faudra : celui de la séance s'il est écrit ; sinon l'allure à plat, corrigée de la pente. */
  const time = (item) => (item.calage?.minutes ? [F.duration(item.calage.minutes * 60, { short: true }), "ta séance"]
    : [F.duration((effort(item.points, data.pentes) / 1000) * pace(), { short: true }), `à ${F.pace(1000 / pace())} à plat`]);

  const stat = (value, label) => `<div><b>${value}</b><span>${label}</span></div>`;
  function drawSheet() {
    const item = current();
    $(".pc-resume").hidden = !phone() || Boolean(S.tracer || S.cancel);
    sheet.hidden = !item || Boolean(S.tracer || S.cancel);
    if (sheet.hidden) return;
    const m = item.mesures; const n = items().length; const k = item.kept;
    sheet.innerHTML = `
      ${n > 1 ? `<div class="pc-ligne pc-pages"><button type="button" class="btn btn-ghost icon-btn" data-avant aria-label="Parcours précédent">${icon("left")}</button><b>Parcours ${S.sel + 1} sur ${n}</b><button type="button" class="btn btn-ghost icon-btn" data-apres aria-label="Parcours suivant">${icon("right")}</button></div>` : ""}
      ${k ? `<div class="pc-ligne pc-nom"><b>${F.escape(k.nom)}</b><button type="button" class="btn btn-ghost icon-btn pc-etoile" data-etoile aria-pressed="${k.favori}" aria-label="Favori">${icon("star")}</button></div>` : ""}
      <div class="pc-stats">${stat(km(m.distance_m), "distance")}${stat(dplus(m.dplus), "D+")}${stat(pct(m.chemin), "chemin")}${stat(...time(item))}</div>
      <div class="pc-profil"></div>
      ${blocks(item.calage)}
      <p class="pc-sols">${[ground(m), F.isNum(m.pente_max) ? `pente ${Math.round(m.pente_max)} % au plus` : ""].filter(Boolean).join(" · ")}</p>
      ${keptWishes(f, m).length ? `<p class="pc-tenus">${keptWishes(f, m).map((x) => `<span>${x}</span>`).join("")}</p>` : ""}
      ${item.fraicheur != null ? `<div class="pc-frais"><em>Fraîcheur ${pct(item.fraicheur)}</em><small>pas pris depuis 3 mois</small><i><u style="width:${Math.round(item.fraicheur * 100)}%"></u></i></div>` : ""}
      ${k?.date_prevue && k.date_prevue >= F.isoDate(new Date()) ? `<p class="pc-date">${icon("calendar")}Prévu ${F.escape(F.dateLong(k.date_prevue).toLowerCase())}</p>` : ""}
      <div class="pc-actions">
        <button type="button" class="btn ${k && !item.change ? "" : "btn-primary"}" data-garder>${k && !item.change ? `${icon("check")}Enregistré` : k ? "Enregistrer les changements" : "Enregistrer"}</button>
        <button type="button" class="btn" data-montre>${icon("watch")}Vers la montre</button>
        <button type="button" class="btn" data-retoucher>${icon("edit")}Retoucher</button>
        <button type="button" class="btn" data-date>${icon("calendar")}${k?.date_prevue ? "Changer la date" : "Prévoir une date"}</button>
      </div>`;
    drawProfile(sheet.querySelector(".pc-profil"), item.points, item.sol, (p) => carte.follow(p), item.calage?.blocs);
  }
  sheet.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if ("avant" in d) select(S.sel - 1); else if ("apres" in d) select(S.sel + 1);
    else if ("retoucher" in d) trace(current()); else if ("garder" in d) save(current(), { again: true }); else if ("montre" in d) watch(current()); else if ("date" in d) plan(current()); else if ("etoile" in d) star(current());
  });
  // sur le téléphone, on passe d'un parcours à l'autre du doigt (hors du profil, qui se lit aussi du doigt)
  let swipe = null;
  sheet.addEventListener("touchstart", (e) => { swipe = e.target.closest(".pc-profil") ? null : [e.touches[0].clientX, e.touches[0].clientY]; }, { passive: true });
  sheet.addEventListener("touchend", (e) => {
    if (!swipe || items().length < 2) return;
    const dx = e.changedTouches[0].clientX - swipe[0]; const dy = e.changedTouches[0].clientY - swipe[1];
    if (Math.abs(dx) > 50 && Math.abs(dx) > 2 * Math.abs(dy)) select(S.sel + (dx < 0 ? 1 : -1));
  });

  // =============================================================== garder, prévoir, envoyer
  const body = (item) => ({ points: item.points, sol: item.sol, traits: item.traits || "", infos: { source: item.source || "recherche", ...(item.calage ? { blocs: item.calage } : {}) } });
  const wasKept = (item, kept) => {
    item.kept = kept; item.change = false;
    data.parcours = [kept, ...data.parcours.filter((p) => p.id !== kept.id)];
    drawSheet(); drawStrip(); drawPanel();
    return kept;
  };

  /** Le parcours gardé, en demandant son nom la première fois ; null si on renonce. */
  function save(item, { again = false, title = "Enregistrer ce parcours" } = {}) {
    if (item.kept && item.change) return api.put(`/api/parcours/mes/${item.kept.id}`, body(item)).then((k) => { toast("Changements enregistrés."); return wasKept(item, k); }).catch((err) => { say(err); return null; });
    if (item.kept && !again) return Promise.resolve(item.kept);
    const k = item.kept;
    const loop = !f.ab;
    return new Promise((ok) => {
      const dlg = openDialog(`<form class="dlg" method="dialog"><div class="dlg-head"><h2>${k ? "Ce parcours" : title}</h2></div><div class="dlg-body">
        <label class="field"><span>Nom</span><input type="text" name="nom" maxlength="80" required value="${F.escape(k?.nom || `${loop ? "Boucle" : "Parcours"} de ${km(item.mesures.distance_m)}`)}"></label>
        <label class="field"><span>Note (facultatif)</span><textarea name="note" rows="2" maxlength="1000" placeholder="Boueux l'hiver, fontaine au km 6…">${F.escape(k?.note || "")}</textarea></label>
        <label class="check"><input type="checkbox" name="favori" ${k?.favori ? "checked" : ""}>Dans mes favoris</label></div>
        <div class="dlg-foot"><button type="button" class="btn" data-non>Annuler</button><button type="submit" class="btn btn-primary">Enregistrer</button></div></form>`);
      let kept = null;
      dlg.querySelector("[data-non]").onclick = () => dlg.close();
      dlg.querySelector("input[name=nom]").select();
      dlg.querySelector("form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const form = new FormData(e.target);
        const values = { nom: form.get("nom"), note: form.get("note"), favori: form.get("favori") === "on" };
        try {
          kept = k ? await api.put(`/api/parcours/mes/${k.id}`, values) : await api.post("/api/parcours/mes", { ...values, ...body(item) });
          wasKept(item, kept); dlg.close(); toast("Enregistré dans tes parcours.");
        } catch (err) { say(err); }
      });
      dlg.addEventListener("close", () => ok(kept));
    });
  }

  async function star(item) {
    try { wasKept(item, await api.put(`/api/parcours/mes/${item.kept.id}`, { favori: !item.kept.favori })); } catch (err) { say(err); }
  }

  async function plan(item) {
    const kept = await save(item, { title: "Garde-le d'abord sous un nom" });
    if (!kept) return;
    const today = F.isoDate(new Date());
    const wanted = data.seances[S.seance];  // choisie dans les réglages : c'est pour elle
    const dlg = openDialog(`<form class="dlg" method="dialog"><div class="dlg-head"><h2>Quand le cours-tu ?</h2><p>« ${F.escape(kept.nom)} » ira dans ton calendrier Foulée.</p></div><div class="dlg-body">
      <label class="field"><span>Jour</span><input type="date" name="date" required min="${today}" value="${kept.date_prevue && kept.date_prevue >= today ? kept.date_prevue : wanted?.date || F.isoDate(F.addDays(new Date(), 1))}"></label><div data-seances></div></div>
      <div class="dlg-foot">${kept.date_prevue ? `<button type="button" class="btn btn-danger" data-retirer>Retirer la date</button>` : ""}<button type="button" class="btn" data-non>Annuler</button><button type="submit" class="btn btn-primary">Prévoir</button></div></form>`);
    const day = dlg.querySelector("[name=date]"); const box = dlg.querySelector("[data-seances]");
    const sessions = async () => {
      if (!day.value) return;
      const asked = day.value;
      const list = await api.get("/api/parcours/seances", { jour: asked }).catch(() => []);
      if (asked !== day.value) return;
      box.innerHTML = list.length ? `<div class="field"><span>Ce jour-là, tu as déjà</span>
        ${list.map((s, i) => `<label class="check"><input type="radio" name="seance" value="${F.escape(s.cle)}" ${(kept.seance ? kept.seance === s.cle : wanted?.date === asked ? wanted.cle === s.cle : i === 0) ? "checked" : ""}>L'attacher à « ${F.escape(s.titre)} »</label>`).join("")}
        <label class="check"><input type="radio" name="seance" value="">En faire une sortie à part</label></div>` : "";
    };
    day.addEventListener("change", sessions); sessions();
    dlg.querySelector("[data-non]").onclick = () => dlg.close();
    const send = async (values, text) => { try { wasKept(item, await api.put(`/api/parcours/mes/${kept.id}/date`, values)); dlg.close(); toast(text); } catch (err) { say(err); } };
    dlg.querySelector("[data-retirer]")?.addEventListener("click", () => send({ date: null }, "Date retirée."));
    dlg.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      send({ date: day.value, seance: new FormData(e.target).get("seance") || null }, `Prévu ${F.dateLong(day.value).toLowerCase()}.`);
    });
  }

  function download(item) {
    api.postForFile("/api/parcours/gpx", { ...body(item), nom: item.kept?.nom || `Boucle de ${km(item.mesures.distance_m)}` }).then(({ blob, name }) => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob); link.download = name; document.body.append(link); link.click();
      setTimeout(() => { URL.revokeObjectURL(link.href); link.remove(); }, 1000);
    }).catch(say);
  }

  function watch(item) {
    const sent = item.kept?.envoi;
    const dlg = openDialog(`<div class="dlg"><div class="dlg-head"><h2>Vers la montre</h2><p>${sent ? "Déjà envoyé : le renvoyer remplace celui de ta montre." : "Il arrive dans le menu Parcours de ta montre Garmin, à sa prochaine synchro."}</p></div>
      <div class="dlg-body" data-corps><button type="button" class="btn btn-primary btn-block" data-envoyer>${icon("watch")}${sent ? "Renvoyer" : "Envoyer"} sur ma montre</button>
      <button type="button" class="btn btn-block" data-gpx style="margin-top:8px">${icon("download")}Télécharger le fichier GPX</button><p class="hint" style="margin-top:10px">Le GPX s'importe dans Garmin Connect (Entraînement → Parcours) ou dans une autre appli.</p></div>
      <div class="dlg-foot"><button type="button" class="btn" data-non>Fermer</button></div></div>`);
    dlg.querySelector("[data-non]").onclick = () => dlg.close();
    dlg.querySelector("[data-gpx]").onclick = () => download(item);
    const go = dlg.querySelector("[data-envoyer]");
    go.onclick = async () => {
      const kept = item.kept && !item.change ? item.kept : await save(item, { title: "Garde-le d'abord sous un nom" });
      if (!kept) return;
      go.disabled = true; go.textContent = "Envoi…";
      try {
        const res = await api.post(`/api/parcours/mes/${kept.id}/montre`);
        if (res.a_relier) {
          dlg.querySelector("[data-corps]").innerHTML = `<p>${F.escape(res.raison || "Relie d'abord ta montre : Garmin te demande ton accord, puis tu reviens ici.")}</p><a class="btn btn-primary btn-block" href="${F.escape(res.adresse)}">Ouvrir la page de Garmin</a><p class="hint">Au retour, rouvre ce parcours et envoie-le.</p>`;
          return;
        }
        wasKept(item, { ...kept, envoi: res.envoi }); dlg.close();
        toast("Envoyé. Synchronise ta montre : il sera dans le menu Parcours.");
      } catch (err) { say(err); go.disabled = false; go.textContent = "Réessayer"; }
    };
  }

  // =============================================================== à la main
  function stopTrace() { if (!S.tracer) return; S.tracer.stop(); S.tracer = null; root.classList.remove("pc-edite"); bar.hidden = true; }

  function trace(item = null) {
    S.cancel?.(); stopTrace();
    show("carte"); root.classList.add("pc-edite"); sheet.hidden = true;
    carte.routes([], 0); carte.points({});
    const t = S.tracer = new Tracer(carte, { toast, onChange: () => drawBar(), onSelect: () => drawBar() });
    $(".pc-resume").hidden = true;
    const drawBar = () => {
      if (S.tracer !== t) return;
      const has = t.legs.length > 0; const drawn = has ? t.trace() : null; const m = has ? mesurer(drawn.points, drawn.sol, drawn.traits) : null;
      bar.hidden = false;
      bar.innerHTML = `<div class="pc-ligne pc-compte">${m ? `<b>${km(m.distance_m)}</b><span>${dplus(m.dplus)} D+</span><span>${pct(m.chemin)} chemin</span>` : `<span>${t.stops.length ? "Touche la carte pour le point suivant." : "Touche la carte pour poser ton départ."}</span>`}${t.busy ? "<i class=\"pc-calcul\">calcul…</i>" : ""}</div>
        <div class="pc-ligne pc-outils">
          <button type="button" class="btn btn-small" data-t="undo" ${t.canUndo ? "" : "disabled"}>Annuler</button><button type="button" class="btn btn-small" data-t="redo" ${t.canRedo ? "" : "disabled"}>Rétablir</button>
          <button type="button" class="btn btn-small" data-t="droit" aria-pressed="${t.droit}">Ligne droite</button>
          ${t.sel >= 0 && t.stops.length > 1 ? `<button type="button" class="btn btn-small btn-danger" data-t="remove">Enlever ce point</button>` : ""}
          ${has && !t.ferme ? `<button type="button" class="btn btn-small" data-t="home">Rentrer par un autre chemin</button><button type="button" class="btn btn-small" data-t="back">Rentrer par le même</button>` : ""}
          ${has ? `<button type="button" class="btn btn-small" data-t="reverse">Inverser le sens</button>` : ""}
          <span class="pc-fin"><button type="button" class="btn btn-small btn-ghost" data-t="quit">Abandonner</button><button type="button" class="btn btn-small btn-primary" data-t="done" ${has && !t.busy ? "" : "disabled"}>Terminer</button></span></div>`;
    };
    bar.onclick = (e) => {
      const b = e.target.closest("[data-t]"); if (!b || S.tracer !== t) return;
      const what = b.dataset.t;
      if (what === "undo") t.undo(); else if (what === "redo") t.redo(); else if (what === "droit") { t.droit = !t.droit; drawBar(); if (t.droit) toast("Le prochain point se relie tout droit : pour un chemin que la carte ne connaît pas."); } else if (what === "remove") t.run(() => t.remove(t.sel)); else if (what === "home") t.run(() => t.home()); else if (what === "back") t.run(() => t.back()); else if (what === "reverse") t.run(() => t.reverse());
      else if (what === "quit") { stopTrace(); drawMap(); drawSheet(); frame(); if (phone() && !items().length) show("reglages"); } else if (what === "done") {
        const { points, sol, traits } = t.trace();
        S.manuel = { points, sol, traits, mesures: mesurer(points, sol, traits), fraicheur: null, source: "main", kept: item?.kept || null, change: Boolean(item?.kept) };
        stopTrace(); S.sel = 0; drawMap(); drawSheet(); drawStrip(); frame();
      }
    };
    if (item) { t.load(item.points, item.sol, item.traits); frame(); }
    drawBar();
  }

  // =============================================================== l'ouverture
  drawPanel(); drawMap(); drawStrip(); frame();
  settings.conditions();
  if (params.get("pret")) { await ready({ jour: params.get("pret"), seance: params.get("seance") }, Number(params.get("n")) || 0); return; }
  const wanted = params.get("id");
  if (wanted) {
    try {
      const kept = await api.get(`/api/parcours/mes/${encodeURIComponent(wanted)}`, null, { fresh: true });
      if (!alive) return;
      S.manuel = { points: kept.points, sol: kept.sol, traits: kept.traits, mesures: kept.mesures, fraicheur: null, calage: kept.infos?.blocs || null, kept };
      show("carte"); drawMap(); drawSheet(); drawStrip(); frame();
      if (params.get("retoucher")) trace(S.manuel);
      return;
    } catch (err) { say(err); }
  }
  if (state.en_cours) { S.search = true; drawPanel(); show("carte"); follow().catch(say).finally(() => { S.search = false; if (alive) drawPanel(); }); } else if (state.propositions.length) { receive(); if (phone()) show("carte"); }
}

export { renderMesParcours };

/** L'administrateur a ouvert la page avant d'installer le moteur : la commande, et où elle se tape. Un membre n'arrive ici
 *  que par une adresse gardée (son menu n'a pas l'entrée) : la commande ne le regarde pas. */
function missingEngine(admin) {
  if (!admin) return `<div class="pc-absent"><h1>Parcours</h1><p>Cette page n'est pas encore ouverte. Reviens un peu plus tard.</p></div>`;
  return `<div class="pc-absent"><h1>Parcours</h1><p>Il manque le moteur qui calcule les chemins. Il s'installe une fois, en SSH sur la VM du relais :</p>
    <pre>sudo bash /opt/foulee/scripts/installer-parcours.sh</pre>
    <p class="hint">Il télécharge aussi la carte de ta région. Compte quelques minutes, puis recharge cette page. Tant qu'il n'est pas là, aucun membre ne voit cette page.</p></div>`;
}
