"""Le déroulé d'une séance dans le commentaire de Garmin Connect (foulee/deroule.py) : son calendrier ne montre que le nom, et la
séance y était une boîte noire."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient
from test_atelier import ADDRESS, HEADERS, PASSWORD, RUN
from test_relais_garmin import accept, fake, propose, relay, token  # noqa: F401 — les branchements du faux Garmin

from foulee import calendrier, coach, db, deroule, esquisse, garmin_training, reglages, renfo_seances, workout_fit
from foulee.relais import club, store
from foulee.web import create_app

WARM = [{"genre": "echauffement", "nom": "Échauffement", "duree_min": 20, "pct_vma": 65},
        {"genre": "echauffement", "nom": "Gammes", "duree_min": 5, "note": "Montées de genoux, talons-fesses"},
        {"genre": "echauffement", "nom": "Lignes droites", "repetitions": 3, "duree_min": 0.33, "pct_vma": 90, "recup_min": 1,
         "recup_texte": "en marchant"}]
CALM = {"genre": "calme", "nom": "Retour au calme", "duree_min": 10, "pct_vma": 60}


def test_the_whole_session_in_the_comment():
    item = {"titre": "Seuil 3 × 10 min", "sport": "course", "consigne": "Réguliers plutôt que rapides.", "blocs": [
        *WARM, {"genre": "corps", "nom": "Seuil", "repetitions": 3, "duree_min": 10, "pct_vma": 88, "recup_min": 2, "recup_texte": "trot"},
        CALM]}
    assert deroule.commentaire(item, 15).splitlines() == [
        "Environ 1 h 12",
        "• Échauffement : 20 min à 6:09 /km (65 % VMA)",
        "• Gammes : 5 min. Montées de genoux, talons-fesses",
        "• Lignes droites : 3 × 20 s à 4:27 /km (90 % VMA), récup 1 min en marchant",
        "• Seuil : 3 × 10 min à 4:33 /km (88 % VMA), récup 2 min trot",
        "• Retour au calme : 10 min à 6:40 /km (60 % VMA)",
        "",
        "Réguliers plutôt que rapides."]
    # sans VMA, les pourcentages restent ; c'est bien ce que Garmin reçoit
    assert "• Seuil : 3 × 10 min à 88 % VMA, récup 2 min trot" in deroule.commentaire(item, None)
    assert garmin_training.build(item, 15)["description"] == deroule.commentaire(item, 15)


def test_every_way_to_write_a_block():
    def line(**block):
        return deroule.lignes({"sport": "course", "blocs": [{"genre": "corps", **block}]}, 15)[0].removeprefix("• ")

    assert line(nom="400 m", repetitions=10, distance_m=400, pct_vma=100, recup_min=1.5) == "10 × 400 m à 4:00 /km (100 % VMA), récup 1 min 30"
    assert line(nom="30/30", repetitions=8, duree_min=0.5, zone_fc=5, recup_min=0.5) == "8 × 30 s en zone FC 5, récup 30 s"
    assert line(nom="Footing", distance_m=8000, pct_vma=65) == "Footing : 8 km à 6:09 /km (65 % VMA)"
    assert line(nom="Endurance", duree_min=95) == "Endurance : 1 h 35"
    assert line(nom="Ligne à ligne", repetitions=10, libre=True, recup_libre=True) == "Ligne à ligne : 10 fois, à la touche Lap, récup à la touche Lap"
    assert line(nom="", duree_min=12, note="au feeling") == "Effort : 12 min. au feeling"


def test_a_transition_is_a_break_not_an_effort():
    """Au stade : le temps de rejoindre la piste, puis de souffler. La montre la compte comme une récup, attend la touche Lap s'il
    le faut, et ne demande aucune allure ; la durée de la séance reste écrite."""
    lap, timed = {"genre": "transition", "nom": "", "libre": True}, {"genre": "transition", "nom": "Transition", "duree_min": 3}
    fast = {"genre": "corps", "nom": "400 m", "repetitions": 10, "distance_m": 400, "pct_vma": 100, "recup_min": 1.5}
    blocks = club.clean_blocks([WARM[0], lap, fast, timed, CALM])
    assert [b["nom"] for b in blocks if b["genre"] == "transition"] == ["Transition", "Transition"]
    text = deroule.commentaire({"sport": "course", "blocs": blocks}, 15).splitlines()
    assert text[0] == "Environ 1 h 04" and esquisse.duration(blocks, 15) == 64    # 20 + 1,5 + 29,5 + 3 + 10
    assert text[2] == "• Transition : jusqu'à la touche Lap" and text[4] == "• Transition : 3 min"
    steps = garmin_training.build({"sport": "course", "blocs": blocks}, 15)["segments"][0]["steps"]
    seen = [(s["intensity"], s["durationType"], s["targetType"]) for s in steps if s["type"] == "WorkoutStep"]
    assert seen[1] == ("RECOVERY", "OPEN", "OPEN") and seen[2] == ("RECOVERY", "TIME", "OPEN")
    fit = workout_fit.steps_for({"sport": "course", "blocs": blocks}, 15)
    assert (fit[1]["intensity"], fit[1]["duration_type"], fit[1]["target_type"]) == ("recovery", "open", "open")
    # un effort à la touche Lap, lui, laisse la durée inconnue
    assert esquisse.duration([*blocks, {"genre": "corps", "libre": True}], 15) is None


def test_strength_sessions_say_their_exercises():
    session = {"titre": "Renfo", "exercices": [{"nom": "Squat", "series": 3, "reps": "12", "charge_kg": 20, "recup_s": 45},
                                               {"nom": "Planche", "series": 2, "reps": "30 s par côté", "recup_s": 30}],
               "echauffement": True, "etirements": False}
    text = deroule.commentaire(renfo_seances.to_item(session), None)
    assert "• Squat : 3 × 12 répétitions, 20 kg, récup 45 s" in text and "• Planche : 2 × 30 s par côté, récup 30 s" in text
    circuit = deroule.commentaire(renfo_seances.to_item({**session, "circuit": {"tours": 3, "repos_s": 60}}), None)
    assert "• Bloc 1 : 3 tours, 1 min de repos après chacun, 10 s pour changer de côté\n– Squat : 12 répétitions, 20 kg\n– Planche : 30 s par côté" in circuit
    # deux blocs, puis un exercice en séries : la puce dit où un bloc finit
    more = {**session, "exercices": [{**session["exercices"][0], "circuit": 0}, {**session["exercices"][1], "circuit": 1},
                                     session["exercices"][0]], "circuits": [{"tours": 4, "repos_s": 60}, {"tours": 2, "repos_s": 0}]}
    text = deroule.commentaire(renfo_seances.to_item(more), None).split("\n")[1:]
    assert text == ["• Bloc 1 : 4 tours, 1 min de repos après chacun", "– Squat : 12 répétitions, 20 kg", "• Bloc 2 : 2 tours, 10 s pour changer de côté",
                    "– Planche : 30 s par côté", "• Squat : 3 × 12 répétitions, 20 kg, récup 45 s"]


def test_garmin_limits():
    long_one = {"titre": "20' + gammes + 3 LD / 3 × 10' seuil r2' / 10' et encore un nom qui n'en finit pas du tout", "sport": "course",
                "consigne": "Très long. " * 200, "blocs": [{"genre": "corps", "nom": "Seuil", "duree_min": 10}]}
    workout = garmin_training.build(long_one, 15)
    assert len(workout["workoutName"]) <= 80 and workout["workoutName"].startswith("Foulée Coach - 20' + gammes + 3 LD / 3 × 10'")
    assert len(workout["description"]) <= 1024 and workout["description"].endswith("…")
    # refusée ainsi, elle part comme avant : un nom court, la consigne seule
    plain = garmin_training.build(long_one, 15, sobre=True)
    assert len(plain["workoutName"]) <= 50 and plain["description"].startswith("Très long.") and len(plain["description"]) <= 1024
    assert garmin_training.build({**long_one, "consigne": ""}, 15, sobre=True)["description"] is None


def link(relay, fake):  # noqa: F811
    """Un membre relié à sa montre par le faux Garmin ; rend son client et un jour à venir."""
    sophie = token(relay, "sophie")
    code = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    with db.session() as conn:
        coach.join(conn, ADDRESS, code=code, ident="lucas", name="Lucas B.", password=PASSWORD)
        reglages.apply(conn, {"vma_kmh": 16.0})
        conn.commit()
    client, day = TestClient(create_app()), (date.today() + timedelta(days=2)).isoformat()
    accept(relay, fake, client.post("/api/atelier/seance/montre", headers=HEADERS, json={"seance": RUN, "date": day}).json()["adresse"])
    return client, day


def test_what_is_shown_is_what_garmin_gets(relay, fake):  # noqa: F811
    client, day = link(relay, fake)
    shown = client.post("/api/atelier/apercu", headers=HEADERS, json={"seance": RUN}).json()
    assert client.post("/api/atelier/seance/montre", headers=HEADERS, json={"seance": RUN, "date": day}).json()["envoi"]
    (workout,) = fake.workouts.values()
    assert shown == {"nom": workout["workoutName"], "commentaire": workout["description"]} and "• " in shown["commentaire"]
    # une séance pas encore finie ne casse pas l'aperçu
    assert client.post("/api/atelier/apercu", headers=HEADERS, json={"seance": {"titre": "", "blocs": []}}).json() == {"nom": "", "commentaire": ""}


def test_garmin_refuses_then_accepts_a_plain_one(relay, fake):  # noqa: F811
    client, day = link(relay, fake)
    fake.refuse_descriptions = True                          # un Garmin plus sévère que sa documentation
    sent = client.post("/api/atelier/seance/montre", headers=HEADERS, json={"seance": RUN, "date": day}).json()
    assert sent["envoi"]["date"] == day
    (workout,) = fake.workouts.values()
    assert "•" not in (workout["description"] or "")


def test_foulee_keeps_the_blocks_of_what_it_sent(relay, fake):  # noqa: F811
    """Le calendrier de Garmin ne rend que le nom : lu tout seul, « 5 × 1000 (92 %) r2' » devenait cinq fois deux minutes."""
    session = {"titre": "20' / 5 × 1000 (92 %) r2' / 10'", "sport": "course", "titres": "technique", "blocs": [
        WARM[0], {"genre": "corps", "nom": "1000 m", "repetitions": 5, "distance_m": 1000, "pct_vma": 92, "recup_min": 2}, CALM]}
    day = (date.today() + timedelta(days=3)).isoformat()
    with db.session() as conn:
        reglages.apply(conn, {"vma_kmh": 16.0})
        calendrier.ready(conn)
        conn.execute(calendrier.INSERT, (day, None, None, 1, "Foulée Coach - " + session["titre"], None, None, "seance", "course", "g1", store.now()))
        before = calendrier.plan(conn, date.today(), date.today() + timedelta(days=5))[0]
        calendrier.remember_sent(conn, session["titre"], "course", day, session["blocs"])
        after = calendrier.plan(conn, date.today(), date.today() + timedelta(days=5))[0]
        # un nom que Garmin a coupé se reconnaît aussi ; le même nom un autre jour, non
        conn.execute("UPDATE calendar_events SET title = 'Foulée Coach - 20'' / 5 × 1000 (92 %) r2'")
        cut = calendrier.plan(conn, date.today(), date.today() + timedelta(days=5))[0]
        conn.execute("UPDATE calendar_events SET date = ?", ((date.today() + timedelta(days=4)).isoformat(),))
        other = calendrier.plan(conn, date.today(), date.today() + timedelta(days=5))[0]
    assert before["minutes"] != 58 and after["minutes"] == cut["minutes"] == 58 and other["minutes"] != 58
    assert after["blocs"][1]["distance_m"] == 1000
