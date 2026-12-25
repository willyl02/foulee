"""Le suivi du renfo dans l'Atelier : la dernière fois et la progression, la récupération des muscles, et les
exercices à éviter ou à remplacer."""

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from foulee import db, renfo, renfo_catalogue as rc, renfo_suivi
from foulee.web import create_app

NOW = datetime(2026, 12, 12, 18, 0)


def _renfo(conn, ident, when, exercises):
    """Une séance de renfo faite : exercises = [(catégorie, nom, séries, répétitions totales, durée, charge max)]."""
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, duration_s) "
                 "VALUES (?, 'garmin', ?, ?, ?, 'renfo', 'Renfo', 1800)",
                 (ident, ident, when.strftime("%Y-%m-%d %H:%M:%S"), when.date().isoformat()))
    for i, (category, name, sets, reps, seconds, kg) in enumerate(exercises):
        conn.execute("INSERT INTO exercises(activity_id, idx, category, name, sets, reps, duration_s, max_kg, volume_kg) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)", (ident, i, category, name, sets, reps, seconds, kg))


def _run(conn, ident, when, km, hard=False):
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, distance_m, duration_s, "
                 "te_aerobic, te_anaerobic) VALUES (?, 'garmin', ?, ?, ?, 'course', 'Course', ?, ?, ?, ?)",
                 (ident, ident, when.strftime("%Y-%m-%d %H:%M:%S"), when.date().isoformat(), km * 1000, km * 300,
                  4.2 if hard else 2.5, 3.0 if hard else 0.5))


def test_progression_double_progression():
    goblet = {"nom": "Squat goblet", "garmin": "squat/goblet_squat", "series": 3, "reps": "8 à 12"}
    top = [{"date": "2026-12-08", "series": 3, "reps": 12, "duree_s": None, "charge_kg": 12.0}]
    advice = renfo_suivi.advise(goblet, top)
    assert advice["conseil"]["charge_kg"] == 14 and advice["conseil"]["reps"] == "8"  # un cran, et on repart du bas
    middle = renfo_suivi.advise(goblet, [{**top[0], "reps": 10}])
    assert middle["conseil"]["charge_kg"] == 12 and "11 répétitions" in middle["conseil"]["texte"]
    # plus de répétitions que prévu, mais moins de séries : jamais « vise 16, jusqu'à 12 »
    short = renfo_suivi.advise({**goblet, "series": 5, "reps": "12"}, [{**top[0], "reps": 15}])
    assert "tiens 5 séries de 12" in short["conseil"]["texte"] and "vise" not in short["conseil"]["texte"]
    low = renfo_suivi.advise(goblet, [{**top[0], "reps": 6}])
    assert "garde 12 kg" in low["conseil"]["texte"]
    plank = renfo_suivi.advise({"nom": "Planche", "series": 3, "reps": "30 s"},
                               [{"date": "2026-12-08", "series": 3, "reps": None, "duree_s": 30, "charge_kg": None}])
    assert plank["conseil"]["reps"] == "35 s"
    pushups = renfo_suivi.advise({"nom": "Pompes", "garmin": "push_up/push_up", "series": 3, "reps": "10"},
                                 [{"date": "2026-12-08", "series": 3, "reps": 10, "duree_s": None, "charge_kg": None}])
    assert pushups["conseil"]["reps"] == "12" and pushups["conseil"]["variante"]["nom"]  # une variante plus dure
    assert renfo_suivi.advise(goblet, []) is None


def test_history_from_the_watch_matches_the_catalogue():
    with db.session() as conn:
        _renfo(conn, "garmin:1", NOW - timedelta(days=10), [("squat", "weighted_goblet_squat", 3, 30, 90, 10.0)])
        _renfo(conn, "garmin:2", NOW - timedelta(days=3), [("squat", "goblet_squat", 3, 36, 100, 12.0),
                                                           ("plank", "plank", 3, 3, 120, None)])
        res = renfo_suivi.progression(conn, {"exercices": [
            {"nom": "Squat goblet", "garmin": "squat/goblet_squat", "series": 3, "reps": "8 à 12"},
            {"nom": "Planche", "series": 3, "reps": "30 s"},
            {"nom": "Jamais fait", "series": 3, "reps": "10"}]})
    goblet, plank, never = res
    assert goblet["fois"] == 2 and goblet["derniere"]["charge_kg"] == 12 and goblet["meilleure_charge"] == 12
    assert goblet["conseil"]["charge_kg"] == 14  # 3 × 12 à 12 kg : en haut de la fourchette
    assert plank["derniere"]["duree_s"] == 40 and never is None


