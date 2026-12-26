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
