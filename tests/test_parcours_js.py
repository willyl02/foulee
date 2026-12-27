"""La page « Parcours », côté navigateur : fermer les parcours montrés (foulee/static/js/parcours-fermer.js), sans navigateur."""
import shutil

import pytest
from test_js_pieges import _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

# La page, réduite à ce que « Fermer » en connaît : ses propositions, ce qui part au serveur, ce qui s'affiche en bas
PAGE = """
const { fermer } = await import("./js/parcours-fermer.js");
const said = [], asked = [], sent = [];
globalThis.history = { replaceState: (a, b, to) => { location.hash = to; } };
globalThis.fetch = async (path, { method, body }) => { sent.push(`${method} ${path} ${body}`); return { ok: true, status: 200, json: async () => ({}) }; };
const page = (S, { hash = "#/parcours", answer = true } = {}) => {
  said.length = asked.length = sent.length = 0;
  let forget = () => {};
  location.hash = hash;
  Object.assign(S, { manuel: null, props: [], sel: 0, constat: null, pret: null, mais: null, decouvre: false, search: false, tracer: null, cancel: null, ...S });
  const items = () => [...(S.manuel ? [S.manuel] : []), ...S.props];
  const clear = () => { forget(); Object.assign(S, { props: [], constat: null, sel: 0, pret: null, mais: null, decouvre: false }); };
  const nothing = () => {};
  const p = fermer({ S, items, clear, alive: () => true, drawMap: nothing, redraw: nothing, show: nothing, frame: nothing,
    toast: (text, { geste }) => { const box = { text, geste, remove: () => { box.gone = true; } }; said.push(box); return box; },
    ask: async (...words) => { asked.push(words); return answer; } });
  ({ forget } = p);
  return { S, items, clear, ...p };
};
const looped = ["a", "b", "c", "d", "e"];
"""


def test_closing_leaves_the_map_and_can_be_undone(tmp_path):
    """Les parcours trouvés n'avaient pas de sortie : ni croix, ni bouton, et ils revenaient à chaque ouverture de la page."""
    assert _module(tmp_path, PAGE + """
const p = page({ props: looped, sel: 3, pret: { jour: "2026-12-26" } }, { hash: "#/parcours?pret=2026-12-26&n=3" });
await p.close();
console.log(p.items().length, p.S.pret, asked.length, location.hash, sent.join());
console.log(said[0].text, "|", said[0].geste[0]);
said[0].geste[1]();                                              // un clic par erreur : tout revient, le même choisi
console.log(p.items().join(""), p.S.sel, p.S.pret.jour, location.hash, sent[1]);
""").splitlines() == [
        '0 null 0 #/parcours PUT /api/parcours/recherche {"ferme":true}',
        "5 parcours fermés. | Les remettre",
        'abcde 3 2026-12-26 #/parcours?pret=2026-12-26&n=3 PUT /api/parcours/recherche {"ferme":false}']


def test_an_unsaved_route_is_not_lost_without_a_word(tmp_path):
    assert _module(tmp_path, PAGE + """
const mine = { source: "main", kept: null };                      // tracé à la main, puis poussé de la tête par un autre
for (const [manuel, answer, props = []] of [[{ kept: null }, false], [{ kept: null }, true], [{ kept: { nom: "Le lac" }, change: true }, false], [{ kept: { nom: "Le lac" } }, false], [null, false, [{ kept: null }, mine]]]) {
  const p = page({ manuel, props }, { answer });
  await p.close();
  console.log(asked.length ? asked[0][0] + " " + asked[0][1] : "sans question", "→", p.items().length, sent.length, said.map((x) => `${x.text} ${x.geste[0]}`).join());
}
""").splitlines() == [
        "Fermer sans enregistrer ? Ce tracé n'est pas dans « Mes parcours » : il sera perdu. → 1 0 ",
        "Fermer sans enregistrer ? Ce tracé n'est pas dans « Mes parcours » : il sera perdu. → 0 0 1 parcours fermé. Le remettre",
        "Fermer sans enregistrer ? Ce que tu as changé dans « Le lac » sera perdu. → 1 0 ",
        "sans question → 0 0 1 parcours fermé. Le remettre",
        "Fermer sans enregistrer ? Ce tracé n'est pas dans « Mes parcours » : il sera perdu. → 2 0"]