def test_recovery_and_key_run_alert():
    with db.session() as conn:
        _renfo(conn, "garmin:1", NOW - timedelta(hours=20), [("squat", "goblet_squat", 4, 40, 120, 12.0),
                                                             ("lunge", "dumbbell_reverse_lunge", 4, 40, 120, 8.0)])
        _renfo(conn, "garmin:2", NOW - timedelta(days=6), [("row", "dumbbell_row", 4, 40, 120, 12.0)])  # trop vieux
        _run(conn, "garmin:3", NOW - timedelta(hours=30), 12, hard=True)
        conn.execute("INSERT INTO calendar_events(date, all_day, title, kind, sport, uid, fetched_at) "
                     "VALUES (?, 1, 'Fractionné 10 × 400 m', 'seance', 'course', 'x', ?)",
                     ((NOW.date() + timedelta(days=1)).isoformat(), NOW.isoformat()))
        legs = {"exercices": [{"nom": "Squat goblet", "garmin": "squat/goblet_squat", "series": 4, "reps": "10"},
                              {"nom": "Fente arrière", "series": 4, "reps": "10 par jambe"}]}
        rec = renfo_suivi.recovery(conn, NOW.date(), now=NOW, session=legs)
        upper = renfo_suivi.recovery(conn, NOW.date(), now=NOW, session={"exercices": [
            {"nom": "Pompes", "series": 3, "reps": "10"}]})
        later = renfo_suivi.recovery(conn, NOW.date() + timedelta(days=4), now=NOW)
    muscles = {m["cle"]: m for m in rec["muscles"]}
    assert muscles["quadriceps"]["etat"] == "fatigue" and muscles["quadriceps"]["pret_dans_h"]
    assert "dorsaux" not in muscles  # la séance d'il y a 6 jours est récupérée
    assert muscles["mollets"]["reste"] > 0  # la course compte sur les jambes
    assert rec["course_km"] == 12 and rec["cle"]["jours"] == 1 and "Fractionné" in rec["alerte"]
    assert upper["alerte"] is None  # le haut du corps la veille d'un fractionné : rien à redire
    assert later["muscles"] == []


def test_avoid_and_exclude_and_replace():
    conf = {"renfo": {"materiel": [], "eviter": ["sol", "genoux"], "exclus": ["Step-up"]}}
    session = rc.suggest("coureur", 30, conf, seed=2)
    for e in session["exercices"]:
        entry = rc.by_name(e["nom"])
        assert not {"sol", "genoux"} & set(entry["eviter"]) and e["nom"] != "Step-up"
    alternatives = rc.alternatives("Squat", "squat/squat", conf)
    assert alternatives and all(rc.allowed(a, renfo.settings_of(conf)) and rc.fits(a, []) for a in alternatives)
    assert all(a["famille"] == "genou" for a in alternatives)
    assert rc.by_name("Pont fessier")["eviter"] == ["sol"] and rc.by_name("Fente arrière")["eviter"] == ["genoux"]
    with pytest.raises(ValueError):
        renfo.clean_settings({"eviter": ["tout"]})
    assert renfo.clean_settings({"exclus": ["  Step-up ", "Step-up", ""]})["exclus"] == ["Step-up"]


def test_api_bilan_has_history_and_recovery():
    client = TestClient(create_app())
    headers = {"X-Foulee": "1"}
    session = {"titre": "Test", "exercices": [{"nom": "Squat goblet", "garmin": "squat/goblet_squat", "series": 3,
                                               "reps": "12"}]}
    res = client.post("/api/atelier/renfo/bilan", headers=headers,
                      json={"seance": session, "date": date.today().isoformat()}).json()
    assert res["historique"] == [None] and res["recuperation"]["muscles"] == [] and res["muscles"]
    alt = client.post("/api/renfo/remplacer", headers=headers, json={"nom": "Squat goblet",
                                                                     "garmin": "squat/goblet_squat"}).json()
    assert alt["exercices"] and all(a["famille"] == "genou" for a in alt["exercices"])


