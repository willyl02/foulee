"""Mes séances de renfo (0.8.2) : composées dans Foulée, gardées, en .fit et sur la montre par le relais."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from foulee import appariement, coach, db, deroule, garmin_training, renfo, renfo_seances, workout_fit
from foulee.web import create_app
from foulee.relais import club
from test_relais_garmin import ADDRESS, PASSWORD, accept, fake, relay, token  # noqa: F401

SESSION = {"titre": "Renfo arrière", "consigne": "Lentement",
           "exercices": [{"nom": "Pont fessier", "series": 3, "reps": "15", "recup_s": 45},
                         {"nom": "Planche", "series": 3, "reps": "30 à 45 s", "recup_s": 30},
                         {"nom": "Rowing inversé", "series": 3, "reps": "8 à 12", "recup_s": 60}]}


def test_session_becomes_watch_blocks():
    assert renfo_seances.parse_dosage("3 × 10 par jambe") == (3, "10 par jambe")
    item = renfo_seances.to_item(SESSION, "2026-12-01")
    assert item["sport"] == "renfo" and item["date"] == "2026-12-01"
    warm, bridge, plank, row, stretch = item["blocs"]
    assert warm["genre"] == "echauffement" and stretch["genre"] == "calme"
    # l'exercice conseillé retrouve son exercice Garmin (la montre l'affiche) et la montre compte les 15 répétitions
    assert bridge == {"genre": "corps", "nom": "Pont fessier", "repetitions": 3, "libre": True, "reps": 15,
                      "garmin": "hip_raise/hip_raise", "note": "15 répétitions", "recup_min": 0.75}
    assert plank["duree_min"] == 0.5 and "libre" not in plank   # une série en secondes est chronométrée
    assert row["note"] == "8 à 12 répétitions"
    # sans échauffement ni étirements, et le fichier .fit se fabrique
    bare = renfo_seances.to_item({**SESSION, "echauffement": False, "etirements": False})
    assert [b["nom"] for b in bare["blocs"]] == ["Pont fessier", "Planche", "Rowing inversé"]
    assert workout_fit.build(item, None)[:14]
    with pytest.raises(renfo_seances.SessionError):
        renfo_seances.clean({"titre": "Vide", "exercices": []})


def test_library_names_count_on_the_right_side():
    lib = renfo_seances.library()
    assert {f["famille"] for f in lib} == set(renfo.EXERCISE_LIBRARY)
    bridge = next(e for f in lib for e in f["exercices"] if e["nom"] == "Pont fessier")
    assert (bridge["series"], bridge["reps"]) == (3, "15")


def test_app_keeps_sessions_and_makes_the_fit_file():
    client = TestClient(create_app())
    headers = {"X-Foulee": "1"}
    start = client.get("/api/renfo/seances").json()
    assert start["seances"] == [] and start["montre"] is False and start["bibliotheque"]
    saved = client.put("/api/renfo/seances", headers=headers, json={"seances": [SESSION]}).json()["seances"]
    assert saved[0]["titre"] == "Renfo arrière" and len(saved[0]["id"]) >= 6
    assert client.get("/api/renfo/seances").json()["seances"] == saved
    fit = client.post("/api/renfo/seance.fit", headers=headers, json={"seance": SESSION})
    assert fit.status_code == 200 and fit.headers["content-disposition"].endswith('.fit"') and fit.content[8:12] == b".FIT"
    bad = client.put("/api/renfo/seances", headers=headers, json={"seances": [{"titre": "", "exercices": []}]})
    assert bad.status_code == 400
    # sans relais : pas d'envoi sur la montre, le fichier .fit reste
    watch = client.post("/api/renfo/seance/montre", headers=headers, json={"seance": SESSION})
    assert watch.status_code == 409 and ".fit" in watch.json()["detail"]


def test_my_session_goes_to_my_watch_through_the_relay(relay, fake):
    sophie = token(relay, "sophie")
    code = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    with db.session() as conn:
        coach.join(conn, ADDRESS, code=code, ident="lucas", name="Lucas B.", password=PASSWORD)
    day = (date.today() + timedelta(days=1)).isoformat()
    item = renfo_seances.to_item(SESSION, day)
    with db.session() as conn:
        first = coach.garmin_personal(conn, item)
    assert first["a_relier"] is True and not fake.workouts
    accept(relay, fake, first["adresse"])
    assert not fake.workouts  # relier ne l'envoie pas toute seule : on la renvoie
    with db.session() as conn:
        sent = coach.garmin_personal(conn, item)
    assert sent["envoi"]["date"] == day and sent["envoi"]["confirme"] is True  # relue chez Garmin
    (workout,) = fake.workouts.values()
    assert workout["sport"] == "STRENGTH_TRAINING" and workout["workoutName"] == "Foulée Coach - Renfo arrière"
    loop = workout["segments"][0]["steps"][1]
    # l'exercice de la base de Garmin : la montre l'affiche et compte les 15 répétitions
    assert loop["repeatValue"] == 3 and loop["steps"][0]["durationType"] == "REPS"
    assert loop["steps"][0]["durationValue"] == 15 and loop["steps"][0]["exerciseName"] == "HIP_RAISE"
    assert loop["steps"][0]["description"] == "Pont fessier · 15 répétitions"
    assert loop["steps"][1]["intensity"] == "REST" and loop["steps"][1]["durationValue"] == 45
    (schedule,) = fake.schedules.values()
    assert schedule["date"] == day
    # le relais garde seulement l'envoi chez Garmin, pas la séance ; un coach s'en sert pour lui-même : sa montre
    # à lui d'abord (relier), jamais celle d'un élève
    mine = relay.post("/api/v1/garmin/perso", headers=sophie, json=item)
    assert mine.status_code == 200 and mine.json()["a_relier"] is True


def test_circuit_and_exercises_refused_by_garmin(relay, fake):
    """Un circuit (une boucle de tous les exercices) avec une charge ; si Garmin refuse les exercices de sa base, la
    séance repart sans eux, en clair dans la description."""
    sophie = token(relay, "sophie")
    code = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    with db.session() as conn:
        coach.join(conn, ADDRESS, code=code, ident="lucas", name="Lucas B.", password=PASSWORD)
    circuit = {**SESSION, "circuit": {"tours": 4, "repos_s": 90},
               "exercices": [{**SESSION["exercices"][0], "charge_kg": 10}, *SESSION["exercices"][1:]]}
    item = renfo_seances.to_item(circuit, (date.today() + timedelta(days=1)).isoformat())
    with db.session() as conn:
        accept(relay, fake, coach.garmin_personal(conn, item)["adresse"])
    fake.reject_exercises = True
    with db.session() as conn:
        assert "envoi" in coach.garmin_personal(conn, item)
    (workout,) = fake.workouts.values()
    loop = workout["segments"][0]["steps"][1]
    assert loop["repeatValue"] == 4 and len([s for s in loop["steps"] if s["intensity"] == "INTERVAL"]) == 3
    assert loop["steps"][-1]["description"] == "Repos du tour" and loop["steps"][-1]["durationValue"] == 90
    assert not garmin_training.has_exercises(workout) and "10 kg" in loop["steps"][0]["description"]
    # le même circuit en .fit : une seule boucle de 4 tours, la charge sur l'étape
    steps = workout_fit.decode(workout_fit.build(item, None))["workout_step_mesgs"]
    assert [s["target_value"] for s in steps if s["duration_type"] == "repeat_until_steps_cmplt"] == [4]
    assert next(s for s in steps if s.get("wkt_step_name") == "Pont fessier")["exercise_weight"] == 10


def test_send_says_when_garmin_does_not_show_it(relay, fake, monkeypatch, capsys):
    """Garmin accepte la séance mais ne la montre pas au jour dit : l'envoi le dit, et « garmin planning » liste ce
    que Garmin a noté."""
    from foulee import cli

    sophie = token(relay, "sophie")
    code = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    day = date.today().isoformat()
    item = renfo_seances.to_item(SESSION, day)
    with db.session() as conn:
        coach.join(conn, ADDRESS, code=code, ident="lucas", name="Lucas B.", password=PASSWORD)
        accept(relay, fake, coach.garmin_personal(conn, item)["adresse"])
        fake.hides_schedules = True
        assert coach.garmin_personal(conn, item)["envoi"]["confirme"] is False
    assert cli.main(["relais", "garmin", "planning", "lucas"]) == 0
    out = capsys.readouterr().out
    assert "Renfo arrière" in out and "STRENGTH_TRAINING" in out


def test_redirected_post_is_not_a_success(monkeypatch):
    """Une redirection qui change le POST en GET finit en « 200 », sans rien enregistrer : ce n'est pas un envoi."""
    from types import SimpleNamespace as NS

    from foulee.relais import garmin

    answer = NS(status_code=200, content=b"[]", json=lambda: [], history=[NS(status_code=301)], request=NS(method="GET"))
    monkeypatch.setattr(garmin.requests, "request", lambda *a, **k: answer)
    assert garmin._http("POST", "https://exemple.test", headers={})[0] == 502
    assert garmin._http("GET", "https://exemple.test", headers={})[0] == 200


