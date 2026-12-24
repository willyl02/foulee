"""0.8.3 : les séances prévues du calendrier Garmin lues chez Garmin, pour les dessiner telles qu'elles sont
(demande de William : « Endurance de Force : Avis de tempête », 7 × 30 s rapides et 3 min de récup)."""

import datetime as dt
import json

from foulee import calendrier, db
from foulee.garmin import seances
from foulee.garmin.client import GarminError

TODAY = dt.date.today()


def day(offset: int) -> dt.date:
    return TODAY + dt.timedelta(days=offset)


def step(order, kind, cond, value, target="no.target", low=None, high=None, zone=None):
    return {"type": "ExecutableStepDTO", "stepOrder": order, "stepType": {"stepTypeKey": kind},
            "endCondition": {"conditionTypeKey": cond}, "endConditionValue": value,
            "targetType": {"workoutTargetTypeKey": target}, "targetValueOne": low, "targetValueTwo": high,
            "zoneNumber": zone}


def kmh(v):  # km/h → m/s
    return v / 3.6


TEMPETE = {  # comme la renvoie Garmin Connect (allégée)
    "workoutId": 1763763857, "workoutName": "21KM-S3-6-Endurance de Force : « Avis de tempête »",
    "sportType": {"sportTypeKey": "running"},
    "workoutSegments": [{"segmentOrder": 1, "workoutSteps": [
        step(1, "warmup", "time", 1200, "pace.zone", kmh(10.5), kmh(11.7)),
        {"type": "RepeatGroupDTO", "stepOrder": 2, "stepType": {"stepTypeKey": "repeat"}, "numberOfIterations": 7,
         "endCondition": {"conditionTypeKey": "iterations"}, "endConditionValue": 7, "workoutSteps": [
             step(3, "interval", "time", 30, "pace.zone", kmh(17.5), kmh(18.5)),
             step(4, "recovery", "time", 180)]},
        step(5, "cooldown", "time", 600, "heart.rate.zone", zone=1),
    ]}]}
SQUATS = {"workoutId": 1762623899, "sportType": {"sportTypeKey": "strength_training"},
          "workoutSegments": [{"segmentOrder": 1, "workoutSteps": [step(1, "interval", "reps", 10)]}]}


def test_a_garmin_workout_becomes_the_blocks_of_the_sketch():
    blocks = seances.blocks_of(TEMPETE, vma=16)
    assert blocks == [
        {"genre": "echauffement", "duree_min": 20.0, "pct_vma": 69},
        {"genre": "corps", "duree_min": 0.5, "pct_vma": 112, "repetitions": 7, "recup_min": 3.0},
        {"genre": "calme", "duree_min": 10.0, "zone_fc": 1},
    ]
    assert seances.sport_of(TEMPETE) == "course" and seances.sport_of(SQUATS) == "renfo"
    assert seances.workout_id("20261120T223509Z-1763763857@172.23.128.1") == "1763763857"
    assert seances.workout_id("coach:3") is None and seances.workout_id(None) is None
    # sans VMA : la durée reste, l'intensité vient du genre ; une distance, un « jusqu'au bouton Lap »
    track = {"workoutSegments": [{"workoutSteps": [step(1, "interval", "distance", 400), step(2, "interval", "lap.button", None)]}]}
    assert seances.blocks_of(track, None) == [{"genre": "corps", "distance_m": 400}, {"genre": "corps", "libre": True}]
    assert seances.blocks_of(None, 16) == [] and seances.blocks_of({"workoutSegments": "x"}, 16) == []


