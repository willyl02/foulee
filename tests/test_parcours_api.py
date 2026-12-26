"""Le générateur de parcours par l'interface : ouvert à tous, recherche suivie, zones et parcours gardés, et rien
pour le coach."""
from __future__ import annotations

import json
import threading
import time

import pytest
from faux_moteur import CENTRE, ZONE, FauxMoteur, spot
from test_enligne import ADMIN, account_id, login, server  # noqa: F401 — server : le serveur de test

from foulee import coach, db, enligne
from foulee.parcours import adresse, generateur, moteur, recherches
from foulee.relais import espaces, service, store

OUTLINE = [list(p) for p in ZONE]
WANTED = {"zone": {"contour": OUTLINE}, "depart": list(CENTRE), "distance_m": 8000}


@pytest.fixture()
def engine(monkeypatch):
    fake = FauxMoteur()
    monkeypatch.setattr(moteur, "actuel", lambda: fake)
    recherches.oublier()
    yield fake
    recherches.oublier()


@pytest.fixture()
def admin(server, engine):  # noqa: F811
    client = login(server, ADMIN)
    client.get("/api/bootstrap")
    return client


def offer(client, value):
    """La case « Parcours » de l'administration (Fonctions proposées en ligne)."""
    assert client.put("/api/en-ligne/admin/service", json={"parcours": value}).status_code == 200


def wait(client):
    """Une recherche s'arrête d'elle-même à LONG_S : l'attendre moins longtemps ferait échouer le test sur une machine lente."""
    until = time.monotonic() + generateur.LONG_S + 10
    while time.monotonic() < until:
        state = client.get("/api/parcours/recherche").json()
        if not state["en_cours"]:
            return state
        time.sleep(0.05)
    raise AssertionError("recherche sans fin")


def search(client, **wanted):
    res = client.post("/api/parcours/recherche", json={**WANTED, **wanted})
    assert res.status_code == 200, res.text
    return wait(client)


def opened(client):
    return client.get("/api/bootstrap").json()["en_ligne"]["fonctions"]["parcours"]


def test_open_to_every_member(server, admin):  # noqa: F811
    simon = login(server, "simon")
    assert opened(admin) and opened(simon)                  # d'office, sans rien choisir
    assert simon.get("/api/parcours").status_code == 200 and account_id("simon") in enligne._with_routes()
    # une fonction comme les autres : l'administrateur peut la retirer à tous, et la remettre
    offer(admin, False)
    assert not opened(admin) and not opened(simon) and simon.get("/api/parcours").status_code == 403
    assert enligne._with_routes() == []                     # plus rien ne se prépare non plus la nuit
    offer(admin, True)
    assert opened(simon) and simon.get("/api/parcours").status_code == 200
    assert 'data-svc="parcours"' in admin.get("/admin").text


@pytest.mark.parametrize("before", ["non", "admin", "testeurs", "tous"])
def test_the_trial_is_over_whatever_was_chosen(server, admin, before):  # noqa: F811
    """À l'essai, le réglage disait à qui la page était ouverte ; ce qu'il en reste dans la base ne la ferme à personne."""
    with store.session() as conn:
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (service.KEY, json.dumps({"parcours": before, "codes_jours": 14})))
    service.forget_cache()
    assert opened(login(server, "simon"))
    with store.session() as conn:
        assert service.get(conn)["codes_jours"] == 14       # les autres réglages ne bougent pas


def test_without_the_engine(server, admin, monkeypatch):  # noqa: F811
    monkeypatch.setattr(moteur, "actuel", lambda: None)
    # pas installé : l'administrateur voit la page, avec quoi faire ; un membre ne voit pas une page morte
    assert opened(admin) is True and opened(login(server, "simon")) is False
    assert admin.get("/api/parcours").json()["moteur"] == {"installe": False, "repond": False}
    res = admin.post("/api/parcours/recherche", json=WANTED)
    assert res.status_code == 503 and "arrêté" in res.json()["detail"]