def test_an_unfinished_retouch_is_work_too(tmp_path):
    """Une retouche en cours se garde d'une proposition à l'autre : ni « Encore », ni « Fermer » ne l'emporte sans un mot."""
    assert _module(tmp_path, PAGE + """
const { handmade, losses, unsaved } = await import("./js/parcours-fermer.js");
const underway = { canUndo: true }; const untouched = { canUndo: false };
const list = { "une proposition": { points: [] }, "retouchée": { points: [], retouche: underway }, "ouverte pour rien": { points: [], retouche: untouched }, "tracé en cours": { source: "main", retouche: underway },
  "gardé": { points: [], kept: { nom: "Le lac" } }, "gardé, retouché": { points: [], kept: { nom: "Le lac" }, retouche: underway } };
for (const [name, item] of Object.entries(list)) console.log(name, "→", handmade(item), handmade(item) ? unsaved(item) : "");
const p = page({ props: [list["une proposition"], list["retouchée"]] }, { answer: false });
await p.close(); console.log(asked[0].join(" / "), p.items().length);
console.log(losses(Object.values(list).filter(handmade)), losses([]) === "");
""").splitlines() == [
        "une proposition → false ",
        "retouchée → true Tu n'as pas fini de retoucher un parcours : tes changements seront perdus.",
        "ouverte pour rien → false ",
        "tracé en cours → true Tu n'as pas fini de tracer ton parcours : il sera perdu.",
        "gardé → false ",
        "gardé, retouché → true Ce que tu as changé dans « Le lac » sera perdu.",
        "Fermer sans enregistrer ? / Tu n'as pas fini de retoucher un parcours : tes changements seront perdus. / Fermer / Le garder 2",
        "3 parcours tracés ou retouchés ne sont pas enregistrés : ils seront perdus. true"]


def test_closing_while_searching_or_with_nothing_found(tmp_path):
    assert _module(tmp_path, PAGE + """
// « Encore » est en route : les anciens partent, la recherche va au bout et ses variantes gardent leur nom
const p = page({ props: looped, search: true, mais: { mot: "court" } });
await p.close();
console.log(p.items().length, p.S.mais.mot, sent.length, said.length);
// « Pas de proposition » se ferme aussi : rien à remettre
const q = page({ constat: { quoi: "chemin" } });
await q.close();
console.log(q.S.constat, sent.length, said.length);
// fermés, puis une autre recherche : « Les remettre » s'en va, il effacerait ce qu'elle trouve
const r = page({ props: looped });
await r.close();
const before = said[0].gone;
r.clear();
console.log(before, said[0].gone);
""").splitlines() == ["0 court 0 0", "null 1 0", "undefined true"]


# ------------------------------------------------------------------ retoucher : tirer le tracé vers une autre route
# Leaflet, réduit à ce que le traceur en demande ; et le serveur, qui relie deux points tout droit en passant par le milieu, ou
# refait un tracé tiré à 150 m de chaque côté de la main
TRACER = """
const layer = () => ({ addTo() { return this; }, remove() {}, clearLayers() { return this; }, on() { return this; }, setLatLngs() {}, setStyle(s) { Object.assign(this, s); }, setLatLng() {} });
const held = new Set(["la carte glisse", "le texte se sélectionne", "une image se tire"]);
globalThis.L = { layerGroup: layer, polyline: layer, marker: layer, divIcon: (x) => x, DomEvent: { stop() {} }, DomUtil: {
  disableTextSelection: () => held.delete("le texte se sélectionne"), enableTextSelection: () => held.add("le texte se sélectionne"),
  disableImageDrag: () => held.delete("une image se tire"), enableImageDrag: () => held.add("une image se tire") } };
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "#c00" });
const classes = new Set(); const heard = {};
document.addEventListener = (what, f) => { heard[what] = f; };     // lâché n'importe où dans la page
const map = { on: (what, f) => { heard[what] = f; }, off() {}, dragging: { enable: () => held.add("la carte glisse"), disable: () => held.delete("la carte glisse") },
  getContainer: () => ({ classList: { add: (...x) => x.forEach((y) => classes.add(y)), remove: (...x) => x.forEach((y) => classes.delete(y)) } }) };
const { metres } = await import("./js/parcours-outils.js");
const asked = []; let wrong = null;
const leg = (points) => ({ points, sol: "r".repeat(points.length - 1), traits: "B".repeat(points.length - 1) });
globalThis.fetch = async (path, { body }) => {
  const ask = JSON.parse(body); asked.push(ask);
  if (ask.troncons) return { ok: true, status: 200, json: async () => ({ troncons: ask.troncons.map(({ de, vers }) => (wrong ? { erreur: wrong } : leg([[...de, 100], [(de[0] + vers[0]) / 2, (de[1] + vers[1]) / 2, 110], [...vers, 120]]))) }) };
  const { avant, apres, vers } = ask; const hand = avant ? avant.points[avant.points.length - 1] : apres.points[0];
  const far = (side) => side.points.filter((p) => metres(p, hand) > 150);
  return { ok: true, status: 200, json: async () => (wrong ? { erreur: wrong } : { avant: avant && leg([...far(avant), [...vers, 120]]), apres: apres && leg([[...vers, 120], ...far(apres)]) }) };
};
const { Tracer } = await import("./js/parcours-tracer.js");
const { grab, spot } = await import("./js/parcours-tirer.js");
const said = []; let arrows = [];
const carte = { map, trait: "#c00", arrows: (pieces) => { arrows = pieces; } };
const tracer = (points) => { const t = new Tracer(carte, { toast: (x) => said.push(x) }); t.load(points, "c".repeat(points.length - 1), "A".repeat(points.length - 1)); t.start(); return t; };
const at = (x, y) => [49 + y / 1112, 3 + x / 729.5, 100];  // x et y en centaines de mètres
const line = [at(0, 0), at(0, 4), at(0, 8), at(0, 12), at(0, 16)];
const where = (p) => [(p[1] - 3) * 729.5, (p[0] - 49) * 1112].map((v) => Math.round(v * 10) / 10 || 0).join(",");
const show = (points) => points.map(where).join(" ");
const pull = (t, from, to) => { const hand = t.take(from.slice(0, 2)); hand.go(to.slice(0, 2)); hand.drop(to.slice(0, 2)); return t.queue; };
"""


