"""Ce que Garmin pousse sur le relais (Health et Activity API) : réponse immédiate, accord du coureur, chiffrement,
mises à jour remplacées, fichiers FIT, déconnexion, et les envois qui ne viennent pas de Garmin."""

import base64
import json

import pytest

from foulee import cli
from foulee.relais import garmin, garmin_recus, store
from test_relais_garmin import ADDRESS, PASSWORD, accept, fake, join, relay, token  # noqa: F401

USER = "garmin-user-1"  # l'identifiant que donne le faux Garmin
FILE_URL = "https://apis.garmin.com/wellness-api/rest/activityFile?id=42&token=abc"


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(garmin_recus, "FILE_GAP", 0)


def linked(relay, fake, *, consent=True):
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    accept(relay, fake, relay.post("/api/v1/garmin/relier", headers=lucas).json()["adresse"])
    if consent:
        res = relay.put("/api/v1/garmin/donnees", headers=lucas, json={"accepte": True})
        assert res.status_code == 200 and res.json()["donnees"] is True
    return lucas, lucas_id


def daily(steps, duration=86400):
    return {"userId": USER, "summaryId": "x1-6a2b", "calendarDate": "2026-11-28", "steps": steps,
            "durationInSeconds": duration, "restingHeartRateInBeatsPerMinute": 48}


def stored(account_id):
    with store.session() as conn:
        rows = conn.execute("SELECT * FROM garmin_recus WHERE compte_id = ? ORDER BY type", (account_id,)).fetchall()
        return [(row["type"], row["cle"], row["jour"], garmin_recus.load(row)) for row in rows]


def test_nothing_is_kept_without_consent(relay, fake):
    lucas, lucas_id = linked(relay, fake, consent=False)
    status = relay.get("/api/v1/garmin", headers=lucas).json()
    assert status["donnees"] is False and status["recus"] == 0
    res = relay.post("/garmin/push/dailies", json={"dailies": [daily(4200)]})
    assert res.status_code == 200
    assert stored(lucas_id) == []
    # un coureur inconnu du relais : jeté aussi, et Garmin reçoit quand même son 200
    res = relay.post("/garmin/push/sleeps", json={"sleeps": [{"userId": "quelqu-un-d-autre", "summaryId": "s"}]})
    assert res.status_code == 200


def test_consent_keeps_encrypts_and_replaces_updates(relay, fake):
    lucas, lucas_id = linked(relay, fake)
    assert relay.post("/garmin/push/dailies", json={"dailies": [daily(4200, 43200)]}).status_code == 200
    assert relay.post("/garmin/push/dailies", json={"dailies": [daily(11873)]}).status_code == 200
    ((kind, key, day, content),) = stored(lucas_id)
    assert (kind, key, day) == ("dailies", "x1-6a2b", "2026-11-28") and content["steps"] == 11873
    with store.session() as conn:
        raw = conn.execute("SELECT contenu FROM garmin_recus").fetchone()[0]
    assert "11873" not in raw and "restingHeart" not in raw  # chiffré en base
    assert relay.get("/api/v1/garmin", headers=lucas).json()["recus"] == 1

    # un jour sans calendarDate : le début, à l'heure de la montre
    relay.post("/garmin/push/activities", json={"activities": [{
        "userId": USER, "summaryId": "1001", "startTimeInSeconds": 1795905000, "startTimeOffsetInSeconds": 3600,
        "activityType": "RUNNING", "distanceInMeters": 10012.5}]})
    days = {kind: day for kind, _, day, _ in stored(lucas_id)}
    assert days["activities"] == "2026-11-28"

    # retirer l'accord : plus rien n'entre, et ce qui est arrivé reste (l'effacer se demande : test_delier.py)
    res = relay.put("/api/v1/garmin/donnees", headers=lucas, json={"accepte": False})
    assert res.json()["donnees"] is False
    relay.post("/garmin/push/dailies", json={"dailies": [daily(15000)]})
    assert {kind: content.get("steps") for kind, _, _, content in stored(lucas_id)} == {"activities": None, "dailies": 11873}
    assert space_values(lucas_id)[0]["steps"] == 11873


