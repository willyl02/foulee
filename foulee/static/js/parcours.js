// La page « Parcours » : des boucles variées qui ne sortent jamais de ma zone. À gauche les réglages, au milieu la carte,
// en dessous les propositions ; sur le téléphone, les réglages d'abord, puis la carte et une proposition à la fois.
// Le calcul se fait sur le serveur (foulee/parcours/) ; ici on demande, on montre, on retouche et on garde.
import * as api from "./api.js";
import { confirm, openDialog } from "./editor.js";
import * as F from "./format.js";
import { guard } from "./garde.js";
import { icon, retour } from "./icons.js";
import { Carte, CHALEUR, circle, inside } from "./parcours-carte.js";
import { allures, fichier, passages } from "./parcours-course.js";
import { formOf, kept as keptWishes, request } from "./parcours-demande.js";
import { fermer, handmade, unsaved } from "./parcours-fermer.js";
import { garder } from "./parcours-garder.js";
import { renderMesParcours } from "./parcours-mes.js";
import { along, dplus, drawProfile, effort, ground, km, leJour, LIEUX, mesurer, minutes, pct, shape } from "./parcours-outils.js";
import { panneau } from "./parcours-panneau.js";
import { grab, spot } from "./parcours-tirer.js";
import { Tracer } from "./parcours-tracer.js";
import { zoneEditor } from "./parcours-zones.js";

const LEVERS = { grands_axes: () => "Accepter les grands axes", doubles: () => "Accepter de repasser", chemin: (part) => `Accepter ${pct(part)} de chemin` };
// « Celui-là, mais… » (foulee/parcours/variantes.py) : la puce, et comment s'appellent une variante, puis plusieurs
const MAIS = [["court", "Plus court", "plus courte", "plus courtes"], ["long", "Plus long", "plus longue", "plus longues"], ["plat", "Plus plat", "plus plate", "plus plates"],
  ["chemin", "Plus de chemin", "avec plus de chemin", "avec plus de chemin"], ["route", "Plus de route", "avec plus de route", "avec plus de route"], ["ailleurs", "Passer ailleurs", "qui passe ailleurs", "qui passent ailleurs"]];