def test_favorites_are_kept_in_the_renfo_settings():
    from foulee import renfo

    out = renfo.clean_settings({"favoris": ["squat/goblet_squat", " Fente  arrière ", "squat/goblet_squat", ""]})
    assert out["favoris"] == ["squat/goblet_squat", "Fente arrière"]
    assert renfo.clean_settings({})["favoris"] == []
    with pytest.raises(ValueError):
        renfo.clean_settings({"favoris": "squat"})


def test_records_are_spotted():
    """Le trophée : la dernière fois bat toutes celles d'avant (charge, répétitions à la même charge, durée)."""
    before = [{"date": "2026-11-01", "series": 3, "reps": 10, "duree_s": None, "charge_kg": 20.0}]
    up = {"date": "2026-12-01", "series": 3, "reps": 8, "duree_s": None, "charge_kg": 22.5}
    assert renfo_suivi.beaten(up, before) == {"type": "charge", "texte": "22,5 kg (avant : 20 kg)"}
    more = {**before[0], "date": "2026-12-01", "reps": 12}
    assert renfo_suivi.beaten(more, before)["type"] == "reps"
    assert renfo_suivi.beaten({**before[0], "reps": 9}, before) is None
    assert renfo_suivi.beaten(up, []) is None  # la première fois n'est pas un record
    plank = [{"date": "2026-11-01", "series": 3, "reps": None, "duree_s": 30, "charge_kg": None}]
    assert renfo_suivi.beaten({**plank[0], "duree_s": 40}, plank)["texte"] == "40 s (avant : 30 s)"
    pushups = [{"date": "2026-11-01", "series": 3, "reps": 10, "duree_s": None, "charge_kg": None}]
    assert renfo_suivi.beaten({**pushups[0], "reps": 13}, pushups)["type"] == "reps"
    advice = renfo_suivi.advise({"nom": "Squat goblet", "series": 3, "reps": "8 à 12"}, [up, *before])
    assert advice["record"]["type"] == "charge"


def test_week_streak_and_records():
    today = date(2026, 12, 10)  # un jeudi
    monday = date(2026, 12, 7)
    with db.session() as conn:
        # trois semaines d'affilée (dont celle-ci), un trou avant
        _renfo(conn, "garmin:w0", datetime(2026, 11, 9, 18), [("squat", "goblet_squat", 3, 30, 90, 10.0)])
        _renfo(conn, "garmin:w1", datetime(2026, 11, 24, 18), [("squat", "goblet_squat", 3, 30, 90, 12.0)])
        _renfo(conn, "garmin:w2", datetime(2026, 12, 2, 18), [("squat", "goblet_squat", 3, 30, 90, 12.0)])
        _renfo(conn, "garmin:w3", datetime(2026, 12, 8, 18), [("squat", "goblet_squat", 3, 30, 90, 14.0),
                                                               ("plank", "plank", 3, 3, 120, None)])
        out = renfo_suivi.week(conn, today)
        assert out["debut"] == monday.isoformat() and out["affilee"] == 3 and out["cette_semaine"]
        assert len(out["seances"]) == 1 and out["series"] == 6 and out["objectif"] == 2
        assert {m["cle"] for m in out["muscles"]} >= {"quadriceps", "fessiers", "abdos"}
        assert [r["nom"] for r in out["records"]] == ["Squat goblet"] and out["records"][0]["date"] == "2026-12-08"
        # le lundi suivant, pas encore de séance : la série tient (3 semaines), elle attend celle-ci
        later = renfo_suivi.week(conn, date(2026, 12, 14))
        assert later["affilee"] == 3 and not later["cette_semaine"] and later["series"] == 0
        # une semaine sans renfo : la série retombe à zéro
        assert renfo_suivi.week(conn, date(2026, 12, 22))["affilee"] == 0
