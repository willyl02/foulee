"""Le récap du dimanche (Foulée en ligne) : ce qu'il dit, à qui et quand il part, et comment on l'arrête."""

import re
from datetime import date, datetime

import pytest
from test_enligne import PASSWORD, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_notifications import mails  # noqa: F401 (la fixture)

from foulee import coach, db, enligne_recap
from foulee.relais import courriel, espaces, notifs, store

SUNDAY = date(2026, 11, 22)


def run(conn, day, km, minutes, sport="course"):
    ident = f"garmin:{day}{sport}{km}"
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, distance_m, duration_s, moving_s, avg_hr) "
                 "VALUES (?, 'garmin', ?, ?, ?, ?, 'Séance', ?, ?, ?, 152)",
                 (ident, ident, f"2026-11-{day:02d} 08:00:00", f"2026-11-{day:02d}", sport, km * 1000, minutes * 60, minutes * 60))


def planned(conn, day, title, sport="course", kind="seance"):
    conn.execute("INSERT INTO calendar_events(date, all_day, title, kind, sport, uid) VALUES (?, 1, ?, ?, ?, ?)",
                 (day if isinstance(day, str) else f"2026-11-{day:02d}", title, kind, sport, f"{title}{day}"))


def test_the_week_in_five_lines():
    with db.session() as conn:
        for day, km, minutes in ((16, 8, 45), (18, 10.4, 52), (22, 16, 88)):
            run(conn, day, km, minutes)
        run(conn, 20, 0, 40, sport="renfo")
        planned(conn, 16, "Footing 45 min")
        planned(conn, 17, "Natation", sport="natation")
        planned(conn, 18, "Côtes (coach)")
        planned(conn, 22, "Sortie longue 1 h 30")
        planned(conn, 24, "6 × 800 m à 95 % VMA")
        planned(conn, 26, "Footing 50 min")
        db.set_setting(conn, "objectif", {"nom": "Semi de Paris", "date": "2027-01-10", "distance_km": 21.1})
        text = enligne_recap.lines(conn, SUNDAY)
    assert text == [
        "Ta semaine : 3 séances faites sur 4 prévues, 1 en plus, 34,4 km de course.",
        "La plus longue : dimanche, 16 km en 1 h 28.",
        "Manquée : « Natation », mardi.",
        "La semaine prochaine : 2 séances, dont « 6 × 800 m à 95 % VMA » mardi.",
        "« Semi de Paris » : dans 7 semaines.",
    ]
    # une boîte mail n'est pas faite pour des données de santé
    assert not re.search(r"bpm|152|sommeil|VFC", " ".join(text), re.I)


def test_what_is_missing_is_not_made_up():
    with db.session() as conn:
        # ni séance, ni rien de prévu : pas d'e-mail pour ne rien dire
        assert enligne_recap.lines(conn, SUNDAY) == []
        run(conn, 21, 30, 75, sport="velo")
        run(conn, 19, 0, 40, sport="renfo")
        assert enligne_recap.lines(conn, SUNDAY) == ["Ta semaine : 2 séances, 1 h 55.", "La plus longue : samedi, 1 h 15 de vélo."]
        # prévue dimanche, pas encore reçue de la montre : ni faite, ni manquée
        planned(conn, 22, "Sortie longue 1 h 30")
        planned(conn, "2026-11-29", "10 km du Lac", kind="course")
        planned(conn, 25, "Footing 40 min")
        assert enligne_recap.lines(conn, SUNDAY) == [
            "Ta semaine : 2 séances, 1 h 55.",
            "La plus longue : samedi, 1 h 15 de vélo.",
            "Pas encore reçue : « Sortie longue 1 h 30 », prévue dimanche. Si tu l'as faite, synchronise ta montre.",
            "La semaine prochaine : 2 séances, dont ta course « 10 km du Lac » dimanche.",
        ]


