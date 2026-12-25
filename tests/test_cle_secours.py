"""La clé de secours, créée dans le navigateur (static/js/cle-secours.js) : les mêmes clés que le serveur (relais/cadenas.py)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_cadenas import KEY, LOCK

from foulee.relais import cadenas

MODULE = Path(__file__).resolve().parent.parent / "foulee" / "static" / "js" / "cle-secours.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node absent")


def js(code: str):
    run = subprocess.run(["node", "--input-type=module", "-e", f"import * as K from {json.dumps(MODULE.as_uri())};\n{code}"],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_the_browser_makes_keys_the_server_understands():
    pairs = js("const all = []; for (let i = 0; i < 20; i++) all.push(await K.createKey()); console.log(JSON.stringify(all));")
    assert len({p["secrete"] for p in pairs}) == 20
    for pair in pairs:
        assert re.fullmatch(r"AGE-SECRET-KEY-1[0-9A-Z]{58}", pair["secrete"])
        assert cadenas.publique(pair["secrete"]) == pair["publique"] == cadenas.verrou(pair["publique"])


def test_a_key_given_back_is_recognised():
    """« Vérifier ma clé » : le fichier rangé redonne la moitié que le serveur connaît, sans rien lui envoyer."""
    texts = [KEY, KEY.lower(), f"  {KEY}\n", f"# un commentaire\n{KEY}\n# la suite", KEY[:-1], KEY[:-1] + "Q", LOCK, "", "bonjour",
             KEY[:30] + KEY[30:].lower()]
    halves = js(f"const out = []; for (const t of {json.dumps(texts)}) out.push(await K.publicHalf(t)); console.log(JSON.stringify(out));")
    assert halves == [LOCK] * 4 + [None] * 6


def test_the_file_to_keep_is_one_that_age_reads():
    text = js(f"console.log(JSON.stringify(K.keyFile({{ secrete: {json.dumps(KEY)} }}, '25 décembre 2026', 'app.foulee.test')));")
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert lines == [KEY] and cadenas.publique(text) == LOCK
    assert "sudo foulee relais drive restaurer" in text and "app.foulee.test" in text
    # la marche à suivre, là où elle se lit encore quand le serveur a disparu
    title = "### Le serveur a disparu : tout remettre"
    assert title in (MODULE.parents[3] / "README.md").read_text(encoding="utf-8")
    assert "github.com/willyl02/foulee#" + re.sub(r"[^\w -]", "", title[4:].lower()).replace(" ", "-") in text


def test_the_key_never_leaves_the_browser():
    """Le module ne parle à personne : ni requête, ni mémoire du navigateur, ni journal."""
    source = MODULE.read_text(encoding="utf-8")
    assert not re.search(r"fetch\(|XMLHttpRequest|sendBeacon|localStorage|sessionStorage|indexedDB|console\.|document\.cookie", source)
