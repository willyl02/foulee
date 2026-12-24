"""Les parcours déjà prêts : cherchés la veille au soir pour la séance du lendemain, montrés sur « Aujourd'hui » et sur la
page « Parcours », jamais deux fois, et jamais pour rien."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

import pytest
from faux_moteur import CENTRE, ZONE, FauxMoteur, spot
from test_enligne import account_id, login, server  # noqa: F401 — server : le serveur de test
from test_parcours_api import WANTED, admin, engine, level, wait  # noqa: F401 — l'administrateur et le faux moteur

from foulee import coach, db, enligne, jour, reglages
from foulee.parcours import generateur, mes_parcours, moteur, page, prets, zones
from foulee.relais import espaces

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)
TEMPO = {"id": 7, "titre": "Seuil 2 x 5 min", "sport": "course", "date": TOMORROW.isoformat(), "blocs": [
    {"genre": "echauffement", "duree_min": 10, "pct_vma": 65}, {"genre": "corps", "repetitions": 2, "duree_min": 5, "pct_vma": 85,
                                                                "recup_min": 2}, {"genre": "calme", "duree_min": 10, "pct_vma": 60}]}


@pytest.fixture()
def conn(isolated, monkeypatch):
    monkeypatch.setattr(jour, "_data", lambda conn: None)
    with db.session() as c:
        yield c


def ready(conn, item=TEMPO, **settings):
    """Un coureur qui a une zone, un départ, une séance demain, et a déjà cherché avec ces réglages."""
    zone = zones.save(conn, {"nom": "Chez moi", "contour": [list(p) for p in ZONE], "depart": list(CENTRE)})
    page.read_request(conn, {"zone": zone, "zone_id": zone["id"], "depart": list(CENTRE), "distance_m": 9000, **settings})
    reglages.apply(conn, {"vma_kmh": 15.0})
    coach.store_proposals(conn, [item])
    return zone


def prepare(conn, engine=None, day=TOMORROW):
    return prets.preparer(conn, engine or FauxMoteur(), day, random.Random(3))


def waiting(conn, today=TODAY):
    return prets.liste(conn, page.planned(conn, today), today)


def test_the_evening_before_or_early_in_the_morning():
    at = lambda hour: prets.day_to_prepare(datetime(2026, 12, 24, hour, 10))  # noqa: E731
    assert at(19) == at(23) == date(2026, 12, 25) and at(5) == date(2026, 12, 24)
    assert at(12) is None and at(0) is None and at(18) is None


def test_three_routes_for_tomorrow(conn):
    ready(conn, part_chemin=0.8, terrain="trail", minutes=50, passages=[list(spot(8, 8))])
    assert prepare(conn) == 3 and prepare(conn) == 0             # une fois suffit
    (one,) = waiting(conn)
    assert one["titre"].startswith("Seuil 2 x 5 min") and one["nombre"] == 3 and one["jour"] == TOMORROW.isoformat()
    found = prets.ouvrir(conn, TOMORROW, one["seance"])
    # la taille de la séance, pas celle de la dernière recherche ; ses habitudes de terrain, sans ses lieux de passage
    assert found["reglages"]["part_chemin"] == .8 and "minutes" not in found["reglages"] and "passages" not in found["reglages"]
    assert 5400 <= found["reglages"]["distance_m"] <= 6500
    for p in found["propositions"]:
        assert abs(p["mesures"]["distance_m"] / found["reglages"]["distance_m"] - 1) <= .051
        assert len(p["calage"]["blocs"]) == 2
    assert len(prets.traces(conn, TOMORROW)) == 3
    small = prets.apercus(conn, TOMORROW)[one["seance"]]
    assert len(small) == 3 and all(len(x["forme"]) <= 41 and x["distance_m"] > 5000 for x in small)
    # la dernière recherche du coureur, elle, n'a pas changé
    assert page.last(conn)["distance_m"] == 9000


@pytest.mark.parametrize(("quoi", "valeur", "key", "eased"), [("chemin", .32, "part_chemin", .32), ("pente", 9, "pente_max", 9),
                                                              ("pente", 22, "pente_max", None), ("doubles", None, "accepter_doubles", True)])
def test_a_zone_without_enough_paths_still_gives_three_routes(conn, monkeypatch, quoi, valeur, key, eased):
    """« Je ne trouve pas 50 % de chemin sans boue. Le mieux : 32 % » : la veille au soir, personne n'est là pour l'accepter."""
    ready(conn)
    real, asked = generateur.chercher, []

    def short(wanted, engine, **options):
        found = real(wanted, engine, **options)
        asked.append(wanted)
        if len(asked) == 1:
            return generateur.Resultat(found.propositions[:1], {"quoi": quoi, "valeur": valeur, "texte": "Le mieux : 32 %."})
        return found
    monkeypatch.setattr(prets, "chercher", short)
    assert prepare(conn) == 3 and len(asked) == 2 and getattr(asked[1], key) == eased
    found = prets.ouvrir(conn, TOMORROW)
    assert found["constat"]["texte"] == "Le mieux : 32 %."                    # la page dit quand même ce que la zone ne permet pas
    assert len({str(p["points"]) for p in found["propositions"]}) == 3
    assert found["reglages"].get(key) == page.last(conn).get(key)             # ses réglages à lui n'ont pas bougé


def test_a_changed_session_is_prepared_again(conn):
    ready(conn)
    prepare(conn)
    before = prets.ouvrir(conn, TOMORROW)["reglages"]["distance_m"]
    coach.store_proposals(conn, [{**TEMPO, "blocs": [{**TEMPO["blocs"][0], "duree_min": 25}, *TEMPO["blocs"][1:]]}])
    assert prepare(conn) == 3
    assert prets.ouvrir(conn, TOMORROW)["reglages"]["distance_m"] > before + 1500
    coach.store_proposals(conn, [])                              # annulée : plus rien à annoncer
    assert waiting(conn) == []


def test_nothing_when_nothing_is_needed(conn):
    zone = ready(conn)
    assert prepare(conn, day=TOMORROW + timedelta(days=1)) == 0
    reglages.apply(conn, {"parcours_prets": False})
    assert prepare(conn) == 0
    reglages.apply(conn, {"parcours_prets": True})
    # un parcours est déjà choisi pour cette séance
    kept = mes_parcours.save(conn, {"nom": "Mon tour", "points": [[49.0 + i * .001, 3.0, 100.0] for i in range(40)], "sol": "c" * 39})
    (session,) = mes_parcours.sessions(conn, TOMORROW.isoformat())
    mes_parcours.plan(conn, kept["id"], TOMORROW.isoformat(), session["cle"], today=TODAY)
    assert prepare(conn) == 0
    mes_parcours.unplan(conn, kept["id"])
    zones.delete(conn, zone["id"])
    assert prepare(conn) == 0


def test_a_chosen_route_ends_the_waiting(conn):
    ready(conn)
    prepare(conn)
    found = prets.ouvrir(conn, TOMORROW)
    kept = mes_parcours.save(conn, {"nom": "Seuil", **{k: found["propositions"][0][k] for k in ("points", "sol", "traits")}})
    mes_parcours.plan(conn, kept["id"], TOMORROW.isoformat(), found["seance"], today=TODAY)
    assert waiting(conn) == []


def test_a_stopped_engine_is_tried_again_and_an_impossible_zone_is_not(conn):
    ready(conn)
    assert prepare(conn, FauxMoteur(arrete=True)) == 0
    assert conn.execute("SELECT COUNT(*) FROM parcours_prets").fetchone()[0] == 0
    # 6 km de chemins qu'aucune carte ne connaît : on le note, sans y revenir toutes les dix minutes
    class Nulle(FauxMoteur):
        def relier(self, *a, **k):
            self.appels += 1
            raise moteur.PasDeChemin("carte")
    lost = Nulle()
    assert prepare(conn, lost) == 0
    called = lost.appels
    assert prepare(conn, lost) == 0 and lost.appels == called and waiting(conn) == []


def test_the_night_the_rain_and_the_hunt_are_ticked(conn, monkeypatch):
    said = [{"cle": "nuit", "texte": "il fera nuit"}, {"cle": "pluie", "texte": "14 mm de pluie en trois jours"},
            {"cle": "sans_bois", "texte": "week-end de chasse"}]
    monkeypatch.setattr(prets.conditions, "conditions", lambda *a, **k: {"jour": "", "heure": 18, "conseils": said})
    ready(conn, ambiance=["foret", "calme"], nuit=False)
    (session,) = [s for s in page.planned(conn, TOMORROW) if s["date"] == TOMORROW.isoformat()]
    raw = prets.request_for(conn, session, TOMORROW)
    assert raw["nuit"] and raw["pluie"] and raw["ambiance"] == ["calme", "sans_bois"]
    prepare(conn)
    assert prets.ouvrir(conn, TOMORROW)["conseils"][0] == "il fera nuit"


def test_without_a_known_length_the_last_distance_is_kept(conn):
    ready(conn, item={"id": 8, "titre": "Sortie longue du club", "sport": "course", "date": TOMORROW.isoformat(), "blocs": []})
    prepare(conn)
    assert prets.ouvrir(conn, TOMORROW)["reglages"]["distance_m"] == 9000


# ------------------------------------------------------------------ en ligne
def test_every_evening_for_every_member_who_has_a_zone(server, admin, engine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(jour, "_data", lambda conn: None)
    level(admin, "tous")
    simon = login(server, "simon")
    simon.get("/api/bootstrap")
    for client, name in ((admin, None), (simon, "simon")):
        client.put("/api/parcours/zones", json={"nom": "Chez moi", "contour": WANTED["zone"]["contour"], "depart": list(CENTRE)})
        client.put("/api/settings", json={"vma_kmh": 15})
    with espaces.using(account_id("simon")), db.session() as c:
        coach.store_proposals(c, [TEMPO])
    evening = datetime(TODAY.year, TODAY.month, TODAY.day, 20)
    assert enligne.prepare_routes(evening.replace(hour=14)) == 0
    assert enligne.prepare_routes(evening) == 3 and enligne.prepare_routes(evening) == 0
    # la page l'annonce, l'ouvre, et « Encore » n'y revient pas
    data = simon.get("/api/parcours").json()
    (one,) = data["prets"]
    assert data["preparer"] is True and admin.get("/api/parcours").json()["prets"] == []
    found = simon.get(f"/api/parcours/prets/{one['jour']}", params={"seance": one["seance"]}).json()
    assert len(found["propositions"]) == 3
    res = simon.post("/api/parcours/recherche", json={**WANTED, **found["reglages"], "seance": one["seance"], "encore": True,
                                                      "pret": {"jour": one["jour"], "seance": one["seance"]}})
    assert res.status_code == 200, res.text
    seen = [moteur.Trace([tuple(x) for x in p["points"]], p["sol"], p["traits"]) for p in found["propositions"]]
    for p in wait(simon)["propositions"]:
        again = moteur.Trace([tuple(x) for x in p["points"]], p["sol"], p["traits"])
        assert all(generateur.commun(again, old, [CENTRE]) < generateur.SEEN for old in seen)
    assert simon.get("/api/parcours/prets/2020-01-01").status_code == 404 and simon.get("/api/parcours/prets/hier").status_code == 400
    # le jour venu, la carte de la séance les montre
    with espaces.using(account_id("simon")), db.session() as c:
        (planned,) = jour.day_page(c, db.get_settings(c), TOMORROW)["prevues"]
    assert planned["prets"]["cle"] == one["seance"] and len(planned["prets"]["parcours"]) == 3
    # il n'en veut plus : la case de la page, et le tour suivant n'en fait plus
    simon.put("/api/settings", json={"parcours_prets": False})
    assert simon.get("/api/parcours").json()["preparer"] is False


def test_a_broken_space_does_not_stop_the_others(server, admin, engine, monkeypatch):  # noqa: F811
    level(admin, "tous")
    login(server, "simon").get("/api/bootstrap")
    seen = []

    def one(conn, engine, day):
        seen.append(1)
        if len(seen) == 1:
            raise RuntimeError("base abîmée")
        return 2
    monkeypatch.setattr(prets, "preparer", one)
    assert enligne.prepare_routes(datetime(2026, 12, 24, 21)) == 2 * (len(seen) - 1) and len(seen) >= 2
