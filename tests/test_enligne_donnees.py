"""« Télécharger mes données » dans Foulée en ligne : un .zip que chacun emporte, lisible sans Foulée. Tout ce qui est à lui,
rien de ce qui est aux autres, et aucun secret."""

import base64
import csv
import io
import json
import re
import zipfile
from xml.etree import ElementTree

from test_enligne import PASSWORD, account_id, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_retours_en_ligne import BUG, confirm, picture

from foulee import atelier, calendrier, config, db, enligne_donnees, profile, vault
from foulee.parcours import mes_parcours
from foulee.relais import club, espaces, notifs, store

ZIP = "/api/en-ligne/mes-donnees.zip"
LINE = [[49.04 + i / 1000, 3.4, 60 + i] for i in range(30)]
SECRETS = ("jeton-withings-tres-secret", "https://connect.garmin.com/calendrier-tres-secret.ics")


def pupil(server, ident="lea", name="Léa M.", coach="simon"):  # noqa: F811
    with store.session() as conn:
        role, boss = ("eleve", store.find(conn, coach)["id"]) if coach else ("solo", None)
        store.create_account(conn, ident=ident, name=name, password=PASSWORD, role=role, coach_id=boss)
    client = login(server, ident)
    client.get("/api/bootstrap")
    return client


def fill(ident="lea"):
    """L'espace d'une coureuse : deux séances, trois jours de mesures, une séance prévue, un parcours."""
    with espaces.using(account_id(ident)), db.session() as conn:
        add = "INSERT INTO activities(id, source, source_id, start_local, date, sport, name, description, distance_m, duration_s, "\
              "moving_s, avg_hr, max_hr, avg_speed, elev_gain_m, te_aerobic, hr_zones, extra) VALUES (?, 'garmin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        conn.execute(add, ("garmin:1", "1", "2026-12-21 18:05:00", "2026-12-21", "course", "Footing du soir", "Un peu ; de vent\nbelle nuit",
                           10550, 3725, 3700, 148, 171, 2.85, 84, 3.1, "[600, 1800, 1000, 300, 25]",
                           json.dumps({"appareil": "Garmin Forerunner 970", "gct": 245, "bb_impact": -7, "lieu": "Bourg-Lac"})))
        conn.execute(add, ("garmin:2", "2", "2026-12-23 07:00:00", "2026-12-23", "renfo", "=HYPERLINK(\"http://x\")", None,
                           None, 2400, 2400, 110, 140, None, None, None, None, json.dumps({"sets": 9})))
        conn.execute("INSERT INTO laps(activity_id, idx, duration_s, distance_m, avg_hr, avg_speed) VALUES ('garmin:1', 0, 351, 1000, 140, 2.849)")
        conn.execute("INSERT INTO exercises(activity_id, idx, category, name, sets, reps, duration_s, max_kg, volume_kg) "
                     "VALUES ('garmin:2', 0, 'squat', 'goblet_squat', 3, 30, 120, 12.5, 375)")
        conn.execute("INSERT INTO ressentis(activity_id, rpe, note, modifie_le) VALUES ('garmin:1', 7, 'Dur sur la fin', '2026-12-21 20:00:00')")
        for day, metric, value in (("2026-12-21", "sleep_s", 27120), ("2026-12-21", "resting_hr", 47), ("2026-12-21", "sleep_start_h", 23.75),
                                   ("2026-12-22", "sleep_s", 25200), ("2026-12-22", "weight_kg", 61.4), ("2026-12-23", "steps", 9120)):
            db.put_daily(conn, day, {metric: value})
        conn.execute("INSERT INTO calendar_events(date, all_day, title, kind, sport, uid) VALUES ('2026-12-26', 1, 'Seuil 3 × 10 min', 'seance', 'course', 'x1')")
        mes_parcours.save(conn, {"nom": "Tour du lac : l'été", "points": LINE, "sol": "c" * (len(LINE) - 1)})
        atelier.save(conn, [{"id": "a1", "titre": "Côtes courtes", "sport": "course", "consigne": "",
                             "blocs": [{"genre": "corps", "nom": "Côte", "repetitions": 8, "duree_min": 0.5, "recup_min": 1}]}])
        db.set_setting(conn, "vma_kmh", 15.5)
        # ce qui ne sort jamais
        calendrier.save_url(SECRETS[1])
        vault.set_secret("withings", SECRETS[0])


