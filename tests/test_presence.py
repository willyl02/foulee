"""Qui se sert de Foulée en ce moment ? Avant de redémarrer, la mise à jour regarde (relais/presence.py, scripts/maj_serveur.py)."""

import json
import re
import time
from pathlib import Path

import pytest

from foulee.relais import presence, store, supervision
from test_enligne import login, server  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def fresh():
    presence.forget()
    yield
    presence.forget()


def account(name="Camille Roux", ident="camille", **more):
    with store.session() as conn:
        return store.create_account(conn, ident=ident, name=name, password="un-mot-de-passe", role="solo", **more)


def written():
    return json.loads(presence.path().read_text(encoding="utf-8"))["vus"]


def test_the_last_gesture_of_each_member_is_known(monkeypatch):
    monkeypatch.setattr(presence, "WRITE_EVERY", 0)
    camille, hugo, boss = account(), account("Hugo Petit", "hugo"), account("Admin", "admin", admin=True)
    presence.saw(camille, "0", "/api/jour")
    presence.saw(hugo, "200", "/api/sync")                 # sa page est ouverte, il n'y touche plus depuis trois minutes
    presence.saw(boss, "0", "/api/jour")                    # l'administrateur : c'est lui qui met à jour
    assert [(who["nom"], who["depuis_s"]) for who in presence.now_here()] == [("Camille Roux", 0), ("Hugo Petit", 200)]
    assert set(written()) == {str(camille["id"]), str(hugo["id"])} and "Camille" not in presence.path().read_text()
    presence.saw(camille, "400", "/api/sync")               # une requête partie plus tôt ne la fait pas reculer
    assert presence.now_here()[0]["depuis_s"] < 5


def test_what_the_browser_asks_by_itself_is_not_a_gesture():
    camille = account()
    for where in ("/sw.js", "/manifest.webmanifest", "/api/sync", "/api/coach/r/nouveautes"):
        presence.saw(camille, None, where)
    presence.saw(camille, "3600", "/api/sync")              # une page oubliée depuis une heure
    assert presence.now_here() == [] and not presence.path().exists()
    presence.saw(camille, None, "/")                        # la page s'ouvre
    assert len(presence.now_here()) == 1
    presence.saw(camille, "bizarre", "/api/jour")
    assert len(presence.now_here()) == 1


def test_the_file_is_not_written_at_every_request(monkeypatch):
    camille, hugo = account(), account("Hugo Petit", "hugo")
    presence.saw(camille, "0", "/")
    presence.saw(hugo, "0", "/")
    assert set(written()) == {str(camille["id"])}           # une écriture toutes les dix secondes au plus
    monkeypatch.setattr(presence, "WRITE_EVERY", 0)
    presence._SEEN[camille["id"]] = time.time() - presence.KEEP - 1
    presence.saw(hugo, "0", "/")
    assert set(written()) == {str(hugo["id"])}              # parti depuis longtemps : oublié


def test_an_old_gesture_is_forgotten_even_when_nobody_comes_back():
    """« L'heure de ton dernier geste, un quart d'heure au plus » : la page de confidentialité le promet."""
    camille, hugo = account(), account("Hugo Petit", "hugo")
    presence.saw(camille, "0", "/")
    presence.saw(hugo, "0", "/")
    presence.sweep()
    assert set(written()) == {str(camille["id"]), str(hugo["id"])}
    presence._SEEN[camille["id"]] -= presence.KEEP + 1
    presence.sweep()
    assert set(written()) == {str(hugo["id"])}
    presence._SEEN[hugo["id"]] -= presence.KEEP + 1
    presence.sweep()
    assert not presence.path().exists() and presence.now_here() == []
    assert "un quart d'heure au plus" in (ROOT / "foulee" / "site" / "confidentialite.html").read_text(encoding="utf-8")
    assert presence.KEEP + supervision.STEP == 15 * 60 and presence.KEEP > presence.ACTIVE


def test_the_script_and_the_relay_agree():
    """Le script de mise à jour n'utilise que Python : il ne peut pas lire la constante du relais."""
    script = (ROOT / "scripts" / "maj_serveur.py").read_text(encoding="utf-8")
    assert re.search(r"^ACTIVE = 5 \* 60\b", script, re.M) and presence.ACTIVE == 5 * 60 and f'"{presence.FILE}"' in script


def test_every_request_of_the_interface_says_it(server):  # noqa: F811
    camille = account()
    client = login(server, "camille", "un-mot-de-passe")
    presence.forget()
    assert client.get("/api/bootstrap", headers={"X-Foulee-Geste": "42"}).status_code == 200
    assert 42 <= presence.now_here()[0]["depuis_s"] <= 45 and written() == {str(camille["id"]): written()[str(camille["id"])]}
    api = (ROOT / "foulee" / "static" / "js" / "api.js").read_text(encoding="utf-8")
    assert api.count("headers: headers(") == 3 and '"X-Foulee-Geste"' in api