def test_fit_file_is_downloaded_once_from_garmin_only(relay, fake, monkeypatch):
    lucas, lucas_id = linked(relay, fake)
    calls = []

    def download(url, headers):
        calls.append((url, headers))
        return 200, b"\x0e\x10FIT-contenu"

    monkeypatch.setattr(garmin_recus, "file_transport", download)
    announce = {"userId": USER, "summaryId": "1001-file", "fileType": "FIT", "callbackURL": FILE_URL,
                "startTimeInSeconds": 1795905000, "activityType": "RUNNING", "manual": False}
    assert relay.post("/garmin/push/activity-files", json={"activityFiles": [announce]}).status_code == 200
    ((url, headers),) = calls
    assert url == FILE_URL and headers["Authorization"].startswith("Bearer acces-")
    files = {kind: content for kind, _, _, content in stored(lucas_id)}
    assert base64.b64decode(files["fit"]["data"]) == b"\x0e\x10FIT-contenu"
    assert files["activityFiles"]["callbackURL"] == FILE_URL

    # une adresse qui n'est pas celle de Garmin n'est jamais suivie
    for bad in ("https://evil.example/wellness-api/rest/activityFile?id=1", "http://apis.garmin.com/wellness-api/rest/activityFile",
                "https://apis.garmin.com/autre-chose", "https://user@apis.garmin.com/wellness-api/rest/activityFile"):
        relay.post("/garmin/push/activity-files", json={"activityFiles": [{**announce, "callbackURL": bad}]})
    assert len(calls) == 1


def test_deregistration_and_permission_change(relay, fake):
    lucas, lucas_id = linked(relay, fake)
    relay.post("/garmin/push/dailies", json={"dailies": [daily(4200)]})
    relay.post("/garmin/push/user-permissions", json={"userPermissionsChange": [{
        "userId": USER, "summaryId": "p1", "permissions": ["ACTIVITY_EXPORT", "WORKOUT_IMPORT"],
        "changeTimeInSeconds": 1795905000}]})
    with store.session() as conn:
        granted = conn.execute("SELECT autorisations FROM garmin_liens").fetchone()[0]
    assert json.loads(granted) == ["ACTIVITY_EXPORT", "WORKOUT_IMPORT"]

    fake.registered = False                               # il a retiré Foulée dans Garmin Connect
    relay.post("/garmin/push/deregistrations", json={"deregistrations": [{"userId": USER}]})
    assert relay.get("/api/v1/garmin", headers=lucas).json()["relie"] is False
    relay.post("/garmin/push/dailies", json={"dailies": [daily(15000)]})
    assert space_values(lucas_id)[0]["steps"] == 4200     # la liaison tombe, ses données restent, et plus rien n'entre


def test_refused_requests(relay, fake, monkeypatch):
    assert relay.post("/garmin/push/epochs", json={"epochs": []}).status_code == 404       # type non déclaré
    assert relay.post("/garmin/push/dailies", content=b"pas du json").status_code == 400
    assert relay.post("/garmin/push/dailies", json={"autre": 1}).status_code == 400
    assert relay.get("/garmin/push/dailies").status_code == 404

    monkeypatch.setenv("FOULEE_GARMIN_PUSH_IPS", "203.0.113.0/24, 198.51.100.7")
    body = {"dailies": []}
    assert relay.post("/garmin/push/dailies", json=body).status_code == 403
    assert relay.post("/garmin/push/dailies", json=body, headers={"cf-connecting-ip": "192.0.2.9"}).status_code == 403
    assert relay.post("/garmin/push/dailies", json=body, headers={"cf-connecting-ip": "203.0.113.40"}).status_code == 200
    assert relay.post("/garmin/push/dailies", json=body, headers={"cf-connecting-ip": "198.51.100.7"}).status_code == 200


def test_big_bodies_are_accepted_for_garmin_only(relay, fake):
    lucas, lucas_id = linked(relay, fake)
    samples = {str(15 * i): 60 + i % 40 for i in range(5760)}  # une journée de FC toutes les 15 s
    big = {"dailies": [{**daily(9000), "timeOffsetHeartRateSamples": samples}]}
    assert len(json.dumps(big)) > 64 * 1024
    assert relay.post("/garmin/push/dailies", json=big).status_code == 200
    assert stored(lucas_id)[0][3]["timeOffsetHeartRateSamples"]["86385"] == 60 + 5759 % 40
    assert relay.post("/api/v1/connexion", content=b"x" * (65 * 1024),
                      headers={"content-type": "application/json"}).status_code == 413