def unzip(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip" and response.headers["cache-control"] == "no-store"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    return {info.filename: archive.read(info) for info in archive.infolist()}


def table(content):
    """Ouvert comme le ferait Excel en français : UTF-8 annoncé, point-virgule, virgule décimale."""
    assert content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig")), delimiter=";"))
    return [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]


def test_everything_a_runner_takes_away(server):  # noqa: F811
    lea, simon = pupil(server), login(server, "simon")
    fill()
    me = account_id("lea")
    with store.session() as conn:
        account = store.find(conn, "lea")
        club.post(conn, account, f"eleve-{me}", "Je décale à jeudi ?")
        club.post(conn, store.find(conn, "simon"), f"eleve-{me}", "Oui, bonne idée.")
        club.post(conn, account, "groupe", "À samedi !")
        club.set_accord(conn, me, {"seances": True, "sante": False})
    confirm("lea")
    assert lea.post("/api/en-ligne/retours", json={**BUG, "captures": [picture()]}).status_code == 200
    assert simon.get("/api/bootstrap").status_code == 200

    told = lea.get("/api/en-ligne/mes-donnees").json()
    assert (told["seances"], told["jours"], told["parcours"], told["messages"], told["fichiers"]) == (2, 3, 1, 3, 0)
    res = lea.get(ZIP)
    assert "foulee-mes-donnees-" in res.headers["content-disposition"] and res.headers["content-disposition"].startswith("attachment")
    files = unzip(res)

    read_me = files["Lis-moi.txt"].decode("utf-8-sig")
    assert "santé" in read_me and "Séances.csv" in read_me and "Garmin Forerunner 970" in read_me
    run, gym = table(files["Séances.csv"])
    assert run["Date"] == "2026-12-21" and run["Heure"] == "18:05" and run["Sport"] == "Course à pied" and run["Nom"] == "Footing du soir"
    assert run["Distance (km)"] == "10,55" and run["Durée d'activité (h:mm:ss)"] == "1:02:05" and run["Allure moyenne (h:mm:ss au km)"] == "0:05:51"
    assert run["Description"] == "Un peu ; de vent\nbelle nuit" and run["Ressenti (1 à 10)"] == "7" and run["Mon mot"] == "Dur sur la fin"
    assert run["Montre"] == "Garmin Forerunner 970" and run["Temps en zone FC 2 (h:mm:ss)"] == "0:30:00"
    assert run["Temps de contact au sol (ms)"] == "245" and gym["Séries de renfo"] == "9"
    assert run["Effet des séances sur la Body Battery"] == "-7"       # un nombre négatif reste un nombre
    assert "Puissance moyenne (W)" not in run                 # une colonne que rien ne remplit n'encombre pas le tableau
    assert gym["Nom"].startswith("'=HYPERLINK")                # le nom d'une séance n'est pas une formule qu'Excel exécute
    lap, = table(files["Tours.csv"])
    assert (lap["Séance"], lap["Tour"], lap["Distance (km)"], lap["Allure (h:mm:ss au km)"]) == ("Footing du soir", "1", "1", "0:05:51")
    squat, = table(files["Renfo.csv"])
    assert squat["Séries"] == "3" and squat["Charge max (kg)"] == "12,5" and squat["Exercice"]
    nights = table(files["Sommeil et récupération.csv"])
    assert [n["Date"] for n in nights] == ["2026-12-21", "2026-12-22"]
    assert nights[0]["Durée de sommeil (h:mm:ss)"] == "7:32:00" and nights[0]["Heure de coucher"] == "23:45" and nights[1]["FC de repos (bpm)"] == ""
    days = table(files["Mesures du jour.csv"])
    assert {d["Date"]: (d["Poids (kg)"], d["Pas (pas)"] if "Pas (pas)" in d else d["Pas"]) for d in days} \
        == {"2026-12-22": ("61,4", ""), "2026-12-23": ("", "9120")}
    event, = table(files["Calendrier.csv"])
    assert (event["Date"], event["Titre"], event["Type"]) == ("2026-12-26", "Seuil 3 × 10 min", "séance")

    name, = [n for n in files if n.startswith("Parcours/") and n.endswith(".gpx")]
    assert "Tour du lac" in name and not set(':"<>|?*\\') & set(name)
    assert len(ElementTree.fromstring(files[name]).findall(".//{http://www.topografix.com/GPX/1/1}trkpt")) == len(LINE)
    kept, = table(files["Parcours/Mes parcours.csv"])
    assert kept["Nom"] == "Tour du lac : l'été" and kept["Distance (km)"] == "3,22" and kept["Dénivelé positif (m)"] == "29"

    talk = table(files["Messages.csv"])
    assert [(m["De"], m["Message"]) for m in talk if m["Conversation"] != "Fil du groupe"] \
        == [("Léa M.", "Je décale à jeudi ?"), ("Simon C.", "Oui, bonne idée.")]
    assert [m["Message"] for m in talk if m["Conversation"] == "Fil du groupe"] == ["À samedi !"]
    asked, = table(files["Un bug, une idée.csv"])
    assert asked["Titre"] == BUG["titre"] and len([n for n in files if n.startswith("Captures/")]) == 1

    settings = json.loads(files["Réglages et vues.json"])
    assert settings["reglages"]["vma_kmh"] == 15.5 and settings["vues"]
    assert lea.post("/api/reglages/import", json={"donnees": settings}).status_code == 200      # et il se reprend dans Foulée
    assert json.loads(files["Séances de l'Atelier.json"])["course"][0]["titre"] == "Côtes courtes"
    identity = files["Mon compte.txt"].decode("utf-8-sig")
    assert "lea@exemple.fr" in identity and "élève de Simon C." in identity and "Léa M." in identity
    assert "tes séances" in identity.lower()                   # ce qu'elle partage avec son coach
    assert "- navigateur, depuis" in identity and "- Foulée en ligne" not in identity

    everything = b"\n".join(files.values()).decode("utf-8", "replace")
    with store.session() as conn:
        row = store.find(conn, "lea")
        topic = notifs.settings(conn, me)["ntfy"]["sujet"]
    with espaces.using(me):
        token = vault.get_secret("relais")
    for secret in (*SECRETS, row["mot_de_passe"], topic, token):
        assert secret and secret not in everything
    assert not [n for n in files if n.startswith(("Fichiers de la montre/", "Données brutes/"))]


def test_a_coach_takes_his_work_not_the_health_of_his_runners(server):  # noqa: F811
    pupil(server)
    me, boss = account_id("lea"), account_id("simon")
    simon = login(server, "simon")
    simon.get("/api/bootstrap")
    blocks = [{"genre": "echauffement", "nom": "Échauffement", "duree_min": 20},
              {"genre": "corps", "nom": "VMA", "repetitions": 10, "distance_m": 400, "pct_vma": 100, "recup_min": 1}]
    with store.session() as conn:
        coach = store.find(conn, "simon")
        conn.execute("INSERT INTO propositions(coach_id, eleve_id, date, titre, sport, contenu, cree_le, modifie_le) VALUES (?,?,?,?,?,?,?,?)",
                     (boss, me, "2026-12-27", "VMA 10 × 400 m", "course", json.dumps({"blocs": blocks, "consigne": "Souple"}), store.now(), store.now()))
        conn.execute("INSERT INTO modeles(coach_id, titre, sport, contenu, cree_le) VALUES (?, 'Ma VMA', 'course', ?, ?)",
                     (boss, json.dumps({"blocs": blocks}), store.now()))
        conn.execute("INSERT INTO partages(eleve_id, contenu, recu_le) VALUES (?, ?, ?)",
                     (me, json.dumps({"seances": [{"cle": "k", "date": "2026-12-24", "nom": "Séance privée de Léa", "fc_moy": 151}]}), store.now()))
        club.post(conn, coach, f"eleve-{me}", "Belle séance !")
    files = unzip(simon.get(ZIP))
    sent, = table(files["Coach/Séances proposées.csv"])
    assert (sent["Date"], sent["Élève"], sent["Titre"]) == ("2026-12-27", "Léa M.", "VMA 10 × 400 m")
    assert sent["Contenu"] == "Échauffement 20 min, VMA 10 × 400 m à 100 % de VMA (récup 1 min)" and sent["Consigne"] == "Souple"
    assert json.loads(files["Coach/Modèles.json"])[0]["titre"] == "Ma VMA"
    assert [m["Message"] for m in table(files["Messages.csv"])] == ["Belle séance !"]
    everything = b"\n".join(files.values()).decode("utf-8", "replace")
    assert "Séance privée de Léa" not in everything
    assert not re.search(r"\b151\b", everything)             # un nombre à part : les identifiants des tuiles sont tirés au hasard
    # et elle, de son côté, emporte ce que son coach lui a proposé
    mine, = table(unzip(login(server, "lea").get(ZIP))["Séances de mon coach.csv"])
    assert mine["Titre"] == "VMA 10 × 400 m" and mine["Coach"] == "Simon C."


def test_the_watch_files_come_with_the_box(server):  # noqa: F811
    lea = pupil(server, coach=None)
    fill()
    with espaces.using(account_id("lea")), db.session() as conn:
        (config.fit_dir() / "1.fit").write_bytes(b"\x0e\x10FIT" * 500)
        conn.execute("UPDATE activities SET fit_path = ? WHERE id = 'garmin:1'", (str(config.fit_dir() / "1.fit"),))
        conn.execute("INSERT INTO raw(source, kind, key, fetched_at, payload) VALUES ('garmin', 'sleep', '2026-12-21', ?, ?)",
                     (db.now_iso(), json.dumps({"sleepTimeInSeconds": 27120})))
        buffer = io.BytesIO(base64.b64decode(picture().split(",")[1]))
        profile.photo_path().write_bytes(buffer.getvalue())
    told = lea.get("/api/en-ligne/mes-donnees").json()
    assert told["fichiers"] == 1 and told["poids"] >= 2500
    light = unzip(lea.get(ZIP))
    assert "Photo de profil.jpg" in light and not [n for n in light if n.endswith((".fit", ".jsonl"))]
    files = unzip(lea.get(f"{ZIP}?complet=1"))
    name, = [n for n in files if n.endswith(".fit")]
    assert name == "Fichiers de la montre/2026-12-21 Footing du soir.fit" and files[name] == b"\x0e\x10FIT" * 500
    line = json.loads(files["Données brutes/garmin sleep.jsonl"].decode().splitlines()[0])
    assert line["cle"] == "2026-12-21" and line["contenu"]["sleepTimeInSeconds"] == 27120
    assert set(light) < set(files)


def test_each_his_own(server, monkeypatch):  # noqa: F811
    lea, tom = pupil(server, coach=None), pupil(server, "tom", "Tom B.", coach=None)
    fill()
    assert browser(server).get(ZIP).status_code == 401
    # un espace vide donne quand même un fichier qui s'ouvre, sans tableau vide ni rien de Léa
    files = unzip(tom.get(ZIP))
    assert set(files) == {"Lis-moi.txt", "Mon compte.txt", "Réglages et vues.json"} and "Léa" not in files["Mon compte.txt"].decode()
    monkeypatch.setattr(enligne_donnees, "PER_HOUR", 2)
    assert [lea.get(ZIP).status_code for _ in range(3)] == [200, 200, 429]
    assert tom.get(ZIP).status_code == 200                      # chacun son compte
