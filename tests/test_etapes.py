"""Le prévu face au fait, étape par étape : une séance créée dans une autre appli arrivait de l'appli Garmin du club sans ses
étapes, et l'Accueil en faisait « 12 × 2 min 20 », la moyenne de douze efforts qui n'ont rien à voir entre eux."""

import datetime as dt
import json

import pytest
from garmin_fit_sdk import Encoder, Profile

from foulee import analysis, calendrier, coach, config, db, etapes, jour
from foulee.garmin import officiel, seances
from foulee.garmin.client import GarminError
from foulee.relais import club

MN = Profile["mesg_num"]
TODAY = dt.date.today()
START = dt.datetime.combine(TODAY, dt.time(9, 30), dt.timezone.utc)
VMA = 16.0


def pace(text: str) -> float:
    minutes, seconds = text.split(":")
    return 1000 / (int(minutes) * 60 + int(seconds))


def step_of(kind: str, seconds: int, slow: str, fast: str, notes: str = "") -> dict:
    return {"intensity": kind, "duration_type": "time", "duration_value": seconds * 1000, "target_type": "speed", "target_value": 0,
            "custom_target_value_low": round(pace(slow) * 1000), "custom_target_value_high": round(pace(fast) * 1000),
            **({"notes": notes} if notes else {})}


# 15 min, 3 × (1 min à 3:45, 2 min à 4:10, 4 min à 4:35, 5 min de récup), 10 min : les étapes telles que l'appli les a écrites
STEPS = [
    step_of("warmup", 900, "6:00", "5:30", "Allure EF"),
    step_of("active", 60, "4:00", "3:30", "Allure VMA"),
    step_of("active", 120, "4:25", "3:55", "Allure Seuil 30"),
    step_of("active", 240, "4:50", "4:20", "88 % VMA · 4:35 /km"),
    step_of("rest", 300, "6:00", "5:30"),
    {"duration_type": "repeat_until_steps_cmplt", "duration_value": 1, "target_type": "open", "target_value": 3},
    step_of("cooldown", 600, "6:00", "5:30"),
]
# [intensité, étape, secondes, allure] ; l'échauffement et le retour au calme passent un kilomètre : la montre y coupe des tours
RUN = [("warmup", 0, 345, "5:45"), ("warmup", 0, 350, "5:50"), ("warmup", 0, 205, "5:40"),
       *[lap for a, b, c in (("3:40", "4:05", "4:52"), ("3:46", "4:20", "4:40"), ("3:29", "4:40", "4:36"))
         for lap in (("active", 1, 60, a), ("active", 2, 120, b), ("active", 3, 240, c), ("rest", 4, 300, "5:58"))],
       ("cooldown", 6, 340, "5:40"), ("cooldown", 6, 260, "5:50"), ("cooldown", None, 2, "6:30")]


def meters(seconds: int, text: str) -> float:
    return round(seconds * pace(text), 2) if seconds not in (345, 350, 340) else 1000.0


def activity_fit(*, steps=STEPS, laps=RUN, indexed=True) -> bytes:
    """Le fichier d'une séance suivie. ``steps=None`` : celui que Garmin envoie à une appli qui n'a pas créé la séance."""
    enc = Encoder()
    enc.write_mesg({"mesg_num": MN["FILE_ID"], "manufacturer": "garmin", "product": 1, "time_created": START, "type": "activity",
                    "serial_number": 42})
    if steps:
        enc.write_mesg({"mesg_num": MN["WORKOUT"], "sport": "running", "wkt_name": "S8-6-Variation", "num_valid_steps": len(steps)})
        for i, step in enumerate(steps):
            enc.write_mesg({"mesg_num": MN["WORKOUT_STEP"], "message_index": i, **step})
    clock, total = 0, sum(lap[2] for lap in laps)
    for at in range(0, total, 5):
        enc.write_mesg({"mesg_num": MN["RECORD"], "timestamp": START + dt.timedelta(seconds=at), "heart_rate": 140, "enhanced_speed": 3.0,
                        "distance": at * 3.0})
    for index, (kind, step, seconds, text) in enumerate(laps):
        enc.write_mesg({"mesg_num": MN["LAP"], "message_index": index, "start_time": START + dt.timedelta(seconds=clock),
                        "timestamp": START + dt.timedelta(seconds=clock + seconds), "total_elapsed_time": float(seconds),
                        "total_timer_time": float(seconds), "total_distance": meters(seconds, text), "avg_heart_rate": 150,
                        "enhanced_avg_speed": meters(seconds, text) / seconds, "intensity": kind,
                        **({"wkt_step_index": step} if indexed and step is not None else {})})
        clock += seconds
    enc.write_mesg({"mesg_num": MN["SESSION"], "timestamp": START + dt.timedelta(seconds=total), "start_time": START, "sport": "running",
                    "total_elapsed_time": float(total), "total_timer_time": float(total), "total_distance": 9000.0, "sub_sport": "generic"})
    return enc.close()