def test_search_then_again(admin):
    state = search(admin)
    assert len(state["propositions"]) == 6 and state["constat"] is None and state["progression"] == 1
    first = state["propositions"][0]
    assert len(first["sol"]) == len(first["points"]) - 1 and first["fraicheur"] == 1
    assert 7600 <= first["mesures"]["distance_m"] <= 8400
    ids = {p["id"] for p in state["propositions"]}
    shapes = {str(p["points"]) for p in state["propositions"]}
    more = search(admin, encore=True)
    assert not ids & {p["id"] for p in more["propositions"]} and not shapes & {str(p["points"]) for p in more["propositions"]}
    # la page rouvre sur les derniers réglages, et sur les dernières propositions
    page = admin.get("/api/parcours").json()
    assert page["derniere"]["distance_m"] == 8000 and page["derniere"]["depart"] == list(CENTRE)
    assert admin.get("/api/parcours/recherche").json()["propositions"] == more["propositions"]


def test_closed_proposals_do_not_come_back(admin, engine, monkeypatch):
    """« Fermer » laisse la carte seule, et la page qui se rouvre aussi ; « Les remettre » les rend, comme avant."""
    def close(value):
        res = admin.put("/api/parcours/recherche", json={"ferme": value})
        assert res.status_code == 200, res.text
        return res.json()

    assert close(True)["propositions"] == []                # rien à fermer : rien ne casse
    found = search(admin)["propositions"]
    assert close(True)["propositions"] == [] and admin.get("/api/parcours/recherche").json()["propositions"] == []
    assert admin.get("/api/parcours").json()["derniere"]["distance_m"] == 8000       # les réglages, eux, restent
    assert close(False)["propositions"] == found and admin.get("/api/parcours/recherche").json()["propositions"] == found
    more = search(admin, encore=True)["propositions"]       # et « Encore » se rappelle ce qu'il a montré
    assert more and not {str(p["points"]) for p in found} & {str(p["points"]) for p in more}
    # fermées, puis une autre recherche : la nouvelle s'affiche, même demandée pendant qu'une autre page ferme
    close(True)
    answer, go = engine.relier, threading.Event()
    monkeypatch.setattr(engine, "relier", lambda *a, **k: (go.wait(30), answer(*a, **k))[1])
    assert admin.post("/api/parcours/recherche", json=WANTED).status_code == 200
    assert close(True)["en_cours"] is True
    go.set()
    assert wait(admin)["propositions"]


def test_one_search_at_a_time_and_each_his_own(server, admin, engine, monkeypatch):  # noqa: F811
    answer, go = engine.relier, threading.Event()     # le moteur ne répond qu'au feu vert : la 1re recherche est bien en cours
    monkeypatch.setattr(engine, "relier", lambda *a, **k: (go.wait(30), answer(*a, **k))[1])
    assert admin.post("/api/parcours/recherche", json=WANTED).status_code == 200
    assert admin.post("/api/parcours/recherche", json=WANTED).status_code == 409
    simon = login(server, "simon")
    assert simon.get("/api/parcours/recherche").json()["propositions"] == []
    go.set()
    assert wait(admin)["propositions"]


def test_wrong_requests_are_explained(admin, engine):
    for wanted in ({"depart": list(spot(0, 0))}, {"distance_m": 100}, {"distance_m": "loin"}, {"zone": {}}, {"depart": None}):
        res = admin.post("/api/parcours/recherche", json={**WANTED, **wanted})
        assert res.status_code == 400 and len(res.json()["detail"]) > 15, wanted
    assert "60 km" in admin.post("/api/parcours/recherche", json={**WANTED, "distance_m": 90_000}).json()["detail"]
    engine.arrete = True
    state = search(admin)
    assert "arrêté" in state["erreur"] and state["propositions"] == []


