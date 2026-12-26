"""Les étapes d'une séance faite, côté interface (etapes.js), et l'analyse aux couleurs des zones (fractions.js)."""

import html as entities
import json
import re
import shutil
from pathlib import Path

import pytest

from test_js_pieges import JS, _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
CSS = Path(JS).parent / "css" / "app.css"


def pace(text: str) -> float:
    minutes, seconds = text.split(":")
    return round(1000 / (int(minutes) * 60 + int(seconds)), 4)


def runs(*paces, held=(), seconds=60, fc=165):
    return [{"duree_s": seconds, "distance_m": round(seconds * pace(p)), "vitesse": pace(p), "fc": fc, "tenu": p in held} for p in paces]


EASY = [pace("5:58"), pace("5:28")]
VARIATION = {"source": "montre", "groupes": [
    {"fois": 1, "etapes": [{"genre": "echauffement", "duree_s": 1200, "vise": EASY, "fourchette": True, "faits": runs("5:40", held=("5:40",), seconds=1200)}]},
    {"fois": 3, "etapes": [
        {"genre": "corps", "duree_s": 60, "vise": [pace("4:12"), pace("3:42")], "fourchette": False, "nom": "Allure VMA", "faits": runs("3:58", "3:48", "4:22", held=("3:58", "3:48"))},
        {"genre": "recup", "duree_s": 90, "faits": runs("5:49", "14:00", "6:10", seconds=90)}]},
    {"fois": 1, "etapes": [{"genre": "calme", "libre": True, "faits": []}]}]}


def told(html: str) -> str:
    html = re.sub(r"<caption.*?</caption>|<thead>.*?</thead>", "", html)
    return " ".join(entities.unescape(re.sub(r"<[^>]+>", " ", html.replace("</tr>", " / "))).split())


def test_each_repetition_faces_its_target(tmp_path):
    out = json.loads(_module(tmp_path, f"""
const {{ stepsHTML, alone, summary, aim, label, keyState }} = await import("./js/etapes.js");
const v = {json.dumps(VARIATION)};
const many = {{ genre: "corps", distance_m: 400, vise: [4.4, 4.7], faits: {json.dumps(runs(*["3:40"] * 6, "3:48", "3:30", held=("3:40",)))} }};
const foot = {{ groupes: [{{ fois: 1, etapes: [{{ genre: "corps", duree_s: 2700, vise: {EASY}, fourchette: true, faits: {json.dumps(runs("5:44", seconds=2700))} }}] }}] }};
const uneven = {{ groupes: [{{ fois: 1, etapes: [[4.4, 4.7], [3.4, 4.1]].map((vise) => ({{ genre: "corps", duree_s: 60, vise, faits: {json.dumps(runs("3:40", held=("3:40",)))} }})) }}] }};
const heart = {{ groupes: [{{ fois: 1, etapes: [{{ genre: "corps", duree_s: 2700, zone_fc: 2, faits: {json.dumps(runs("5:44", seconds=2700, fc=138))} }}] }}] }};
const bare = {{ ...v, source: "tours", incomplet: true, groupes: v.groupes.map((g) => ({{ ...g, etapes: g.etapes.map(({{ vise, ...s }}) => ({{ ...s, faits: s.faits.map((f) => ({{ ...f, tenu: null }})) }})) }})) }};
console.log(JSON.stringify({{ html: stepsHTML(v, {{ vma: 15 }}), summary: summary(many), alone: [alone(foot), alone(heart), alone(v), alone(null)], empty: [stepsHTML(foot), stepsHTML(null)],
  bare: stepsHTML(bare, {{ cle: "a-donner" }}), notes: ["", "la", "refusee"].map((cle) => stepsHTML(bare, {{ cle }}).split('class="et-key">')[1].split("</p>")[0]),
  uneven: stepsHTML(uneven).includes("</span>, dans la fourchette visée."), asked: stepsHTML({{ ...bare, incomplet: false }}, {{ cle: "la" }}).includes("et-key"),
  keys: [{{ cle: true }}, {{ cle: true, cle_refusee: {{ depuis: "x" }} }}, {{ en_ligne: {{ fonctions: {{ cle_garmin: true }} }} }}, {{ en_ligne: {{ fonctions: {{}} }} }}, {{}}].map(keyState),
  labels: [{{ genre: "corps", duree_s: 45 }}, {{ genre: "corps", duree_s: 90 }}, {{ genre: "corps", distance_m: 2500 }}, {{ genre: "recup", libre: true }}, {{ genre: "corps", duree_s: 612, environ: true }}].map((s) => label(s)[0]) }}));
"""))
    assert told(out["html"]) == ("Échauffement 20 min 5:28 à 5:58 5:40 / 3 × fois 1 min Allure VMA 3:57 3:58 3:48 4:22 / 1 min 30 de récup – 5:49 marche 6:10 / "
                                 "Retour au calme jusqu'à la touche Lap – pas faite / En vert , à 15 s près de l'allure visée.")
    assert out["uneven"] is True and out["html"].count("is-held") == 4 and 'title="De 3:42 à 4:12 /km"' in out["html"] and 'rowspan="2"' in out["html"]
    assert out["summary"] == ["3:39 en moyenne", "de 3:30 à 3:48", "6 sur 8 dans l'allure"]
    # un footing : une ligne, pas un tableau ; une séance en zone de FC se compare en battements
    assert out["alone"] == [["Allure", "5:28 à 5:58 /km", "5:44 /km"], ["FC", "zone FC 2", "138 bpm"], None, None] and out["empty"] == ["", ""]
    # sans les allures visées, pas de colonne vide : on dit pourquoi, et où les retrouver quand c'est possible
    assert "Visé" not in out["bare"] and "Garmin ne transmet pas les allures visées" in out["bare"] and "section=cle" in out["bare"]
    none, waiting, refused = out["notes"]
    assert none.endswith("autre appli.") and waiting.endswith("à la prochaine synchro.") and "remplace-la" in refused
    assert out["asked"] is False                                          # le fichier complet n'en avait pas non plus : rien à promettre
    assert out["keys"] == ["la", "refusee", "a-donner", "", ""]
    assert out["labels"] == ["45 s", "1 min 30", "2,5 km", "Récup", "≈ 10 min 12"]


