"""Les séries de renfo lues dans le fichier de la montre, et le résumé à coller dans Strava."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from garmin_fit_sdk import Encoder
from garmin_fit_sdk.profile import Profile

from foulee import analysis, appariement, db, garmin_training, renfo, renfo_catalogue, renfo_series, web, workout_fit
from foulee.garmin import officiel

MESG = Profile["mesg_num"]
START = datetime(2026, 12, 23, 17, 54, 24, tzinfo=timezone.utc)
SQUAT, BIRD = ("squat", "barbell_back_squat"), ("hip_stability", "dead_bug")


def fit_file(steps: list[dict], sets: list[dict]) -> bytes:
    """Une séance de renfo telle que la montre l'enregistre."""
    out = Encoder()
    out.write_mesg({"mesg_num": MESG["FILE_ID"], "type": "activity", "manufacturer": "garmin", "product": 1,
                    "serial_number": 1, "time_created": START})
    for i, s in enumerate(steps):
        out.write_mesg({"mesg_num": MESG["WORKOUT_STEP"], "message_index": i, "target_type": "open", **s})
    when = START
    for i, s in enumerate(sets):
        out.write_mesg({"mesg_num": MESG["SET"], "message_index": i, "timestamp": when, "start_time": when, **s})
        when += timedelta(seconds=s["duration"])
    for k in range(0, 60, 10):
        out.write_mesg({"mesg_num": MESG["RECORD"], "timestamp": START + timedelta(seconds=k), "heart_rate": 90 + k})
    out.write_mesg({"mesg_num": MESG["SESSION"], "timestamp": when, "start_time": START, "sport": "training",
                    "sub_sport": "strength_training", "total_timer_time": 3081.0, "total_elapsed_time": 3081.0})
    return out.close()


def one_set(exercise, seconds: float, step: int | None = None, reps: int | None = None, kg: float = 0.0,
            kind: str = "active") -> dict:
    category, number = renfo_catalogue.fit_ids("/".join(exercise)) if exercise else (None, None)
    return {"set_type": kind, "duration": float(seconds), "weight": kg,
            **({"category": [category], "category_subtype": [number]} if exercise else {}),
            **({"repetitions": reps} if reps is not None else {}), **({"wkt_step_index": step} if step is not None else {})}


# la séance du 23 décembre : la récup envoyée en « RECOVERY », que la montre a comptée comme une série
STEPS = [{"intensity": "interval", "duration_type": "reps", "duration_value": 10, "notes": "Squat arrière"},
         {"intensity": "recovery", "duration_type": "time", "duration_value": 60000, "notes": "Récup"},
         {"intensity": "interval", "duration_type": "time", "duration_value": 30000, "notes": "Dead bug · côté gauche"},
         {"intensity": "interval", "duration_type": "time", "duration_value": 30000, "notes": "Dead bug · côté droit"},
         {"intensity": "interval", "duration_type": "open", "duration_value": 0, "notes": "Marche du canard · lentement"}]
SETS = [one_set(SQUAT, 35, 0, 10, 68.0), one_set(None, 60, 1, 8), one_set(SQUAT, 36, 0, 10, 67.5), one_set(None, 62, 1, 7),
        one_set(BIRD, 30, 2, 4), one_set(BIRD, 30, 3, 5), one_set(None, 20, 4, 12), one_set(None, 45, None, None, 0.0, "rest")]
RECORD = {"summaryId": "77", "activityId": 77, "activityName": "Foulée Coach - Ma routine #1", "durationInSeconds": 3081,
          "startTimeInSeconds": int(START.timestamp()), "startTimeOffsetInSeconds": 3600,
          "activityType": "STRENGTH_TRAINING", "deviceName": "forerunner970"}


