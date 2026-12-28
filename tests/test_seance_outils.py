"""L'éditeur de séance (Atelier, « Proposer une séance ») : la boîte à outils, qui pose un bloc tout fait à sa place, et les séances
toutes faites (foulee/static/js/seance-outils.js, seances-types.js), sans navigateur."""
import json
import shutil

import pytest
from test_js_pieges import _module

from foulee import atelier, garmin_training, workout_fit
from foulee.relais import club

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


def test_a_transition_finds_its_place(tmp_path):
    """Au stade, il faut le temps de rejoindre la piste, de boire, de se placer. D'abord avant le corps de séance, puis avant le
    retour au calme, puis dans l'échauffement ; ou juste après le bloc où l'on est."""
    assert _module(tmp_path, TOOLS + """
const line = (blocs) => console.log(blocs.map((b) => (b.genre !== "transition" ? b.nom : b.libre ? "Lap" : `${b.duree_min}'`)).join(" · "));
let s = compose("echauffement", "gammes", "ld", "vma-400", "calme");
for (let i = 0; i < 4; i += 1) { s = add(s, "lap").blocs; line(s); }
console.log(ready(s, "lap"), ready(s, "temps"), add(s, "lap").at);          // plus une place où elle servirait
line(compose("echauffement", "calme", "lap", "vma-200", "temps", "vma-400"));   // composée dans l'ordre
line(add(compose("echauffement", "gammes", "seuil", "calme"), "lap", 0).blocs);  // on est dans l'échauffement
line(add(compose("echauffement", "seuil", "calme"), "temps", 2).blocs);          // jamais après le retour au calme
line(compose("footing", "lap", "ld"));
line(compose("echauffement", "seuil", "calme", "lap", "lap", "series"));         // elle sépare les deux séries
""").splitlines() == [
        "Échauffement · Gammes · Lignes droites · Lap · 400 m · Retour au calme",
        "Échauffement · Gammes · Lignes droites · Lap · 400 m · Lap · Retour au calme",
        "Échauffement · Lap · Gammes · Lignes droites · Lap · 400 m · Lap · Retour au calme",
        "Échauffement · Lap · Gammes · Lap · Lignes droites · Lap · 400 m · Lap · Retour au calme",
        "false false -1",
        "Échauffement · Lap · 200 m · 3' · 400 m · Retour au calme",
        "Échauffement · Lap · Gammes · Seuil · Retour au calme",
        "Échauffement · 3' · Seuil · Retour au calme",
        "Footing · Lap · Lignes droites",
        "Échauffement · Lap · Seuil · Lap · Seuil · Retour au calme"]


def test_a_recovery_between_series_asks_no_pace_on_the_watch(tmp_path):
    """Trois minutes « en trottinant ou en marchant » avec une allure à tenir : la montre vibrait dès qu'on marchait."""
    blocks = json.loads(_module(tmp_path, TOOLS + """
console.log(JSON.stringify(compose("echauffement", "vma-30", "calme", "series", "lap")));"""))
    steps = garmin_training.build({"titre": "x", "sport": "course", "blocs": club.clean_blocks(blocks)}, 15)["segments"][0]["steps"]
    breaks = [s for s in steps if s.get("intensity") == "RECOVERY"]
    assert [(s["durationType"], s["targetType"]) for s in breaks] == [("OPEN", "OPEN"), ("TIME", "OPEN")]


def test_every_tool_explains_itself(tmp_path):
    """« PPG, ça veut dire quoi ? » : chaque outil le dit, en une ou deux phrases, avec ce que le clic ajoute."""
    tools = json.loads(_module(tmp_path, """
const { BOITE, explique } = await import("./js/seance-outils.js");
console.log(JSON.stringify(BOITE.flatMap((g) => g.outils.map((o) => ({ nom: o.nom, ...explique(o.cle, []) })))));"""))
    for tool in tools:
        assert tool["titre"] and 40 < len(tool["texte"]) < 230 and tool["texte"][-1] in ".»" and tool["note"], tool["nom"]
    said = {t["nom"]: t for t in tools}
    assert "préparation physique générale" in said["PPG"]["titre"]
    assert said["Appui sur Lap"]["note"] and "Lap" in said["Appui sur Lap"]["texte"]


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


FIELDS = """
const { blockForm, readBlock } = await import("./js/bloc-editor.js");
const { BRIQUES } = await import("./js/seance-outils.js");
/** Un bloc à l'écran, sans navigateur : ses champs, et ce qu'on y tape. */
function screen(block) {
  const html = blockForm(block, 0, 1);
  const input = (k) => new RegExp(`data-k="${k}"[^>]*? value="([^"]*)"`).exec(html)?.[1];
  const chosen = (k) => new RegExp(`data-k="${k}"[^]*?<option value="(\\\\w+)" selected`).exec(html)?.[1];
  const fields = {};
  for (const k of ["nom", "repetitions", "qty", "pct_vma", "rest", "recup_texte", "note"]) if (input(k) !== undefined) fields[k] = { value: input(k) };
  for (const k of ["genre", "unit", "effort", "restunit"]) fields[k] = { value: chosen(k) };
  const el = { dataset: { suit: /data-suit="([^"]*)"/.exec(html)?.[1] ?? "" }, querySelector: (s) => fields[/data-k="(\\w+)"/.exec(s)[1]] ?? null };
  let now = block;
  return (k, ...values) => { for (const value of values) { fields[k].value = value; now = readBlock(el, now); } return `${now.nom} | ${fields.nom.value}`; };
}
"""


def test_the_name_of_a_block_follows_its_size(tmp_path):
    """« 200 m » corrigé en 300 m devient « 300 m » : ce nom s'affiche sur la montre. Un nom écrit à la main ne bouge plus."""
    assert _module(tmp_path, FIELDS + """
let type = screen(BRIQUES["vma-200"]);
console.log(type("qty", "20", "2", "", "3", "30", "300"));   // chiffre par chiffre, en passant par un champ vide
console.log(type("repetitions", "6"));
type = screen(BRIQUES["vma-3min"]);
console.log(type("qty", "2,5"));
type = screen(BRIQUES["vma-30"]);
console.log(type("qty", "45"), "/", type("rest", "15"));
type = screen(BRIQUES["vma-200"]);
console.log(type("nom", "Dans le virage"), "/", type("qty", "100"));
type = screen(BRIQUES.seuil);
console.log(type("qty", "12"));
type = screen({ ...BRIQUES["vma-200"], distance_m: 300 });   // gardé avant : son nom ne dit pas sa taille, on n'y touche pas
console.log(type("qty", "400"));
""").splitlines() == ["300 m | 300 m", "300 m | 300 m", "2 min 30 | 2 min 30", "45/30 | 45/30 / 45/15 | 45/15",
                      "Dans le virage | Dans le virage / Dans le virage | Dans le virage", "Seuil | Seuil", "200 m | 200 m"]
