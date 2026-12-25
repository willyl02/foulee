"""« Supprimer mon compte » dans Foulée en ligne : fermé aussitôt, effacé sept jours plus tard, et d'ici là on peut le garder,
tel qu'il était."""

import json
import re
import shutil
from datetime import datetime, timedelta

import pytest
from test_enligne import ADMIN, PASSWORD, account_id, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_enligne_donnees import fill, pupil
from test_js_pieges import _module
from test_notifications import mails  # noqa: F401 (la fixture)
from test_retours_en_ligne import confirm

from foulee import db, enligne_depart
from foulee.relais import club, departs, espaces, garmin, garmin_recus, notifs, sauvegarde, store

GONE = "/api/en-ligne/compte/supprimer"


@pytest.fixture
def clock(monkeypatch):
    time = {"now": datetime(2026, 11, 20, 14, 0)}           # hors des heures calmes : les e-mails partent aussitôt
    monkeypatch.setattr(notifs, "SYNC", True)
    monkeypatch.setattr(store, "local_now", lambda: time["now"])
    return time


def body(mail):
    return " ".join(mail.get_body(("plain",)).get_content().split())


def leave(client, password=PASSWORD):
    return client.post(GONE, json={"mot_de_passe": password})


def sign_in(server, ident, password=PASSWORD):  # noqa: F811
    client = browser(server)
    return client, client.post("/connexion", data={"identifiant": ident, "mot_de_passe": password})


def keep(client, page):
    token = re.search(r'name="jeton" value="([^"]+)"', page.text).group(1)
    return client.post("/compte/garder", data={"jeton": token})


def row_of(ident):
    with store.session() as conn:
        return store.find(conn, ident)


def test_the_password_is_asked_again(server, clock):  # noqa: F811
    lea = pupil(server)
    told = lea.get("/api/en-ligne/compte/depart").json()
    assert told == {"possible": True, "efface_le": "2026-11-27", "coach": "Simon C.", "eleves": 0, "claude": False, "courriel": None}
    assert leave(lea, "").status_code == 400 and "Mot de passe incorrect" in leave(lea, "pas-le-bon-du-tout").json()["detail"]
    assert row_of("lea")["actif"] == 1 and lea.get("/api/bootstrap").status_code == 200
    assert [leave(lea, "encore-un-essai").status_code for _ in range(4)][-1] == 429
    assert leave(lea).status_code == 429                    # la session volée ne devine pas le mot de passe
    assert browser(server).post(GONE, json={"mot_de_passe": PASSWORD}).status_code == 401


def test_the_account_closes_at_once(server, clock, mails):  # noqa: F811
    lea, phone, simon = pupil(server), None, login(server, "simon")
    phone = login(server, "lea")
    simon.get("/api/bootstrap")
    me, boss = account_id("lea"), account_id("simon")
    fill()
    confirm("lea"), confirm("simon")
    with store.session() as conn:
        conn.execute("INSERT INTO claude_jetons(empreinte, compte_id, client_id, genre, lot, scopes, expire, depuis) "
                     "VALUES ('x', ?, 'c', 'acces', 'l', '', 9e12, ?)", (me, store.now()))
        assert [s["nom"] for s in store.students(conn, boss)] == ["Léa M."]
    assert lea.get("/api/en-ligne/compte/depart").json()["claude"] is True
    done = leave(lea)
    assert done.status_code == 200 and done.json() == {"efface_le": "2026-11-27", "courriel": "l•••@exemple.fr"}
    # plus personne n'entre : ni ici, ni sur son téléphone, ni Claude ; et son coach ne voit plus rien d'elle
    for client in (lea, phone):
        assert client.get("/api/bootstrap").status_code == 401
    with store.session() as conn:
        assert store.students(conn, boss) == []
        assert conn.execute("SELECT COUNT(*) FROM claude_jetons").fetchone()[0] == 0
        assert departs.pending(conn, me)["efface_le"] == "2026-11-27 14:00:00"
    assert espaces.exists(me)                                # rien n'est encore effacé
    to_lea, to_simon = (next(m for m in mails if m["To"] == f"{who}@exemple.fr") for who in ("lea", "simon"))
    assert "vendredi 27 novembre" in to_lea["Subject"] and "Le garder" in body(to_lea) and "app.foulee.test" in body(to_lea)
    assert "Léa M. a supprimé son compte" in to_simon["Subject"]
    # l'appli installée, elle aussi, le dit
    refused = browser(server, "relais.foulee.test").post("/api/v1/connexion", json={"identifiant": "lea", "mot_de_passe": PASSWORD})
    assert refused.status_code == 403 and "27 novembre" in refused.json()["detail"]