def add_activity(conn, ident="77", name="Saint-Aubin - S8-6-Variation", day=TODAY):
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, distance_m, duration_s, moving_s, avg_speed) "
                 "VALUES (?, 'garmin', ?, ?, ?, 'course', ?, 9000, 3622, 3600, 2.5)",
                 (f"garmin:{ident}", ident, f"{day.isoformat()} 09:30:00", day.isoformat(), name))


def plan_session(conn, title="S8-6-Variation"):
    calendrier.store(conn, calendrier.parse("\r\n".join([
        "BEGIN:VCALENDAR", "PRODID:-//Garmin Connect//ICalProvider 1.0//EN", "BEGIN:VEVENT", "UID:a@b",
        f"DTSTART;VALUE=DATE:{TODAY:%Y%m%d}", f"SUMMARY:{title}", "END:VEVENT", "END:VCALENDAR"]), TODAY), today=TODAY)
    db.set_setting(conn, "vma_kmh", VMA)


def flat(groups):
    return [(g["fois"], [s.get("duree_s") or s.get("distance_m") for s in g["etapes"]]) for g in groups]


def shown(speed):
    seconds = round(1000 / speed)
    return f"{seconds // 60}:{seconds % 60:02d}"


# ------------------------------------------------------------------ avec les étapes du fichier
def test_every_target_faces_what_was_run():
    with db.session() as conn:
        plan_session(conn)
        add_activity(conn)
        assert officiel.store_fit(conn, "77", activity_fit()) == "ok"
        (done,) = jour.day_page(conn, db.get_settings(conn), TODAY)["faites"]
        detail = analysis.activity_detail(conn, "garmin:77", db.get_settings(conn))
        (planned,) = calendrier.plan(conn, TODAY, TODAY)
    assert done["etapes"]["source"] == "montre" and done["efforts"] is None
    warm, loop, calm = done["etapes"]["groupes"]
    assert flat(done["etapes"]["groupes"]) == [(1, [900]), (3, [60, 120, 240, 300]), (1, [600])]
    # l'aisance se vise entre deux allures, un effort à une allure ; les bornes sont celles de la montre
    assert warm["etapes"][0]["fourchette"] is True and [shown(v) for v in warm["etapes"][0]["vise"]] == ["6:00", "5:30"]
    fast, threshold, sweet, rest = loop["etapes"]
    assert not fast["fourchette"] and [shown(v) for v in fast["vise"]] == ["4:00", "3:30"]
    assert [shown(f["vitesse"]) for f in fast["faits"]] == ["3:40", "3:46", "3:29"]
    assert [f["tenu"] for f in fast["faits"]] == [True, True, False]
    assert [shown(f["vitesse"]) for f in threshold["faits"]] == ["4:05", "4:20", "4:40"] and rest["genre"] == "recup"
    # quatre tours au kilomètre pour un échauffement : une seule allure ; les deux secondes de la fin ne comptent pas
    assert len(warm["etapes"][0]["faits"]) == 1 and warm["etapes"][0]["faits"][0]["duree_s"] == 900
    assert calm["etapes"][0]["faits"][0]["duree_s"] == 600
    # le nom donné par l'appli, sauf quand il ne fait que répéter les chiffres
    assert [s.get("nom") for s in loop["etapes"]] == ["Allure VMA", "Allure Seuil 30", None, None]
    # la page de la séance dit la même chose, et sait quoi viser à chaque tour
    assert detail["etapes"] == done["etapes"]
    assert [shown(lap["vise"][0]) if lap["vise"] else None for lap in detail["analyse"]][2:6] == ["6:00", "4:00", "4:25", "4:50"]
    assert detail["analyse"][-1]["vise"] is None
    assert planned["minutes"] == 61 and planned["esquisse_approchee"] is False and len(planned["blocs"]) == 14


