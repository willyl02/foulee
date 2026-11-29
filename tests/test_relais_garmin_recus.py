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

    # retirer l'accord efface tout
    res = relay.put("/api/v1/garmin/donnees", headers=lucas, json={"accepte": False})
    assert res.json()["donnees"] is False and res.json()["recus"] == 0 and stored(lucas_id) == []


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

    relay.post("/garmin/push/deregistrations", json={"deregistrations": [{"userId": USER}]})
    status = relay.get("/api/v1/garmin", headers=lucas).json()
    assert status["relie"] is False and status["recus"] == 0 and stored(lucas_id) == []


def test_unlinking_erases_what_was_received(relay, fake):
    lucas, lucas_id = linked(relay, fake)
    relay.post("/garmin/push/sleeps", json={"sleeps": [{"userId": USER, "summaryId": "s1",
                                                        "calendarDate": "2026-11-28"}]})
    assert len(stored(lucas_id)) == 1
    relay.delete("/api/v1/garmin", headers=lucas)
    assert stored(lucas_id) == []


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
    assert stored(lucas_id) == []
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
