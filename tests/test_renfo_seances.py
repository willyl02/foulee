"""Mes séances de renfo (0.8.2) : composées dans Foulée, gardées, en .fit et sur la montre par le relais."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from foulee import coach, db, garmin_training, renfo, renfo_seances, workout_fit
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