def test_pulling_the_route_bends_only_the_piece_pulled(tmp_path):
    assert _module(tmp_path, TRACER + """
const t = tracer(line); const beyond = t.legs[1];
console.log(show(t.stops), t.legs.length);
await pull(t, at(0, 5), at(3, 4));
console.log(show(t.stops), t.trace().sol, t.legs[2] === beyond);  // au-delà du repère, c'est le même tronçon : rien n'a bougé
const { avant, apres } = asked[asked.length - 1];
console.log(show(avant.points), "|", show(apres.points));         // et le serveur a de quoi choisir où l'ancien tracé reprend
t.undo(); await t.queue;
console.log(show(t.stops), t.trace().sol);
""").splitlines() == ["0,0 0,8 0,16 2", "0,0 3,4 0,8 0,16 rrcc true", "0,0 0,4 0,5 | 0,5 0,8 0,12 0,16", "0,0 0,8 0,16 cccc"]


def test_a_mark_nobody_asked_for_does_not_hold_the_route(tmp_path):
    """Un point est posé d'office tous les kilomètres environ : tiré juste à côté, le tracé devait y repasser."""
    assert _module(tmp_path, TRACER + """
const t = tracer(line);
await pull(t, at(0, 7.5), at(3, 8));
console.log(show(t.stops), "|", show(t.trace().points));
const mine = tracer(line); await mine.run(() => mine.insert(at(0, 8)));   // le même, touché : il est voulu, on y passe
await pull(mine, at(0, 7.5), at(3, 8));
console.log(show(mine.stops), "|", asked[asked.length - 1].apres.points.length);
""").splitlines() == ["0,0 3,8 0,16 | 0,0 0,4 3,8 0,12 0,16", "0,0 3,8 0,8 0,16 | 2"]


def test_removing_a_point_puts_back_what_was_there(tmp_path):
    """Avant, le bout d'avant et d'après se refaisaient au plus court : la proposition ne revenait pas."""
    assert _module(tmp_path, TRACER + """
const t = tracer(line); const before = show(t.trace().points);
await pull(t, at(0, 7.5), at(3, 8));
await t.run(() => t.move(t.stops[1], at(-3, 9).slice(0, 2)));     // déplacé encore : c'est toujours le même point
console.log(show(t.stops), t.stops.length);
await t.run(() => t.remove(1));
console.log(show(t.stops), show(t.trace().points) === before, t.trace().sol, asked.some((x) => x.troncons));
""").splitlines() == ["0,0 -3,9 0,16 3", "0,0 0,8 0,16 true cccc false"]


