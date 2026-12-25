"""Un parcours à une date : dans le calendrier de Foulée, seul ou attaché à la séance prévue ce jour-là ; et sur la
montre, par l'appli Garmin du club (un faux Garmin)."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from test_relais_garmin import accept, fake, join, relay, token  # noqa: F401 — le faux Garmin et le relais de test

from foulee import calendrier, coach, db
from foulee.garmin import seances
from foulee.parcours import mes_parcours, page
from foulee.parcours.moteur import ParcoursError


TODAY = date(2026, 12, 24)
DAY = TODAY + timedelta(days=3)
POINTS = [[49.0 + i * 0.001, 3.0, 100.0 + i] for i in range(40)]


@pytest.fixture()
def conn(isolated):
    with db.session() as c:
        yield c


def keep(conn, name="Tour du bois", sol="c"):
    return mes_parcours.save(conn, {"nom": name, "points": POINTS, "sol": sol * 39})


def event(title, day, uid):
    return {"title": title, "start": day, "end": day + timedelta(days=1), "all_day": True, "description": "", "location": "",
            "uid": uid}


def planned(conn, day=DAY):
    return calendrier.plan(conn, day, day, TODAY)


def test_an_outing_of_its_own(conn):
    kept = keep(conn)
    item = mes_parcours.plan(conn, kept["id"], DAY.isoformat(), today=TODAY)
    assert item["date_prevue"] == DAY.isoformat()
    (row,) = planned(conn)
    assert row["titre"] == "Tour du bois" and row["sport"] == "trail" and row["statut"] == "a_venir"
    assert row["parcours"] == {"id": kept["id"], "nom": "Tour du bois"} and "4,3 km" in row["description"]
    # changer de date la déplace ; la renommer la renomme ; supprimer le parcours l'enlève
    mes_parcours.plan(conn, kept["id"], (DAY + timedelta(days=1)).isoformat(), today=TODAY)
    assert planned(conn) == [] and len(planned(conn, DAY + timedelta(days=1))) == 1
    mes_parcours.save(conn, {"id": kept["id"], "nom": "Le bois"})
    assert planned(conn, DAY + timedelta(days=1))[0]["titre"] == "Le bois"
    mes_parcours.delete(conn, kept["id"])
    assert planned(conn, DAY + timedelta(days=1)) == []


def test_it_survives_a_new_reading_of_the_calendar(conn):
    kept = keep(conn, sol="r")
    mes_parcours.plan(conn, kept["id"], DAY.isoformat(), today=TODAY)
    for _ in range(2):
        calendrier.store(conn, [event("Footing 1h", DAY - timedelta(days=1), "x1")], TODAY)
    rows = planned(conn)
    assert [r["titre"] for r in rows] == ["Tour du bois"] and rows[0]["sport"] == "course"


def test_attached_to_the_session_of_the_day(conn):
    calendrier.store(conn, [event("Footing 1h", DAY, "x1")], TODAY)
    (session,) = mes_parcours.sessions(conn, DAY.isoformat())
    kept = keep(conn)
    mes_parcours.plan(conn, kept["id"], DAY.isoformat(), session["cle"], today=TODAY)
    calendrier.store(conn, [event("Footing 1h", DAY, "x1")], TODAY)             # relu : l'événement a changé de numéro
    (row,) = planned(conn)                                                      # la séance seule, avec le parcours en plus
    assert row["titre"] == "Footing 1h" and row["parcours"]["id"] == kept["id"]
    mes_parcours.unplan(conn, kept["id"])
    assert "parcours" not in planned(conn)[0] and mes_parcours.get(conn, kept["id"])["date_prevue"] is None


def test_it_follows_a_session_the_coach_moves(conn):
    item = {"id": 7, "titre": "Footing", "sport": "course", "blocs": [], "date": DAY.isoformat()}
    coach.store_proposals(conn, [item])
    (session,) = mes_parcours.sessions(conn, DAY.isoformat())
    kept = keep(conn)
    mes_parcours.plan(conn, kept["id"], DAY.isoformat(), session["cle"], today=TODAY)
    later = DAY + timedelta(days=2)
    coach.store_proposals(conn, [{**item, "date": later.isoformat()}])
    assert mes_parcours.get(conn, kept["id"])["date_prevue"] == later.isoformat()
    assert planned(conn) == [] and planned(conn, later)[0]["parcours"]["id"] == kept["id"]
    coach.store_proposals(conn, [])                                             # annulée : mon parcours, lui, ne bouge pas
    assert mes_parcours.get(conn, kept["id"])["date_prevue"] == later.isoformat()


def run_done(conn, day, name, minutes, moving=None, planned=None):
    if planned:                                      # la séance suivie sur la montre, gardée avec l'activité
        step = {"endCondition": {"conditionTypeKey": "time"}, "endConditionValue": planned * 60}
        seances.ensure_table(conn)
        conn.execute("INSERT INTO garmin_workouts VALUES (?, 'x', 200, ?)",
                     (seances.followed_key(f"garmin:{day}"), json.dumps({"workoutSegments": [{"workoutSteps": [step]}]})))
    conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, name, distance_m, duration_s, "
                 "moving_s) VALUES (?, 'garmin', ?, ?, ?, 'course', ?, 9000, ?, ?)",
                 (f"garmin:{day}", day, day, f"{day} 10:00:00", name, minutes * 60, (moving or minutes) * 60))


def test_a_title_gives_no_duration(conn):
    """Un calendrier Garmin ne publie que des titres. L'esquisse devinée du nom (50 min pour toute endurance) est un dessin,
    pas une durée : on dit qu'on ne sait pas, avec un repère vérifiable, la précédente du même nom."""
    run_done(conn, "2026-12-14", "Ville - 21KM-S7-5-Endurance Fondamentale", 43, planned=40)
    run_done(conn, "2026-12-20", "Ville - 21KM-S8-4-Endurance Fondamentale", 63, moving=35)
    calendrier.store(conn, [event("21KM-S8-5-Endurance Fondamentale", DAY, "a1"),
                            event("21KM-S8-7-Endurance fondamentale", DAY + timedelta(days=1), "a2"),
                            event("21KM-S8-9-Sortie Longue & Active", DAY + timedelta(days=2), "a3"),
                            event("Footing 1h", DAY + timedelta(days=3), "a4"),
                            event("Footing 10 km", DAY + timedelta(days=4), "a5")], TODAY)
    same_slot, same_name, unknown, known, measured = page.planned(conn, TODAY)
    assert [s["minutes"] for s in (same_slot, same_name, unknown)] == [None, None, None]
    assert same_slot["repere"] == {"minutes": 40, "date": "2026-12-14"}         # la 5e de la semaine 7, telle que prévue
    assert same_name["repere"] == {"minutes": 63, "date": "2026-12-20"}         # à défaut, la dernière (au chrono)
    assert unknown["repere"] is None
    assert known["minutes"] == 60 and known["repere"] is None
    assert measured["distance_m"] == 10_000 and measured["repere"] is None       # une distance reste une distance
    assert same_slot["cle"] == mes_parcours.sessions(conn, DAY.isoformat())[0]["cle"]