def test_zones_and_avoided_places(admin):
    zone = admin.put("/api/parcours/zones", json={"nom": "Maison", "contour": OUTLINE, "depart": list(CENTRE)}).json()
    assert [z["nom"] for z in admin.get("/api/parcours").json()["zones"]] == ["Maison"]
    assert admin.put("/api/parcours/zones", json={"nom": "X", "contour": OUTLINE[:2]}).status_code == 400
    place = admin.post("/api/parcours/evites", json={"lat": spot(10, 11.5)[0], "lon": spot(10, 11.5)[1]}).json()
    assert len(admin.get("/api/parcours").json()["evites"]) == 1
    assert admin.delete(f"/api/parcours/evites/{place['id']}").status_code == 200
    assert admin.delete(f"/api/parcours/zones/{zone['id']}").status_code == 200
    page = admin.get("/api/parcours").json()
    assert page["zones"] == [] and page["evites"] == []


def test_keep_star_export_and_delete(admin):
    p = search(admin)["propositions"][0]
    kept = admin.post("/api/parcours/mes", json={"nom": "Le grand tour", "points": p["points"], "sol": p["sol"]}).json()
    assert admin.get("/api/parcours").json()["parcours"][0]["nom"] == "Le grand tour"
    assert admin.put(f"/api/parcours/mes/{kept['id']}", json={"favori": True}).json()["favori"] is True
    file = admin.get(f"/api/parcours/mes/{kept['id']}/gpx")
    assert file.status_code == 200 and "<trkpt" in file.text and 'filename="Le grand tour.gpx"' in file.headers["content-disposition"]
    file = admin.post("/api/parcours/gpx", json={"nom": "Pas gardé", "points": p["points"], "sol": p["sol"]})
    assert file.status_code == 200 and "<trkpt" in file.text and 'filename="Pas garde.gpx"' in file.headers["content-disposition"]
    assert admin.delete(f"/api/parcours/mes/{kept['id']}").status_code == 200
    assert admin.get(f"/api/parcours/mes/{kept['id']}").status_code == 404


def test_address_search(admin, monkeypatch):
    seen = []

    def ign(q, near):
        seen.append((q, near))
        return {"features": [{"geometry": {"coordinates": [3.4, 49.04]}, "properties": {"label": "1 Rue du Bois 02400 Exempleville"}}]}

    monkeypatch.setattr(adresse, "ask", ign)
    assert admin.get("/api/parcours/adresse", params={"q": "1 rue du bois"}).json() == [
        {"nom": "1 Rue du Bois 02400 Exempleville", "lat": 49.04, "lon": 3.4}]
    assert admin.get("/api/parcours/adresse", params={"q": "ab"}).json() == [] and len(seen) == 1
    monkeypatch.setattr(adresse, "ask", lambda q, near: (_ for _ in ()).throw(OSError("coupé")))
    assert admin.get("/api/parcours/adresse", params={"q": "1 rue du bois"}).status_code == 502


def test_places_and_recipes(admin):
    page = admin.get("/api/parcours").json()
    assert page["lieux"] == [] and page["recettes"] == []
    home = {"nom": "Maison", "lat": CENTRE[0], "lon": CENTRE[1]}
    (kept,) = admin.put("/api/parcours/lieux", json=home).json()
    assert kept["nom"] == "Maison" and kept["lat"] == round(CENTRE[0], 6)
    # le même nom remplace, au lieu de doubler
    assert len(admin.put("/api/parcours/lieux", json={**home, "nom": "maison", "lat": 49.02}).json()) == 1
    assert admin.put("/api/parcours/lieux", json={"nom": " ", "lat": 49, "lon": 3}).status_code == 400
    assert admin.put("/api/parcours/lieux", json={"nom": "Club", "lat": "ici", "lon": 3}).status_code == 400
    settings = {"distance_m": 9000, "ambiance": ["foret"], "chemins": "sentiers", "depart": list(CENTRE), "zone_id": "z1", "autre": 1}
    (recipe,) = admin.put("/api/parcours/recettes", json={"nom": "Footing en forêt", "reglages": settings}).json()
    # sans le demander, une recette ne garde pas d'où l'on part ; et rien que la page ne connaisse pas
    assert recipe["reglages"] == {"distance_m": 9000, "ambiance": ["foret"], "chemins": "sentiers"}
    (recipe,) = admin.put("/api/parcours/recettes", json={"nom": "Footing en forêt", "reglages": settings, "depart": True}).json()
    assert recipe["reglages"]["depart"] == list(CENTRE) and recipe["reglages"]["zone_id"] == "z1"
    assert admin.put("/api/parcours/recettes", json={"nom": "Vide", "reglages": {}}).status_code == 400
    assert admin.delete(f"/api/parcours/recettes/{recipe['id']}").json() == []
    (place,) = admin.get("/api/parcours").json()["lieux"]
    assert admin.delete(f"/api/parcours/lieux/{place['id']}").json() == []