def test_the_route_follows_the_hand(tmp_path):
    """Avant, rien ne bougeait tant qu'on n'avait pas lâché : on ne voyait pas que le tracé se tirait."""
    assert _module(tmp_path, TRACER + """
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const t = tracer(line); let drawn = 0; t.onChange = () => { drawn += 1; };
const event = (p, x = 0) => ({ latlng: { lat: p[0], lng: p[1] }, containerPoint: { x, distanceTo: (o) => Math.abs(x - o.x) }, originalEvent: { button: 0 } });
const start = event(at(0, 5)); let opened = 0;
grab(map, start, () => { opened += 1; return t.take(spot(start)); });
heard.mousemove(event(at(0.1, 5), 3));
console.log(classes.has("pc-tire"), asked.length, opened);       // trois pixels : ce n'est pas encore tirer
for (let k = 1; k <= 20; k += 1) heard.mousemove(event(at(k / 5, 5), 10 * k));
await wait(250);
console.log(classes.has("pc-tire"), asked.length, where(asked[asked.length - 1].vers), Math.round(drawn > 0), t.stops.length, t.legs.length, held.size, opened);
console.log(show(t.trace().points));                             // la distance affichée est déjà celle du nouveau tracé
heard.mouseup({}); await t.queue;                                // sur la barre du bas : c'est lâché, au dernier endroit de la carte
console.log(classes.has("pc-tire"), t.live, show(t.stops), t.su, held.size);
""").splitlines() == ["false 0 0", "true 2 4,5 1 3 2 0 1", "0,0 4,5 0,8 0,12 0,16", "false null 0,0 4,5 0,8 0,16 true 3"]


def test_a_proposal_is_pulled_without_opening_the_retouch_first(tmp_path):
    """La main était là, et c'est la carte qui glissait : sur une proposition, le tracé ne savait que se laisser toucher."""
    assert _module(tmp_path, TRACER + """
const { Carte } = await import("./js/parcours-carte.js");
const heardBy = (telephone) => {
  globalThis.matchMedia = () => ({ matches: !telephone });
  const lines = []; L.polyline = (points, style) => { const l = layer(); l.on = (what) => { (l.hears ||= []).push(what); return l; }; l.style = style; lines.push(l); return l; };
  Carte.prototype.route.call({ layers: { choisi: layer() }, follow() {}, arrows() {}, map }, { points: line }, () => {}, () => {});
  const hit = lines.find((l) => l.hears); return `${hit.hears.join()} ${hit.style.weight}`;
};
console.log(heardBy(false)); console.log(heardBy(true));          // au doigt, la carte doit continuer de glisser
let opened = 0; const press = { originalEvent: { button: 0 }, containerPoint: { distanceTo: () => 0 } };
grab(map, press, () => { opened += 1; }); heard.mouseup({});      // un simple clic : « Ne plus passer ici » s'en occupe
grab(map, { ...press, originalEvent: { button: 2 } }, () => { opened += 1; });
console.log(opened, held.size);
""").splitlines() == ["click,mousedown,mousemove,mouseout 16", "click 24", "0 3"]


def test_where_no_way_goes_the_route_stays(tmp_path):
    assert _module(tmp_path, TRACER + """
const t = tracer(line); wrong = "Aucun chemin ne relie ces deux points : essaie en mode manuel.";
await pull(t, at(0, 5), at(3, 4));
console.log(show(t.stops), t.trace().sol, said.join(), t.canUndo);
""").splitlines() == ["0,0 0,8 0,16 cccc Aucun chemin ne relie ces deux points : essaie en mode manuel. false"]


def test_a_straight_line_is_pulled_whole(tmp_path):
    """Tout droit, là où la carte ne connaît rien : il n'y a pas d'ancien tracé à recoudre, ni rien à demander au serveur."""
    assert _module(tmp_path, TRACER + """
const t = tracer([at(0, 0), at(0, 5)]); t.droit = true;
await t.run(() => t.add(at(0, 10).slice(0, 2)));
t.droit = false;                                                  // l'interrupteur coupé, ce qui est tout droit le reste
await pull(t, at(0, 8), at(3, 8));
console.log(show(t.stops), t.legs.map((l) => l.droit).join(), asked.length);
await t.run(() => t.remove(2));
console.log(show(t.stops), t.legs.map((l) => `${l.droit}${l.points.length}`).join(), asked.length);
""").splitlines() == ["0,0 0,5 3,8 0,10 false,true,true 0", "0,0 0,5 0,10 false2,true2 0"]