def test_until_then_everything_comes_back(server, clock, mails):  # noqa: F811
    lea, simon = pupil(server), login(server, "simon")
    me, boss = account_id("lea"), account_id("simon")
    fill()
    confirm("lea"), confirm("simon")
    with store.session() as conn:
        club.set_accord(conn, me, {"seances": True})
        club.post(conn, store.find(conn, "lea"), f"eleve-{me}", "Je décale à jeudi ?")
    leave(lea)
    clock["now"] += timedelta(days=6, hours=23)
    assert departs.purge() == 0
    client, page = sign_in(server, "lea", "pas-le-bon-du-tout")
    assert page.status_code == 401 and "s'efface" not in page.text       # rien n'est dit sans le mot de passe
    client, page = sign_in(server, "lea")
    assert page.status_code == 200 and "vendredi 27 novembre" in page.text and "Le garder" in page.text
    assert client.get("/api/bootstrap").status_code == 401               # le mot de passe ne suffit pas : il faut le dire
    mails.clear()
    back = keep(client, page)
    assert back.status_code == 303 and back.headers["location"] == "/"
    client.headers["X-Foulee"] = "1"
    boot = client.get("/api/bootstrap").json()
    assert boot["en_ligne"]["compte"]["role"] == "eleve" and boot["volumes"]["activities"] == 2
    assert client.get("/api/coach").json()["compte"]["coach"]["nom"] == "Simon C."
    with store.session() as conn:
        assert departs.pending(conn, me) is None and club.get_accord(conn, me)["seances"] is True
        assert conn.execute("SELECT texte FROM messages").fetchone()[0] == "Je décale à jeudi ?"
        assert [s["nom"] for s in store.students(conn, boss)] == ["Léa M."]
    assert {m["To"]: m["Subject"] for m in mails} == {"lea@exemple.fr": "Foulée : ton compte est rouvert",
                                                      "simon@exemple.fr": "Foulée : Léa M. garde son compte"}
    assert keep(client, page).status_code == 400                          # le bouton ne sert qu'une fois
    assert simon.get("/api/bootstrap").status_code == 200


def test_after_seven_days_nothing_is_left(server, clock, mails):  # noqa: F811
    lea = pupil(server)
    me, boss = account_id("lea"), account_id("simon")
    fill()
    confirm("lea")
    with store.session() as conn:
        account = store.find(conn, "lea")
        club.post(conn, account, f"eleve-{me}", "Rien que pour toi")
        club.post(conn, account, "groupe", "À samedi !")
    leave(lea)
    mails.clear()
    clock["now"] += timedelta(days=7, minutes=1)
    # la semaine passée, le mot de passe n'ouvre plus rien, même si le ménage n'est pas encore passé
    assert "Le garder" not in sign_in(server, "lea")[1].text
    assert departs.purge() == 1 and departs.purge() == 0
    assert row_of("lea") is None and not espaces.exists(me)
    with store.session() as conn:
        assert [r["texte"] for r in conn.execute("SELECT texte FROM messages")] == ["À samedi !"]
        assert club.read_thread(conn, store.find(conn, "simon"), "groupe")["messages"][0]["auteur"]["nom"] == "Compte supprimé"
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            columns = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")} & {"compte_id", "eleve_id", "auteur_id"}
            for column in columns:
                assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (me,)).fetchone()[0] == 0, table
    last, = mails
    assert last["To"] == "lea@exemple.fr" and "effacé" in last["Subject"]
    assert sign_in(server, "lea")[1].status_code == 401 and boss