def test_the_coach_sees_what_was_aimed_at_each_lap():
    """« Le coach voit la même analyse » : la bande de l'allure visée comprise, quand l'élève partage ses séances."""
    with db.session() as conn:
        plan_session(conn)
        add_activity(conn)
        officiel.store_fit(conn, "77", activity_fit())
        (shared,) = coach.snapshot(conn, {"seances": True}, TODAY)["seances"]
    kept = club._clean_session(json.loads(json.dumps(shared)), "2000-01-01")["tours"]
    assert [shown(lap["vise"][0]) if "vise" in lap else None for lap in kept][2:7] == ["6:00", "4:00", "4:25", "4:50", "6:00"]
    assert "vise" not in kept[-1]                                # les deux secondes avant d'arrêter la montre
    for wrong in ("vite", [4], [None, 4.0], [5.0, 4.0], [4.0, 900]):
        assert "vise" not in club._clean_session({"cle": "a", "date": "2026-12-24", "tours": [{"duree_s": 60, "vise": wrong}]}, "2000-01-01")["tours"][0]


def test_a_step_keeps_its_name_unless_it_repeats_the_line():
    names = {"VMA": "VMA", "Allure VMA": "Allure VMA", "VMA courte": "VMA courte", "95 % VMA": None, "100 VMA": None, "3:17 /km": None,
             "Recovery": None, "Échauffement": None, "Repos · Au train": "Au train", "": None, "x" * 60: None}
    assert {name: etapes._name({"_nom": name}) for name in names} == names


def test_steps_are_found_even_when_the_laps_do_not_name_them():
    """Certaines montres n'écrivent pas l'étape de chaque tour : la durée et le genre suffisent."""
    with db.session() as conn:
        plan_session(conn)
        add_activity(conn)
        officiel.store_fit(conn, "77", activity_fit(indexed=False))
        steps = etapes.of(conn, conn.execute("SELECT * FROM activities").fetchone(), None, VMA)
    assert [len(s["faits"]) for g in steps["groupes"] for s in g["etapes"]] == [1, 3, 3, 3, 3, 1]
    assert [shown(f["vitesse"]) for f in steps["groupes"][1]["etapes"][2]["faits"]] == ["4:52", "4:40", "4:36"]


def test_a_session_cut_short_keeps_what_was_done():
    with db.session() as conn:
        add_activity(conn)
        officiel.store_fit(conn, "77", activity_fit(laps=RUN[:8]))
        steps = etapes.of(conn, conn.execute("SELECT * FROM activities").fetchone(), None, VMA)
    assert [len(s["faits"]) for g in steps["groupes"] for s in g["etapes"]] == [1, 2, 1, 1, 1, 0]


# ------------------------------------------------------------------ sans elles : les tours
def test_without_the_steps_the_laps_give_the_structure_never_an_average():
    with db.session() as conn:
        plan_session(conn)
        add_activity(conn)
        officiel.store_fit(conn, "77", activity_fit(steps=None))
        (done,) = jour.day_page(conn, db.get_settings(conn), TODAY)["faites"]
        (planned,) = calendrier.plan(conn, TODAY, TODAY)
    assert done["etapes"]["source"] == "tours"
    assert flat(done["etapes"]["groupes"]) == [(1, [900]), (3, [60, 120, 240, 300]), (1, [600])]
    assert not any("vise" in s for g in done["etapes"]["groupes"] for s in g["etapes"])   # les tours ne disent pas ce qui était visé
    assert planned["minutes"] == 61 and [b["duree_min"] for b in planned["blocs"]][:5] == [15, 1, 2, 4, 5]
    assert planned["suivie"] is True


def lap(kind, seconds, distance):
    return {"intensity": kind, "duration_s": seconds, "distance_m": distance}