def test_in_manual_mode_the_route_leaves_the_ways_and_comes_back(tmp_path):
    """L'interrupteur ne servait qu'à poser le point suivant : sur une boucle fermée, il ne faisait rien. Tiré en mode manuel, le
    tracé quitte les chemins aussi loin de la main qu'on l'a tiré, et les reprend d'autant ; ailleurs, rien ne bouge."""
    assert _module(tmp_path, TRACER + """
const say = () => console.log(show(t.stops), t.legs.map((l) => Number(l.droit)).join(""));
const t = tracer(line); const before = show(t.trace().points); t.droit = true;
await pull(t, at(0, 10), at(2, 10)); say();
console.log(show(t.trace().points), t.trace().sol, t.trace().points.map((p) => p[2]).join(), asked.length);   // hors des chemins, l'altitude ne se sait pas
await t.run(() => t.move(t.stops[2], at(4, 10).slice(0, 2))); say();     // le point lui-même : ses deux bouts seulement
await t.run(() => t.remove(2)); console.log(show(t.trace().points) === before, t.trace().sol);
t.undo(); await t.queue; say();
await t.run(() => t.remove(1)); console.log(show(t.trace().points) === before);   // là où il quitte le tracé : c'est tout le détour qui s'en va
await pull(t, at(0, 0.5), at(6, 1)); say();                              // tout près d'un bout, il part de ce bout
t.undo(); await t.queue; await pull(t, at(0, 10), at(2, 10));
t.droit = false; await t.run(() => t.move(t.stops[1], at(-1, 7).slice(0, 2))); say();   // coupé : le côté qui suit les chemins les suit encore
console.log(asked.length, Object.keys(asked[0]).join(), show(asked[0].avant.points));
""").splitlines() == [
        "0,0 0,8 2,10 0,12 0,16 0110", "0,0 0,4 0,8 2,10 0,12 0,16 cciic 100,100,100,,100,100 0",
        "0,0 0,8 4,10 0,12 0,16 0110", "true cccc", "0,0 0,8 4,10 0,12 0,16 0110", "true", "0,0 6,1 0,6.5 0,8 0,16 1100",
        "0,0 -1,7 2,10 0,12 0,16 0110", "1 avant,vers 0,0 0,4 0,8"]


def test_a_retouch_waits_while_another_route_is_shown(tmp_path):
    """Regarder une autre proposition terminait la retouche. Elle attend, hors de la carte : points, « Annuler », calcul en route."""
    assert _module(tmp_path, TRACER + """
const t = tracer(line); await pull(t, at(0, 5), at(3, 4));
console.log([...classes].join(), arrows.length, t.canUndo);
let drawn = 0; const spy = L.polyline; L.polyline = (...x) => { drawn += 1; return spy(...x); };
t.stop(); console.log([...classes].join(), arrows.length, t.canUndo, show(t.stops));
const landing = pull(t, at(0, 14), at(2, 14)); t.stop(); drawn = 0; await landing;       // lâché, puis aussitôt une autre proposition
console.log(drawn, [...classes].join(), arrows.length, show(t.stops), Math.round(t.now.mesures.distance_m / 100));
t.start(); console.log(drawn > 0, [...classes].join(), arrows.length); t.undo(); await t.queue; t.undo(); await t.queue; console.log(show(t.stops));
""").splitlines() == ["pc-trace,pc-pose 3 true", " 0 true 0,0 3,4 0,8 0,16", "0  0 0,0 3,4 0,8 2,14 0,16 20", "true pc-trace,pc-pose 4", "0,0 0,8 0,16"]


def test_turning_back_keeps_the_chosen_point_and_what_it_replaced(tmp_path):
    """Après « Inverser le sens », « Enlever ce point » en enlevait un autre, et ne remettait plus la proposition."""
    assert _module(tmp_path, TRACER + """
const t = tracer([at(0, 0), at(0, 8), at(8, 8), at(8, 0), at(0, 0)]); const before = show(t.trace().points); t.droit = true;
await pull(t, at(8, 4), at(10, 4)); t.sel = t.stops.findIndex((p) => where(p) === "10,4");
await t.run(() => t.reverse()); console.log(show(t.stops), where(t.stops[t.sel]));
t.sel = 0; await t.run(() => t.reverse()); console.log(t.sel);          // le départ d'une boucle reste le départ
await t.run(() => t.reverse()); await t.run(() => t.remove(t.stops.findIndex((p) => where(p) === "10,4")));
console.log(show(t.trace().points)); await t.run(() => t.reverse()); console.log(show(t.trace().points) === before);
const go = tracer(line); await go.run(() => go.back());                  // l'aller et le retour : on tire l'un sans toucher à l'autre
await go.run(() => go.move(go.stops[3], at(3, 8).slice(0, 2))); console.log(show(go.stops));
""").splitlines() == ["0,0 8,0 8,2 10,4 8,6 8,8 0,8 0,0 10,4", "0", "0,0 8,0 8,8 0,8 0,0", "true", "0,0 0,8 0,16 3,8 0,0"]


