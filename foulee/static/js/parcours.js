// La page « Parcours » : des boucles variées qui ne sortent jamais de ma zone. À gauche les réglages, au milieu la carte,
// en dessous les propositions ; sur le téléphone, les réglages d'abord, puis la carte et une proposition à la fois.
// Le calcul se fait sur le serveur (foulee/parcours/) ; ici on demande, on montre, on retouche et on garde.
import * as api from "./api.js";
import { confirm, openDialog } from "./editor.js";
import { keepFocus } from "./focus.js";
import * as F from "./format.js";
import { guard } from "./garde.js";
import { icon, retour } from "./icons.js";
import { attente } from "./parcours-attente.js";
import { centrer, marque, present, vignettes } from "./parcours-bandeau.js";
import { barre } from "./parcours-barre.js";
import { Carte, circle, inside } from "./parcours-carte.js";
import { scale } from "./parcours-chaleur.js";
import { allures, fichier, passages } from "./parcours-course.js";
import { formOf, request } from "./parcours-demande.js";
import { fermer, handmade, losses, unsaved } from "./parcours-fermer.js";
import { facts } from "./parcours-fiche.js";
import { garder } from "./parcours-garder.js";
import { myBrand } from "./marques.js";
import { renderMesParcours } from "./parcours-mes.js";
import { drawProfile, km, leJour, minutes, pct } from "./parcours-outils.js";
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