def test_the_runners_of_a_coach_keep_their_account(server, clock, mails):  # noqa: F811
    lea = pupil(server)
    simon = login(server, "simon")
    me, boss = account_id("lea"), account_id("simon")
    confirm("lea"), confirm("simon")
    with store.session() as conn:
        code = store.create_invitation(conn, boss)["code"]
        club.set_accord(conn, me, {"seances": True})
    assert simon.get("/api/en-ligne/compte/depart").json()["eleves"] == 1
    mails.clear()
    leave(simon)
    told = next(m for m in mails if m["To"] == "lea@exemple.fr")
    assert "Simon C. quitte Foulée" in told["Subject"] and "vendredi 27 novembre" in body(told)
    # elle le lit aussi dans Foulée ; ses séances et sa conversation restent là, au cas où il revienne
    relay = browser(server, "relais.foulee.test")
    token = relay.post("/api/v1/connexion", json={"identifiant": "lea", "mot_de_passe": PASSWORD}).json()["jeton"]
    mine = relay.get("/api/v1/moi/coach", headers={"Authorization": f"Bearer {token}"}).json()
    assert mine["coach"]["efface_le"] == "2026-11-27" and mine["accord"]["seances"] is True
    # son code d'invitation ne fait plus entrer personne, et on ne peut plus le choisir
    with store.session() as conn:
        with pytest.raises(store.RelayError):
            store.invitation_kind(conn, code)
        assert "Simon C." not in [c["nom"] for c in store.coaches(conn)]
    clock["now"] += timedelta(days=8)
    assert departs.purge() == 1
    lea.get("/api/bootstrap")
    state = lea.get("/api/bootstrap").json()["en_ligne"]
    assert state["compte"]["role"] == "solo" and state["coach"]["reponse"]["parti"] is True and state["coach"]["reponse"]["nom"] == "Simon C."
    assert espaces.exists(me)


def test_a_coach_who_left_meanwhile(server, clock):  # noqa: F811
    """Elle revient, mais son coach, lui, n'est plus là : elle retrouve son compte, sans coach."""
    lea, simon = pupil(server), login(server, "simon")
    leave(lea), leave(simon)
    client, page = sign_in(server, "lea")
    assert keep(client, page).status_code == 303
    row = row_of("lea")
    assert (row["actif"], row["role"], row["coach_id"]) == (1, "solo", None)
    assert client.get("/api/bootstrap").json()["en_ligne"]["coach"]["reponse"]["nom"] == "Simon C."


def test_someone_must_stay_to_run_foulee(server, clock):  # noqa: F811
    william = login(server, ADMIN)
    told = william.get("/api/en-ligne/compte/depart").json()
    assert told["possible"] is False and "seul administrateur" in told["raison"]
    res = leave(william)
    assert res.status_code == 400 and "seul administrateur" in res.json()["detail"] and row_of(ADMIN)["actif"] == 1
    with store.session() as conn:
        store.create_account(conn, ident="second", name="Second A.", password=PASSWORD, role="coach", admin=True)
    assert leave(william).status_code == 200


def test_what_the_watch_still_sends_waits_without_being_read(server, clock, monkeypatch):  # noqa: F811
    lea = pupil(server, coach=None)
    me = account_id("lea")
    with store.session() as conn:
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees) VALUES (?, 'u1', ?, ?, 1)",
                     (me, garmin._cipher().encrypt(b"{}").decode(), store.now()))
    steps = {"userId": "u1", "calendarDate": "2026-11-21", "durationInSeconds": 86400}
    leave(lea)
    garmin_recus.process({"dailies": [{**steps, "summaryId": "d1", "steps": 8000}]})

    def seen():
        with espaces.using(me), db.session(readonly=True) as conn:
            return [r["value"] for r in conn.execute("SELECT value FROM daily WHERE metric = 'steps'")]

    assert seen() == []
    client, page = sign_in(server, "lea")
    keep(client, page)
    assert seen() == [8000]                                   # il revient : rien ne manque
    garmin_recus.process({"dailies": [{**steps, "summaryId": "d1", "steps": 9000}]})
    assert seen() == [9000]