def test_consent_needs_a_link(relay, fake):
    sophie = token(relay, "sophie")
    lucas, _ = join(relay, sophie, "lucas", "Lucas B.")
    res = relay.put("/api/v1/garmin/donnees", headers=lucas, json={"accepte": True})
    assert res.status_code == 400 and "Relie d'abord" in res.json()["detail"]


def test_cli_summary_and_consent(relay, fake, monkeypatch, capsys):
    lucas, lucas_id = linked(relay, fake, consent=False)
    assert cli.main(["relais", "garmin", "recus"]) == 0
    assert "lucas — pas d'accord" in capsys.readouterr().out

    monkeypatch.setattr("builtins.input", lambda _: "oui")
    assert cli.main(["relais", "garmin", "donnees", "lucas"]) == 0
    relay.post("/garmin/push/hrv", json={"hrv": [{"userId": USER, "summaryId": "h1", "calendarDate": "2026-11-28",
                                                  "lastNightAvg": 44}]})
    capsys.readouterr()
    assert cli.main(["relais", "garmin", "recus"]) == 0
    out = capsys.readouterr().out
    assert "lucas — accord donné — 1 hrv" in out and "lastNightAvg" not in out

    monkeypatch.setattr("builtins.input", lambda _: "non")
    assert cli.main(["relais", "garmin", "donnees", "lucas"]) == 0
    assert "Ce qu'il a déjà dans Foulée y reste" in capsys.readouterr().out
    relay.post("/garmin/push/dailies", json={"dailies": [daily(4200)]})
    assert [kind for kind, *_ in stored(lucas_id)] == ["hrv"]
    assert cli.main(["relais", "garmin", "donnees", "personne"]) == 1


