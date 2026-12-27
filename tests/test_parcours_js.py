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
for (const [manuel, answer] of [[{ kept: null }, false], [{ kept: null }, true], [{ kept: { nom: "Le lac" }, change: true }, false], [{ kept: { nom: "Le lac" } }, false]]) {
  const p = page({ manuel }, { answer });
  await p.close();
  console.log(asked.length ? asked[0][0] + " " + asked[0][1] : "sans question", "→", p.items().length, sent.length, said.map((x) => `${x.text} ${x.geste[0]}`).join());
}
""").splitlines() == [
        "Fermer sans enregistrer ? Ce tracé n'est pas dans « Mes parcours » : il sera perdu. → 1 0 ",
        "Fermer sans enregistrer ? Ce tracé n'est pas dans « Mes parcours » : il sera perdu. → 0 0 1 parcours fermé. Le remettre",
        "Fermer sans enregistrer ? Ce que tu as changé dans « Le lac » sera perdu. → 1 0 ",
        "sans question → 0 0 1 parcours fermé. Le remettre"]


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
# Leaflet, réduit à ce que le traceur en demande ; et le serveur, qui relie deux points tout droit en passant par le milieu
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
const asked = []; let wrong = null;
globalThis.fetch = async (path, { body }) => {
  const { troncons } = JSON.parse(body); asked.push(troncons);
  const leg = ({ de, vers }) => ({ points: [[...de, 100], [(de[0] + vers[0]) / 2, (de[1] + vers[1]) / 2, 110], [...vers, 120]], sol: "rr", traits: "BB" });
  return { ok: true, status: 200, json: async () => ({ troncons: troncons.map((t) => (wrong ? { erreur: wrong } : leg(t))) }) };
};
const { Tracer } = await import("./js/parcours-tracer.js");
const said = [];
const tracer = (points) => { const t = new Tracer({ map }, { toast: (x) => said.push(x) }); t.load(points, "c".repeat(points.length - 1), "A".repeat(points.length - 1)); return t; };
const at = (x, y) => [49 + y / 1112, 3 + x / 729.5, 100];  // x et y en centaines de mètres
const line = [at(0, 0), at(0, 4), at(0, 8), at(0, 12), at(0, 16)];
const where = (p) => [(p[1] - 3) * 729.5, (p[0] - 49) * 1112].map((v) => Math.round(v * 10) / 10 || 0).join(",");
"""


def test_pulling_the_route_bends_only_the_piece_pulled(tmp_path):
    assert _module(tmp_path, TRACER + """
const t = tracer(line);
console.log(t.stops.map(where).join(" "), t.legs.length);
await t.run(() => t.bend(t.nearest(at(0.1, 5)).k, at(3, 4).slice(0, 2)));
console.log(t.stops.map(where).join(" "), t.trace().sol, asked[0].map((x) => where(x.de) + ">" + where(x.vers)).join(" "));
await t.run(() => t.move(1, at(-3, 4).slice(0, 2)));            // un point posé se déplace : ses deux tronçons, et eux seuls
console.log(t.stops.map(where).join(" "), asked[1].length);
t.undo(); t.undo(); await t.queue;
console.log(t.stops.map(where).join(" "), t.trace().sol);
""").splitlines() == [
        "0,0 0,8 0,16 2", "0,0 3,4 0,8 0,16 rrrrcc 0,0>3,4 3,4>0,8", "0,0 -3,4 0,8 0,16 2", "0,0 0,8 0,16 cccc"]


def test_the_route_follows_the_hand(tmp_path):
    """Avant, rien ne bougeait tant qu'on n'avait pas lâché : on ne voyait pas que le tracé se tirait."""
    assert _module(tmp_path, TRACER + """
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const t = tracer(line); let drawn = 0; t.onChange = () => { drawn += 1; };
const event = (p, x = 0) => ({ latlng: { lat: p[0], lng: p[1] }, containerPoint: { x, distanceTo: (o) => Math.abs(x - o.x) }, originalEvent: { button: 0 } });
t.pull(event(at(0, 5)));
heard.mousemove(event(at(0.1, 5), 3));
console.log(classes.has("pc-tire"), asked.length);               // trois pixels : ce n'est pas encore tirer
for (let k = 1; k <= 20; k += 1) heard.mousemove(event(at(k / 5, 5), 10 * k));
await wait(250);
console.log(classes.has("pc-tire"), asked.length, where(asked[asked.length - 1][0].vers), Math.round(drawn > 0), t.stops.length, t.legs.length, held.size);
const { points } = t.trace();                                    // la distance affichée est déjà celle du nouveau tracé
console.log(points.map(where).join(" "));
heard.mouseup({}); await t.queue;                                // sur la barre du bas : c'est lâché, au dernier endroit de la carte
console.log(classes.has("pc-tire"), t.live, t.stops.map(where).join(" "), t.su, held.size);
""").splitlines() == [
        "false 0", "true 2 4,5 1 3 2 0", "0,0 2,2.5 4,5 2,6.5 0,8 0,12 0,16", "false null 0,0 4,5 0,8 0,16 true 3"]