def test_the_arrows_stay_where_nothing_changes(tmp_path):
    """Dès qu'on retouchait, plus rien ne disait dans quel sens on court. Elles sont là, et n'avancent pas toutes quand on en tire un bout."""
    assert _module(tmp_path, TRACER + """
const { heading } = await import("./js/parcours-outils.js");
const marks = (pieces) => pieces.flatMap(({ points, from }) => heading(points, from, 300)).map(({ p, angle }) => `${where(p)}/${angle}`);
const t = tracer(line); const before = marks(arrows); console.log(before.join(" "));
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const hand = t.take(at(0, 10).slice(0, 2)); hand.go(at(2, 10).slice(0, 2)); await wait(30);
const during = marks(arrows); console.log(during.filter((x) => x.startsWith("0,") && Number(x.split("/")[0].slice(2)) < 8).join(" "), during.some((x) => !x.startsWith("0,")));
await t.queue; t.stop(); await t.run(() => t.reverse()); t.start(); console.log(marks(arrows)[0]);
""").splitlines() == ["0,1.5/0 0,4.5/0 0,7.5/0 0,10.5/0 0,13.5/0", "0,1.5/0 0,4.5/0 0,7.5/0 true", "0,14.5/180"]


def test_a_point_falls_where_the_route_was_touched(tmp_path):
    """Sur une longue ligne droite, le point sautait au virage le plus proche, parfois à 300 m du clic."""
    assert _module(tmp_path, TRACER + """
const t = tracer(line);
console.log(t.insert(at(0.1, 5.5)), show(t.stops), t.sel, t.legs.map((l) => l.sol + l.points.length).join(" "));
console.log(t.insert(at(0, 5.6)), t.sel);                        // tout contre un point posé : on le choisit
const { split, onto } = await import("./js/parcours-outils.js");
// le carrefour qui finissait le segment reste au bout du second morceau
const halves = split({ points: [at(0, 0), at(0, 10)], sol: "r", traits: "h" }, onto([at(0, 0), at(0, 10)], at(1, 4)));
console.log(halves.map((l) => `${l.sol}${l.traits}${l.points.length}`).join(" "), halves[1].points[0][2]);
""").splitlines() == ["true 0,0 0,5.5 0,8 0,16 1 cc3 c2 cc3", "false 1", "rB2 rh2 100"]


def test_the_tools_say_what_to_do_now(tmp_path):
    """Le conseil suit la main, et se tait une fois le geste connu ; Ctrl+Z annule, sauf dans un champ ou quand rien n'est en cours."""
    assert _module(tmp_path, """
const { conseil } = await import("./js/parcours-barre.js");
const { clavier } = await import("./js/seance-historique.js");
const t = { stops: [], legs: [], souris: true };
for (const more of [{}, { stops: [1] }, { legs: [1] }, { souris: false }, { droit: true }, { droit: false, su: true }]) { Object.assign(t, more); console.log(conseil(t) || "—"); }
let keys = null, gone = false; document.addEventListener = (what, f) => { keys = f; }; document.removeEventListener = () => { gone = true; };
const box = { isConnected: true }; const went = []; let ready = true; clavier(box, (way) => went.push(way), () => ready);
const press = (key, more = {}) => { let ours = false; keys({ key, ctrlKey: true, target: { closest: () => null }, preventDefault: () => { ours = true; }, ...more }); return ours; };
console.log(press("z"), press("y"), press("Z", { shiftKey: true }), went.join());
console.log(press("z", { target: { closest: () => ({}) } }), press("z", { ctrlKey: false }), press("a"));
ready = false; console.log(press("z"), went.length); box.isConnected = false; press("z"); console.log(gone);
""").splitlines() == [
        "Touche la carte pour poser ton départ.", "Touche la carte pour le point suivant.", "Tire le tracé pour le faire passer par une autre route.",
        "Touche le tracé pour y poser un point, puis tire ce point.", "Le tracé va tout droit, sans suivre les chemins.", "—",
        "true true true -1,1,1", "false false false", "false 3", "true"]