def test_older_relay_database_gets_the_new_columns():
    import sqlite3

    path = store.db_path()
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE comptes (id INTEGER PRIMARY KEY, identifiant TEXT NOT NULL UNIQUE, nom TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('coach', 'eleve', 'solo')), admin INTEGER NOT NULL DEFAULT 0,
        coach_id INTEGER REFERENCES comptes(id) ON DELETE CASCADE, mot_de_passe TEXT NOT NULL,
        actif INTEGER NOT NULL DEFAULT 1, cree_le TEXT NOT NULL, derniere_connexion TEXT);
        CREATE TABLE garmin_liens (compte_id INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
        garmin_user TEXT NOT NULL, jetons TEXT NOT NULL, relie_le TEXT NOT NULL,
        coach_peut_envoyer INTEGER NOT NULL DEFAULT 1);
        INSERT INTO comptes VALUES (1, 'lucas', 'Lucas', 'eleve', 0, NULL, 'x', 1, '2026-11-01', NULL);
        INSERT INTO garmin_liens VALUES (1, 'u1', 'scelle', '2026-11-02', 1);""")
    conn.commit()
    conn.close()
    with store.session() as conn:
        row = conn.execute("SELECT * FROM garmin_liens").fetchone()
        assert row["donnees"] == 0 and row["autorisations"] is None and row["coach_peut_envoyer"] == 1


def test_cli_last_push_and_permissions(relay, fake, monkeypatch, capsys):
    lucas, lucas_id = linked(relay, fake, consent=False)
    assert cli.main(["relais", "garmin", "recus"]) == 0
    assert "Garmin n'a encore rien envoyé" in capsys.readouterr().out
    relay.post("/garmin/push/dailies", json={"dailies": [daily(4200)]})
    assert cli.main(["relais", "garmin", "recus"]) == 0
    out = capsys.readouterr().out
    assert "Dernier envoi de Garmin" in out and "(dailies)" in out and "0 gardé(s), 1 jeté(s)" in out

    # relié du temps où l'appli n'envoyait que des séances : il manque la santé et les activités
    assert cli.main(["relais", "garmin", "verifier", "lucas"]) == 1
    out = capsys.readouterr().out
    assert "WORKOUT_IMPORT" in out and "Il manque HEALTH_EXPORT, ACTIVITY_EXPORT" in out
    fake.permissions = ["WORKOUT_IMPORT", "HEALTH_EXPORT", "ACTIVITY_EXPORT"]
    assert cli.main(["relais", "garmin", "verifier", "lucas"]) == 0
    assert "✓ Santé et activités autorisées" in capsys.readouterr().out
    with store.session() as conn:
        assert json.loads(conn.execute("SELECT autorisations FROM garmin_liens").fetchone()[0])[-1] == "ACTIVITY_EXPORT"


# ------------------------------------------------------- l'espace du compte
SLEEP_START = 1795815000      # 2026-11-27 21:30 UTC, 22:30 à la montre
RUN_START = 1795856400        # 2026-11-28 09:00 UTC, 10:00 à la montre


def space_values(account_id, day="2026-11-28"):
    from foulee import db
    from foulee.relais import espaces

    with espaces.using(account_id), db.session(readonly=True) as conn:
        daily = {r["metric"]: r["value"] for r in conn.execute("SELECT metric, value FROM daily WHERE date = ?", (day,))}
        runs = [dict(r) for r in conn.execute("SELECT * FROM activities")]
    return daily, runs


def push_day(relay):
    day = "2026-11-28"
    relay.post("/garmin/push/dailies", json={"dailies": [{
        **daily(11873), "activeKilocalories": 650, "bmrKilocalories": 1700, "averageStressLevel": -1,
        "moderateIntensityDurationInSeconds": 1200, "vigorousIntensityDurationInSeconds": 1800,
        "maxStressLevel": 80, "bodyBatteryChargedValue": 45, "bodyBatteryDrainedValue": 50}]})
    relay.post("/garmin/push/sleeps", json={"sleeps": [{
        "userId": USER, "summaryId": "s1", "calendarDate": day, "startTimeInSeconds": SLEEP_START,
        "startTimeOffsetInSeconds": 3600, "durationInSeconds": 28800, "deepSleepDurationInSeconds": 5400,
        "lightSleepDurationInSeconds": 14400, "remSleepInSeconds": 6000, "awakeDurationInSeconds": 3000,
        "overallSleepScore": {"value": 87, "qualifierKey": "GOOD"}, "timeOffsetSleepSpo2": {"0": 95, "60": 93},
        "timeOffsetSleepRespiration": {"60": 15.3, "120": 12.7}}]})
    relay.post("/garmin/push/hrv", json={"hrv": [
        {"userId": USER, "summaryId": f"h{i}", "calendarDate": f"2026-11-{28 - i:02d}", "lastNightAvg": 40 + i % 5,
         "lastNight5MinHigh": 70} for i in range(14)]})
    relay.post("/garmin/push/stress-details", json={"stressDetails": [{
        "userId": USER, "summaryId": "st1", "calendarDate": day,
        "timeOffsetBodyBatteryValues": {"0": 30, "3600": 80, "7200": 62},
        "bodyBatteryActivityEventList": [{"eventType": "SLEEP", "bodyBatteryImpact": 50},
                                         {"eventType": "ACTIVITY", "bodyBatteryImpact": -12}]}]})
    relay.post("/garmin/push/user-metrics", json={"userMetrics": [{"userId": USER, "summaryId": "u1",
                                                                   "calendarDate": day, "vo2Max": 52.0,
                                                                   "fitnessAge": 38}]})
    relay.post("/garmin/push/body-compositions", json={"bodyComps": [
        {"userId": USER, "summaryId": "b1", "measurementTimeInSeconds": RUN_START - 3000,
         "measurementTimeOffsetInSeconds": 3600, "weightInGrams": 70800},
        {"userId": USER, "summaryId": "b2", "measurementTimeInSeconds": RUN_START - 1000,
         "measurementTimeOffsetInSeconds": 3600, "weightInGrams": 71200, "bodyFatInPercent": 14.5}]})
    relay.post("/garmin/push/pulse-ox", json={"pulseox": [
        {"userId": USER, "summaryId": "p1", "calendarDate": day, "timeOffsetSpo2Values": {"0": 97, "60": 95}},
        {"userId": USER, "summaryId": "p2", "calendarDate": day, "timeOffsetSpo2Values": {"0": 92}}]})
    relay.post("/garmin/push/respiration", json={"allDayRespiration": [
        {"userId": USER, "summaryId": "r1", "startTimeInSeconds": RUN_START, "startTimeOffsetInSeconds": 3600,
         "timeOffsetEpochToBreaths": {"0": 14.0, "60": 16.0}}]})
    relay.post("/garmin/push/hydration", json={"hydration": [
        {"userId": USER, "summaryId": "w1", "calendarDate": day, "fluidIntakeInML": 500},
        {"userId": USER, "summaryId": "w2", "calendarDate": day, "fluidIntakeInML": 750}]})


def run_summary():
    return {"userId": USER, "summaryId": "5001", "activityId": 5001, "activityName": "Footing", "activityType": "RUNNING",
            "startTimeInSeconds": RUN_START, "startTimeOffsetInSeconds": 3600, "durationInSeconds": 300,
            "distanceInMeters": 960.0, "averageHeartRateInBeatsPerMinute": 150, "deviceName": "Forerunner 970"}


def fit_announce():
    return {"userId": USER, "summaryId": "5001-file", "activityId": 5001, "fileType": "FIT", "callbackURL": FILE_URL,
            "startTimeInSeconds": RUN_START, "activityType": "RUNNING", "manual": False}


def serve_fit(monkeypatch):
    import datetime as dt

    from fake_garmin import make_fit

    content = make_fit(dt.datetime(2026, 11, 28, 9, 0, tzinfo=dt.timezone.utc), minutes=5, effect=(3.4, 1.2, 145.0))
    monkeypatch.setattr(garmin_recus, "file_transport", lambda url, headers: (200, content))


def test_received_data_lands_in_the_account_space(relay, fake, monkeypatch):
    lucas, lucas_id = linked(relay, fake)
    push_day(relay)
    serve_fit(monkeypatch)
    relay.post("/garmin/push/activities", json={"activities": [run_summary()]})
    relay.post("/garmin/push/activity-files", json={"activityFiles": [fit_announce()]})

    values, (run,) = space_values(lucas_id)
    expected = {"steps": 11873, "cal_total": 2350, "int_minutes": 80, "stress_max": 80, "bb_charged": 45,
                "sleep_s": 25800, "sleep_score": 87, "sleep_spo2_avg": 94, "sleep_spo2_min": 93, "sleep_resp": 14,
                "hrv_night": 40, "hrv_high": 70, "bb_min": 30, "bb_max": 80, "bb_last": 62, "bb_sleep_gain": 50,
                "bb_activity_cost": 12, "vo2max": 52, "fitness_age": 38, "weight_kg": 71.2, "body_fat_pct": 14.5,
                "spo2_avg": 94.7, "spo2_min": 92, "resp_avg": 15, "resp_min": 14, "resp_max": 16,
                "hydration_ml": 1250}
    assert {k: values.get(k) for k in expected} == expected
    assert "stress_avg" not in values                       # -1 chez Garmin : pas assez de mesures
    assert values["hrv_week"] == 42 and values["hrv_bl_low"] <= values["hrv_bl_high"] and "hrv_status" in values
    assert run["id"] == "garmin:5001" and run["sport"] == "course" and run["start_local"] == "2026-11-28 10:00:00"
    assert run["has_streams"] == 1 and run["te_aerobic"] == 3.4 and run["te_anaerobic"] == 1.2
    assert run["garmin_load"] == 145 and json.loads(run["extra"])["appareil"] == "Forerunner 970"

    # le même jour renvoyé, plus complet : remplacé, pas additionné
    relay.post("/garmin/push/dailies", json={"dailies": [{**daily(12500), "bmrKilocalories": 1700}]})
    assert space_values(lucas_id)[0]["steps"] == 12500

    # délier ne perd rien
    relay.delete("/api/v1/garmin", headers=lucas)
    values, (run,) = space_values(lucas_id)
    assert values["steps"] == 12500 and values["sleep_score"] == 87 and run["has_streams"] == 1


def test_fit_before_its_summary_and_withdrawn_consent(relay, fake, monkeypatch):
    lucas, lucas_id = linked(relay, fake)
    serve_fit(monkeypatch)
    relay.post("/garmin/push/activity-files", json={"activityFiles": [fit_announce()]})
    assert space_values(lucas_id)[1] == []                 # le fichier attend son résumé
    relay.post("/garmin/push/activities", json={"activities": [run_summary()]})
    (run,) = space_values(lucas_id)[1]
    assert run["has_streams"] == 1 and run["te_aerobic"] == 3.4

    # son accord retiré, un fichier annoncé ne se télécharge plus ; celui d'avant reste
    relay.put("/api/v1/garmin/donnees", headers=lucas, json={"accepte": False})
    monkeypatch.setattr(garmin_recus, "file_transport", lambda url, headers: pytest.fail("rien ne doit partir chez Garmin"))
    relay.post("/garmin/push/activity-files", json={"activityFiles": [fit_announce()]})
    assert space_values(lucas_id)[1] == [run]


def test_replay_and_account_deletion(relay, fake):
    from foulee.relais import espaces

    lucas, lucas_id = linked(relay, fake)
    push_day(relay)
    espaces.erase(lucas_id)
    assert cli.main(["relais", "garmin", "rejouer", "lucas"]) == 0
    assert space_values(lucas_id)[0]["steps"] == 11873
    relay.post("/api/v1/moi/quitter", headers=lucas, json={"mot_de_passe": PASSWORD})
    assert not espaces.exists(lucas_id)


@pytest.fixture
def trimmed(relay, fake, monkeypatch):
    """Une séance de Campus : le fichier envoyé à l'appli du club n'a plus ses étapes, celui de Garmin Connect les a toujours."""
    from types import SimpleNamespace

    import test_etapes as run

    from foulee import db, sync, vault
    from foulee.garmin import client, seances
    from foulee.relais import espaces

    asked = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def download_activity(self, ident):
            asked.append(ident)
            return run.activity_fit()

    monkeypatch.setattr(client, "GarminSession", Session)
    monkeypatch.setattr(garmin_recus, "file_transport", lambda url, headers: (200, run.activity_fit(steps=None)))
    monkeypatch.setattr(sync, "disabled_sources", None)
    _, account = linked(relay, fake)
    start = int(run.START.timestamp())
    summary, announce = {**run_summary(), "startTimeInSeconds": start}, {**fit_announce(), "startTimeInSeconds": start}

    def note(change=None):
        """La fiche de la séance suivie ; ``change`` : la remplacer (celle d'une version d'avant)."""
        with espaces.using(account), db.session() as conn:
            if change:
                conn.execute("UPDATE garmin_workouts SET json = ? WHERE id = 'activite:garmin:5001'", (json.dumps(change),))
            return seances.followed(conn, ["garmin:5001"])["garmin:5001"]

    def key():
        with espaces.using(account):
            vault.set_key("GCDC_cle-inventee")

    return SimpleNamespace(asked=asked, note=note, key=key, push=lambda: relay.post("/garmin/push/activities", json={"activities": [summary]}),
                           push_file=lambda: relay.post("/garmin/push/activity-files", json={"activityFiles": [announce]}))


def test_the_full_file_comes_back_at_once_for_who_gave_an_api_key(trimmed, monkeypatch):
    """Avec sa clé API, le membre retrouve ses allures visées en rentrant, sans attendre sa prochaine synchro."""
    from foulee import sync

    trimmed.push()
    trimmed.push_file()
    assert trimmed.asked == [] and trimmed.note()["_source"] == "tours"    # sans clé, la durée de chaque étape, sans l'allure visée
    trimmed.key()
    monkeypatch.setattr(sync, "disabled_sources", lambda: {"garmin"})
    trimmed.push()
    assert trimmed.asked == []                             # l'administrateur a retiré la clé API
    monkeypatch.setattr(sync, "disabled_sources", None)
    trimmed.push()
    assert trimmed.asked == ["5001"] and trimmed.note()["_source"] == "fit"
    trimmed.push()
    assert trimmed.asked == ["5001"]


def test_after_an_update_the_month_is_read_again_without_a_sync(trimmed):
    """La séance du jour gardait son « 12 × 2 min 20 » jusqu'à la prochaine synchro avec la clé, et pour toujours chez qui n'en a pas."""
    from foulee import enligne

    trimmed.push()
    trimmed.push_file()
    before = {"_source": "intervalles", "_v": 2, "workoutSegments": [{"segmentOrder": 1, "workoutSteps": []}]}
    trimmed.note(before)
    assert enligne.reread_sessions(pause=0) == 1 and trimmed.asked == []
    assert trimmed.note()["_source"] == "tours" and enligne.reread_sessions(pause=0) == 0      # relue une fois, pas à chaque démarrage
    trimmed.note(before)
    trimmed.key()
    assert enligne.reread_sessions(pause=0) == 1 and trimmed.asked == ["5001"] and trimmed.note()["_source"] == "fit"
    assert enligne.reread_sessions(pause=0) == 0 and trimmed.asked == ["5001"]