def test_the_wishes_reach_the_search(admin, engine):
    state = search(admin, nuit=True, ambiance=["calme", "inconnue"], nouveaute=5, chemins="roulants", pente_max=12, rayon_m=2700)
    first = state["propositions"][0]
    assert len(first["traits"]) == len(first["sol"]) and first["mesures"]["eclaire"] > .5 and first["mesures"]["pente_max"] is not None
    last = admin.get("/api/parcours").json()["derniere"]
    assert last["nuit"] is True and last["nouveaute"] == 5 and last["rayon_m"] == 2700
    for wrong in ({"pente_max": 90}, {"rayon_m": 10}, {"nouveaute": 9}, {"ambiance": ["foret", "sans_bois"]}):
        assert admin.post("/api/parcours/recherche", json={**WANTED, **wrong}).status_code == 400, wrong
    # gardé, il garde ce que la carte disait de ses voies
    kept = admin.post("/api/parcours/mes", json={"nom": "De nuit", "points": first["points"], "sol": first["sol"], "traits": first["traits"],
                                                 "infos": {"source": "recherche", "autre": 1}}).json()
    again = admin.get(f"/api/parcours/mes/{kept['id']}").json()
    assert again["traits"] == first["traits"] and again["infos"] == {"source": "recherche"}
    assert again["mesures"]["eclaire"] == pytest.approx(first["mesures"]["eclaire"], abs=.02)
    assert admin.post("/api/parcours/mes", json={"nom": "Faux", "points": first["points"], "sol": first["sol"], "traits": "A"}).status_code == 400


def test_the_night_of_yesterday_is_not_the_one_of_today(admin):
    from datetime import date, timedelta

    from foulee.parcours import page

    search(admin, nuit=True, pluie=True)
    with espaces.using(account_id(ADMIN)), db.session() as conn:
        assert page.last(conn)["nuit"] is True
        tomorrow = page.last(conn, date.today() + timedelta(days=1))
        assert "nuit" not in tomorrow and "pluie" not in tomorrow and tomorrow["distance_m"] == 8000


def test_conditions_of_the_day(admin):
    said = admin.get("/api/parcours/conditions", params={"jour": "2026-12-24", "heure": 21, "lat": 49, "lon": 3}).json()
    assert said["heure"] == 21 and said["conseils"][0]["cle"] == "nuit"
    assert admin.get("/api/parcours/conditions", params={"jour": "demain"}).status_code == 400
    assert admin.get("/api/parcours/conditions", params={"heure": 40}).status_code == 400


def test_nothing_goes_to_the_coach(admin):
    p = search(admin)["propositions"][0]
    admin.put("/api/parcours/zones", json={"nom": "Zone secrète", "contour": OUTLINE})
    admin.post("/api/parcours/mes", json={"nom": "Parcours secret", "points": p["points"], "sol": p["sol"]})
    with espaces.using(account_id(ADMIN)), db.session() as conn:
        shared = str(coach.snapshot(conn, {k: True for k in coach.ACCORD_DEFAULT}))
    assert "secret" not in shared and "secrète" not in shared


