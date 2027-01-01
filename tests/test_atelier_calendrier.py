"""Une séance de l'Atelier envoyée sur la montre est dans le calendrier de Foulée tout de suite, avec son contenu ; quand Garmin la
rend, c'est la même."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from foulee import calendrier, coach, db
from foulee.web import create_app

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)
RENFO = {"id": "routine-1", "titre": "Renfo #1", "consigne": "Lentement", "echauffement": True, "etirements": False,
         "circuits": [{"tours": 4, "repos_s": 60}],
         "exercices": [{"nom": "Squat", "garmin": "squat/squat", "series": 3, "reps": "12", "recup_s": 15, "circuit": 0},
                       {"nom": "Planche", "series": 3, "reps": "30 s", "recup_s": 15, "circuit": 0}]}
RUN = {"id": "seuil-1234", "titre": "Seuil 3 × 10 min", "sport": "course", "consigne": "",
       "blocs": [{"nom": "Seuil", "genre": "corps", "repetitions": 3, "duree_min": 10, "pct_vma": 88, "recup_min": 2}]}


@pytest.fixture
def atelier(monkeypatch):
    """L'appli, avec un relais qui dit toujours « envoyée »."""
    def sent(conn, item):
        calendrier.remember_sent(conn, item["titre"], item["sport"], item["date"], item["blocs"])
        return {"envoi": {"date": item["date"], "confirme": True}}
    monkeypatch.setattr(coach, "garmin_personal", sent)
    client = TestClient(create_app())
    client.headers["X-Foulee"] = "1"
    return client


def send(client, session, day=TOMORROW):
    what = "renfo" if "exercices" in session else "atelier"
    answer = client.post(f"/api/{what}/seance/montre", json={"seance": session, "date": day.isoformat()})
    assert answer.status_code == 200, answer.text
    return shown(client)


def shown(client):
    return client.get("/api/calendrier", params={"start": TODAY.isoformat(), "end": (TODAY + timedelta(days=9)).isoformat()}).json()["evenements"]


def garmin_gives(*sessions, uid="20261229T1-1@garmin"):
    """Une lecture du calendrier Garmin Connect."""
    with db.session() as conn:
        calendrier.apply(conn, [{"title": title, "start": day, "end": None, "all_day": True, "garmin": True, "uid": f"{n}{uid}",
                                 "description": "", "location": ""} for n, (title, day) in enumerate(sessions)], {"garmin": True})
        conn.commit()


def test_it_is_there_at_once_with_its_exercises(atelier):
    (one,) = send(atelier, RENFO)
    assert (one["titre"], one["date"], one["sport"], one["origine"]) == ("Renfo #1", TOMORROW.isoformat(), "renfo", "atelier")
    assert one["sur_montre"] and one["statut"] == "a_venir" and one["renfo"]["circuits"] == [{"tours": 4, "repos_s": 60, "cote_s": 10}]
    assert [e["nom"] for e in one["renfo"]["exercices"]] == ["Squat", "Planche"] and one["renfo"]["exercices"][0]["anim"]
    # aujourd'hui, elle est aussi sur l'Accueil
    send(atelier, RENFO, TODAY)
    planned = atelier.get("/api/jour").json()["prevues"]
    assert [p["titre"] for p in planned] == ["Renfo #1"] and planned[0]["renfo"]["exercices"][1]["reps"] == "30 s"


def test_it_can_be_taken_back_to_the_atelier(atelier):
    """Le bouton « Éditer dans l'Atelier » rouvre la même séance : son identifiant suit, même si elle n'est pas gardée."""
    (one,) = send(atelier, RENFO)
    assert one["renfo"]["id"] == "routine-1"
    renamed = {**RENFO, "titre": "Renfo du mardi"}                     # reprise, renommée, renvoyée : elle prend sa place
    (one,) = send(atelier, renamed)
    assert (one["titre"], one["renfo"]["id"]) == ("Renfo du mardi", "routine-1")
    assert calendrier._atelier_key("atelier:renfo du mardi:2027-01-02") is None      # sans identifiant : c'est le nom


