"""« 15 par jambe » : ce qu'on écrit dans l'Atelier, et ce que la montre en fait. L'écran (renfo-reps.js) et le serveur (read_reps)
lisent la même chose."""

import json
import shutil

import pytest
from test_js_pieges import _module

from foulee import garmin_training, renfo_seances, renfo_suivi

node = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

# ce qu'on tape → ce que Foulée garde
WRITTEN = {
    "15": "15", "15 reps": "15", "15 par jambe": "15 par jambe", "15 jambe": "15 par jambe", "15/jambe": "15 par jambe",
    "15 par jambes": "15 par jambe", "15x jambe": "15 par jambe", "15 de chaque côté": "15 par côté", "12 par coté": "12 par côté",
    "10 bras": "10 par bras", "8-12": "8 à 12", "8/12": "8 à 12", "12 à 8": "8 à 12", "8 a 12 par bras": "8 à 12 par bras",
    "30 s": "30 s", "30s": "30 s", "30 sec par coté": "30 s par côté", "30''": "30 s", "1 min": "60 s", "1 à 2 min": "60 à 120 s",
    "45 s par pied": "45 s par pied", "10, tenir 3 s": "10, tenir 3 s", "12 (goblet)": "12 (goblet)",
    "10 par jambe, lent": "10 par jambe, lent",
    # pas un nombre : gardé tel quel, et l'écran le dit
    "max": "max", "quinze": "quinze", "20 alternés": "20 alternés", "": "", "0": "0",
}


@pytest.mark.parametrize("typed", WRITTEN)
def test_what_is_typed_is_understood(typed):
    assert renfo_seances.write_reps(typed) == WRITTEN[typed] == renfo_seances.write_reps(WRITTEN[typed])


@node
def test_the_screen_reads_the_same(tmp_path):
    said = _module(tmp_path, f"""
const {{ assembler, lire, modeDe, dire }} = await import("./js/renfo-reps.js");
const typed = {json.dumps(list(WRITTEN), ensure_ascii=False)};
console.log(JSON.stringify(typed.map((x) => assembler(x, "reps"))));
// le menu complète la case ; ce qui est écrit dans la case passe devant
console.log([assembler("15", "reps jambe"), assembler("30", "s côté"), assembler("15 par bras", "s jambe"), assembler("10", "reps", ", tenir 3 s"), assembler("max", "reps jambe")].join(" | "));
console.log(modeDe("30 s par côté"), "|", modeDe("max"), "|", dire("15 par jambe").texte, "|", dire("30 s par côté").texte, "|", dire("8 à 12").texte, "|", dire("max").attention, dire("").attention);
""").splitlines()
    assert json.loads(said[0]) == list(WRITTEN.values())
    assert said[1] == "15 par jambe | 30 s par côté | 15 s par bras | 10, tenir 3 s | max"
    assert said[2] == "s côté | reps | 15 à gauche, puis 15 à droite | 30 s à gauche, puis 30 s à droite |  | true true"


def test_the_watch_does_one_side_then_the_other():
    """Une série de « 15 jambe » : 15 à gauche, le temps de changer, 15 à droite, puis la récup."""
    item = renfo_seances.to_item({"titre": "Mollets", "echauffement": False, "etirements": False, "exercices": [
        {"nom": "Élévations des mollets sur une jambe", "series": 3, "reps": "15 jambe", "recup_s": 45}]})
    (loop,) = garmin_training.build(item, None)["segments"][0]["steps"]
    assert loop["repeatValue"] == 3
    assert [(s["intensity"], s["durationType"], s["durationValue"]) for s in loop["steps"]] == [
        ("INTERVAL", "REPS", 15.0), ("REST", "TIME", 10.0), ("INTERVAL", "REPS", 15.0), ("REST", "TIME", 45.0)]
    assert ["gauche" in loop["steps"][0]["description"], "droite" in loop["steps"][2]["description"]] == [True, True]


def test_applying_an_advice_keeps_the_side():
    """« Appliquer » allongeait « 45 s par côté » en « 50 s », tout court : la séance perdait un côté."""
    def advice(text, **last):
        done = [{"date": "2026-12-20", "series": 6, "reps": None, "duree_s": None, "charge_kg": None, **last}]
        return renfo_suivi.advise({"nom": "Planche latérale", "series": 3, "reps": text}, done)["conseil"]["reps"]
    assert advice("45 s par côté", duree_s=45) == "55 s par côté" and advice("45 s", duree_s=45) == "55 s"
    assert advice("10 par bras", reps=10) == "12 par bras" and advice("8 à 12 par jambe", reps=12, charge_kg=10) == "8 par jambe"
