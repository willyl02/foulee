"""La barre du bas, au téléphone : quatre boutons sous le pouce, et le nom de la page dans la barre du haut."""
import json
import re
import shutil

import pytest

from foulee import config
from test_js_pieges import _module

STATIC = config.STATIC_DIR
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
node = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

VIEWS = """
const vue = (id, name, ...types) => ({ id, name, icon: "home", spec: { tuiles: types.map((type) => ({ type })) } });
const accueil = vue("accueil", "Accueil", "jour"), calendrier = vue("calendrier", "Calendrier", "agenda");
const entrainement = vue("entrainement", "Entraînement", "graphique"), seance = vue("seance", "Séance", "seance_mesures");
"""


def _shortcuts(tmp_path, call: str) -> list:
    return json.loads(_module(tmp_path, VIEWS + f"""
const {{ shortcuts }} = await import("./js/barre.js");
console.log(JSON.stringify({call}));
"""))


@node
def test_a_student_a_coach_and_a_lone_runner_each_have_their_third_button(tmp_path):
    out = _shortcuts(tmp_path, """[
      shortcuts({ views: [accueil, entrainement, calendrier], coach: { role: "eleve" }, parcours: true }),
      shortcuts({ views: [accueil, entrainement, calendrier], coach: { role: "coach" }, parcours: true }),
      shortcuts({ views: [accueil, entrainement, calendrier], coach: null, parcours: true }),
      shortcuts({ views: [accueil, entrainement, calendrier], coach: null, parcours: false }),
    ]""")
    assert [[t["label"] for t in tabs] for tabs in out] == [
        ["Accueil", "Calendrier", "Mon coach"], ["Accueil", "Calendrier", "Mes élèves"],
        ["Accueil", "Calendrier", "Parcours"], ["Accueil", "Calendrier", "Mes plans"]]
    assert out[0][0]["href"] == "#/vue/accueil" and out[0][2]["href"] == "#/coach" and out[2][2]["href"] == "#/parcours"
    assert out[0][2]["icon"] == "user" and out[1][2]["icon"] == "club"      # les icônes du menu
    assert out[0][2]["unread"] and not out[2][2].get("unread")              # la pastille des messages : sur le coach


@node
def test_without_a_calendar_view_the_second_button_is_training(tmp_path):
    """Un compte sans calendrier n'a pas la vue « Calendrier » ; chacun renomme, déplace ou retire ses vues."""
    out = _shortcuts(tmp_path, """[
      shortcuts({ views: [accueil, entrainement, seance], parcours: true }),
      shortcuts({ views: [seance, vue("v1", "Ma semaine", "agenda"), accueil], parcours: true }),
      shortcuts({ views: [vue("v2", "Mon tableau", "kpi"), seance], parcours: true }),
      shortcuts({ views: [accueil], parcours: true }),
      shortcuts({ views: [], parcours: false }),
    ]""")
    names = [[t["label"] for t in tabs] for tabs in out]
    assert names == [["Accueil", "Entraînement", "Parcours"], ["Accueil", "Ma semaine", "Parcours"],
                     ["Mon tableau", "Séance", "Parcours"], ["Accueil", "Parcours"], ["Mes plans"]]


@node
def test_the_bar_goes_away_while_typing_and_comes_back_with_the_keyboard_closed(tmp_path):
    """Android referme le clavier sans quitter le champ : la barre doit revenir, sinon plus de menu."""
    out = json.loads(_module(tmp_path, """
const { typingState } = await import("./js/barre.js");
let s = { hidden: false, seen: false };
const steps = [[false, false], [true, false], [true, true], [true, false], [true, true], [false, true], [false, false], [true, false]];
console.log(JSON.stringify(steps.map(([field, keyboard]) => { s = typingState(s, { field, keyboard }); return s.hidden; })));
"""))
    #        rien, un champ, le clavier monte, « retour », on retouche le champ, on le quitte, rien, un autre champ
    assert out == [False, True, True, False, True, False, False, True]


@node
def test_only_the_fields_that_open_a_keyboard_count(tmp_path):
    out = _module(tmp_path, """
const { TEXT_FIELD } = await import("./js/barre.js");
console.log(["textarea", 'type="text"', 'type="search"', 'type="number"', 'type="password"', 'input:not([type])'].every((x) => TEXT_FIELD.includes(x)),
  ["checkbox", "range", "date", "file", "select", "radio"].some((x) => TEXT_FIELD.includes(x)));
""")
    assert out == "true false"


def test_the_page_draws_up_to_the_edges_of_an_iphone():
    """Sans « viewport-fit=cover », la barre du bas passe sous le trait de l'iPhone (env() y vaut zéro)."""
    assert "viewport-fit=cover" in HTML
    assert 'id="tabbar"' in HTML and "env(safe-area-inset-bottom)" in CSS
    assert "env(safe-area-inset-left)" in CSS     # tenu couché, l'encoche ne mange pas le texte


def test_only_the_phone_changes():
    """Ordinateur et tablette : rien de neuf. Tout ce qui parle de la barre est dans la règle du téléphone."""
    phone = CSS[CSS.index("téléphone : la barre du bas"):]
    outside = re.sub(r"@media \(max-width: 640px\) \{.*?\n\}", "", phone[:phone.index("/* fin de la barre du bas */")], flags=re.S)
    assert ".tabbar, " in outside and "display: none" in outside
    assert "display: grid" not in outside


def test_the_drawer_can_be_closed_without_choosing_anything():
    """Le menu ouvert cachait son propre bouton : sans choisir une page, on ne pouvait plus le refermer."""
    app = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert 'id="rail-veil"' in HTML
    assert '$("#rail-veil").addEventListener("click"' in app and '"Escape"' in app


def test_change_the_view_is_at_the_bottom_on_a_phone():
    app = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert 'class="view-foot"' in app
    assert ".view-foot { display: none" in CSS