def test_the_structure_read_in_the_laps():
    # 10 × 400 m : chaque répétition a sa durée, et l'une tombe pile sur 1 min 15
    track = [lap("warmup", 361.2, 1000), lap("warmup", 538.8, 1530),
             *[x for s in (76.3, 75.0, 74.8, 76.1) for x in (lap("active", s, 400.2), lap("rest", 60.0, 95.4))], lap("cooldown", 612.4, 1804.6)]
    groups = etapes.groups_of(seances.workout_from_laps(track))
    assert flat(groups) == [(1, [900]), (4, [400, 60]), (1, [612])]
    assert groups[2]["etapes"][0]["environ"] is True                                   # arrêté à la main
    # un seuil de 8 min passe deux kilomètres : une étape, pas trois
    tempo = seances.workout_from_laps([lap("active", 245, 1000), lap("active", 240, 1000.4), lap("active", 115.0, 470), lap("rest", 90, 150)])
    assert flat(etapes.groups_of(tempo)) == [(1, [600]), (1, [90])] and tempo["_mesuree"] is True
    # une sortie libre n'a pas d'étapes, une montre qui n'écrit que « actif » non plus
    assert seances.workout_from_laps([lap("active", 330, 1000), lap("active", 335, 1000), lap("active", 80, 240)]) is None
    assert seances.workout_from_laps([]) is None


def test_what_was_done_is_never_said_to_be_planned():
    """Sans étapes ni tours, le résumé de Garmin donne un dessin, pas une durée prévue."""
    with db.session() as conn:
        plan_session(conn)
        add_activity(conn)
        db.put_raw(conn, "garmin", "activity", "77", {"splitSummaries": [
            {"noOfSplits": 1, "duration": 900.0, "splitType": "INTERVAL_WARMUP", "averageSpeed": 2.9},
            {"noOfSplits": 9, "duration": 1260.0, "splitType": "INTERVAL_ACTIVE", "averageSpeed": 3.9}]})
        assert seances.followed_sync(conn, TODAY) == 1
        (planned,) = calendrier.plan(conn, TODAY, TODAY)
        page = jour.day_page(conn, db.get_settings(conn), TODAY)["faites"][0]
    assert planned["blocs"] and planned["minutes"] is None and page["etapes"] is None


# ------------------------------------------------------------------ le fichier complet, repris avec la clé API
class Garmin:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def download_activity(self, ident):
        self.asked.append(ident)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def received(conn, ident="77"):
    """Reçue de l'appli Garmin du club, sans ses étapes."""
    add_activity(conn, ident)
    officiel.store_fit(conn, ident, activity_fit(steps=None))
    return config.fit_dir() / f"{ident}.fit"


def test_the_full_file_replaces_the_one_garmin_had_trimmed():
    with db.session() as conn:
        plan_session(conn)
        path = received(conn)
        garmin = Garmin(activity_fit())
        assert seances.fetch_originals(conn, garmin) == 1 and garmin.asked == ["77"]
        assert path.read_bytes() == activity_fit()
        steps = etapes.of(conn, conn.execute("SELECT * FROM activities").fetchone(), None, VMA)
        assert steps["source"] == "montre" and steps["groupes"][1]["etapes"][0]["vise"]
        assert seances.fetch_originals(conn, garmin) == 0 and seances.followed_sync(conn) == 0 and len(garmin.asked) == 1


def test_a_session_without_steps_is_asked_only_once():
    """Une sortie libre : le fichier complet n'a pas d'étapes non plus."""
    with db.session() as conn:
        path = received(conn)
        before = path.read_bytes()
        garmin = Garmin(activity_fit(steps=None))
        waiting = lambda: etapes.of(conn, conn.execute("SELECT * FROM activities").fetchone(), None, VMA)["incomplet"]  # noqa: E731
        assert waiting() is True                       # l'interface dit que les allures visées vont arriver, ou comment les avoir
        assert seances.fetch_originals(conn, garmin) == 0 and seances.fetch_originals(conn, garmin) == 0
        assert garmin.asked == ["77"] and path.read_bytes() == before
        assert seances.followed(conn, ["garmin:77"])["garmin:77"]["_source"] == "tours" and waiting() is False


def test_strength_training_does_not_need_the_full_file():
    with db.session() as conn:
        received(conn)
        assert len(seances.incomplete(conn)) == 1
        conn.execute("UPDATE activities SET sport = 'renfo'")
        assert seances.incomplete(conn) == []