def test_rest_until_the_lap_button():
    """« Récup : touche Lap » : une étape ouverte chez Garmin et dans le .fit, les secondes gardées pour y revenir."""
    session = {**SESSION, "exercices": [{**SESSION["exercices"][0], "recup_s": 60, "recup_libre": True},
                                        *SESSION["exercices"][1:]]}
    kept = renfo_seances.clean(session)["exercices"]
    assert kept[0]["recup_libre"] is True and kept[0]["recup_s"] == 60 and "recup_libre" not in kept[1]
    item = {**renfo_seances.to_item(session)}
    item["blocs"] = club.clean_blocks(item["blocs"])  # comme au relais
    rest = garmin_training.build(item, None)["segments"][0]["steps"][1]["steps"][1]
    assert rest["intensity"] == "REST" and rest["durationType"] == "OPEN" and rest["durationValue"] is None
    steps = workout_fit.decode(workout_fit.build(item, None))["workout_step_mesgs"]
    assert next(s for s in steps if s["intensity"] == "rest")["duration_type"] == "open"
    # en circuit : la transition attend la touche Lap aussi
    item = renfo_seances.to_item({**session, "circuit": {"tours": 3, "repos_s": 60}})
    loop = garmin_training.build(item, None)["segments"][0]["steps"][1]["steps"]
    assert loop[1]["durationType"] == "OPEN" and "Lap" in loop[1]["description"]
    steps = workout_fit.decode(workout_fit.build(item, None))["workout_step_mesgs"]
    assert next(s for s in steps if s.get("wkt_step_name") == "Transition")["duration_type"] == "open"