def test_the_analysis_wears_the_colours_of_the_zones(tmp_path):
    """Deux teintes pour cinq zones, et aucune des deux n'était la bonne : le bleu de la zone 2 disait « zone 3 »."""
    out = json.loads(_module(tmp_path, """
const { analysisHTML, sessionHTML } = await import("./js/fractions.js");
const laps = [1, 2, 3, 4, 5].map((zone, i) => ({ debut_s: i * 60, fin_s: i * 60 + 60, duree_s: 60, vitesse: 3 + i / 2, fc_moy: 120 + 10 * i, zone, zone_pct: 80, intensite: i === 1 ? "rest" : "active", vise: i === 4 ? [4.7, 5.2] : null }));
const streams = { t: [...Array(301).keys()], spd: Array(301).fill(3), hr: Array(301).fill(140) };
console.log(JSON.stringify({ html: analysisHTML(laps, null), full: sessionHTML({ sport: "course", analyse: laps }, streams), bike: sessionHTML({ sport: "velo", analyse: laps }, null),
  one: sessionHTML({ sport: "course", analyse: laps.slice(1, 2) }, null), nothing: sessionHTML({}, null) }));
"""))
    for zone in range(1, 6):
        assert out["html"].count(f'class="an-shade an-z{zone}"') == 2        # l'allure et la FC, la récup comprise
    css = CSS.read_text(encoding="utf-8")
    assert all(f".an-z{n} {{ --zone: var(--z{n}); }}" in css for n in range(1, 6))    # les couleurs des Réglages
    assert out["html"].count('class="an-goal"') == 1 and "visé de 3:12 à 3:33" in out["html"] and "L'allure visée" in out["html"]
    assert out["bike"].count("an-goal") == 0 and "km/h" in out["bike"]                  # à vélo, pas d'allure au kilomètre
    assert out["full"].count("an-line-v") == 1 and out["full"].count("L") > 300           # la vraie courbe, pas une marche par tour
    assert '<i class="an-long">1m' not in out["html"] and '<i class="an-brief">1m</i>' in out["html"]
    assert out["one"] == "" and out["nothing"] == ""


def test_the_home_page_shows_the_same_analysis_as_the_session_page():
    """L'Accueil ne recevait que la moyenne de chaque tour : des marches d'escalier à la place des courbes."""
    home, session = ((Path(JS) / name).read_text(encoding="utf-8") for name in ("tiles-jour.js", "tiles-activity.js"))
    assert "sessionHTML(a, curves)" in home and "/streams`" in home and "sessionHTML(a, await ctx.activityStreams())" in session
    assert "stepsHTML(a.etapes" in home and "stepsHTML(a.etapes" in session
