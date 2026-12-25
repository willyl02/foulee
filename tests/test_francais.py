"""L'élision devant un nom et les espaces qui ne se coupent pas (foulee/francais.py, et leurs pendants JavaScript)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from foulee.francais import de, inside, spaces

JS = Path(__file__).resolve().parent.parent / "foulee" / "static" / "js"
NB = "\u00a0"


@pytest.mark.parametrize("name, said", [("Alex", "d'Alex"), ("Camille", "de Camille"), ("Élodie", "d'Élodie"),
                                        ("Hugo", "de Hugo"), ("Yann", "de Yann"), ("Yves", "d'Yves"),
                                        ("Œdipe", "d'Œdipe"), ("", "de ")])
def test_elision(name, said):
    assert de(name) == said


def test_a_label_inside_a_sentence():
    """La forme du jour écrivait « à surveiller : fc de repos »."""
    assert [inside(label) for label in ("FC de repos", "VFC de la nuit", "SpO2 moyenne de la nuit", "Body Battery au réveil",
                                        "Score de sommeil", "Écart", "")] == [
        "FC de repos", "VFC de la nuit", "SpO2 moyenne de la nuit", "Body Battery au réveil", "score de sommeil", "écart", ""]


def test_spaces_that_do_not_break():
    page = spaces('<p title="Quoi ?">Tape « Valider » : 80 % ?</p><script>a ? b : c</script><code>x : y</code>')
    assert page == (f'<p title="Quoi ?">Tape «{NB}Valider{NB}»{NB}: 80{NB}%{NB}?</p>'
                    "<script>a ? b : c</script><code>x : y</code>")


@pytest.mark.skipif(not shutil.which("node"), reason="sans Node.js, rien pour lire le JavaScript")
def test_the_interface_says_the_same():
    script = f"""
      import {{ count, de, que }} from "{(JS / 'format.js').as_uri()}";
      import {{ fix }} from "{(JS / 'typographie.js').as_uri()}";
      console.log(JSON.stringify([["Alex", "Camille", "Élodie", "Hugo", "Yann", "Yves"].map((n) => de(n) + n), que("Alex"), que("Camille"),
        count(1, "séance"), count(3, "séance"), count(0, "séance"),
        fix("« Seuil » : 12 km en 56 min à 4:48 /km, 18 h 10 ; 80 % ?")]));"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True).stdout
    names, qu_alex, que_camille, one, three, zero, text = json.loads(out)
    assert names == [de(n) for n in ("Alex", "Camille", "Élodie", "Hugo", "Yann", "Yves")]
    assert (qu_alex, que_camille) == ("qu'", "que ") and (one, three, zero) == ("1 séance", "3 séances", "0 séance")
    assert text == f"«{NB}Seuil{NB}»{NB}: 12{NB}km en 56{NB}min à 4:48{NB}/km, 18{NB}h{NB}10{NB}; 80{NB}%{NB}?"