@pytest.mark.parametrize("refusal,again", [(GarminError("panne", 503), True), (GarminError("clé", 401, key_rejected=True), True),
                                           (GarminError("absent", 403), False)])
def test_a_refusal_never_loses_the_file_already_there(refusal, again):
    with db.session() as conn:
        received(conn)
        garmin = Garmin(refusal, activity_fit())
        assert seances.fetch_originals(conn, garmin) == 0
        assert seances.fetch_originals(conn, garmin) == (1 if again else 0)
        assert json.loads(conn.execute("SELECT json FROM garmin_workouts").fetchone()[0])["_source"] == ("fit" if again else "tours")


def test_a_file_downloaded_with_the_key_is_already_the_full_one():
    from foulee.garmin import sync

    with db.session() as conn:
        add_activity(conn)
        settings = db.get_settings(conn)
        assert sync.fetch_fit(Garmin(activity_fit(steps=None)), conn, "garmin:77", settings, analysis.hr_profile(conn, settings)) == "ok"
        assert seances.incomplete(conn) == []


def test_a_file_that_arrives_after_the_first_look_is_read():
    with db.session() as conn:
        plan_session(conn)
        add_activity(conn)
        assert seances.followed_sync(conn) == 0 and seances.followed_sync(conn) == 0    # rien à lire : une fiche vide
        officiel.store_fit(conn, "77", activity_fit())
        assert seances.followed(conn, ["garmin:77"])["garmin:77"]["_source"] == "fit"


# ------------------------------------------------------------------ les séances du coach et de l'Atelier
def test_the_blocks_of_the_coach_give_the_targets_too():
    blocks = [{"genre": "echauffement", "duree_min": 15, "pct_vma": 65}, {"genre": "corps", "distance_m": 1000, "repetitions": 2, "pct_vma": 90,
               "recup_min": 2, "nom": "Au train"}, {"genre": "transition", "libre": True}, {"genre": "calme", "duree_min": 10, "zone_fc": 1}]
    groups = etapes.groups_of_blocks(blocks, VMA)
    assert flat(groups) == [(1, [900]), (2, [1000, 120]), (1, [None]), (1, [600])]
    assert groups[1]["etapes"][0]["nom"] == "Au train" and groups[3]["etapes"][0]["zone_fc"] == 1
    assert "vise" not in etapes.groups_of_blocks(blocks, None)[0]["etapes"][0]           # sans VMA, pas d'allure
    laps = [{**x, "avg_hr": None} for x in (
        lap("warmup", 900, 2600), lap("active", 250, 1000), lap("rest", 120, 200), lap("active", 262, 1001), lap("rest", 120, 200),
        lap("recovery", 47, 60), lap("cooldown", 600, 1700))]
    found = etapes.compare(groups, laps, [], VMA)
    efforts = found["groupes"][1]["etapes"][0]
    assert [f["tenu"] for f in efforts["faits"]] == [True, False] and found["visees"][1] == efforts["vise"]
    assert found["groupes"][2]["etapes"][0]["faits"][0]["duree_s"] == 47


def test_laps_made_by_hand_are_not_forced_into_the_session():
    groups = etapes.groups_of_blocks([{"genre": "echauffement", "duree_min": 15}, {"genre": "corps", "duree_min": 10, "repetitions": 3}], VMA)
    laps = [{**lap("active", 330, 1000), "avg_hr": 140} for _ in range(8)]
    assert etapes.compare(groups, laps, [], VMA) is None
    assert etapes.compare(groups, [], [], VMA) is None and etapes.compare([], laps, [], VMA) is None


def test_loops_inside_loops_are_opened():
    def step(order, kind, seconds):
        return {"stepOrder": order, "stepType": {"stepTypeKey": kind}, "endCondition": {"conditionTypeKey": "time"}, "endConditionValue": seconds}
    workout = {"workoutSegments": [{"workoutSteps": [{"stepOrder": 1, "numberOfIterations": 2, "workoutSteps": [
        {"stepOrder": 1, "numberOfIterations": 10, "workoutSteps": [step(1, "interval", 30), step(2, "recovery", 30)]}, step(2, "rest", 180)]}]}]}
    assert flat(etapes.groups_of(workout)) == [(10, [30, 30]), (1, [180]), (10, [30, 30]), (1, [180])]