const PACE = 330;  // 5:30 au km, tant qu'aucune sortie ne dit mieux
const phone = () => window.matchMedia("(max-width: 900px)").matches;
/** Une préférence de ce navigateur ; sans mémoire (navigation privée), la valeur d'office. */
const seen = (key, fallback) => { try { return localStorage.getItem(`parcours.${key}`) ?? fallback; } catch { return fallback; } };
const recall = (key, value) => { try { localStorage.setItem(`parcours.${key}`, value); } catch { /* tant pis */ } };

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
    alentours: null, lieux: seen("lieux", "1") === "1",  // l'eau, les points de vue… de la zone, et si on les montre
    voies: null, decouvre: false,  // « Explorer » : les chemins de la zone, et la recherche de ceux qui manquent
    mais: null,  // « celui-là, mais… » : { mot, item }, le parcours dont on regarde les variantes
    puces: false,  // ses choix sont dépliés sur la fiche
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
      <a class="pc-resume pc-vers-mes" href="#/parcours/mes" hidden>${icon("left")}<span>Mes parcours</span></a>
      <div class="pc-calques" hidden></div>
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
  keep?.({ dispose() { alive = false; forget(); watchTop.disconnect(); S.tracer?.stop(); carte.dispose(); } });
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
    carte.routes(items(), S.sel, { onPick: select, onTouch: touchRoute, onPull: pullRoute, alone: Boolean(S.voies) });
  }

  // =============================================================== les alentours
  /** L'eau, les points de vue et la part de chemins courus de cette zone. La première fois, le serveur les lit sur
   *  OpenStreetMap en une minute : on redemande de temps en temps. */
  async function around(turn = 0) {
    const zone = S.zone?.id;
    if (!zone) { S.alentours = null; drawLayers(); return; }
    let found;
    try { found = await api.get("/api/parcours/alentours", { zone }, { fresh: true }); } catch { return; }
    if (!alive || S.zone?.id !== zone) return;
    const news = !S.alentours || S.alentours.faits !== found.faits || Boolean(S.alentours.bilan) !== Boolean(found.bilan) || S.alentours.attente !== found.attente;
    S.alentours = found;
    if (news) { drawLayers(); if (!panel.contains(document.activeElement)) drawPanel(); drawSheet(); }
    if (found.attente && turn < 60) setTimeout(() => { if (alive) around(turn + 1); }, turn ? 5000 : 2000);
  }

  function drawLayers() {
    const box = $(".pc-calques"); const a = S.alentours;
    box.hidden = !(a?.points.length || a?.bilan) || Boolean(S.tracer || S.cancel);
    box.innerHTML = `${a?.points.length ? `<button type="button" class="btn" data-lieux aria-pressed="${S.lieux}" title="Eau, toilettes, points de vue">${icon("drop")}<span>Eau, vues</span></button>` : ""}
      ${a?.bilan ? `<button type="button" class="btn" data-explorer aria-pressed="${Boolean(S.voies)}" title="Où tu passes souvent, et ce qui t'attend">${icon("compass")}<span>Explorer</span></button>` : ""}<div class="pc-explorer" hidden></div>`;
    carte.lieux(S.lieux && !S.tracer && !root.classList.contains("pc-edite") ? a?.points : [], (x) => {
      if (f.passages.length >= 5) { toast("Cinq lieux où passer au plus.", { error: true }); return; }
      setPlace("passage", [x.lat, x.lon]);
      toast("Ajouté : la prochaine recherche y passera.");
    });
    carte.explorer(S.tracer ? null : S.voies);
    drawExplorer();
  }
  $(".pc-calques").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || "decouvrir" in b.dataset) return;
    if ("lieux" in b.dataset) { S.lieux = !S.lieux; recall("lieux", S.lieux ? "1" : "0"); drawLayers(); } else explore();
  });

  /** « Explorer » : sur la carte, les chemins de la zone, d'autant plus foncés que j'y passe souvent, et ceux qui m'attendent. */
  async function explore() {
    if (S.voies) S.voies = null;
    else {
      try { S.voies = (await api.get("/api/parcours/explorer", { zone: S.zone.id }, { fresh: true })).voies; } catch (err) { say(err); return; }
      if (!alive) return;
      show("carte");
    }
    drawLayers(); drawMap(); drawPanel();
  }
  function drawExplorer() {
    const box = $(".pc-explorer"); const b = S.alentours?.bilan;
    if (!box) return;
    box.hidden = !(S.voies && b);
    if (box.hidden) return;
    const left = b.chemins.total_m - b.chemins.courus_m;
    const most = Math.max(...S.voies.map(([, times]) => times));
    box.innerHTML = `${most ? `<p class="pc-chaleur" title="Plus tu y passes, plus c'est foncé"><span>1 fois</span><i style="background:linear-gradient(90deg, ${CHALEUR.join(", ")})"></i><span>${F.int(Math.max(4, most))} fois</span></p>` : ""}
      <p><i class="reste"></i>${left > 500 ? `${km(left)} de chemins t'attendent` : "ce qui t'attend"}</p>
      <button type="button" class="btn btn-small btn-primary" data-decouvrir ${S.search ? "disabled" : ""}>Un parcours qui en découvre</button>`;
    box.querySelector("[data-decouvrir]").onclick = () => search(false, true);
  }

  function frame() {
    const item = current();
    const wide = !phone();
    // à la main, la fiche n'est plus à gauche : les outils sont en bas, sur la carte ou dessous
    if (item) carte.fit(item.points, S.tracer ? [40, 40, wide ? 150 : 40, 40] : wide ? [40, 40, 40, 340] : [70, 24, 30, 24]);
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

  /** Tirer le parcours choisi, c'est le retoucher : la retouche s'ouvre dès que la main part, et prend la suite du geste. */
  function pullRoute(e) { grab(carte.map, e, () => { trace(current(), true); return S.tracer.take(spot(e)); }); }

  function select(i) {
    const n = items().length;
    if (!n) return;
    S.sel = (i + n) % n;
    drawMap(); drawSheet(); drawStrip(); frame();
  }

  // =============================================================== les réglages
  const ctx = {
    S, data, toast, say, phone, pace, distance, alive: () => alive, drawMap: () => drawMap(), frame: () => frame(), clear,
    search: () => search(), importer: () => importer(), redraw: () => { drawSheet(); drawStrip(); drawPanel(); },
    kept: (item, k) => keeper.kept(item, k), like: (item, name) => like(item, name), ready: (which) => ready(which), trace: () => trace(), editZone: (z) => editZone(z), aim: (key) => aim(key), avoided: () => avoided(),
    look: (p) => carte.map.setView(p, 14), center: () => { const c = carte.map.getCenter(); return [c.lat, c.lng]; },
    useZone(zone) {
      S.zone = zone;
      if (zone.depart && !(f.depart && inside(f.depart, zone.contour))) { f.depart = zone.depart; f.depart_nom = "Départ habituel"; }
      clear(); S.voies = null; S.alentours = null; drawLayers(); drawPanel(); drawMap(); frame(); around();
    },
    explorer: () => explore(),
    drawResume(text) { $(".pc-resume").innerHTML = `<span>${F.escape(text)}</span><i>Modifier</i>`; },
  };
  const settings = panneau(ctx, panel);
  const drawPanel = () => settings.draw();
  const { setPlace } = settings;
  const keeper = garder(ctx);
  const { close, forget } = fermer({ ...ctx, items, show, ask: confirm });
  $(".pc-resume").addEventListener("click", () => show("reglages"));

  function aim(key) {
    S.cancel?.();
    if (S.tracer) { stopTrace(true); drawMap(); drawStrip(); }  // sinon le même toucher poserait aussi un point du tracé
    show("carte");
    sheet.hidden = true;
    const names = { depart: "ton départ", arrivee: "ton arrivée", passage: "le lieu où passer" };
    const off = carte.pick((p) => { end(); setPlace(key, p, "Point sur la carte"); });
    const end = () => { off(); S.cancel = null; bar.hidden = true; drawSheet(); drawLayers(); if (phone()) show("reglages"); };
    S.cancel = end; drawSheet(); drawLayers();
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
    S.cancel?.(); stopTrace(true); forget();
    show("carte"); root.classList.add("pc-edite");
    carte.routes([], 0); carte.points({}); carte.zone(null, [], data.evites); drawLayers();
    sheet.hidden = true;
    const first = !zone && !S.zone;
    const end = () => { S.cancel = null; editor.stop(); root.classList.remove("pc-edite"); bar.hidden = true; drawPanel(); drawMap(); drawSheet(); drawLayers(); frame(); if (phone()) show("reglages"); };
    const editor = zoneEditor({ carte, bar, toast, depart: f.depart, draft: zone || { nom: first ? "Ma zone" : "", contour: null, interdits: [] }, count: data.zones.length,
      onCancel: () => end(),
      onDelete: async () => {
        if (!await confirm("Supprimer cette zone ?", `« ${zone.nom} » et ses secteurs à éviter seront effacés. Tes parcours enregistrés restent.`, "Supprimer")) return false;
        await api.del(`/api/parcours/zones/${zone.id}`); data.zones = data.zones.filter((z) => z.id !== zone.id); S.zone = data.zones[0] || null; S.voies = null; clear(); end(); toast("Zone supprimée."); around();
        return true;
      },
      onSave: async (draft) => {
        const start = f.depart && inside(f.depart, draft.contour) ? f.depart : draft.depart && inside(draft.depart, draft.contour) ? draft.depart : null;
        const saved = await keepZone({ ...draft, depart: start });
        S.zone = saved;
        if (start && !f.depart) { f.depart = start; f.depart_nom = "Départ habituel"; }
        S.voies = null; clear(); end(); toast("Zone enregistrée."); around();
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
  /** Plus de propositions ; ``all`` : ni ce que j'ai tracé à la main sans l'enregistrer. */
  function clear(all = false) { S.props = all ? [] : S.props.filter(handmade); S.constat = null; S.sel = 0; S.pret = null; S.mais = null; S.decouvre = false; forget(); carte.map.closePopup(); drawSheet(); drawStrip(); }

  /** Les parcours préparés la veille, avec les réglages qui les ont faits : « Encore » en cherche d'autres du même genre. */
  async function ready({ jour, seance }, n = 0) {
    S.cancel?.(); stopTrace(true);
    try {
      const found = await api.get(`/api/parcours/prets/${encodeURIComponent(jour)}`, { seance: seance || "" }, { fresh: true });
      if (!alive) return;
      settings.adopt(found.reglages, data.seances.findIndex((s) => s.cle === found.seance));
      if (!unsaved(S.manuel)) S.manuel = null;
      state = { ...found, en_cours: false };
      show("carte"); receive();
      S.pret = { jour, seance: found.seance };
      if (S.props[n]) select(items().indexOf(S.props[n]));
      drawPanel(); settings.conditions();
    } catch (err) { say(err); }
  }

  /** ``discover`` : « un parcours qui en découvre », les chemins jamais courus d'abord. */
  async function search(again = false, discover = again === true && S.decouvre) {
    if (S.search) return;
    S.cancel?.(); stopTrace(true);
    if (!S.zone) { if (f.depart) { toast("D'abord ta zone : tes parcours resteront dedans."); editZone(null); } else toast("Dis d'abord d'où tu pars : la zone se dessinera autour.", { error: true }); return; }
    if (!f.depart) { toast("Choisis d'abord ton point de départ.", { error: true }); return; }
    if (f.ab && !f.arrivee) { toast("Choisis ton arrivée, ou reviens à une boucle.", { error: true }); return; }
    try {
      if (!S.zone.id) S.zone = await keepZone({ ...S.zone, depart: S.zone.depart && inside(S.zone.depart, S.zone.contour) ? S.zone.depart : null });  // chercher dedans, c'est l'accepter
      S.search = true; if (again !== true) clear(); S.decouvre = discover; drawMap(); drawPanel(); drawStrip(); drawExplorer();
      state = await api.post("/api/parcours/recherche", {
        ...request(f, S.zone, distance()), ...forSession(), zone: { contour: S.zone.contour, interdits: S.zone.interdits }, encore: again, ...(again === true && S.pret ? { pret: S.pret } : {}), ...(discover ? { explorer: true } : {}) });
      if (!alive) return;
      show("carte");
      await follow();
    } catch (err) { say(err); } finally { S.search = false; if (alive) { $(".pc-avance").hidden = true; drawPanel(); drawStrip(); drawExplorer(); } }
  }

  /** « Celui-là, mais… » : le même, changé d'un mot. ``again`` : d'autres variantes du même. */
  async function vary(mot, again = false) {
    if (S.search) return;
    const item = again ? S.mais.item : current();
    try {
      S.search = true; drawPanel(); drawStrip();
      state = await api.post("/api/parcours/recherche", { ...request(f, S.zone, distance()), ...forSession(), zone: S.zone?.contour ? { contour: S.zone.contour, interdits: S.zone.interdits } : { contour: circle(item.points[0], 5000) },
        depart: item.points[0].slice(0, 2), arrivee: null, base: { points: item.points, sol: item.sol, traits: item.traits || "" }, mais: mot, encore: again });
      if (!alive) return;
      S.mais = { mot, item }; S.puces = false;
      await follow();
    } catch (err) { say(err); } finally { S.search = false; if (alive) { $(".pc-avance").hidden = true; drawPanel(); drawStrip(); drawSheet(); } }
  }

  /** Des boucles d'entraînement qui ressemblent à une course : la même part de chemin, le même dénivelé au kilomètre. */
  function like(item, name) {
    const m = item.mesures;
    f.temps = false; f.ab = false; f.distance_m = Math.round(Math.min(distance(), m.distance_m) / 500) * 500 || 5000;
    f.dplus_m = F.isNum(m.dplus) ? Math.round((m.dplus / m.distance_m) * f.distance_m / 10) * 10 : null;
    f.part_chemin = Math.round(m.chemin * 20) / 20; f.terrain = m.chemin > 0.65 ? "trail" : m.chemin > 0.3 ? "mixte" : "route";
    f.chemins = m.sentier > 0.2 && m.sentier > m.chemin / 2 ? "sentiers" : "tous";
    S.seance = null; S.plus = true; lead(null);
    toast(`Réglé comme ${name ? `« ${name} »` : "ce parcours"} : ${pct(f.part_chemin)} de chemin${f.dplus_m == null ? "" : `, ${f.dplus_m} m de D+ pour ${km(f.distance_m)}`}.`);
    drawPanel(); search();
  }

  /** ``item`` prend la tête. Celui qui l'avait, s'il n'est pas enregistré, reste à côté ; sauf si c'est lui qu'on a retouché (``from``). */
  function lead(item, from = null) {
    if (S.manuel !== from && unsaved(S.manuel)) S.props = [...S.props, S.manuel];
    S.manuel = item; S.sel = 0;
  }

  /** Un tracé venu d'ailleurs prend la tête, pas encore enregistré. */
  function adopt(found) {
    clear();
    lead({ ...found, fraicheur: null, kept: null });
    show("carte"); drawMap(); drawSheet(); drawStrip(); frame();
    const lost = found.mesures.inconnu;
    toast(lost > 0.3 ? `Tracé prêt. La carte ne reconnaît pas ${pct(lost)} de ses chemins : là, le sol reste inconnu.` : "Tracé prêt : enregistre-le s'il te plaît.");
  }
  async function importer() {
    const found = await fichier(toast);
    if (found && alive) adopt(found);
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
    forget();
    if (state.propositions.length || state.constat?.quoi !== "fini") {
      const kin = Boolean(state.propositions[0]?.origine);  // des variantes : le parcours de départ reste en tête
      S.props = [...(kin && S.manuel ? state.propositions.slice(1) : state.propositions), ...S.props.filter(handmade)];
      if (!kin && !unsaved(S.manuel)) S.manuel = null;  // enregistré, il se retrouve ; sinon il reste là, en tête
      S.sel = (kin || S.manuel) && items().length > 1 ? 1 : 0;
    }
    S.constat = state.constat;
    drawMap(); drawSheet(); drawStrip();
    if (!S.tracer) frame();  // en train de retoucher : la carte ne bouge pas sous la main
  }

  // =============================================================== les propositions
  function verdict() {
    const c = S.constat;
    if (!c) return "";
    const accept = { temps: () => `Accepter ${minutes(c.valeur)}`, distance: () => `Accepter ${km(c.valeur)}`, chemin: () => `Accepter ${pct(c.valeur)}`, dplus: () => `Accepter ${c.valeur} m`, pente: () => `Accepter ${c.valeur} %`, doubles: () => "Accepter les passages en double" }[c.quoi];
    const enough = c.quoi === "distance" && c.valeur < 1000;
    const levers = c.leviers || [];  // ce qui bloque vraiment : le proposer avant de baisser la demande
    return `<div class="pc-constat" role="status"><p>${icon("info")}<span>${F.escape(c.texte)}</span></p><span class="pc-ligne">
      ${levers.map((x, i) => `<button type="button" class="btn btn-small ${i ? "" : "btn-primary"}" data-levier="${x.quoi}">${LEVERS[x.quoi](x.valeur)}</button>`).join("")}
      ${accept && !enough ? `<button type="button" class="btn btn-small ${levers.length ? "" : "btn-primary"}" data-accepter>${accept()}</button>` : ""}
      ${c.quoi === "fini" ? "" : f.rayon_m && ["distance", "temps"].includes(c.quoi) ? `<button type="button" class="btn btn-small" data-loin>Aller plus loin</button>` : `<button type="button" class="btn btn-small" data-agrandir>Agrandir la zone</button>`}</span></div>`;
  }

  /** « 3 variantes plus courtes » */
  const kin = (n) => { const [, , one, many] = MAIS.find(([key]) => key === S.mais.mot); return n > 1 ? `${n} variantes ${many}` : `Une variante ${one}`; };

  function drawStrip() {
    const list = items();
    strip.hidden = !list.length && !S.constat;
    root.classList.toggle("pc-vide", strip.hidden);
    if (strip.hidden) { carte.map.invalidateSize(); return; }
    const n = S.props.filter((p) => p.source !== "main").length;
    strip.innerHTML = `${verdict()}
      <div class="pc-ligne pc-tete"><b>${n && S.mais ? kin(n - (S.props[0].origine ? 1 : 0)) : n ? `${n} proposition${n > 1 ? "s" : ""} dans ta zone` : list.length ? "Mon tracé" : "Pas de proposition"}</b><span class="pc-ligne">${n ? `<button type="button" class="btn btn-small" data-encore ${S.search ? "disabled" : ""}>${icon("sync")}Encore</button>` : ""}<button type="button" class="btn btn-small" data-fermer title="Ne garder que la carte">${icon("close")}Fermer</button></span></div>
      <div class="pc-cartes">${list.map((p, i) => `<button type="button" class="pc-carte" data-i="${i}" aria-pressed="${i === S.sel}">
        <span class="pc-haut"><b>${km(p.mesures.distance_m)}</b>${shape(p.points, 48)}</span>
        <span>${dplus(p.mesures.dplus)} D+</span><span>${pct(p.mesures.chemin)} chemin</span>${keptWishes(f, p.mesures).slice(0, 2).map((x) => `<span class="pc-tenu">${x}</span>`).join("")}
        ${p.origine ? `<span class="pc-frais"><em>Celui de départ</em></span>` : p.fraicheur != null ? `<span class="pc-frais"><em>${p.jamais ? "Jamais couru" : "Fraîcheur"} ${pct(p.fraicheur)}</em><i><u style="width:${Math.round(p.fraicheur * 100)}%"></u></i></span>` : `<span class="pc-frais"><em>${F.escape(p.kept?.nom || p.nom || "Mon tracé")}</em></span>`}</button>`).join("")}</div>`;
    carte.map.invalidateSize();
  }
  strip.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.i) select(Number(b.dataset.i));
    else if ("encore" in b.dataset) { if (S.mais) vary(S.mais.mot, true); else search(true); }
    else if ("fermer" in b.dataset) close();
    else if ("agrandir" in b.dataset) editZone(S.zone);
    else if ("loin" in b.dataset) { f.rayon_m = null; drawPanel(); drawMap(); search(); }
    else if (b.dataset.levier) {
      const which = b.dataset.levier;
      if (which === "chemin") f.part_chemin = S.constat.leviers.find((x) => x.quoi === which).valeur;
      else { if (which === "grands_axes") f.eviter_grands_axes = false; else f.accepter_doubles = true; S.plus = true; }
      drawPanel(); search();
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
    return `<p class="pc-blocs"><span>${c.cote ? `<b>${c.montees} montées</b> de ${Math.round(to - from)} m à ${F.dec1(c.pente)} %, au km ${F.dec1(from / 1000)}` : `<b>${F.escape(c.texte || c.titre)}</b>, du km ${F.dec1(from / 1000)} au km ${F.dec1(to / 1000)} : pente ${F.dec1(c.pente)}\u00a0%, ${cross}`}</span></p>`;
  }

  /** « Eau au km 4,2 et 9,8 · Point de vue au km 6 » : ce qu'on croise en chemin. */
  function passed(item) {
    if (!S.alentours?.points.length) return "";
    item.croise ||= along(item.points, S.alentours.points);
    const list = item.croise.map((x) => { const at = x.km.slice(0, 3).map((v) => F.dec1(v)); const last = at.pop(); return `<span>${icon(LIEUX[x.genre][1])}${LIEUX[x.genre][2]} au km ${at.length ? `${at.join(", ")} et ` : ""}${last}</span>`; });
    return list.length ? `<p class="pc-croise">${list.join("")}</p>` : "";
  }

  /** Le temps qu'il faudra : celui de la séance s'il est écrit ; sinon l'allure à plat, corrigée de la pente. */
  const time = (item) => (item.calage?.minutes ? [F.duration(item.calage.minutes * 60, { short: true }), "ta séance"]
    : [F.duration((effort(item.points, data.pentes) / 1000) * pace(), { short: true }), `à ${F.pace(1000 / pace())} à plat`]);

  const stat = (value, label) => `<div><b>${value}</b><span>${label}</span></div>`;
  function drawSheet() {
    const item = current();
    const listed = Boolean(item?.kept) && item.kept.id === params.get("id");     // ouvert depuis « Mes parcours » : on y retourne
    $(".pc-resume").hidden = listed || !phone() || Boolean(S.tracer || S.cancel);
    $(".pc-vers-mes").hidden = !listed || !phone() || Boolean(S.tracer || S.cancel);
    sheet.hidden = !item || Boolean(S.tracer || S.cancel);
    if (sheet.hidden) return;
    const m = item.mesures; const n = items().length; const k = item.kept;
    const race = k?.infos?.course || item.course;
    const place = listed && !phone() ? retour("#/parcours/mes", "Mes parcours")
      : n > 1 ? `<button type="button" class="btn btn-ghost icon-btn pc-tourne" data-avant aria-label="Parcours précédent">${icon("left")}</button><b>Parcours ${S.sel + 1} sur ${n}</b><button type="button" class="btn btn-ghost icon-btn pc-tourne" data-apres aria-label="Parcours suivant">${icon("right")}</button>` : "";
    const name = k ? `<b>${F.escape(k.nom)}</b><button type="button" class="btn btn-ghost icon-btn pc-etoile" data-etoile aria-pressed="${k.favori}" aria-label="Favori">${icon("star")}</button>` : "";
    const heads = [place, name].filter(Boolean);
    if (!heads.length) heads.push(`<b>${item === S.manuel ? F.escape(item.nom || "Mon tracé") : "Une proposition"}</b>`);
    const leave = n > 1 ? `Fermer les ${n} parcours` : "Fermer ce parcours";  // la croix ferme tout, pas seulement la fiche : elle le dit
    sheet.innerHTML = `
      ${heads.map((x, i) => `<div class="pc-ligne pc-entete">${x}${i ? "" : `<button type="button" class="btn btn-ghost icon-btn pc-croix" data-fermer title="${leave}" aria-label="${leave}">${icon("close")}</button>`}</div>`).join("")}
      <div class="pc-stats">${stat(km(m.distance_m), "distance")}${stat(dplus(m.dplus), "D+")}${stat(pct(m.chemin), "chemin")}${stat(...time(item))}</div>
      <div class="pc-profil"></div>
      ${blocks(item.calage)}
      <p class="pc-sols">${[ground(m), F.isNum(m.pente_max) ? `pente ${Math.round(m.pente_max)}\u00a0% au plus` : ""].filter(Boolean).join(" · ")}</p>
      ${passed(item)}
      ${keptWishes(f, m).length ? `<p class="pc-tenus">${keptWishes(f, m).map((x) => `<span>${x}</span>`).join("")}</p>` : ""}
      ${item.fraicheur != null ? `<div class="pc-frais"><em>${item.jamais ? "Jamais couru" : "Fraîcheur"} ${pct(item.fraicheur)}</em><small>${item.jamais ? "dans aucune de tes sorties" : "pas pris depuis 3 mois"}</small><i><u style="width:${Math.round(item.fraicheur * 100)}%"></u></i></div>` : ""}
      ${race ? `<p class="pc-date">${icon("flag")}${F.escape(race.nom)}${race.secondes ? ` : ${F.chrono(race.secondes)} visé` : ""}</p>` : ""}
      ${k?.date_prevue && k.date_prevue >= F.isoDate(new Date()) ? `<p class="pc-date">${icon("calendar")}Prévu ${F.escape(F.dateLong(k.date_prevue).toLowerCase())}</p>` : ""}
      <div class="pc-actions">
        <button type="button" class="btn ${k && !item.change ? "" : "btn-primary"}" data-garder>${k && !item.change ? `${icon("check")}Enregistré` : k ? "Enregistrer les changements" : "Enregistrer"}</button>
        <button type="button" class="btn" data-montre>${icon("watch")}Vers la montre</button>
        <button type="button" class="btn" data-retoucher>${icon("edit")}Retoucher</button>
        <button type="button" class="btn" data-date>${icon("calendar")}${k?.date_prevue ? "Changer la date" : "Prévoir une date"}</button>
      </div>
      <p class="pc-liens"><button type="button" class="pc-lien" data-puces aria-expanded="${S.puces}">Celui-là, mais…</button><button type="button" class="pc-lien" data-allures>Plan d'allure</button>${item.passages?.length ? `<button type="button" class="pc-lien" data-passages>${item.passages.length > 1 ? `Couru ${item.passages.length} fois` : `Couru ${leJour(item.passages[0].date)}`}</button>` : ""}</p>
      ${S.puces ? `<div class="pc-puces" role="group" aria-label="Celui-là, mais…">${MAIS.map(([key, label]) => `<button type="button" class="pc-puce" data-mais="${key}" ${S.search ? "disabled" : ""}>${label}</button>`).join("")}</div>` : ""}`;
    if (k && item.passages === undefined) runs(item);
    drawProfile(sheet.querySelector(".pc-profil"), item.points, item.sol, (p) => carte.follow(p), item.calage?.blocs);
  }
  sheet.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if ("avant" in d) select(S.sel - 1); else if ("apres" in d) select(S.sel + 1); else if ("fermer" in d) close();
    else if ("retoucher" in d) trace(current()); else if ("garder" in d) keeper.save(current(), { again: true }); else if ("montre" in d) keeper.watch(current()); else if ("date" in d) keeper.plan(current()); else if ("etoile" in d) keeper.star(current());
    else if ("puces" in d) { S.puces = !S.puces; drawSheet(); } else if (d.mais) vary(d.mais); else if ("allures" in d) allures(ctx, current()); else if ("passages" in d) passages(current());
  });

  /** Combien de fois je l'ai couru : cherché dans mes sorties, sans retarder la fiche. */
  async function runs(item) {
    item.passages = null;
    try { item.passages = (await api.get(`/api/parcours/mes/${item.kept.id}/passages`, null, { fresh: true })).passages; } catch { return; }
    if (alive && item.passages.length && current() === item) drawSheet();
  }
  // sur le téléphone, on passe d'un parcours à l'autre du doigt (hors du profil, qui se lit aussi du doigt)
  let swipe = null;
  sheet.addEventListener("touchstart", (e) => { swipe = e.target.closest(".pc-profil") ? null : [e.touches[0].clientX, e.touches[0].clientY]; }, { passive: true });
  sheet.addEventListener("touchend", (e) => {
    if (!swipe || items().length < 2) return;
    const dx = e.changedTouches[0].clientX - swipe[0]; const dy = e.changedTouches[0].clientY - swipe[1];
    if (Math.abs(dx) > 50 && Math.abs(dx) > 2 * Math.abs(dy)) select(S.sel + (dx < 0 ? 1 : -1));
  });

  // =============================================================== à la main
  /** La retouche s'arrête. ``keep`` : ce qu'elle a changé prend la tête, c'est « Terminer » ; et une recherche lancée au milieu
   *  d'une retouche ne la perd pas. */
  function stopTrace(keep = false) {
    const t = S.tracer;
    if (!t) return;
    if (keep && t.canUndo && t.legs.length) {
      const { points, sol, traits } = t.trace(); const { item } = t;
      lead({ points, sol, traits, mesures: mesurer(points, sol, traits), fraicheur: null, source: "main", kept: item?.kept || null, change: Boolean(item?.kept) }, item);
    }
    t.stop(); S.tracer = null; root.classList.remove("pc-edite"); bar.hidden = true; drawLayers();
  }

  /** Tracer à la main, ou retoucher ``item``. ``held`` : la main le tient déjà (il a été tiré sur la proposition). */
  function trace(item = null, held = false) {
    S.cancel?.(); stopTrace(true); forget(); carte.map.closePopup();
    show("carte");
    const still = held || Boolean(item && carte.near(item.points));  // on en regardait un bout de près : on y reste
    root.classList.add("pc-edite"); sheet.hidden = true;
    carte.map.invalidateSize({ pan: !still });  // les propositions laissent leur place à la carte, qui ne doit pas glisser sous la main
    carte.routes([], 0); carte.points({});
    const t = S.tracer = new Tracer(carte, { toast, item, onChange: () => drawBar(), onSelect: () => drawBar() });
    $(".pc-resume").hidden = $(".pc-vers-mes").hidden = true; drawLayers();
    const drawBar = () => {
      if (S.tracer !== t) return;
      const has = t.legs.length > 0; const drawn = has ? t.trace() : null; const m = has ? mesurer(drawn.points, drawn.sol, drawn.traits) : null;
      bar.hidden = false;
      bar.innerHTML = `<div class="pc-ligne pc-compte">${m ? `<b>${km(m.distance_m)}</b><span>${dplus(m.dplus)} D+</span><span>${pct(m.chemin)} chemin</span>${t.su || t.live ? "" : `<span>${t.souris ? "Tire le tracé pour le faire passer par une autre route." : "Touche le tracé pour y poser un point, puis tire ce point."}</span>`}` : `<span>${t.stops.length ? "Touche la carte pour le point suivant." : "Touche la carte pour poser ton départ."}</span>`}${t.busy ? "<i class=\"pc-calcul\">calcul…</i>" : ""}</div>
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
      else if (what === "quit") { stopTrace(); drawMap(); drawSheet(); frame(); if (phone() && !items().length) show("reglages"); } else if (what === "done") { stopTrace(true); drawMap(); drawSheet(); drawStrip(); frame(); }
    };
    if (item) { t.load(item.points, item.sol, item.traits); if (!still) frame(); }
    drawBar();
  }

  // une retouche en cours ou pas enregistrée se perd en changeant de page : on le demande avant
  guard(() => {
    const texte = unsaved(S.tracer?.canUndo ? { kept: S.tracer.item?.kept, change: true } : items().find(handmade));
    return texte && { titre: "Partir sans enregistrer ?", texte, ok: "Partir" };
  });

  // =============================================================== l'ouverture
  drawPanel(); drawMap(); drawStrip(); frame(); around();
  settings.conditions();
  if (params.get("pret")) { await ready({ jour: params.get("pret"), seance: params.get("seance") }, Number(params.get("n")) || 0); return; }
  if (params.get("activite")) {
    toast("Lecture du tracé…");
    try { const found = await api.post("/api/parcours/importer", { activite: params.get("activite") }); if (alive) adopt(found); } catch (err) { say(err); }
    return;
  }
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

/** Le moteur n'est pas installé : à l'administrateur, la commande, et où elle se tape. Un membre n'arrive ici
 *  que par une adresse gardée (son menu n'a pas l'entrée) : la commande ne le regarde pas. */
function missingEngine(admin) {
  if (!admin) return `<div class="pc-absent"><h1>Parcours</h1><p>Cette page n'est pas disponible en ce moment. Reviens un peu plus tard.</p></div>`;
  return `<div class="pc-absent"><h1>Parcours</h1><p>Il manque le moteur qui calcule les chemins. Il s'installe une fois, en SSH sur la VM du relais :</p>
    <pre>sudo bash /opt/foulee/scripts/installer-parcours.sh</pre>
    <p class="hint">Il télécharge aussi la carte de ta région. Compte quelques minutes, puis recharge cette page. Tant qu'il n'est pas là, aucun membre ne voit cette page.</p></div>`;
}