@pytest.fixture(autouse=True)
def same_process(request, monkeypatch):
    """L'espace du membre parle au relais : ici, dans le même processus."""
    if "server" not in request.fixturenames:
        return
    relay = browser(request.getfixturevalue("server"), "relais.foulee.test")

    def through(method, url, *, headers, payload):
        res = relay.request(method, url, headers=headers, json=payload)
        return res.status_code, res.json()

    monkeypatch.setattr(coach, "transport", through)


def test_the_first_line_stays_kind():
    with db.session() as conn:
        planned(conn, 17, "Seuil 3 × 10 min")
        assert enligne_recap.lines(conn, SUNDAY)[:2] == ["Ta semaine : pas de séance enregistrée, sur 1 prévue.",
                                                         "Manquée : « Seuil 3 × 10 min », mardi."]
        run(conn, 21, 12, 60)
        assert enligne_recap.lines(conn, SUNDAY)[0] == "Ta semaine : 1 séance, 12 km de course, mais pas celle qui était prévue."
        planned(conn, 18, "Côtes")
        assert enligne_recap.lines(conn, SUNDAY)[0] == "Ta semaine : 1 séance, 12 km de course, mais aucune des 2 prévues."
        # un essai demandé le mercredi : ce qui est prévu ensuite n'est ni manqué, ni en retard
        planned(conn, 20, "Footing 45 min")
        text = enligne_recap.lines(conn, SUNDAY, date(2026, 11, 18))
        assert "Footing" not in " ".join(text) and "Manquée : « Seuil 3 × 10 min », mardi." in text
        planned(conn, 22, "Sortie longue 1 h 30")
        planned(conn, 24, "Footing 40 min")
        db.set_setting(conn, "objectif", {"nom": "Semi de Paris", "date": "2026-12-02", "distance_km": 21.1})
        run(conn, 19, 0, 40, sport="renfo")
        text = enligne_recap.lines(conn, SUNDAY)
        assert len(text) == 5 and "Manquées" in text[2] and "Pas encore reçue" in text[2] and text[4] == "« Semi de Paris » : dans 10 jours."


def member(server, *, verified=True):  # noqa: F811
    with store.session() as conn:
        lea = store.create_account(conn, ident="lea", name="Léa M.", password=PASSWORD, role="solo")["id"]
        if verified:
            notifs.signup_email(conn, lea, "lea@exemple.fr", verified=True)
    client = login(server, "lea")
    client.get("/api/bootstrap")
    with espaces.using(lea), db.session() as conn:
        run(conn, 18, 10, 52)
    return lea, client


def ask(client, on=True):
    return client.put("/api/coach/r/notifications", json={"recap": {"actif": on}})