def test_sets_come_from_the_watch_file():
    """L'API officielle ne donne pas les exercices : la vue Séance d'un membre restait vide."""
    with db.session() as conn:
        officiel.import_records(conn, "activities", [RECORD])
        assert officiel.store_fit(conn, "77", fit_file(STEPS, SETS)) == "ok"
        sets = renfo_series.stored(conn, "garmin:77")
        assert [(s["category"], s["name"], s["detail"], s["reps"], s["kg"], s["rest_s"]) for s in sets] == [
            (*SQUAT, None, 10, 68.0, 60.0), (*SQUAT, None, 10, 67.5, 62.0), (*BIRD, "côté gauche", 0, 0.0, 0.0),
            (*BIRD, "côté droit", 0, 0.0, 0.0), ("texte", "Marche du canard", None, 12, 0.0, 45.0)]
        data = analysis.activity_detail(conn, "garmin:77", db.get_settings(conn))
        assert (data["renfo"]["series"], data["renfo"]["repetitions"], data["renfo"]["tonnage_kg"]) == (5, 32, 1355.0)
        assert data["extra"]["sets"] == 5
        squat, bug = renfo.exercise_name(*SQUAT), renfo.exercise_name(*BIRD)
        assert data["renfo"]["resume"]["compact"] == (
            "Renfo · 51 min · 5 séries · 32 répétitions · 1 355 kg soulevés\n\n"
            f"-{squat} : 2 séries, récup 1 min - 1x(10 × 68 kg), 1x(10 × 67,5 kg)\n-{bug} : 2 séries - 2x(30 s)\n"
            "-Marche du canard : 1 série, récup 45 s - 1x(12 répétitions)")
        assert data["renfo"]["resume"]["detaille"] == (
            "Renfo · 51 min · 5 séries · 32 répétitions · 1 355 kg soulevés\n\n"
            f"{squat} : 2 séries, récup 1 min\n1. 10 × 68 kg\n2. 10 × 67,5 kg\n\n"
            f"{bug} : 2 séries\n1. 30 s (côté gauche)\n2. 30 s (côté droit)\n\n"
            "Marche du canard : 1 série, récup 45 s\n1. 12 répétitions")
        shown = {x["cle"]: x["affiche"] for g in data["renfo"]["mesures"] for x in g["lignes"]}
        assert shown["effort"] == "3 min (5 %)" and shown["serie"] == "30 s" and shown["recup"] == "1 min"
        assert shown["densite"] == "26 kg" and shown["charge"] == "67,8 kg" and shown["lourde"] == "10 × 68 kg"
        assert shown["force:squat/barbell_back_squat"] == "≈ 91 kg"
        assert "fc_serie" not in shown  # les séries ne couvrent pas la séance : on ne devine pas leur heure
        # renommée dans Garmin Connect : le nouvel envoi, presque vide, n'efface rien
        officiel.import_records(conn, "manuallyUpdatedActivities",
                                [{**RECORD, "activityName": "Renfo du soir", "deviceName": "unknown", "manual": True}])
        data = analysis.activity_detail(conn, "garmin:77", db.get_settings(conn))
        assert data["name"] == "Renfo du soir" and data["appareil"] == "forerunner970"
        assert "manuelle" not in data["extra"] and data["extra"]["sets"] == 5 and data["renfo"]["series"] == 5