def test_my_own_outings_are_not_sessions(conn):
    mes_parcours.plan(conn, keep(conn)["id"], DAY.isoformat(), today=TODAY)
    assert page.planned(conn, TODAY) == []


def test_done_once_run(conn):
    kept = keep(conn)
    mes_parcours.plan(conn, kept["id"], TODAY.isoformat(), today=TODAY)
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, duration_s, moving_s) VALUES "
                 "('a', 'garmin', 'a', ?, ?, 'trail', 'Trail', 1800, 1800)", (f"{TODAY} 09:00:00", TODAY.isoformat()))
    assert planned(conn, TODAY)[0]["statut"] == "fait"


def test_wrong_dates_are_refused(conn):
    kept = keep(conn)
    for day in ("demain", (TODAY - timedelta(days=1)).isoformat(), (TODAY + timedelta(days=800)).isoformat()):
        with pytest.raises(ParcoursError):
            mes_parcours.plan(conn, kept["id"], day, today=TODAY)
    with pytest.raises(ParcoursError):                                          # la séance n'est plus dans le calendrier
        mes_parcours.plan(conn, kept["id"], DAY.isoformat(), "x-inconnue", today=TODAY)


def test_the_coach_does_not_get_it(conn):
    kept = keep(conn, name="Mon coin secret")
    mes_parcours.plan(conn, kept["id"], (date.today() + timedelta(days=2)).isoformat())
    assert "secret" not in str(coach.snapshot(conn, {k: True for k in coach.ACCORD_DEFAULT}))