class FakeSession:
    """answers : {("planifiée"|"séance"|"activité", numéro): réponse ou exception}."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def call(self, method, arg):
        if method == "get":
            kind = "planifiée" if "/schedule/" in arg else "séance"
            key = (kind, arg.rsplit("/", 1)[1])
        else:
            assert method == "get_activity_workouts"
            key = ("activité", str(arg))
        self.asked.append(key)
        answer = self.answers.get(key)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _feed(squats_title="Séance S2 du mardi"):
    events = [(-1, "20261120T223509Z-1763763857@172.23.128.1", "21KM-S3-6-Endurance de Force : « Avis de tempête »"),
              (2, "20261121T122111Z-1762623899@172.23.128.1", squats_title)]
    return "\r\n".join(["BEGIN:VCALENDAR", "PRODID:-//Garmin Connect//ICalProvider 1.0//EN",
                        *[line for d, uid, title in events for line in
                          ("BEGIN:VEVENT", f"UID:{uid}", f"DTSTART;VALUE=DATE:{day(d):%Y%m%d}", f"SUMMARY:{title}", "END:VEVENT")],
                        "END:VCALENDAR"])


def test_a_timed_workout_has_an_exact_duration():
    """Boucles et récups comprises, la dernière aussi : 20 min, 7 × (30 s + 3 min), 10 min."""
    assert seances.seconds_of(TEMPETE) == 1200 + 7 * 210 + 600
    for unknown in (step(1, "warmup", "lap.button", None), step(1, "interval", "distance", 1000)):
        assert seances.seconds_of({"workoutSegments": [{"workoutSteps": [unknown, step(2, "cooldown", "time", 600)]}]}) is None
    assert seances.seconds_of(None) is None and seances.seconds_of({"workoutSegments": "x"}) is None


def test_the_sync_reads_them_once_and_the_calendar_draws_them():
    with db.session() as conn:
        db.set_setting(conn, "vma_kmh", 16)
        calendrier.store(conn, calendrier.parse(_feed(), day(-1)), today=day(-1))
        before = {p["titre"][:10]: p for p in calendrier.plan(conn, day(-3), day(3))}
        assert before["21KM-S3-6-"]["esquisse_approchee"] is True  # deviné du nom
        assert before["Séance S2 "]["sport"] != "renfo"             # rien dans le nom pour le dire
        # le numéro de l'UID est celui de la séance planifiée : Garmin rend la planification et sa séance
        session = FakeSession({("planifiée", "1763763857"): {"workoutScheduleId": 1763763857, "workout": TEMPETE},
                               ("planifiée", "1762623899"): {"workout": SQUATS}})
        assert seances.sync(conn, session) == {"lues": 2}
        assert db.get_meta(conn, seances.ROUTE_KEY) == "planifiée"
        assert seances.sync(conn, session) == {"lues": 0} and len(session.asked) == 2  # pas relues tout de suite
        after = {p["titre"][:10]: p for p in calendrier.plan(conn, day(-3), day(3))}
    tempete = after["21KM-S3-6-"]
    assert tempete["esquisse_approchee"] is False and tempete["blocs"][1]["repetitions"] == 7
    assert before["21KM-S3-6-"]["minutes"] is None and tempete["minutes"] == 54
    assert after["Séance S2 "]["sport"] == "renfo" and "blocs" not in after["Séance S2 "]


def test_the_other_path_is_tried_and_remembered():
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(_feed(), day(-1)), today=day(-1))
        session = FakeSession({("séance", "1763763857"): TEMPETE, ("séance", "1762623899"): SQUATS})
        assert seances.sync(conn, session) == {"lues": 2}
        # la première fois les deux chemins, puis seulement celui qui a répondu
        assert session.asked[:2] == [("planifiée", "1762623899"), ("séance", "1762623899")]
        assert session.asked[2:] == [("séance", "1763763857")]
        assert db.get_meta(conn, seances.ROUTE_KEY) == "séance"


def test_a_key_without_access_to_workouts_is_left_alone_for_a_week(caplog):
    caplog.set_level("INFO", logger="foulee.garmin")
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(_feed(), day(-1)), today=day(-1))
        refused = FakeSession({(k, n): GarminError("refus", 403, detail="Forbidden")
                               for k in ("planifiée", "séance") for n in ("1763763857", "1762623899")})
        result = seances.sync(conn, refused)
        assert result["refus"] is True and result["statut"] == 403 and len(refused.asked) == 4
        assert seances.sync(conn, refused) == {"lues": 0, "refus": True} and len(refused.asked) == 4
        assert "rien de lisible (planifiée HTTP 403, séance HTTP 403)" in caplog.text
        assert "planifiée" in json.loads(db.get_meta(conn, seances.REFUSAL_KEY))["chemins"]


# ------------------------------------------------------------------ séances suivies (dans l'activité)
CHARTEVES = {"activityId": 25150833128, "activityName": "Chartèves - 21KM-S3-6-Endurance de Force",
             "activityType": {"typeKey": "running"}, "splitSummaries": [
                 {"noOfSplits": 1, "duration": 1200.0, "splitType": "INTERVAL_WARMUP", "averageSpeed": 3.023},
                 {"noOfSplits": 1, "duration": 637.9, "splitType": "INTERVAL_COOLDOWN", "averageSpeed": 3.087},
                 {"noOfSplits": 7, "duration": 1260.0, "splitType": "INTERVAL_REST", "averageSpeed": 1.44},
                 {"noOfSplits": 7, "duration": 210.0, "splitType": "INTERVAL_ACTIVE", "averageSpeed": 5.41},
                 {"noOfSplits": 8, "duration": 1182.0, "splitType": "RWD_WALK"}]}


def test_the_followed_workout_comes_from_the_fit_file():
    from garmin_fit_sdk import Decoder, Stream

    from foulee import workout_fit

    item = {"titre": "Avis de tempête", "sport": "course", "blocs": [
        {"genre": "echauffement", "duree_min": 20, "pct_vma": 68},
        {"genre": "corps", "duree_min": 0.5, "pct_vma": 112, "repetitions": 7, "recup_min": 3},
        {"genre": "calme", "duree_min": 10, "zone_fc": 1}]}
    messages, _ = Decoder(Stream.from_byte_array(bytearray(workout_fit.build(item, 16)))).read()
    workout = seances.workout_from_fit(messages)
    assert workout["workoutName"] == "Foulée Coach - Avis de tempête"
    assert seances.blocks_of(workout, 16) == [
        {"genre": "echauffement", "duree_min": 20.0, "pct_vma": 68},
        {"genre": "corps", "duree_min": 0.5, "pct_vma": 112, "repetitions": 7, "recup_min": 3.0},
        {"genre": "calme", "duree_min": 10.0, "zone_fc": 1}]
    assert seances.workout_from_fit({"record_mesgs": [{}]}) is None


def test_without_fit_the_intervals_of_the_activity_are_enough():
    blocks = seances.blocks_of(seances.workout_from_intervals(CHARTEVES), 16)
    assert blocks == [{"genre": "echauffement", "duree_min": 20.0, "pct_vma": 68},
                      {"genre": "corps", "duree_min": 0.5, "pct_vma": 122, "repetitions": 7, "recup_min": 3.0},
                      {"genre": "calme", "duree_min": 10.63, "pct_vma": 69}]
    assert seances.workout_from_intervals({"splitSummaries": [{"splitType": "RWD_RUN", "duration": 600}]}) is None


def test_a_done_session_is_drawn_as_it_was_followed():
    with db.session() as conn:
        db.set_setting(conn, "vma_kmh", 16)
        calendrier.store(conn, calendrier.parse(_feed(), day(-1)), today=day(-1))
        conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, distance_m, duration_s) "
                     "VALUES ('garmin:25150833128', 'garmin', '25150833128', ?, ?, 'course', ?, 8548, 3308)",
                     (f"{day(-1).isoformat()} 11:54:30", day(-1).isoformat(), CHARTEVES["activityName"]))
        db.put_raw(conn, "garmin", "activity", "25150833128", CHARTEVES)
        refused = FakeSession({})  # Garmin ne donne pas les séances prévues
        result = seances.sync(conn, refused)
        assert result["suivies"] == 1 and result["refus"] is True
        plan = {p["titre"][:10]: p for p in calendrier.plan(conn, day(-3), day(3))}
        assert seances.sync(conn, refused).get("suivies") is None  # déjà lue
    tempete = plan["21KM-S3-6-"]
    assert tempete["statut"] == "fait" and tempete["esquisse_approchee"] is False
    assert tempete["blocs"][1]["repetitions"] == 7


def test_efforts_without_target_take_the_pace_actually_run():
    workout = {"workoutSegments": [{"workoutSteps": [
        step(1, "warmup", "time", 1200, "pace.zone", 2.915, 3.195),
        {"type": "RepeatGroupDTO", "stepOrder": 2, "numberOfIterations": 7, "workoutSteps": [
            step(1, "interval", "time", 30), step(2, "rest", "time", 180)]},
        step(3, "cooldown", "time", 600, "pace.zone", 2.915, 3.195)]}]}
    seances.fill_efforts(workout, CHARTEVES)
    blocks = seances.blocks_of(workout, 16)
    assert blocks[1] == {"genre": "corps", "duree_min": 0.5, "pct_vma": 122, "repetitions": 7, "recup_min": 3.0}
    assert blocks[0]["pct_vma"] == 69  # une allure visée reste celle du plan


def test_a_session_known_by_its_name_keeps_its_sport_when_garmin_refuses_the_workout():
    """« Ma routine #1 », renfo composé dans l'Atelier et envoyé sur la montre, revenait du calendrier Garmin en
    course à pied (la clé ne donne pas accès aux séances prévues : seul le nom arrive)."""
    from foulee import renfo_seances

    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(_feed("Ma routine #1"), day(-1)), today=day(-1))
        assert {p["titre"]: p["sport"] for p in calendrier.plan(conn, day(-3), day(3))}["Ma routine #1"] == "course"
        renfo_seances.save(conn, [{"titre": "Ma routine #1", "exercices": [{"nom": "Squat", "series": 3, "reps": "10"}]}])
        assert {p["titre"]: p["sport"] for p in calendrier.plan(conn, day(-3), day(3))}["Ma routine #1"] == "renfo"
        # supprimée de l'Atelier : Foulée se souvient encore de l'avoir envoyée sur la montre
        renfo_seances.save(conn, [])
        calendrier.remember_sent(conn, "Ma routine #1", "renfo", day(2).isoformat())
        assert {p["titre"]: p["sport"] for p in calendrier.plan(conn, day(-3), day(3))}["Ma routine #1"] == "renfo"