export async function renderParcours(page, boot, { toast, params = new URLSearchParams(), keep, sync }) {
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
    // les parcours montrés : ``manuel`` en tête, puis les propositions ; ``sel`` : le rang de celui de la carte. Chacun porte sa
    // retouche tant qu'elle n'est pas finie (``retouche``) ; ``tracer`` : celle de la carte
    props: [], manuel: null, sel: 0, constat: null, tracer: null, cancel: null, plus: false,
    lot: [],  // les propositions de la dernière recherche : à côté peuvent rester mes tracés, et une retouche d'avant
    replie: false, rouvrir: false,  // le bandeau des propositions est baissé ; il l'est le temps d'une retouche
    vers: "",  // ce que cherche la recherche en route, pour le panneau d'attente
    geste: false,  // il retouche depuis que la recherche est partie
    seance: null,  // le parcours est pour cette séance du calendrier (son rang dans data.seances)
    caler: { actif: true, avant_min: 20, apres_min: 10 },  // placer ses efforts au bon endroit
    recette: null, conditions: null, ouvert: null,  // la recette suivie, le temps qu'il fera, le départ en train d'être choisi
    alentours: null, lieux: seen("lieux", "1") === "1",  // l'eau, les points de vue… de la zone, et si on les montre
    explore: null, decouvre: false,  // « Explorer » : mes sorties et les chemins qui attendent, et la recherche de ces chemins-là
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
      <div class="pc-map" aria-label="Carte"><div class="pc-avance" hidden></div></div>
      <button type="button" class="pc-resume" hidden></button>
      <a class="pc-resume pc-vers-mes" href="#/parcours/mes" hidden>${icon("left")}<span>Mes parcours</span></a>
      <div class="pc-calques" hidden></div>
      <div class="pc-barre" hidden></div>
      <div class="pc-fiche" hidden></div>
    </section>
    <section class="pc-bas" hidden></section>
  </div>`;
  const $ = (sel) => page.querySelector(sel);
  const root = $(".pc"); const panel = $(".pc-panneau"); const bar = $(".pc-barre"); const sheet = $(".pc-fiche"); const strip = $(".pc-bas");
  const fond = boot.reglages?.carte_fond || "osm";
  const carte = new Carte($(".pc-map"), fond);
  const progress = attente($(".pc-avance"));
  let alive = true;
  keep?.({ dispose() { alive = false; forget(); watchTop.disconnect(); S.tracer?.stop(); carte.dispose(); } });
  // la page tient dans l'écran, sous ce qui la précède (un bandeau de l'administrateur, la barre du téléphone)
  let small = phone();
  const measure = () => {
    const top = root.getBoundingClientRect().top + window.scrollY; root.style.setProperty("--pc-haut", `${Math.round(top)}px`);
    if (small !== phone()) { small = !small; drawStrip(); }  // une tablette qu'on tourne : le bandeau n'est pas le même
  };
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
    tune();
    carte.zone(S.zone?.contour, S.zone?.interdits, data.evites, f.rayon_m && f.depart ? [f.depart, f.rayon_m] : null);
    if (S.tracer) { carte.points({}); return; }
    carte.points({ depart: f.depart, arrivee: f.ab ? f.arrivee : null, passages: f.passages }, (key, p) => {
      if (key === "depart") { f.depart = p; f.depart_nom = "Point sur la carte"; } else if (key === "arrivee") { f.arrivee = p; f.arrivee_nom = "Point sur la carte"; } else f.passages[Number(key.split("-")[1])] = p;
      drawPanel(); drawMap();
    });
    carte.routes(items().map(present), S.sel, { onPick: select, onTouch: touchRoute, onPull: pullRoute, alone: Boolean(S.explore) });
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
    const box = $(".pc-calques"); const a = S.alentours; const places = a?.points.length && !S.tracer;  // une fontaine ne doit pas arrêter la main qui trace
    box.hidden = !(places || a?.bilan) || Boolean(S.cancel);
    box.innerHTML = `${places ? `<button type="button" class="btn" data-lieux aria-pressed="${S.lieux}" title="Eau, toilettes, points de vue">${icon("drop")}<span>Eau, vues</span></button>` : ""}
      ${a?.bilan ? `<button type="button" class="btn" data-explorer aria-pressed="${Boolean(S.explore)}" title="Où tu passes souvent, et ce qui t'attend">${icon("compass")}<span>Explorer</span></button>` : ""}<div class="pc-explorer" hidden></div>`;
    carte.lieux(S.lieux && !root.classList.contains("pc-edite") ? a?.points : [], (x) => {
      if (f.passages.length >= 5) { toast("Cinq lieux où passer au plus.", { error: true }); return; }
      setPlace("passage", [x.lat, x.lon]);
      toast("Ajouté : la prochaine recherche y passera.");
    });
    carte.explorer(S.explore);
    drawExplorer();
  }
  $(".pc-calques").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if ("lieux" in b.dataset) { S.lieux = !S.lieux; recall("lieux", S.lieux ? "1" : "0"); drawLayers(); } else if ("explorer" in b.dataset) explore();
  });

  /** « Explorer » : sur la carte, par où je suis passé, d'autant plus foncé que c'est souvent, et les chemins qui m'attendent. */
  async function explore() {
    if (S.explore) S.explore = null;
    else {
      try { S.explore = await api.get("/api/parcours/explorer", { zone: S.zone.id }, { fresh: true }); } catch (err) { say(err); return; }
      if (!alive) return;
      show("carte");
    }
    drawLayers(); drawMap(); drawPanel();
    S.tracer?.draw();  // le tracé change de couleur avec ce qu'il y a dessous
  }
  function drawExplorer() {
    const box = $(".pc-explorer"); const b = S.alentours?.bilan;
    if (!box) return;
    box.hidden = !(S.explore && b);
    if (box.hidden) return;
    const left = b.chemins.total_m - b.chemins.courus_m; const { plus } = S.explore;
    box.innerHTML = `${plus ? `<p class="pc-chaleur" title="Plus tu y passes, plus c'est foncé"><span>1 fois</span><i style="background:${scale(plus)}"></i><span>${plus > 1 ? `${F.int(plus)} fois` : ""}</span></p>` : ""}
      <p><i class="reste"></i>${left > 500 ? `${km(left)} de chemins t'attendent` : "ce qui t'attend"}</p>
      ${older(S.explore)}
      ${S.tracer ? "" : `<button type="button" class="btn btn-small btn-primary" data-decouvrir ${S.search ? "disabled" : ""}>Un parcours qui en découvre</button>`}`;
    box.querySelector("[data-decouvrir]")?.addEventListener("click", () => search(false, true));
    box.querySelector("[data-reprendre]")?.addEventListener("click", takeBack);
  }

  /** Ce qui manque à la carte : les sorties d'avant n'ont que leur résumé, tant que leur trace n'a pas été redemandée à Garmin. */
  function older({ sans_trace: n, reprise }) {
    if (!n) return "";
    const said = reprise === "en_route" ? `${n > 1 ? "leurs traces arrivent" : "sa trace arrive"} au fil des synchros.` : `Foulée n'a que ${n > 1 ? "leur" : "son"} résumé.`;
    return `<p class="pc-manque">Il y manque ${F.count(n, "sortie plus ancienne", "sorties plus anciennes")} : ${said}${reprise === "possible" ? ` <button type="button" class="pc-lien" data-reprendre>Reprendre ${n > 1 ? "leurs traces" : "sa trace"}</button>` : ""}</p>`;
  }
  async function takeBack() {
    try { await api.put("/api/settings", { fit_auto_jours: 3660 }); } catch (err) { say(err); return; }  // « Tous », dans les Réglages
    if (!alive) return;
    if (S.explore) S.explore.reprise = "en_route";
    drawExplorer();
    toast("Foulée les redemande à Garmin, les plus récentes d'abord.");
    sync?.(["garmin"]);
  }

  function frame() {
    const points = present(current())?.points;
    const wide = !phone();
    if (S.tracer?.view) { carte.map.setView(...S.tracer.view, { animate: false }); S.tracer.view = null; return; }  // il revient à sa retouche : là où il en était
    // à gauche, la fiche ; et quand on trace, les outils en bas
    if (points) carte.fit(points, wide ? [40, 40, S.tracer ? 130 : 40, 340] : [S.tracer ? 24 : 70, 24, 30, 24]);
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
    S, data, marque: myBrand(boot), toast, say, phone, pace, distance, alive: () => alive, drawMap: () => drawMap(), frame: () => frame(), clear,
    search: () => search(), importer: () => importer(), redraw: () => { drawSheet(); drawStrip(); drawPanel(); },
    kept: (item, k) => keeper.kept(item, k), like: (item, name) => like(item, name), ready: (which) => ready(which), trace: () => trace(), editZone: (z) => editZone(z), aim: (key) => aim(key), avoided: () => avoided(),
    look: (p) => carte.map.setView(p, 14), center: () => { const c = carte.map.getCenter(); return [c.lat, c.lng]; },
    useZone(zone) {
      S.zone = zone;
      if (zone.depart && !(f.depart && inside(f.depart, zone.contour))) { f.depart = zone.depart; f.depart_nom = "Départ habituel"; }
      clear(); S.explore = null; S.alentours = null; drawLayers(); drawPanel(); drawMap(); frame(); around();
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
    show("carte");
    const names = { depart: "ton départ", arrivee: "ton arrivée", passage: "le lieu où passer" };
    const off = carte.pick((p) => { end(); setPlace(key, p, "Point sur la carte"); });
    const end = () => { off(); S.cancel = null; bar.hidden = true; drawMap(); drawSheet(); drawStrip(); drawLayers(); if (phone()) show("reglages"); };
    S.cancel = end; drawMap(); drawSheet(); drawLayers();  // une retouche en cours attend : le même toucher y poserait aussi un point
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
    S.cancel?.(); forget();
    const first = !zone && !S.zone;
    const end = () => { S.cancel = null; editor.stop(); root.classList.remove("pc-edite", "pc-zone"); bar.hidden = true; drawPanel(); drawMap(); drawSheet(); drawStrip(); drawLayers(); frame(); if (phone()) show("reglages"); };
    S.cancel = end; tune();  // une retouche en cours attend
    show("carte"); root.classList.add("pc-edite", "pc-zone");
    carte.routes([], 0); carte.points({}); carte.zone(null, [], data.evites); drawLayers(); drawSheet();
    const editor = zoneEditor({ carte, bar, toast, depart: f.depart, draft: zone || { nom: first ? "Ma zone" : "", contour: null, interdits: [] }, count: data.zones.length,
      onCancel: () => end(),
      onDelete: async () => {
        if (!await confirm("Supprimer cette zone ?", `« ${zone.nom} » et ses secteurs à éviter seront effacés. Tes parcours enregistrés restent.`, "Supprimer")) return false;
        await api.del(`/api/parcours/zones/${zone.id}`); data.zones = data.zones.filter((z) => z.id !== zone.id); S.zone = data.zones[0] || null; S.explore = null; clear(); end(); toast("Zone supprimée."); around();
        return true;
      },
      onSave: async (draft) => {
        const start = f.depart && inside(f.depart, draft.contour) ? f.depart : draft.depart && inside(draft.depart, draft.contour) ? draft.depart : null;
        const saved = await keepZone({ ...draft, depart: start });
        S.zone = saved;
        if (start && !f.depart) { f.depart = start; f.depart_nom = "Départ habituel"; }
        S.explore = null; clear(); end(); toast("Zone enregistrée."); around();
      } });
  }

  async function keepZone(draft) {
    const saved = await api.put("/api/parcours/zones", draft);
    const i = data.zones.findIndex((z) => z.id === saved.id);
    if (i >= 0) data.zones[i] = saved; else data.zones.push(saved);
    return saved;
  }

  // =============================================================== la recherche
  /** Plus de propositions ; ``all`` : ni ce que j'ai tracé ou retouché à la main sans l'enregistrer. */
  function clear(all = false) {
    const shown = current();
    Object.assign(S, { props: all ? [] : S.props.filter(handmade), constat: null, pret: null, mais: null, decouvre: false });
    S.sel = Math.max(0, items().indexOf(shown));
    forget(); carte.map.closePopup(); tune(); drawSheet(); drawStrip();
  }

  /** Les parcours préparés la veille, avec les réglages qui les ont faits : « Encore » en cherche d'autres du même genre. */
  async function ready({ jour, seance }, n = 0) {
    S.cancel?.(); S.geste = false;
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
    S.cancel?.();
    if (!S.zone) { if (f.depart) { toast("D'abord ta zone : tes parcours resteront dedans."); editZone(null); } else toast("Dis d'abord d'où tu pars : la zone se dessinera autour.", { error: true }); return; }
    if (!f.depart) { toast("Choisis d'abord ton point de départ.", { error: true }); return; }
    if (f.ab && !f.arrivee) { toast("Choisis ton arrivée, ou reviens à une boucle.", { error: true }); return; }
    try {
      if (!S.zone.id) S.zone = await keepZone({ ...S.zone, depart: S.zone.depart && inside(S.zone.depart, S.zone.contour) ? S.zone.depart : null });  // chercher dedans, c'est l'accepter
      S.search = true; S.geste = false; if (again !== true) clear(); S.decouvre = discover; drawMap(); drawPanel(); drawStrip(); drawExplorer();
      S.vers = discover ? "Je cherche des chemins que tu n'as jamais courus…" : again === true ? "Je cherche d'autres parcours…" : "";
      progress.show({}, S.vers || "Je cherche tes parcours…");
      state = await api.post("/api/parcours/recherche", {
        ...request(f, S.zone, distance()), ...forSession(), zone: { contour: S.zone.contour, interdits: S.zone.interdits }, encore: again, ...(again === true && S.pret ? { pret: S.pret } : {}), ...(discover ? { explorer: true } : {}) });
      if (!alive) return;
      show("carte");
      await follow();
    } catch (err) { say(err); } finally { S.search = false; if (alive) { progress.hide(); drawPanel(); drawStrip(); drawExplorer(); } }
  }

  /** « Celui-là, mais… » : le même, changé d'un mot. ``again`` : d'autres variantes du même. */
  async function vary(mot, again = false) {
    if (S.search) return;
    const item = again ? S.mais.item : current();
    try {
      S.search = true; S.geste = false; drawPanel(); drawStrip();
      S.vers = `Je cherche des variantes ${MAIS.find(([key]) => key === mot)[3]}…`; progress.show({}, S.vers);
      state = await api.post("/api/parcours/recherche", { ...request(f, S.zone, distance()), ...forSession(), zone: S.zone?.contour ? { contour: S.zone.contour, interdits: S.zone.interdits } : { contour: circle(item.points[0], 5000) },
        depart: item.points[0].slice(0, 2), arrivee: null, base: { points: item.points, sol: item.sol, traits: item.traits || "" }, mais: mot, encore: again });
      if (!alive) return;
      S.mais = { mot, item }; S.puces = false;
      await follow();
    } catch (err) { say(err); } finally { S.search = false; if (alive) { progress.hide(); drawPanel(); drawStrip(); drawSheet(); } }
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
    while (alive && state.en_cours) {
      progress.show(state, S.vers || "Je cherche tes parcours…");
      await new Promise((ok) => { setTimeout(ok, 450); });
      state = await api.get("/api/parcours/recherche", null, { fresh: true });
    }
    if (!alive) return;
    progress.hide();
    if (state.erreur) { toast(state.erreur, { error: true }); show("reglages"); return; }
    receive();
  }

  function receive() {
    forget();
    const held = S.geste ? S.tracer?.item : null;  // il s'est mis à en retoucher un entre-temps : rien ne bouge sous sa main
    if (state.propositions.length || state.constat?.quoi !== "fini") {
      const kin = Boolean(state.propositions[0]?.origine);  // des variantes : le parcours de départ reste en tête
      S.lot = state.propositions;
      S.props = [...(kin && S.manuel ? state.propositions.slice(1) : state.propositions), ...S.props.filter((p) => p === held || handmade(p))];
      if (!kin && S.manuel !== held && !unsaved(S.manuel)) S.manuel = null;  // enregistré, il se retrouve ; sinon il reste là, en tête
      S.sel = held ? items().indexOf(held) : (kin || S.manuel) && items().length > 1 ? 1 : 0;
    }
    S.constat = state.constat;
    if (!held) S.replie = false;  // de nouvelles propositions : elles se montrent
    drawMap(); drawSheet(); drawStrip();
    if (!held) frame();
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
    strip.hidden = S.tracer ? list.length < 2 : !list.length && !S.constat;  // en traçant : seulement s'il y en a un autre à regarder
    const down = S.replie && !phone();  // au téléphone, il n'a déjà que ses boutons
    root.classList.toggle("pc-replie", down);
    if (!strip.hidden) {
      const n = S.props.filter((p) => S.lot.includes(p)).length; const how = down ? "Montrer les propositions" : "Baisser les propositions";
      const title = n && S.mais ? kin(n - (S.props.some((p) => p.origine) ? 1 : 0)) : n ? `${n} proposition${n > 1 ? "s" : ""} dans ta zone` : list.length > 1 ? "Mes tracés" : list.length ? "Mon tracé" : "Pas de proposition";
      const before = strip.querySelector(".pc-cartes"); const [along, chosen] = [before?.scrollLeft, before?.querySelector('[aria-pressed="true"]')?.dataset.i];
      keepFocus(strip, () => {
        strip.innerHTML = `${down ? "" : verdict()}
          <div class="pc-ligne pc-tete"><b>${title}</b><span class="pc-ligne">${down ? "" : `${n ? `<button type="button" class="btn btn-small" data-encore ${S.search ? "disabled" : ""}>${icon("sync")}Encore</button>` : ""}<button type="button" class="btn btn-small" data-fermer title="Ne garder que la carte">${icon("close")}Fermer</button>`}<button type="button" class="btn btn-small icon-btn pc-plier" data-plier aria-expanded="${!down}" title="${how}" aria-label="${how}">${icon("chevron")}</button></span></div>
          ${down ? "" : vignettes(list, S.sel, f)}`;
      });
      const box = strip.querySelector(".pc-cartes");
      if (box && along) box.scrollLeft = along;
      if (box && chosen !== String(S.sel)) centrer(box);
    }
    carte.map.invalidateSize({ pan: false });  // le bandeau monte ou descend par-dessus la carte : elle, elle ne bouge pas
  }

  /** Baisser ou relever le bandeau. */
  function fold(down) { if (S.replie !== down) { S.replie = down; drawStrip(); } }
  /** La main reprend le tracé : toute la place à la carte, le temps de la retouche. */
  function onHand() { S.geste = true; if (!S.replie) { S.rouvrir = true; fold(true); } }

  strip.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b ? "plier" in b.dataset : S.replie) { S.rouvrir = Boolean(S.tracer) && !S.replie; fold(!S.replie); return; }  // replié, toute sa ligne le relève
    if (!b) return;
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

  const told = (item) => facts(item, { form: f, pace: pace(), pentes: data.pentes, places: S.alentours?.points });
  const profile = (item) => drawProfile(sheet.querySelector(".pc-profil"), item.points, item.sol, (p) => carte.follow(p), item.calage?.blocs);

  /** « ‹ Parcours 2 sur 6 › » : les flèches ne servent qu'au téléphone, l'ordinateur a ses vignettes. */
  const turn = (title, n) => (n < 2 ? title : `<button type="button" class="btn btn-ghost icon-btn pc-tourne" data-avant aria-label="Parcours précédent">${icon("left")}</button>${title}<button type="button" class="btn btn-ghost icon-btn pc-tourne" data-apres aria-label="Parcours suivant">${icon("right")}</button>`);

  /** Pendant qu'on trace : la même fiche, sans ses boutons (les outils sont en bas). Elle suit la main. */
  function drawLive({ item, now }) {
    const n = items().length;
    const name = item.kept ? item.kept.nom : item.points && n > 1 ? `Parcours ${S.sel + 1} sur ${n}` : item.nom || "Mon tracé";
    carte.follow(null);  // le profil se redessine : sous la souris, celui qu'elle suivait n'est plus là
    sheet.innerHTML = `<div class="pc-ligne pc-entete">${turn(`<b>${F.escape(name)}</b>${marque(item)}`, n)}</div>${told(now)}`;
    if (now) profile(now);
  }

  function drawSheet() {
    const t = S.tracer; const item = current();
    const listed = Boolean(item?.kept) && item.kept.id === params.get("id");     // ouvert depuis « Mes parcours » : on y retourne
    $(".pc-resume").hidden = listed || !phone() || Boolean(t || S.cancel);
    $(".pc-vers-mes").hidden = !listed || !phone() || Boolean(t || S.cancel);
    sheet.hidden = Boolean(S.cancel) || !(t || item);
    sheet.classList.toggle("pc-vif", Boolean(t)); sheet.classList.toggle("pc-seul", items().length < 2);
    if (sheet.hidden) return;
    if (t) { drawLive(t); return; }
    const n = items().length; const k = item.kept;
    const race = k?.infos?.course || item.course;
    const place = listed && !phone() ? retour("#/parcours/mes", "Mes parcours") : n > 1 ? turn(`<b>Parcours ${S.sel + 1} sur ${n}</b>`, n) : "";
    const name = k ? `<b>${F.escape(k.nom)}</b><button type="button" class="btn btn-ghost icon-btn pc-etoile" data-etoile aria-pressed="${k.favori}" aria-label="Favori">${icon("star")}</button>` : "";
    const heads = [place, name].filter(Boolean);
    if (!heads.length) heads.push(`<b>${item === S.manuel ? F.escape(item.nom || "Mon tracé") : "Une proposition"}</b>`);
    const leave = n > 1 ? `Fermer les ${n} parcours` : "Fermer ce parcours";  // la croix ferme tout, pas seulement la fiche : elle le dit
    sheet.innerHTML = `
      ${heads.map((x, i) => `<div class="pc-ligne pc-entete">${x}${i ? "" : `<button type="button" class="btn btn-ghost icon-btn pc-croix" data-fermer title="${leave}" aria-label="${leave}">${icon("close")}</button>`}</div>`).join("")}
      ${told(item)}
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
    profile(item);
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
    if (!swipe || S.tracer || items().length < 2) return;
    const dx = e.changedTouches[0].clientX - swipe[0]; const dy = e.changedTouches[0].clientY - swipe[1];
    if (Math.abs(dx) > 50 && Math.abs(dx) > 2 * Math.abs(dy)) select(S.sel + (dx < 0 ? 1 : -1));
  });

  // =============================================================== à la main
  const tools = barre(bar, { tracer: () => S.tracer, onEnd: (keep) => finish(keep) });
  let regret = null;  // « Retouche abandonnée. Reprendre », tant que c'est affiché

  /** Les outils vont avec le parcours montré : en pleine retouche, il la retrouve où elle en était ; celle d'un autre attend. */
  function tune() {
    const t = (!S.cancel && current()?.retouche) || null;
    if (t === S.tracer) return;
    if (S.tracer) rest();
    S.tracer = t;
    root.classList.toggle("pc-edite", Boolean(t)); bar.hidden = !t;
    if (t) { carte.points({}); carte.routes([], 0); tools.open(); t.start(); } else if (S.rouvrir) S.replie = S.rouvrir = false;
    drawLayers(); drawStrip();
  }
  /** On regarde autre chose : la retouche attend, telle quelle. Ouverte sans rien changer, elle s'oublie. */
  function rest() {
    const t = S.tracer;
    S.tracer = null;
    t.view = carte.near(t.now?.points || []) ? [carte.map.getCenter(), carte.map.getZoom()] : null;
    t.stop();
    if (!t.canUndo && !t.canRedo && t.item.retouche === t) drop(t.item);
  }
  /** Plus de retouche sur ce parcours ; un tracé parti de rien s'en va avec elle, et l'on revient à celui qu'on regardait. */
  function drop(item) {
    const shown = current() === item && !item.points ? item.depuis : current();
    delete item.retouche;
    if (!item.points) S.props = S.props.filter((p) => p !== item);
    S.sel = Math.max(0, items().indexOf(shown));
  }

  /** Tracer à la main, ou retoucher ``item``. ``held`` : la main le tient déjà (il a été tiré sur la proposition). */
  function trace(item = null, held = false) {
    S.cancel?.(); forget(); regret?.remove(); carte.map.closePopup();
    show("carte");
    const one = item || { source: "main", depuis: current() };  // parti de rien : il a sa place parmi les autres, sans tracé encore
    const still = held || !item || carte.near(item.points);  // on en regardait un bout de près : on y reste
    const t = one.retouche ||= new Tracer(carte, { toast, item: one, onHand, onChange: () => {
      if (!alive) return;
      if (S.tracer === t) { tools.draw(); drawSheet(); }
      if (!S.replie && one.retouche) drawStrip();  // sa vignette aussi ; baissé, le bandeau n'a rien à redire
    } });
    if (!item) S.props = [one, ...S.props]; else if (!t.legs.length) t.load(item.points, item.sol, item.traits);
    S.sel = items().indexOf(one);
    if (!S.replie) { S.replie = true; S.rouvrir = true; }
    S.geste = true;
    drawMap(); drawSheet(); drawStrip();
    if (!still) frame();
  }

  /** « Terminer » : ce qu'on a changé prend la tête, et la proposition d'où il vient reste à côté. « Abandonner » : tout redevient
   *  comme avant ; un clic par erreur se rattrape. */
  function finish(keep) {
    const t = S.tracer; const { item, now } = t; const changed = t.canUndo;
    drop(item);
    if (keep && changed && now) {
      if (item.source === "main") S.props = S.props.filter((p) => p !== item);  // déjà à lui : sa version d'avant s'en va
      const { points, sol, traits, mesures } = now;
      lead({ points, sol, traits, mesures, fraicheur: null, source: "main", nom: item.nom, kept: item.kept || null, change: Boolean(item.kept) }, item);
    } else if (changed) regret = toast(item.points ? "Retouche abandonnée." : "Tracé abandonné.", { geste: ["Reprendre", () => resume(t)] });
    drawMap(); drawSheet(); drawStrip(); frame();
    if (phone() && !items().length) show("reglages");
  }
  function resume(t) {
    if (!alive) return;
    t.item.retouche = t;
    if (!items().includes(t.item)) S.props = [t.item, ...S.props];
    S.sel = items().indexOf(t.item);
    show("carte"); drawMap(); drawSheet(); drawStrip(); frame();
  }

  // une retouche en cours ou pas enregistrée se perd en changeant de page : on le demande avant
  guard(() => {
    const texte = losses(items().filter(handmade));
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