# ------------------------------------------------------------------ sur la montre
PAYLOAD = {"cle": "p0123456789ab", "nom": "Tour du bois", "sport": "trail", "points": POINTS, "dplus": 39, "dmoins": 0}


@pytest.fixture()
def lucas(relay, fake):  # noqa: F811
    headers, _ = join(relay, token(relay, "sophie"), "lucas", "Lucas M.")
    fake.permissions = ["WORKOUT_IMPORT", "COURSE_IMPORT"]
    accept(relay, fake, relay.post("/api/v1/garmin/relier", headers=headers).json()["adresse"])
    return headers


def send(client, headers, **more):
    return client.post("/api/v1/garmin/parcours", headers=headers, json={**PAYLOAD, **more})


def test_sent_replaced_removed(relay, fake, lucas):  # noqa: F811
    res = send(relay, lucas)
    assert res.status_code == 200 and res.json()["envoi"]["envoye_le"]
    ((ident, course),) = fake.courses.items()
    assert course["courseName"] == "Tour du bois" and course["activityType"] == "TRAIL_RUNNING"
    assert course["coordinateSystem"] == "WGS84" and course["elevationGain"] == 39
    points = [(p["latitude"], p["longitude"]) for p in course["geoPoints"]]
    from foulee.parcours import geo
    assert max(geo.metres(a, b) for a, b in zip(points, points[1:])) <= 100      # ce que Garmin demande
    assert course["geoPoints"][0]["elevation"] == 100
    # renvoyé : le même parcours change sur la montre, il ne se dédouble pas
    send(relay, lucas, nom="Le bois", sport="course")
    assert list(fake.courses) == [ident] and fake.courses[ident]["courseName"] == "Le bois"
    assert fake.courses[ident]["activityType"] == "RUNNING"
    # effacé à la main dans Garmin Connect, puis renvoyé : il revient
    fake.courses.clear()
    send(relay, lucas)
    assert len(fake.courses) == 1
    assert relay.delete("/api/v1/garmin/parcours/p0123456789ab", headers=lucas).status_code == 200
    assert fake.courses == {}
    assert relay.delete("/api/v1/garmin/parcours/p0123456789ab", headers=lucas).status_code == 200


def test_another_garmin_account_gets_a_new_course(relay, fake, lucas):  # noqa: F811
    """Le numéro d'un parcours ne vaut que pour le compte Garmin où il a été envoyé."""
    send(relay, lucas)
    ((old, _),) = fake.courses.items()
    fake.user = "garmin-user-2"
    accept(relay, fake, relay.post("/api/v1/garmin/relier", headers=lucas).json()["adresse"])
    assert send(relay, lucas).status_code == 200
    assert len(fake.courses) == 2 and old in fake.courses                       # l'ancien compte garde le sien


def test_permission_missing_keeps_the_watch(relay, fake, lucas):  # noqa: F811
    fake.permissions = ["WORKOUT_IMPORT"]
    data = send(relay, lucas).json()
    assert data["a_relier"] and data["adresse"].startswith("https://") and "parcours" in data["raison"].lower()
    assert relay.get("/api/v1/garmin", headers=lucas).json()["relie"] is True and fake.courses == {}


def test_api_not_open_for_the_app(relay, fake, lucas):  # noqa: F811
    fake.courses_closed = True
    res = send(relay, lucas)
    assert res.status_code == 502 and "GPX" in res.json()["detail"]
    assert relay.get("/api/v1/garmin", headers=lucas).json()["relie"] is True


def test_wrong_courses_are_refused(relay, lucas):  # noqa: F811
    for wrong in ({"points": []}, {"points": "non"}, {"nom": ""}, {"cle": "../x"}):
        assert send(relay, lucas, **wrong).status_code == 400, wrong


def test_nothing_of_the_route_stays_on_the_relay(relay, lucas):  # noqa: F811
    from foulee.relais import store

    send(relay, lucas)
    with store.session() as conn:
        dump = "\n".join(conn.iterdump())
    assert "Tour du bois" not in dump and "49.001" not in dump
