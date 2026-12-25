"""La base du relais, ouverte deux fois dans le même geste : la seconde attendait la première dix secondes, puis échouait
(« database is locked »). Ça arrivait une fois sur cent ou deux, à la connexion ou à l'ouverture de Foulée, quand les réglages gardés dix
secondes en mémoire expiraient au mauvais moment."""

import sqlite3
import threading
import time

import pytest
from test_enligne import PASSWORD, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_enligne_donnees import pupil

from foulee.enligne_pages import service_settings
from foulee.relais import service, store


def test_a_session_inside_a_session_is_the_same():
    done = []
    with store.session() as outer:
        outer.execute("INSERT INTO meta(key, value) VALUES ('dehors', '1')")
        with store.session() as inner:
            assert inner is outer
            inner.execute("INSERT INTO meta(key, value) VALUES ('dedans', '1')")
            store.after_commit(inner, lambda: done.append("après"))
        assert done == []                                   # rien ne part avant que tout soit enregistré
        outer.execute("INSERT INTO meta(key, value) VALUES ('encore', '1')")
    assert done == ["après"]
    with store.session() as conn:
        assert {r["key"] for r in conn.execute("SELECT key FROM meta")} >= {"dehors", "dedans", "encore"}
    with pytest.raises(sqlite3.ProgrammingError):           # et la dernière porte ferme bien
        outer.execute("SELECT 1")


def test_a_failure_forgets_both():
    with pytest.raises(RuntimeError):
        with store.session():
            with store.session() as inner:
                inner.execute("INSERT INTO meta(key, value) VALUES ('perdu', '1')")
            raise RuntimeError("raté")
    with store.session() as conn:
        assert conn.execute("SELECT 1 FROM meta WHERE key = 'perdu'").fetchone() is None


def test_another_request_still_has_its_own():
    """Deux requêtes, deux fils : chacune sa session, l'une après l'autre."""
    seen, inside = [], threading.Event()

    def other():
        inside.wait(5)
        with store.session() as conn:
            seen.append((conn is held, conn.execute("SELECT value FROM meta WHERE key = 'lente'").fetchone()["value"]))

    thread = threading.Thread(target=other)
    thread.start()
    with store.session() as held:
        held.execute("INSERT INTO meta(key, value) VALUES ('lente', 'oui')")
        inside.set()
        time.sleep(0.2)
    thread.join(5)
    assert seen == [(False, "oui")]


def test_the_settings_can_expire_at_any_moment(server, monkeypatch):  # noqa: F811
    """La connexion, l'ouverture de Foulée, un rappel retiré : avec des réglages toujours à relire."""
    monkeypatch.setattr(service, "CACHE_SECONDS", -1)
    began = time.monotonic()
    lea = pupil(server)
    assert login(server, "lea").get("/api/bootstrap").status_code == 200
    assert lea.put("/api/en-ligne/a-completer", json={"masquer": "horaires"}).status_code == 200
    with store.session():
        assert service_settings()["inscriptions"] in (True, False)
    assert browser(server).post("/connexion", data={"identifiant": "lea", "mot_de_passe": PASSWORD}).status_code == 303
    assert time.monotonic() - began < 8
