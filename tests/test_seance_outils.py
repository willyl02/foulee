"""L'éditeur de séance (Atelier, « Proposer une séance ») : la boîte à outils, qui pose un bloc tout fait à sa place, et les séances
toutes faites (foulee/static/js/seance-outils.js, seances-types.js), sans navigateur."""
import json
import shutil

import pytest
from test_js_pieges import _module

from foulee import atelier, garmin_training, workout_fit

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

TOOLS = """
const { add, BOITE, has, ready } = await import("./js/seance-outils.js");
const { technique } = await import("./js/seance-titre.js");
const compose = (...keys) => keys.reduce((blocs, key) => add(blocs, key).blocs, []);
const say = (...keys) => console.log(technique(compose(...keys)));
"""


def test_each_tool_lands_in_its_place(tmp_path):
    """Dans n'importe quel ordre : l'échauffement devant, les gammes puis les lignes droites après lui, le retour au calme à la fin."""
    assert _module(tmp_path, TOOLS + """
say("calme", "seuil", "ld", "gammes", "echauffement");
say("echauffement", "calme", "vma-400");
// un simple footing : les lignes droites se font à la fin, en plus grand nombre
say("footing", "ld");
say("footing", "ld", "gammes", "calme");
// deux efforts qui se suivent ont trois minutes entre eux ; la même série, une fois de plus
say("echauffement", "seuil", "vma-30", "calme");
say("echauffement", "vma-30", "calme", "series");
say("echauffement", "vma-30", "calme", "series", "series");
say("footing", "ppg");
""").splitlines() == [
        "20' + gammes + 3 LD / 3 × 10' seuil r2' / 10'",
        "20' / 10 × 400 (100 %) r1'30 / 10'",
        "30' EF + 6 LD",
        "30' EF + gammes + 6 LD / 10'",
        "20' / 3 × 10' seuil r2' + R3' + 8 × 30/30 (100 %) / 10'",
        "20' / 2 × (8 × 30/30) 100 % R3' / 10'",
        "20' / 3 × (8 × 30/30) 100 % R3' / 10'",
        "30' EF + PPG 10'"]


def test_a_second_click_takes_it_back(tmp_path):
    """Échauffement, gammes, lignes droites, retour au calme : une séance n'en a qu'un, le même bouton l'enlève."""
    assert _module(tmp_path, TOOLS + """
const full = compose("echauffement", "gammes", "ld", "seuil", "calme");
console.log(["echauffement", "gammes", "ld", "calme"].map((k) => has(full, k)).join());
console.log(technique(add(add(full, "gammes").blocs, "ld").blocs));
const one = compose("echauffement");
console.log(add(one, "echauffement").blocs.length);           // le dernier bloc reste : une séance n'est jamais vide
console.log(ready(compose("footing"), "series"), ready(full, "series"), ready([], "series"));
// le bloc ajouté est celui qu'on montre
const { blocs, at } = add(compose("echauffement", "calme"), "seuil");
console.log(blocs[at].nom);
""").splitlines() == ["true,true,true,true", "20' / 3 × 10' seuil r2' / 10'", "1", "false true false", "Seuil"]


def test_the_box_only_holds_known_tools(tmp_path):
    keys = json.loads(_module(tmp_path, TOOLS + """
console.log(JSON.stringify(BOITE.flatMap((g) => g.outils.map((o) => [o.cle, o.nom, add(compose("echauffement", "seuil", "calme"), o.cle).blocs.length]))));"""))
    assert len({k for k, _, _ in keys}) == len(keys) >= 16
    for key, name, count in keys:
        assert name and count != 3, key                       # chacun change la séance


@pytest.fixture(scope="module")
def ready_made(tmp_path_factory):
    out = _module(tmp_path_factory.mktemp("types"), """
const { FAMILLES } = await import("./js/seances-types.js");
const { classique, technique } = await import("./js/seance-titre.js");
console.log(JSON.stringify(FAMILLES.map((f) => ({ ...f, seances: f.groupes.flatMap((g) => g.seances.map((s) => ({ ...s, classique: classique(s.blocs), technique: technique(s.blocs) }))) }))));
""")
    return json.loads(out)


def test_two_families_of_ready_made_sessions(ready_made):
    """L'endurance et ses variantes, puis la qualité : les deux moitiés d'un entraînement polarisé."""
    assert [f["cle"] for f in ready_made] == ["endurance", "qualite"]
    endurance, quality = (f["seances"] for f in ready_made)
    assert len(endurance) >= 8 and len(quality) >= 14
    titles = [s["titre"] for s in endurance + quality]
    assert len(set(titles)) == len(titles)
    for session in endurance:                                 # rien de dur en endurance, hors lignes droites
        assert all(b.get("pct_vma", 65) <= 76 for b in session["blocs"] if b["nom"] != "Lignes droites"), session["titre"]


def test_ready_made_sessions_go_to_the_watch(ready_made):
    for family in ready_made:
        for session in family["seances"]:
            item = atelier.to_item(session)
            workout = garmin_training.build(item, 15)
            assert workout["segments"][0]["steps"], session["titre"]
            assert session["consigne"] and len(session["technique"]) <= 80, session["titre"]
            # un nom qui donne des chiffres suit la séance quand on la change : c'est celui que Foulée écrirait
            if any(c.isdigit() for c in session["titre"]):
                assert session["titre"] == session["classique"]


def test_a_pace_only_for_the_sports_the_watch_gives_one(tmp_path):
    """« 5:04 /km » s'affichait pour une séance de vélo, que la montre reçoit sans allure."""
    out = _module(tmp_path, """
const { vmaFor } = await import("./js/coach-ui.js");
const { SPORTS } = await import("./js/bloc-editor.js");
console.log(JSON.stringify([SPORTS.map(([k]) => k), SPORTS.map(([k]) => k).filter((k) => vmaFor(k, 15)), vmaFor(undefined, 15)]));
""")
    sports, paced, default = json.loads(out)
    assert set(paced) == workout_fit.PACE_SPORTS & set(sports) and default == 15