def test_a_run_too(atelier):
    (one,) = send(atelier, RUN)
    assert one["origine"] == "atelier" and one["blocs"][0]["pct_vma"] == 88 and "renfo" not in one and not one.get("esquisse_approchee")


def test_garmin_gives_it_back_and_it_stays_one(atelier):
    send(atelier, RENFO)
    garmin_gives(("Foulée Coach - Renfo #1", TOMORROW), ("21KM-S9-2-Endurance", TOMORROW))
    found = shown(atelier)
    assert sorted(p["titre"] for p in found) == ["21KM-S9-2-Endurance", "Renfo #1"]
    mine = next(p for p in found if p["titre"] == "Renfo #1")
    assert mine["renfo"]["exercices"] and not mine.get("retirable")               # c'est dans Garmin qu'elle se supprime…
    garmin_gives(("21KM-S9-2-Endurance", TOMORROW))
    assert [p["titre"] for p in shown(atelier)] == ["21KM-S9-2-Endurance"]         # … et elle part d'ici aussi


def test_it_waits_for_garmin_to_publish(atelier):
    """Garmin lu avant d'avoir publié la séance : elle ne disparaît pas."""
    send(atelier, RENFO)
    garmin_gives(("21KM-S9-2-Endurance", TOMORROW))
    mine = next(p for p in shown(atelier) if p["titre"] == "Renfo #1")
    assert mine["retirable"]                                                       # supprimée avant d'être revenue : elle se retire ici
    assert atelier.delete(f"/api/calendrier/evenements/{mine['id']}").status_code == 200
    assert [p["titre"] for p in shown(atelier)] == ["21KM-S9-2-Endurance"]


def test_sent_again_it_replaces_itself(atelier):
    """Corrigée, même renommée, et renvoyée le même jour : une seule, la dernière. Un autre jour, elle s'y ajoute."""
    send(atelier, RENFO)
    garmin_gives(("Foulée Coach - Renfo #1", TOMORROW))
    (one,) = send(atelier, {**RENFO, "titre": "Renfo jambes", "exercices": RENFO["exercices"][:1]})
    assert one["titre"] == "Renfo jambes" and len(one["renfo"]["exercices"]) == 1
    assert len(send(atelier, RENFO, TOMORROW + timedelta(days=2))) == 2


def test_done_it_is_ticked_and_kept(atelier):
    """Faite, elle répond à la séance de la montre ; Garmin peut ne plus la rendre, elle reste."""
    send(atelier, RENFO, TODAY)
    garmin_gives(("Foulée Coach - Renfo #1", TODAY))
    with db.session() as conn:
        conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, name, duration_s) VALUES "
                     "('garmin:1', 'garmin', '1', ?, ?, 'renfo', 'Force', 1800)", (TODAY.isoformat(), f"{TODAY.isoformat()} 13:00:00"))
        conn.commit()
    garmin_gives()
    (one,) = shown(atelier)
    assert (one["statut"], one["seance_id"], one["titre"]) == ("fait", "garmin:1", "Renfo #1")


def test_sent_before_it_was_remembered(atelier):
    """Déjà chez Garmin avant cette version : son contenu vient de la séance gardée dans l'Atelier sous ce nom."""
    atelier.put("/api/renfo/seances", json={"seances": [RENFO]})
    garmin_gives(("Foulée Coach - Renfo #1", TOMORROW))
    (one,) = shown(atelier)
    assert one["origine"] == "garmin" and one["sport"] == "renfo" and len(one["renfo"]["exercices"]) == 2


def test_nothing_is_placed_when_it_did_not_leave(atelier, monkeypatch):
    """Montre à relier d'abord, ou COROS, qui l'écrit elle-même : rien de posé d'avance."""
    monkeypatch.setattr(coach, "garmin_personal", lambda conn, item: {"a_relier": True, "adresse": "https://exemple.test"})
    assert send(atelier, RENFO) == []
    monkeypatch.setattr(coach, "garmin_personal", lambda conn, item: {"envoi": {"date": item["date"], "marque": "coros"}})
    assert send(atelier, RUN) == []