def test_a_forgotten_password_does_not_lock_the_way_back(server, clock, mails):  # noqa: F811
    lea = pupil(server)
    confirm("lea")
    leave(lea)
    mails.clear()
    client = browser(server)
    asked = client.post("/mot-de-passe-oublie", data={"identifiant": "lea@exemple.fr"})
    token = re.search(r'name="jeton" value="([^"]+)"', asked.text).group(1)
    code = re.search(r"\b\d{6}\b", mails[0]["Subject"]).group()
    new = "un-tout-nouveau-mot-de-passe"
    changed = client.post("/mot-de-passe-oublie/changer", data={"jeton": token, "code_email": code, "mot_de_passe": new, "mot_de_passe2": new})
    assert "C'est fait" in changed.text
    client, page = sign_in(server, "lea", new)
    assert "Le garder" in page.text and keep(client, page).status_code == 303


def test_the_admin_sees_it_and_can_reopen(server, clock):  # noqa: F811
    lea, william = pupil(server), login(server, ADMIN)
    me = account_id("lea")
    leave(lea)
    card = next(c for c in william.get("/api/en-ligne/admin").json()["comptes"] if c["id"] == me)
    assert card["efface_le"] == "2026-11-27" and card["actif"] is False
    assert william.put(f"/api/en-ligne/admin/comptes/{me}", json={"actif": True}).status_code == 200
    row = row_of("lea")
    assert row["actif"] == 1 and row["role"] == "eleve" and row["coach_id"] == account_id("simon")
    clock["now"] += timedelta(days=30)
    assert departs.purge() == 0 and row_of("lea") is not None


def test_a_restored_backup_does_not_bring_anyone_back(server, clock):  # noqa: F811
    lea, tom = pupil(server), pupil(server, "tom", "Tom B.")
    me, him = account_id("lea"), account_id("tom")
    before = sauvegarde.create(["relais", "espaces"])
    leave(lea), leave(tom)
    clock["now"] += timedelta(days=2)
    client, page = sign_in(server, "tom")
    keep(client, page)                                        # lui a changé d'avis
    clock["now"] += timedelta(days=6)
    assert departs.purge() == 1
    sauvegarde.restore(before.name, ["relais", "espaces"])
    with store.session() as conn:
        assert store.find(conn, "lea")["actif"] == 0 and store.find(conn, "tom")["actif"] == 1
    assert departs.purge() == 1 and not espaces.exists(me) and row_of("lea") is None
    assert row_of("tom")["id"] == him and espaces.exists(him)


def test_the_page_says_who_and_when(server, clock):  # noqa: F811
    simple = enligne_depart.closing_page({"nom": "Léa M.", "identifiant": "lea", "efface_le": "2027-01-01 14:00:00"}, "jeton")
    text = simple.body.decode()
    assert "vendredi 1er janvier" in text and "« lea »" in text.replace("\u00a0", " ") and 'action="/compte/garder"' in text


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_the_windows_say_what_happens(tmp_path):
    out = _module(tmp_path, """
      const { contents, leavingSteps, weight } = await import("./js/mon-compte.js");
      console.log(JSON.stringify([
        contents({ seances: 412, jours: 1, parcours: 7, messages: 0 }),
        contents({ seances: 0, jours: 0, parcours: 0, messages: 0 }),
        weight({ fichiers: 412, poids: 190e6 }), weight({ fichiers: 0, poids: 5000 }),
        leavingSteps({ efface_le: "2027-01-01", coach: "Chloé <b>", eleves: 0, claude: true }),
        leavingSteps({ efface_le: "2027-01-01", coach: null, eleves: 2, claude: false })]));
    """)
    full, empty, heavy, light, runner, coach = json.loads(out.replace("\u202f", " ").replace("\u00a0", " "))
    assert full == "Dedans : 412 séances, 1 jour de mesures et 7 parcours, tes réglages et la fiche de ton compte."
    assert "tes réglages" in empty and (heavy, light) == ("412 fichiers, jusqu'à 190 Mo", "moins de 1 Mo")
    assert "vendredi 1er janvier" in runner and "Foulée prévient Chloé &lt;b&gt;" in runner and "Claude n'y a plus accès" in runner
    assert "tes 2 élèves" in coach and "Claude" not in coach and "ne se défait pas" in coach