def test_where_no_way_goes_the_route_stays(tmp_path):
    assert _module(tmp_path, TRACER + """
const t = tracer(line); wrong = "Aucun chemin ne relie ces deux points : essaie en ligne droite.";
await t.run(() => t.bend(0, at(3, 4).slice(0, 2)));
console.log(t.stops.map(where).join(" "), t.trace().sol, said.join());
""").splitlines() == ["0,0 0,8 0,16 cccc Aucun chemin ne relie ces deux points : essaie en ligne droite."]


def test_a_point_falls_where_the_route_was_touched(tmp_path):
    """Sur une longue ligne droite, le point sautait au virage le plus proche, parfois à 300 m du clic."""
    assert _module(tmp_path, TRACER + """
const t = tracer(line);
console.log(t.insert(at(0.1, 5.5)), t.stops.map(where).join(" "), t.sel, t.legs.map((l) => l.sol + l.points.length).join(" "));
console.log(t.insert(at(0, 8.1)), t.sel);                        // tout contre un point posé : on le choisit
const { split, onto } = await import("./js/parcours-outils.js");
// le carrefour qui finissait le segment reste au bout du second morceau
const halves = split({ points: [at(0, 0), at(0, 10)], sol: "r", traits: "h" }, onto([at(0, 0), at(0, 10)], at(1, 4)));
console.log(halves.map((l) => `${l.sol}${l.traits}${l.points.length}`).join(" "), halves[1].points[0][2]);
""").splitlines() == ["true 0,0 0,5.5 0,8 0,16 1 cc3 c2 cc3", "false 2", "rB2 rh2 100"]


def test_a_small_hook_is_a_slip_of_the_hand(tmp_path):
    """Lâché un peu après le carrefour, le tracé allait jusque-là et en revenait."""
    assert _module(tmp_path, TRACER + """
const { unhook } = await import("./js/parcours-outils.js");
const leg = (...points) => ({ points, sol: "r".repeat(points.length - 1), traits: "B".repeat(points.length - 1) });
const show = ([a, b]) => `${a.points.map(where).join(" ")} | ${b.points.map(where).join(" ")} | ${a.sol}${b.sol} ${a.traits.length + b.traits.length}`;
console.log(show(unhook(leg(at(0, 0), at(0, 5), at(0.5, 5)), leg(at(0.5, 5), at(0, 5), at(0, 9)))));
console.log(show(unhook(leg(at(0, 0), at(0, 5), at(2, 5)), leg(at(2, 5), at(0, 5), at(0, 9)))));     // 200 m : il y va exprès
console.log(show(unhook(leg(at(0, 0), at(0, 5)), leg(at(0, 5), at(0, 9)))));
""").splitlines() == ["0,0 0,5 | 0,5 0,9 | rr 2", "0,0 0,5 2,5 | 2,5 0,5 0,9 | rrrr 4", "0,0 0,5 | 0,5 0,9 | rr 2"]


# ------------------------------------------------------------------ « Explorer » : plus j'y passe, plus c'est foncé
def test_the_more_passages_the_darker(tmp_path):
    assert _module(tmp_path, """
const { shade, CHALEUR } = await import("./js/parcours-carte.js");
const row = (most) => Array.from({ length: most }, (_, i) => shade(i + 1, most));
console.log(row(44).every((x, i, all) => !i || x >= all[i - 1]), shade(1, 44), shade(44, 44) === CHALEUR.length - 1);
console.log(row(2).join(), row(1).join());                       // deux sorties en tout : pas encore « tous les jours »
const light = (hex) => [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16)).reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
console.log(CHALEUR.every((x, i, all) => !i || light(x) < light(all[i - 1]) - 8));
""").splitlines() == ["true 0 true", "0,3 0", "true"]