def test_it_leaves_once_a_week_to_those_who_asked(server, mails):  # noqa: F811
    lea, client = member(server)
    evening = datetime(2026, 11, 22, 20, 0)
    assert client.get("/api/coach/r/notifications").json()["recap"] == {"possible": True, "actif": False}
    assert enligne_recap.send_due(evening) == 0            # personne ne l'a demandé
    assert ask(client).json()["recap"]["actif"] is True
    assert enligne_recap.send_due(datetime(2026, 11, 22, 19, 59)) == 0 and enligne_recap.send_due(datetime(2026, 11, 21, 21, 0)) == 0
    assert enligne_recap.send_due(evening) == 1 and enligne_recap.send_due(datetime(2026, 11, 22, 20, 5)) == 0
    mail = mails[-1]
    assert mail["To"] == "lea@exemple.fr" and mail["Subject"] == "Ta semaine du 16 au 22 novembre"
    text = mail.get_body(("plain",)).get_content()
    assert "Ta semaine : 1 séance, 10 km de course." in text and "Ne plus le recevoir : https://app.foulee.test/recap/arret?c=" in text
    assert mail["List-Unsubscribe"].startswith("<https://app.foulee.test/recap/arret?c=") and mail["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    # le lundi matin ne sert qu'à rattraper un serveur arrêté la veille au soir
    assert enligne_recap.send_due(datetime(2026, 11, 23, 8, 0)) == 0
    with espaces.using(lea), db.session() as conn:
        planned(conn, "2026-11-30", "Footing 40 min")
    assert enligne_recap.send_due(datetime(2026, 11, 30, 8, 0)) == 1 and mails[-1]["Subject"] == "Ta semaine du 23 au 29 novembre"
    assert enligne_recap.send_due(datetime(2026, 12, 7, 12, 0)) == 0   # lundi midi : trop tard, la semaine est passée


def test_it_needs_a_confirmed_address_and_a_space(server, mails):  # noqa: F811
    lea, client = member(server, verified=False)
    refused = ask(client)
    assert refused.status_code == 400 and "Confirme d'abord ton adresse" in refused.json()["detail"]
    with store.session() as conn:  # un élève resté sur la version installée : ses séances ne sont pas ici
        away = store.create_account(conn, ident="paul", name="Paul", password=PASSWORD, role="solo")
        notifs.signup_email(conn, away["id"], "paul@exemple.fr", verified=True)
        row = store.find(conn, "paul")
        assert notifs.page(conn, row)["recap"]["possible"] is False
        with pytest.raises(store.RelayError):
            notifs.save_settings(conn, row, {"recap": {"actif": True}})
        # retirer son adresse arrête aussi le récap
        notifs.signup_email(conn, lea, "lea@exemple.fr", verified=True)
        notifs.save_settings(conn, store.find(conn, "lea"), {"recap": {"actif": True}})
        assert notifs.save_settings(conn, store.find(conn, "lea"), {"email": {"retirer": True}})["recap"]["actif"] is False


def test_the_link_in_the_mail_stops_it(server, mails):  # noqa: F811
    lea, client = member(server)
    ask(client)
    enligne_recap.send_due(datetime(2026, 11, 22, 20, 0))
    link = mails[-1]["List-Unsubscribe"].strip("<>").split("foulee.test", 1)[1]
    active = lambda: client.get("/api/coach/r/notifications").json()["recap"]["actif"]  # noqa: E731
    visitor = browser(server)
    # l'antivirus d'une boîte mail ouvre les liens tout seul : la page s'ouvre sans rien arrêter
    assert "Arrêter le récap" in visitor.get(link).text and active() is True
    done = visitor.post(link, data={"List-Unsubscribe": "One-Click"})
    assert done.status_code == 200 and "C'est fait" in done.text and active() is False
    assert enligne_recap.send_due(datetime(2026, 11, 29, 20, 0)) == 0
    assert visitor.post("/recap/arret?c=nimporte-quoi").status_code == 404


def test_quiet_hours_and_a_mail_service_in_trouble(server, mails, monkeypatch):  # noqa: F811
    lea, client = member(server)
    ask(client)
    client.put("/api/coach/r/notifications", json={"calme": {"actif": True, "debut": "19:00", "fin": "06:30"}})
    assert enligne_recap.send_due(datetime(2026, 11, 22, 20, 0)) == 0      # de nuit : il attend la fin de ses heures calmes
    monkeypatch.setattr(courriel, "send", lambda *a, **k: (_ for _ in ()).throw(courriel.MailError("en panne")))
    assert [enligne_recap.send_due(datetime(2026, 11, 23, 6, 30 + n)) for n in range(4)] == [1, 1, 1, 0]  # trois essais, pas plus


def test_try_it_now(server, mails, monkeypatch):  # noqa: F811
    lea, client = member(server)
    monkeypatch.setattr(store, "local_now", lambda: datetime(2026, 11, 19, 10, 0))
    done = client.post("/api/coach/r/notifications/essai", json={"canal": "recap"})
    assert done.status_code == 200, done.text
    assert "Ta semaine : 1 séance, 10 km de course." in mails[-1].get_body(("plain",)).get_content()
    again = [client.post("/api/coach/r/notifications/essai", json={"canal": "recap", "n": n}).status_code for n in range(5)]
    assert again == [200, 200, 200, 200, 400] and len(mails) == 5
