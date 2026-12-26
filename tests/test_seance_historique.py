"""« Annuler » et « Rétablir » pendant qu'on compose une séance (foulee/static/js/seance-historique.js), sans navigateur."""
import shutil

import pytest
from test_js_pieges import _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

# une séance réduite à deux champs ; « set » change la séance comme le ferait un geste, « field » dit où l'on tape
START = """
const { historique } = await import("./js/seance-historique.js");
let now = 1000; Date.now = () => now;
let S = { id: "a", titre: "Seuil", blocs: 1 }, field = "";
const h = historique({ lire: () => S, poser: (x) => { S = x; redraw(); }, champ: () => field });
let redraw = () => h.noter();                                   // l'éditeur se redessine, et le dit
const set = (more, later = 5000) => { now += later; S = { ...S, ...more }; h.noter(); };
const see = () => console.log(`${S.id} ${S.titre} ${S.blocs} | ${h.peut(-1) ? "<" : "."}${h.peut(1) ? ">" : "."}`);
h.noter();
"""


def test_back_and_forth(tmp_path):
    assert _module(tmp_path, START + """
see(); h.aller(-1); see();                                       // rien à annuler : rien ne bouge
set({ blocs: 2 }); set({ blocs: 3 }); see();
h.aller(-1); see(); h.aller(-1); see(); h.aller(1); see();
set({ titre: "VMA" }); see();                                    // un nouveau geste : plus rien à rétablir
h.aller(-1); h.aller(-1); h.aller(-1); see();
""").splitlines() == ["a Seuil 1 | ..", "a Seuil 1 | ..", "a Seuil 3 | <.", "a Seuil 2 | <>", "a Seuil 1 | .>", "a Seuil 2 | <>",
                      "a VMA 2 | <.", "a Seuil 1 | .>"]


def test_typing_a_word_is_one_step(tmp_path):
    """« VMA » tapé d'une traite s'annule d'un clic, pas en trois."""
    assert _module(tmp_path, START + """
field = "titre";
set({ titre: "V" }); set({ titre: "VM" }, 200); set({ titre: "VMA" }, 200); see();
h.aller(-1); see(); h.aller(1); see();
set({ titre: "VMA courte" }, 4000); h.aller(-1); see();          // après une pause : un autre geste
field = "blocs"; set({ blocs: 2 }, 100); field = "titre"; set({ titre: "x" }, 100); h.aller(-1); see();   // un autre champ aussi
""").splitlines() == ["a VMA 1 | <.", "a Seuil 1 | .>", "a VMA 1 | <.", "a VMA 1 | <>", "a VMA 2 | <>"]


def test_the_browser_own_undo_counts_as_going_back(tmp_path):
    """Ctrl+Z dans un champ : le navigateur remet le texte d'avant. C'est un retour en arrière, pas un geste de plus."""
    assert _module(tmp_path, START + """
set({ blocs: 2 }); set({ blocs: 1 }); see(); h.aller(1); see();
""").splitlines() == ["a Seuil 1 | .>", "a Seuil 2 | <."]


def test_another_session_can_be_undone_too(tmp_path):
    """Une séance toute faite prise par erreur : la précédente revient avec son numéro. Gardée, une séance ne bouge pas."""
    assert _module(tmp_path, START + """
set({ blocs: 2 }); set({ id: "b", titre: "Footing", blocs: 1 }); h.aller(-1); see();
set({ id: "c" }); see();                                         // seul le numéro change : ce n'est pas un geste
h.aller(-1); see(); h.aller(1); see();
""").splitlines() == ["a Seuil 2 | <>", "c Seuil 2 | <>", "a Seuil 1 | .>", "c Seuil 2 | <>"]


def test_a_state_the_editor_rewrites_does_not_block_the_way(tmp_path):
    """Un nom effacé se réécrit tout seul en revenant : « Annuler » doit quand même passer au geste d'avant."""
    assert _module(tmp_path, START + """
redraw = () => { if (!S.titre) S = { ...S, titre: "Seuil" }; h.noter(); };
set({ blocs: 2 }); set({ titre: "" }); set({ blocs: 3 });
h.aller(-1); see(); h.aller(-1); see(); h.aller(1); see(); h.aller(1); see();
""").splitlines() == ["a Seuil 2 | <>", "a Seuil 1 | .>", "a Seuil 2 | <>", "a Seuil 3 | <."]


def test_each_session_has_its_own_past(tmp_path):
    """La course et le renfo, ou un groupe d'élèves et l'autre : on n'annule que dans celle qu'on regarde."""
    assert _module(tmp_path, """
const { historique } = await import("./js/seance-historique.js");
const all = { course: { n: 1 }, renfo: { n: 10 } }; let tab = "course";
const h = historique({ fil: () => tab, lire: () => all[tab], poser: (x) => { all[tab] = x; h.noter(); } });
h.noter(); all.course = { n: 2 }; h.noter();
tab = "renfo"; h.noter(); console.log(h.peut(-1)); all.renfo = { n: 11 }; h.noter(); h.aller(-1);
tab = "course"; console.log(h.peut(-1)); h.aller(-1); console.log(all.course.n, all.renfo.n);
""").splitlines() == ["false", "true", "1 10"]