# ------------------------------------------------------------------ tracer à la main
def test_drawing_by_hand(admin):
    a, b, c = list(spot(4, 4)), list(spot(8, 4)), list(spot(8, 9))
    res = admin.post("/api/parcours/troncons", json={"troncons": [{"de": a, "vers": b}, {"de": b, "vers": c}]}).json()
    one, two = res["troncons"]
    assert one["points"][-1] == two["points"][0] and len(one["sol"]) == len(one["points"]) - 1     # d'un seul tenant
    # un bout tout droit, là où la carte ne connaît pas de chemin : sans le moteur, et le sol reste inconnu
    straight = admin.post("/api/parcours/troncons", json={"troncons": [{"de": a, "vers": b, "droit": True}]}).json()["troncons"][0]
    assert straight["sol"] == "i" and [p[:2] for p in straight["points"]] == [[round(x, 5) for x in p] for p in (a, b)]
    # rentrer sans refaire l'aller : les chemins déjà pris sont à éviter
    way = one["points"] + two["points"][1:]
    avoid = [[(p[0] + q[0]) / 2, (p[1] + q[1]) / 2] for p, q in zip(way[1:-2], way[2:-1])]
    back = admin.post("/api/parcours/troncons", json={"troncons": [{"de": c, "vers": a, "eviter": avoid}]}).json()["troncons"][0]
    shared = {tuple(p[:2]) for p in back["points"]} & {tuple(p[:2]) for p in way[2:-2]}
    assert not shared and back["points"][-1][:2] == way[0][:2]
    # un point perdu loin des chemins : le tronçon dit pourquoi, les autres se tracent
    lost = admin.post("/api/parcours/troncons", json={"troncons": [{"de": a, "vers": list(spot(-8, 4))}, {"de": b, "vers": c}]}).json()
    assert "trop loin" in lost["troncons"][0]["erreur"] and lost["troncons"][1]["points"]
    many = [{"de": a, "vers": b}] * 60
    assert admin.post("/api/parcours/troncons", json={"troncons": many}).status_code == 400
    assert admin.post("/api/parcours/troncons", json={"troncons": [{"de": a}]}).status_code == 400


def test_a_date_and_the_watch_from_the_page(admin, monkeypatch):
    from datetime import date, timedelta

    from foulee import coach as coach_module

    p = search(admin)["propositions"][0]
    kept = admin.post("/api/parcours/mes", json={"nom": "Le grand tour", "points": p["points"], "sol": p["sol"]}).json()
    day = (date.today() + timedelta(days=4)).isoformat()
    assert admin.get("/api/parcours/seances", params={"jour": day}).json() == []
    assert admin.put(f"/api/parcours/mes/{kept['id']}/date", json={"date": day}).json()["date_prevue"] == day
    calendar = admin.get("/api/calendrier", params={"start": day, "end": day}).json()
    assert "Le grand tour" in str(calendar)
    assert admin.put(f"/api/parcours/mes/{kept['id']}/date", json={"date": None}).json()["date_prevue"] is None
    calls = []
    monkeypatch.setattr(coach_module, "_garmin", lambda conn, method, path, payload=None: calls.append((method, path, payload)) or
                        ({"envoi": {"envoye_le": "2026-12-24 10:00:00"}} if method == "POST" else {"ok": True}))
    assert admin.post(f"/api/parcours/mes/{kept['id']}/montre").json()["envoi"]
    assert calls[0][:2] == ("POST", "/parcours") and calls[0][2]["cle"] == kept["id"] and calls[0][2]["nom"] == "Le grand tour"
    assert admin.get("/api/parcours").json()["parcours"][0]["envoi"]["envoye_le"]
    admin.delete(f"/api/parcours/mes/{kept['id']}")              # il quitte aussi la montre
    assert calls[-1][:2] == ("DELETE", f"/parcours/{kept['id']}")