def test_heart_rate_and_body_measures():
    sets = [{"category": "squat", "name": "squat", "detail": None, "reps": 10, "duration_s": 30.0, "kg": 0.0, "rest_s": 60.0,
             "pauses": 0} for _ in range(4)]
    beats = [110 - max(0, t % 90 - 30) // 2 if t % 90 >= 30 else 95 + t % 90 // 2 for t in range(361)]
    extra = {"bb_impact": -2.0, "sweat": 442.0, "im_mod": 19.0, "im_vig": 1.0, "steps": 1174.0, "temp_min": 28.0, "temp_max": 30.0}
    with db.session() as conn:
        officiel.import_records(conn, "activities", [{**RECORD, "durationInSeconds": 360, "activeKilocalories": 185}])
        renfo_series.store(conn, "garmin:77", sets)
        row = conn.execute("SELECT * FROM activities WHERE id = 'garmin:77'").fetchone()
        shown = {x["cle"]: x["affiche"] for g in renfo_series.measures(conn, row, extra, {"t": list(range(361)), "hr": beats})
                 for x in g["lignes"]}
    assert shown["fc_serie"] == "110 bpm" and shown["fc_recup"] == "−29 bpm"
    assert (shown["bb_impact"], shown["calories"], shown["sweat"], shown["intensite"], shown["steps"], shown["temp"]) == (
        "−2", "185 kcal", "0,44 l", "21 min", "1\u202f174", "28 à 30 °C")
    assert "charge" not in shown and not any(k.startswith("force") for k in shown)  # poids du corps


def test_a_file_already_there_is_read_once():
    with db.session() as conn:
        officiel.import_records(conn, "activities", [RECORD, {**RECORD, "summaryId": "78", "activityId": 78}])
        officiel.store_fit(conn, "77", fit_file(STEPS, SETS))
        officiel.store_fit(conn, "78", fit_file([], []))
        for table in ("exercise_sets", "exercises"):
            conn.execute(f"DELETE FROM {table}")
        assert renfo_series.backfill(conn, "garmin:77") == 1 and len(renfo_series.stored(conn, "garmin:77")) == 5
        assert renfo_series.backfill(conn) == 0
        assert json.loads(db.get_meta(conn, renfo_series.SEEN_KEY)) == ["garmin:78"]


def test_the_summary_of_garmin_connect_keeps_the_last_word():
    """Avec la clé personnelle : le résumé (et ses corrections) compte, sans les récups prises pour des séries."""
    def summary(*items):
        return {"summarizedExerciseSets": [{"category": c, "subCategory": n, "sets": s, "reps": r, "duration": 1000 * d,
                                            "maxWeight": 1000 * kg, "volume": 1000 * kg * r} for c, n, s, r, d, kg in items]}

    with db.session() as conn:
        officiel.import_records(conn, "activities", [RECORD])
        officiel.store_fit(conn, "77", fit_file(STEPS[:2], SETS[:4]))
        renfo.store_exercises(conn, "garmin:77", summary(("SQUAT", "BARBELL_BACK_SQUAT", 2, 20, 71, 68), ("UNKNOWN", None, 2, 15, 122, 0)))
        got = renfo.session(conn, "garmin:77")
        assert [(e["nom_garmin"], e["series"]) for e in got["exercices"]] == [("barbell_back_squat", 2)]
        assert "1. 10 × 68 kg" in got["resume"]["detaille"]
        # corrigé dans l'appli : le détail du fichier n'est plus vrai, le résumé passe exercice par exercice
        renfo.store_exercises(conn, "garmin:77", summary(("SQUAT", "GOBLET_SQUAT", 2, 20, 71, 24)))
        fixed = renfo.session(conn, "garmin:77")["resume"]
        assert list(fixed) == ["compact"]  # les séries une à une ne sont plus connues
        assert fixed["compact"].endswith(f"-{renfo.exercise_name('squat', 'goblet_squat')} : 2 × 10 répétitions, 24 kg")


def test_exercises_guessed_during_the_breaks_are_not_done():
    """La vraie séance du 23 décembre : pendant chaque pause comptée comme une série, la montre devine un exercice, et
    le résumé de Garmin Connect le donne pour fait."""
    def summary(*items):
        return {"summarizedExerciseSets": [{"category": c, "subCategory": n, "sets": s, "reps": r, "duration": 60000 * s,
                                            "maxWeight": 1000 * kg, "volume": 1000 * kg * r} for c, n, s, r, kg in items]}

    polluted = summary(("LUNGE", None, 1, 8, 0), ("PULL_UP", None, 1, 7, 0), ("SQUAT", "BARBELL_BACK_SQUAT", 2, 20, 68))
    guessed = [SETS[0], one_set(("lunge", "lunge"), 60, 1, 8), SETS[2], one_set(("pull_up", "pull_up"), 60, 1, 7)]
    with db.session() as conn:
        officiel.import_records(conn, "activities", [RECORD])
        officiel.store_fit(conn, "77", fit_file(STEPS[:2], guessed))
        db.put_raw(conn, "garmin", "activity", "77", polluted)
        renfo.store_exercises(conn, "garmin:77", polluted)
        got = renfo.session(conn, "garmin:77")
        assert [(e["nom_garmin"], e["series"], e["repetitions"]) for e in got["exercices"]] == [("barbell_back_squat", 2, 20)]
        assert got["resume"]["detaille"].endswith("récup 1 min\n1. 10 × 68 kg\n2. 10 × 67,5 kg")
        # les pauses retirées à la main dans Garmin Connect, et l'exercice corrigé : le résumé reprend la main
        renfo.store_exercises(conn, "garmin:77", summary(("SQUAT", "GOBLET_SQUAT", 2, 20, 24)))
        assert [e["nom_garmin"] for e in renfo.session(conn, "garmin:77")["exercices"]] == ["goblet_squat"]
        # une base de la version d'avant, avec le mauvais résumé : la séance se corrige en s'ouvrant
        renfo.store_exercises(conn, "garmin:77", polluted)
        conn.execute("ALTER TABLE exercise_sets DROP COLUMN pauses")
        conn.execute("INSERT INTO exercises(activity_id, idx, category, sets) VALUES ('garmin:77', 9, 'lunge', 1)")
        db.set_meta(conn, "schema_version", "5")
    with TestClient(web.create_app(), base_url="http://127.0.0.1:8765") as http:
        data = http.get("/api/activities/garmin:77").json()
    assert [(e["nom_garmin"], e["series"]) for e in data["renfo"]["exercices"]] == [("barbell_back_squat", 2)]


def test_what_is_sent_to_the_watch():
    blocks = [{"genre": "corps", "nom": "Squat", "reps": 10, "repetitions": 3, "recup_min": 1, "garmin": "squat/squat"}]
    item = {"titre": "Ma routine #1", "sport": "renfo", "blocs": blocks}
    sent = garmin_training.build(item, None)
    assert sent["workoutName"] == "Foulée Coach - Ma routine #1"
    assert [s["intensity"] for s in sent["segments"][0]["steps"][0]["steps"]] == ["INTERVAL", "REST"]
    circuit = garmin_training.build({**item, "circuit": {"tours": 2, "repos_min": 2}}, None)
    assert circuit["segments"][0]["steps"][0]["steps"][-1]["intensity"] == "REST"
    # en course, on récupère en trottant
    run = garmin_training.build({"titre": "Foulée Coach - Seuil", "sport": "course",
                                 "blocs": [{"genre": "corps", "duree_min": 10, "repetitions": 3, "recup_min": 2}]}, 15)
    assert run["workoutName"] == "Foulée Coach - Seuil" and run["segments"][0]["steps"][0]["steps"][1]["intensity"] == "RECOVERY"
    messages = workout_fit.decode(workout_fit.build(item, None))
    assert messages["workout_mesgs"][0]["wkt_name"] == "Foulée Coach - Ma routine #1"
    assert messages["workout_step_mesgs"][1]["intensity"] == "rest"
    # revenue par le calendrier Garmin, c'est toujours la même séance
    assert appariement.same_session("Ma routine #1", "2026-12-23", "Foulée Coach - Ma routine #1", "2026-12-23")
    long = "Renforcement complet du bas du corps avec haltères et élastique"
    assert appariement.same_session(long, "2026-12-23", workout_fit.branded(long, 50), "2026-12-23")
    assert not appariement.same_session("Ma routine #1", "2026-12-23", "Foulée Coach - Ma routine #2", "2026-12-23")
