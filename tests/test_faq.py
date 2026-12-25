"""L'aide en ligne ne donne pas les réponses de la version installée (PC, Tailscale, Claude Desktop…)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "foulee" / "static" / "js"
SCRIPT = """
import { entries } from %s;
import { EN_LIGNE } from %s;
import { FAQ } from %s;
const out = (machine) => entries({ machine }).map((e) => ({ id: e.id, q: e.item.q, html: e.html, theme: e.cat.titre }));
const tried = entries({ machine: "en_ligne", en_ligne: { fonctions: { parcours: true } } });
console.log(JSON.stringify({ parcours: tried.filter((e) => e.cat.id === "parcours").map((e) => `${e.item.q} ${e.html}`), essai: tried.length, en_ligne: out("en_ligne"), pc: out("pc"), retouches: Object.keys(EN_LIGNE),
  retouchees: Object.entries(EN_LIGNE).filter(([, v]) => typeof v === "function").map(([k]) => k),
  toutes: FAQ.flatMap((c) => c.questions.map((x) => `${c.id}-${x.id}`)) }));
"""
INSTALLED = re.compile(r"Tailscale|Claude Desktop|sur (?:le|ton|ce) PC|ta machine|la machine|foulee sync|foulee relais|barre des menus|Windows"
                       r"|ton serveur|réseau local|dossier des données|relais (?:du club|Foulée)|GitHub", re.I)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_online_help_speaks_of_the_online_version(tmp_path):
    script = tmp_path / "faq.mjs"
    faq, other = json.dumps((JS / "faq.js").as_uri()), json.dumps((JS / "faq-en-ligne.js").as_uri())
    script.write_text(SCRIPT % (faq, other, faq), encoding="utf-8")
    run = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    data = json.loads(run.stdout)
    assert set(data["retouches"]) <= set(data["toutes"])                     # une question renommée se voit
    wrong = {e["id"]: INSTALLED.search(f"{e['q']} {e['html']}")[0] for e in data["en_ligne"]
             if INSTALLED.search(f"{e['q']} {e['html']}")}
    assert wrong == {}
    # « relais » : un mot de la version installée ; en ligne, le membre ne connaît que Foulée (l'adresse de la page de
    # Withings, elle, est la vraie)
    assert [e["id"] for e in data["en_ligne"] if re.search(r"\brelais\b(?!\.foulee)", re.sub(r"<[^>]+>", "", f"{e['q']} {e['html']}"))] == []
    installed = {e["id"]: e["html"] for e in data["pc"]}
    online = {e["id"]: e["html"] for e in data["en_ligne"]}
    assert [k for k in data["retouchees"] if online[k] == installed[k]] == []  # une retouche qui ne retouche plus rien
    assert len(data["pc"]) == len(data["toutes"]) and len(online) >= 100
    # « Parcours » : son aide n'est montrée qu'à ceux qui ont la page (retirée par l'administrateur, ou moteur absent)
    assert len(data["parcours"]) >= 5 and data["essai"] == len(online) + len(data["parcours"])
    assert not [text for text in data["parcours"] if INSTALLED.search(text)]