# ------------------------------------------------------------------ la fiche : la même, qu'on regarde un parcours ou qu'on le trace
def test_the_sheet_is_there_before_the_first_point(tmp_path):
    """Dès qu'on retouchait, la fiche et son profil disparaissaient ; à la main, elle ne venait qu'une fois terminé."""
    assert _module(tmp_path, """
const { facts } = await import("./js/parcours-fiche.js");
const { mesurer } = await import("./js/parcours-outils.js");
const { formOf } = await import("./js/parcours-demande.js");
const ctx = { form: formOf({}), pace: 300, pentes: [[-10, 1], [0, 1], [10, 1]], places: [{ lat: 49.01, lon: 3, genre: "eau" }] };
const say = (item) => facts(item, ctx).replace(/<[^>]+>/g, " ").replace(/\\s+/g, " ").trim();
console.log(say(null));
const points = [[49, 3, 100], [49.01, 3, 130], [49.02, 3, 110]]; const sol = "cr";
console.log(say({ points, sol, mesures: mesurer(points, sol) }));
console.log([null, { points, sol, mesures: mesurer(points, sol) }].map((x) => facts(x, ctx).match(/class="pc-profil/g).length).join());   // la place du profil est toujours là
""").splitlines() == ["– distance – D+ – chemin – temps Ton profil se dessinera ici.",
                      "2,2 km distance 30 m D+ 50 % chemin 11 min à 5:00 à plat 50 % chemin · 50 % route · pente 3 % au plus Eau au km 1,1", "1,1"]


# ------------------------------------------------------------------ le bandeau : une vignette par parcours, telle qu'il est en ce moment
def test_a_thumbnail_shows_the_route_as_it_is_now(tmp_path):
    """En pleine retouche, la vignette porte un repère et les chiffres du moment ; un tracé à peine ouvert n'en a pas encore."""
    assert _module(tmp_path, """
const { marque, present, vignettes } = await import("./js/parcours-bandeau.js");
const { formOf } = await import("./js/parcours-demande.js");
const route = (km) => ({ points: [[49, 3], [49.01, 3]], mesures: { distance_m: km * 1000, dplus: 80, chemin: 0.5 } });
const list = [{ source: "main", retouche: { now: null } }, { ...route(10), fraicheur: 0.4 }, { ...route(10), fraicheur: 0.4, retouche: { now: route(12) } }, { ...route(8), kept: { nom: "Le <lac>" } }];
const html = vignettes(list, 2, formOf({}));
for (const card of html.split("<button").slice(1)) console.log(card.includes('aria-pressed="true"'), (card.match(/<svg class="pc-forme/g) || []).length, card.replace(/^[^>]+>|<[^>]+>/g, " ").replace(/\\s+/g, " ").trim());
console.log(marque(list[0]).includes("Tracé en cours"), present(list[1]) === list[1], present(list[0]).points, present(undefined));
""").splitlines() == ["false 0 – – D+ – chemin Tracé en cours", "false 1 10,0 km 80 m D+ 50 % chemin Fraîcheur 40 %",
                      "true 1 12,0 km 80 m D+ 50 % chemin Retouche en cours", "false 1 8,0 km 80 m D+ 50 % chemin Le &lt;lac&gt;", "true true null undefined"]


# ------------------------------------------------------------------ pendant la recherche
def test_a_search_says_where_it_stands(tmp_path):
    """Une barre fine en haut de la carte : on ne la voyait pas, et l'on croyait que rien ne se passait."""
    assert _module(tmp_path, """
const { attente, dire } = await import("./js/parcours-attente.js");
for (const state of [{}, { attend: true }, { essais: 1 }, { essais: 142, retenus: 1 }, { essais: 900, retenus: 6 }]) console.log(dire(state));
const parts = {}; let drawn = 0;
const box = { hidden: true, set innerHTML(x) { drawn += 1; }, querySelector: (what) => (parts[what] ||= { style: {} }) };
const panel = attente(box); panel.show({}, "Je cherche…"); panel.show({ progression: 0.42, essais: 30 }, "Je cherche…");
console.log(drawn, box.hidden, parts.strong.textContent, parts.b.textContent, parts[".fait"].style.strokeDasharray); panel.hide(); console.log(box.hidden);
""").splitlines() == ["Je lis les chemins autour de ton départ.", "Une autre recherche se termine : la tienne suit.", "1 parcours comparé.",
                      "142 parcours comparés, 1 retenu.", "900 parcours comparés, 6 retenus.", "1 false Je cherche… 42\u00a0% 42 100", "true"]


