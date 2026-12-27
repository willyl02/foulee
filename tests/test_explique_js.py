"""« C'est quoi, le découplage ? » : un « ? » à côté du mot, et une info-bulle (explique.js, bulles.js)."""

import json
import re
import shutil
from pathlib import Path

import pytest

from foulee import analysis
from test_js_pieges import JS, _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")


def told(tmp_path, *sessions):
    return json.loads(_module(tmp_path, f"""
const {{ decouplage, aideHTML }} = await import("./js/explique.js");
const all = {json.dumps(sessions)}.map(decouplage);
console.log(JSON.stringify({{ all, html: aideHTML("Découplage", all[0]) }}));
"""))


def session(drift, sport="course", laps=("active",), **more):
    word = "faible (< 5 %)" if drift < 5 else "modérée (5 à 10 %)" if drift < 10 else "marquée (> 10 %)"
    return {"sport": sport, "decouplage": {"derive_pct": drift, "lecture": word}, "tours": [{"intensity": i} for i in laps], **more}


def test_what_the_number_means_and_what_it_says_this_time(tmp_path):
    out = told(tmp_path, session(3.7), session(6.2), session(12), session(-1.4), session(5.0, laps=("warmup", "active", "rest", "active", "cooldown")),
               session(4.0, etapes={"groupes": [{"fois": 6, "etapes": []}]}), session(8, sport="velo"))
    text = out["all"][0]["texte"]
    assert "Il mesure la dérive cardiaque" in text and "les deux moitiés de la séance" in text
    assert [line.split(" : ")[0] for line in text.split("\n\n")[1].split("\n")] == ["Moins de 5 %", "De 5 à 10 %", "Plus de 10 %"]
    notes = [a["note"] for a in out["all"]]
    assert notes[0].startswith("Ici, ton endurance a tenu.") and "la dérive est modérée" in notes[1] and "la dérive est marquée" in notes[2]
    assert "ta seconde moitié est même meilleure" in notes[3]
    # des efforts et des récups : le chiffre ne dit rien, et la bulle le dit
    assert all(n.startswith("Ici, n'en tiens pas compte") for n in notes[4:6]) and "Ce chiffre se lit sur" in notes[6]
    assert "la même vitesse" in out["all"][6]["texte"] and "la même allure" in text


def test_a_question_mark_opens_it_with_a_simple_tap(tmp_path):
    html = told(tmp_path, session(3.7))["html"]
    assert html.startswith("<button") and "data-bulle-seule" in html and "Moins de 5 %" in html and 'aria-label="Découplage : ce que ça veut dire"' in html
    files = {name: (Path(JS) / name).read_text(encoding="utf-8") for name in ("bulles.js", "app.js", "tiles-activity.js")}
    assert "only(from) && !open" in files["bulles.js"] and 'e.pointerType !== "touch") { open = false; return; }' in files["bulles.js"] and re.search(r"^installBulles\(\);", files["app.js"], re.M)
    assert '"Découplage", F.dec1(a.decouplage.derive_pct), "%", decouplage(a)' in files["tiles-activity.js"]


def test_the_thresholds_are_those_of_the_calculation():
    """Les repères de la bulle sont ceux d'analysis.decoupling."""
    def drift(second):
        n = 1200
        speeds, hearts = [3.0] * n, [140.0] * (n // 2) + [second] * (n // 2)
        return analysis.decoupling({"t": list(range(n)), "spd": speeds, "hr": hearts})

    assert [drift(hr)["lecture"].split(" ")[0] for hr in (143, 150, 160)] == ["faible", "modérée", "marquée"]
    assert drift(147) == {"derive_pct": 4.8, "lecture": "faible (< 5 %)"} and drift(135)["derive_pct"] < 0
