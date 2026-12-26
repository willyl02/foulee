"""La supervision du serveur (page d'administration) : les mesures des dernières 24 heures, et ce que la page en dit."""
import json

import pytest
from test_enligne import ADMIN, login
from test_enligne_admin import server  # noqa: F401 — la fixture

from foulee.parcours import moteur
from foulee.relais import presence, store, supervision

T0 = 1_800_000_000


@pytest.fixture
def counters(server, monkeypatch):  # noqa: F811
    """Les compteurs de la machine, qu'on avance à la main : processeur (total, inactif, volé) et réseau (reçu, envoyé)."""
    now = {"cpu": (1000.0, 900.0, 0.0), "net": (0, 0)}
    monkeypatch.setattr(supervision, "_cpu_times", lambda: now["cpu"])
    monkeypatch.setattr(supervision, "_net_bytes", lambda: now["net"])
    monkeypatch.setattr(supervision, "_meminfo", lambda: {"total": 1000, "utilisee": 130})
    return now


def points():
    return supervision.history()["points"]


def test_a_measure_every_five_minutes(counters):
    """Les courbes partaient de zéro à chaque ouverture de la page : le serveur garde maintenant ses dernières 24 heures."""
    supervision.sample(T0)
    assert points() == [[T0, None, 13.0, None, None]]            # la première n'a rien à quoi se comparer
    counters.update(cpu=(1300.0, 1170.0, 0.0), net=(30_000, 6_000))
    supervision.sample(T0 + 300)
    assert points()[-1] == [T0 + 300, 10.0, 13.0, 100, 20]       # la moyenne de ces cinq minutes
    # Foulée redémarre aussitôt : rien de plus à dire qu'il y a dix secondes
    supervision.sample(T0 + 310)
    assert len(points()) == 2


def test_a_reboot_or_a_long_stop_leaves_a_hole_not_a_peak(counters):
    supervision.sample(T0)
    counters.update(cpu=(100.0, 50.0, 0.0), net=(500, 500))      # la machine a redémarré : ses compteurs aussi
    supervision.sample(T0 + 300)
    assert points()[-1] == [T0 + 300, None, 13.0, None, None]
    counters.update(cpu=(400.0, 200.0, 0.0), net=(600, 600))     # Foulée arrêté deux heures : cette moyenne ne dit plus rien
    supervision.sample(T0 + 300 + 7200)
    assert points()[-1] == [T0 + 7500, None, 13.0, None, None]


def test_only_the_last_day_is_kept(counters):
    for i in range(300):
        counters["cpu"] = (1000.0 + 300 * i, 900.0 + 300 * i, 0.0)
        supervision.sample(T0 + 300 * i)
    kept = points()
    assert len(kept) == 288 and kept[0][0] == T0 + 300 * 12 and kept[-1][0] == T0 + 300 * 299


def test_a_damaged_file_starts_again(counters):
    supervision.sample(T0)
    path = store.db_path().parent / "mesures.json"
    path.write_text('{"points": [', encoding="utf-8")
    assert points() == []
    supervision.sample(T0 + 300)
    assert len(points()) == 1 and json.loads(path.read_text(encoding="utf-8"))["points"]


def test_the_history_is_for_the_admin(counters, server):  # noqa: F811
    supervision.sample(T0)
    url = "/api/en-ligne/admin/supervision/historique"
    assert login(server, ADMIN).get(url).json() == {"pas_s": 300, "points": [[T0, None, 13.0, None, None]]}
    assert login(server, "simon").get(url).status_code == 403


def test_the_route_engine_is_watched_too(server, monkeypatch):  # noqa: F811
    """BRouter est un programme à part : arrêté, « Parcours » ne calcule plus rien, et rien ne le disait à l'administrateur."""
    monkeypatch.setattr(supervision, "_outside", lambda host, path: {"adresse": host, "joignable": True, "code": 200, "delai_ms": 1})
    admin, seen = login(server, ADMIN), []
    for engine, wanted in ((None, None), (True, True), (False, False)):
        supervision.forget()
        fake = None if engine is None else type("Moteur", (), {"repond": lambda self, ok=engine: ok})()
        monkeypatch.setattr(moteur, "actuel", lambda fake=fake: fake)
        data = admin.get("/api/en-ligne/admin/supervision").json()
        seen.append(data["voisins"]["parcours"])
        assert seen[-1] is wanted
    assert data["version"]
    supervision.forget()


def test_the_admin_sees_who_is_there(server, monkeypatch):  # noqa: F811
    """« Qui s'en sert ? » se lit aussi dans la page, pas seulement au moment de mettre à jour."""
    monkeypatch.setattr(supervision, "_outside", lambda host, path: {"adresse": host, "joignable": True, "code": 200, "delai_ms": 1})
    presence.forget()
    admin = login(server, ADMIN)
    assert admin.get("/api/en-ligne/admin/supervision").json()["presents"] == []        # lui-même ne compte pas
    login(server, "simon").get("/api/bootstrap", headers={"X-Foulee-Geste": "70"})
    assert [who["nom"] for who in admin.get("/api/en-ligne/admin/supervision").json()["presents"]] == ["Simon C."]
    presence.forget()
    supervision.forget()