# ------------------------------------------------------------------ « Explorer » : mes vraies traces, d'autant plus foncées que j'y passe
HEAT = """
const { chaleur, crossing, flat, scale, shade } = await import("./js/parcours-chaleur.js");
const light = (rgb) => rgb.match(/\\d+/g).map(Number).reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
"""


def test_the_more_passages_the_darker(tmp_path):
    assert _module(tmp_path, HEAT + """
const row = (most) => Array.from({ length: most }, (_, i) => light(shade(i + 1, most)));
console.log(row(88).every((x, i, all) => !i || x <= all[i - 1]), shade(1, 88), shade(1, 3), Math.round(light(shade(88, 88))));
console.log(light(shade(3, 3)) > 70, light(shade(10, 88)) < light(shade(1, 88)) / 2);   // trois sorties en tout : pas encore « tous les jours »
const steps = scale(88).match(/rgb\\([^)]+\\)/g);
console.log(steps.length, steps[0] === shade(1, 88), steps[6] === shade(88, 88), steps.every((x, i, all) => !i || light(x) < light(all[i - 1])));
""").splitlines() == ["true rgb(240, 123, 54) rgb(231, 117, 52) 22", "true true", "7 true true true"]


def test_an_outing_counts_once_wherever_it_goes_back_and_forth(tmp_path):
    """Chaque sortie est une seule ligne par carreau : dix tours de piste, ou un aller-retour, ne foncent pas la carte dix fois."""
    assert _module(tmp_path, HEAT + """
const pens = []; const pen = () => { const p = { log: [], moveTo(x, y) { p.log.push(`M${Math.round(x)},${Math.round(y)}`); }, lineTo(x, y) { p.log.push(`L${Math.round(x)},${Math.round(y)}`); } }; pens.push(p); return p; };
// au zoom 1, le monde fait deux carreaux sur deux : celui de droite, en haut
const part = (...points) => Float64Array.from(points.flat()); const tile = { x: 1, y: 0 };
const there = part([0.55, 0.25], [0.65, 0.25], [0.65, 0.45]); const back = part([0.65, 0.45], [0.65, 0.25], [0.55, 0.25]);
console.log(crossing([there, back], tile, 1, 100, 2, pen).log.join(" "), pens.length);
console.log(crossing([part([0.1, 0.1], [0.4, 0.4])], tile, 1, 100, 2, pen), pens.length);          // elle n'y passe pas
console.log(crossing([part([0.6, 0.1], [0.6, 0.2], [0.1, 0.2], [0.1, 0.4], [0.6, 0.4], [0.6, 0.45])], tile, 1, 100, 2, pen).log.join(" "));   // sortie par la gauche, revenue plus bas
const drawn = []; const tiles = []; globalThis.window = { devicePixelRatio: 3 }; globalThis.Path2D = function () { Object.assign(this, pen()); };
document.createElement = () => ({ getContext: () => ({ scale(x) { this.ratio = x; }, stroke() { drawn.push([this.strokeStyle, this.globalAlpha.toFixed(3), this.lineWidth].join(" ")); } }) });
globalThis.L = { GridLayer: { extend: (proto) => function (options) { Object.assign(this, proto, { options, getTileSize: () => ({ x: 256 }) }); } } };
const here = [[0, 0, 100000, 100000]]; const layer = chaleur([here, here], 44, { pane: "voies" });
const tileAt = layer.createTile({ x: 0, y: 0, z: 0 }, () => tiles.push("prêt")); await new Promise((ok) => setTimeout(ok, 5));
console.log(tileAt.width, tiles.join(), layer.options.pane); console.log(drawn.join(" | "));
console.log([...flat([0, 0, 4500000, 9000000])].map((v) => v.toFixed(4)).join());
""").splitlines() == ["M10,50 L30,50 L30,90 M30,90 L30,50 L10,50 1", "null 1", "M20,20 L20,40 L-80,40 M-80,80 L20,80 L20,90", "512 prêt voies",
                      "rgb(255, 150, 64) 1.000 1.5 | rgb(255, 150, 64) 1.000 1.5 | rgb(205, 30, 20) 0.200 1.5 | rgb(205, 30, 20) 0.200 1.5 | "
                      "rgb(56, 5, 11) 0.051 1.5 | rgb(56, 5, 11) 0.051 1.5", "0.5000,0.5000,0.7500,0.3597"]