def blocks_of(rounds, *, loose=False):
    """Trois blocs de deux exercices, comme on les compose dans l'Atelier ; ``loose`` : et un exercice en séries à la fin."""
    names = ["Squat", "Planche", "Fente arrière", "Pompes", "Pont fessier", "Bird dog"]
    exercises = [{"nom": n, "series": 3, "reps": "12", "recup_s": 15, "circuit": i // 2} for i, n in enumerate(names)]
    return {"titre": "Trois blocs", "echauffement": False, "etirements": False,
            "exercices": exercises + ([{"nom": "Chaise contre le mur", "series": 2, "reps": "45 s", "recup_s": 30}] if loose else []),
            "circuits": [{"tours": n, "repos_s": 60} for n in rounds]}


def test_blocks_follow_each_other_on_the_watch():
    """Quatre tours du premier bloc, puis quatre du deuxième… : une boucle par bloc, dans Garmin Connect comme dans le .fit."""
    item = renfo_seances.to_item(blocks_of((4, 4, 2), loose=True))
    item["blocs"] = club.clean_blocks(item["blocs"])                       # comme au relais
    steps = garmin_training.build(item, None)["segments"][0]["steps"]
    assert [s["repeatValue"] for s in steps] == [4, 4, 2, 2]
    for loop in steps[:3]:                                                 # deux exercices, la transition, le repos du tour
        assert [s["durationValue"] if s["intensity"] == "REST" else s["description"].split(" · ")[1] for s in loop["steps"]] == \
            ["12 répétitions", 15, "12 répétitions", 60]
    orders = [s["stepOrder"] for loop in steps for s in (loop, *loop["steps"])]
    assert orders == list(range(1, len(orders) + 1))
    fit = workout_fit.decode(workout_fit.build(item, None))["workout_step_mesgs"]
    loops = [(s["duration_step"] if "duration_step" in s else s["duration_value"], s["target_value"]) for s in fit
             if s["duration_type"] == "repeat_until_steps_cmplt"]
    assert loops == [(0, 4), (5, 4), (10, 2), (15, 2)]                      # chaque boucle repart de son premier exercice


def test_blocks_are_numbered_as_shown():
    """Un bloc vide disparaît, un numéro qui n'existe pas aussi ; et la séance gardée se relit pareil."""
    session = blocks_of((4, 3, 2))
    session["exercices"] = [session["exercices"][4], {**session["exercices"][0], "circuit": 9}, session["exercices"][2]]
    kept = renfo_seances.clean(session)
    assert [e.get("circuit") for e in kept["exercices"]] == [0, None, 1]
    assert [c["tours"] for c in kept["circuits"]] == [2, 3] and renfo_seances.clean(kept) == {**kept}
    # une séance gardée avant les blocs : son circuit devient un bloc de tous ses exercices
    old = renfo_seances.clean({**SESSION, "circuit": {"tours": 4, "repos_s": 90}})
    assert old["circuits"] == [{"tours": 4, "repos_s": 90, "cote_s": 10}] and [e["circuit"] for e in old["exercices"]] == [0, 0, 0] and "circuit" not in old
    # et une séance proposée avant les blocs part toujours sur la montre avec ses tours
    item = renfo_seances.to_item(SESSION)
    before = garmin_training.build({**item, "circuit": {"tours": 3, "repos_min": 1}}, None)["segments"][0]["steps"]
    assert [s.get("repeatValue") for s in before] == [None, 3, None]


def test_balance_counts_one_set_per_round():
    """Dans un bloc, chaque exercice se fait autant de fois qu'il y a de tours : le bilan compte celles-là."""
    assert renfo_seances.composed_balance(blocks_of((4, 4, 2), loose=True))["series"] == 4 * 2 + 4 * 2 + 2 * 2 + 2
    half = renfo_seances.as_done({"exercices": [{"nom": "Squat", "series": 3, "circuit": 1}], "circuits": [{"tours": 9}, {"tours": 5}]})
    assert half["exercices"][0]["series"] == 5 and renfo_seances.as_done(half) == half
    assert renfo_seances.as_done(None) == {"exercices": [], "circuits": []}


def test_blocks_last_as_long_as_they_take():
    """La durée annoncée au calendrier : chaque tour, ses transitions et ses repos."""
    item = renfo_seances.to_item({**blocks_of((4,)), "exercices": [{"nom": "Planche", "reps": "30 s", "recup_s": 15, "circuit": 0},
                                                                  {"nom": "Gainage", "reps": "45 s", "recup_s": 15, "circuit": 0}]})
    assert appariement.estimated_minutes(item["blocs"]) == 4 * (0.5 + 0.25 + 0.75 + 1)


def sided(seconds=None, *, loose=False):
    """Squat, puis mollets sur une jambe : dans un bloc de 3 tours, ou en séries."""
    side = {} if seconds is None else {"cote_s": seconds}
    exercises = [{"nom": "Squat", "series": 2, "reps": "12", "recup_s": 15}, {"nom": "Élévations des mollets sur une jambe", "series": 2,
                                                                          "reps": "15 par jambe", "recup_s": 45}]
    return {"titre": "Mollets", "echauffement": False, "etirements": False, **(side if loose else {}),
            "exercices": exercises if loose else [{**e, "circuit": 0} for e in exercises],
            **({} if loose else {"circuits": [{"tours": 3, "repos_s": 60, **side}]})}


def told(steps):
    return [s["description"].split(" · ")[1] if s["intensity"] == "INTERVAL" else (s["description"].split(" · ")[0], s["durationValue"]) for s in steps]


@pytest.mark.parametrize("loose", [False, True])
def test_the_watch_leaves_time_to_change_sides(loose):
    """15 à gauche, 10 s pour se replacer, 15 à droite : dans Garmin Connect comme dans le .fit. Réglable, et 0 pour enchaîner."""
    item = renfo_seances.to_item(sided(20, loose=loose))
    item["blocs"] = club.clean_blocks(item["blocs"])                       # comme au relais
    loop = garmin_training.build(item, None)["segments"][0]["steps"][-1]
    assert told(loop["steps"])[-4:] == ["jambe gauche", ("Change de côté", 20), "jambe droite", ("Récup", 45) if loose else ("Repos du tour", 60)]
    fit = workout_fit.decode(workout_fit.build(item, None))["workout_step_mesgs"]
    change = next(i for i, s in enumerate(fit) if "Change" in (s.get("wkt_step_name") or s.get("notes") or ""))
    assert fit[change]["duration_time"] == 20 and fit[change]["intensity"] == "rest"
    # sans le dire (une séance gardée avant ce réglage) : 10 s ; à zéro, elle enchaîne comme avant
    before = garmin_training.build(renfo_seances.to_item(sided(loose=loose)), None)["segments"][0]["steps"][-1]
    assert ("Change de côté", 10) in told(before["steps"])
    straight = garmin_training.build(renfo_seances.to_item(sided(0, loose=loose)), None)["segments"][0]["steps"][-1]
    assert told(straight["steps"])[-3:-1] == ["jambe gauche", "jambe droite"]


def test_changing_sides_is_written_and_counted():
    item = renfo_seances.to_item(sided(20))
    assert deroule.commentaire(item, None).split("\n")[0] == "• Bloc 1 : 3 tours, 1 min de repos après chacun, 20 s pour changer de côté"
    assert deroule.lignes(renfo_seances.to_item(sided(20, loose=True)), None)[1].endswith("récup 45 s, 20 s pour changer de côté")
    planks = {**sided(30), "exercices": [{"nom": "Planche latérale", "reps": "45 s par côté", "circuit": 0}]}
    assert appariement.estimated_minutes(renfo_seances.to_item(planks)["blocs"]) == 3 * (0.75 + 0.5 + 0.75 + 1)
