"""Les blocs d'une séance de renfo, à l'écran : ajouter, déplacer un exercice d'un bloc à l'autre, compter."""

import shutil

import pytest
from test_js_pieges import _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

SEANCE = """
const { deplacer, minutes, morceaux, rang, ranger, series, titreBloc } = await import("./js/renfo-blocs.js");
const ex = (nom, circuit) => ({ nom, series: 3, reps: "30 s", recup_s: circuit === undefined ? 45 : 15, ...(circuit === undefined ? {} : { circuit }) });
const dit = (s) => morceaux(s).map((p) => (p.tours ? `${p.tours}[${p.exercices.map((e) => e.nom).join("")}]` : p.exercices.map((e) => e.nom).join(""))).join(" ");
const seance = () => ({ exercices: [ex("a", 0), ex("b", 0), ex("c", 1), ex("d")], circuits: [{ tours: 4, repos_s: 60 }, { tours: 2, repos_s: 0 }] });
"""


def test_the_keyboard_walks_in_and_out_of_blocks(tmp_path):
    """Un cran à la fois : on sort d'un bloc avant d'entrer dans le suivant."""
    assert _module(tmp_path, SEANCE + """
const s = seance();
let at = 1;
const seen = [dit(s)];
for (let k = 0; k < 6; k += 1) { at = deplacer(s, at, rang(s, at) + 2); seen.push(dit(s)); }
console.log(seen.join(" | "));
for (let k = 0; k < 9; k += 1) at = deplacer(s, at, rang(s, at) - 1);
console.log(dit(s), at, s.exercices[0].circuit === undefined);
""").splitlines() == ["4[ab] 2[c] d | 4[a] b 2[c] d | 4[a] 2[bc] d | 4[a] 2[cb] d | 4[a] 2[c] bd | 4[a] 2[c] db | 4[a] 2[c] db",
                      "b 4[a] 2[c] d 0 true"]


def test_an_exercise_dropped_elsewhere(tmp_path):
    """Lâché dans un bloc vide, il y reste ; sorti d'un bloc, il retrouve une vraie récup ; entré, une transition."""
    assert _module(tmp_path, SEANCE + """
const s = ranger(seance(), [...morceaux(seance()), { tours: 3, repos_s: 60, exercices: [] }]);
console.log(dit(s));
let at = deplacer(s, 3, 99);                                   // tout en bas, après le bloc vide
console.log(dit(s), at);
const t = seance();
t.circuits.push({ tours: 3, repos_s: 60 });
at = deplacer(t, 0, 9);                                        // a, dans le bloc vide : après son début
console.log(dit(t), at, t.exercices[at].recup_s);
at = deplacer(t, at, 0, () => 45);
console.log(dit(t), t.exercices[at].recup_s);
at = deplacer(t, 0, 2);
console.log(dit(t), t.exercices[at].recup_s);
""").splitlines() == ["4[ab] 2[c] d 3[]", "4[ab] 2[c] d 3[] 3", "4[b] 2[c] d 3[a] 3 15", "a 4[b] 2[c] d 3[] 45", "4[ab] 2[c] d 3[] 15"]


def test_counting_and_old_sessions(tmp_path):
    """Une série par tour ; une séance d'avant les blocs s'ouvre toujours ; le dernier repos ne compte pas."""
    assert _module(tmp_path, SEANCE + """
const s = seance();
console.log(series(s), titreBloc(1, s.circuits[0]));
const old = { exercices: [ex("a"), ex("b")], circuit: { tours: 3, repos_s: 60 } };
console.log(dit(old), series(old), minutes(old), dit(ranger(old, morceaux(old))), "circuit" in old);
const { derouler } = await import("./js/sketch.js");
const loop = { no: 0, tours: 2, repos_min: 1 };
console.log(derouler([{ nom: "x", duree_min: 1, recup_min: 0.25, boucle: loop }, { nom: "y", libre: true, boucle: loop }, { nom: "z" }]).map((b) => b.nom || b.duree_min).join(" "));
""").splitlines() == ["13 Bloc 1 : 4 tours, une série de chaque exercice, 60 s de repos après chaque tour",
                      "3[ab] 6 7 3[ab] false", "x 0.25 y 1 x 0.25 y 1 z"]
