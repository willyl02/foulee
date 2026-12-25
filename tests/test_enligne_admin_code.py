"""Le code par e-mail pour entrer dans l'administration : un mot de passe volé ne suffit plus. L'appareil est retenu 30
jours, et une commande sur le serveur dépanne quand l'e-mail n'arrive pas."""

import re
from datetime import timedelta

import pytest
from test_enligne import ADMIN, PASSWORD, account_id, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_notifications import mails  # noqa: F401 (la fixture)
from test_retours_en_ligne import confirm

from foulee import cli, enligne_admin_code
from foulee.relais import notifs, store

DEVICE = enligne_admin_code.COOKIE
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"


def stranger(server):  # noqa: F811
    """L'administrateur connecté (ou celui qui a son mot de passe), sur un appareil jamais vu."""
    client = login(server, ADMIN)
    client.cookies.delete(DEVICE)
    client.headers["User-Agent"] = CHROME
    return client


def body(mail):
    return mail.get_body(("plain",)).get_content()


def code_of(mail):
    return re.search(r"\b\d{6}\b", mail["Subject"]).group()


def enter(client, code):
    return client.post("/admin/code", data={"code": code})


def test_a_new_device_needs_the_code_sent_by_mail(server, mails):  # noqa: F811
    confirm(ADMIN)
    client = stranger(server)
    asked = client.get("/admin")
    assert asked.status_code == 200 and "Un code pour entrer" in asked.text and "État du serveur" not in asked.text
    assert "a•••@exemple.fr" in asked.text and f"{ADMIN}@exemple.fr" not in asked.text     # l'adresse, à moitié cachée
    assert [m["To"] for m in mails] == [f"{ADMIN}@exemple.fr"] and code_of(mails[0]) not in asked.text
    client.get("/admin")
    assert len(mails) == 1                                                                 # recharger n'en renvoie pas
    # sans le code, rien ne passe : ni les comptes, ni les sauvegardes, ni les messages des membres
    for method, path in (("GET", "/api/en-ligne/admin"), ("GET", "/api/en-ligne/admin/sauvegardes"), ("GET", "/api/en-ligne/admin/retours"),
                         ("PUT", "/api/en-ligne/admin/service"), ("DELETE", f"/api/en-ligne/admin/comptes/{account_id('simon')}"),
                         ("GET", "/api/en-ligne/admin/acces")):
        res = client.request(method, path, json={} if method == "PUT" else None)
        assert res.status_code == 403 and "code" in res.json()["detail"] and res.headers["x-foulee-code"] == "1", path
    # Foulée de tous les jours, lui, ne demande rien
    assert client.get("/api/bootstrap").status_code == 200
    wrong = enter(client, "000000" if code_of(mails[0]) != "000000" else "111111")
    assert wrong.status_code == 400 and "4 essais" in wrong.text
    done = enter(client, f" {code_of(mails[0])[:3]} {code_of(mails[0])[3:]} ")
    assert done.status_code == 303 and done.headers["location"] == "/admin" and DEVICE in done.cookies
    assert "État du serveur" in client.get("/admin").text and client.get("/api/en-ligne/admin").status_code == 200
    # et l'administrateur l'apprend, au cas où ce ne serait pas lui
    assert len(mails) == 2 and mails[1]["To"] == f"{ADMIN}@exemple.fr"
    assert "Chrome sur Windows" in body(mails[1]) and "mot de passe" in body(mails[1])
    # le même code ne sert pas deux fois
    other = stranger(server)
    other.get("/admin")
    assert enter(other, code_of(mails[0])).status_code == 400


def test_a_code_belongs_to_the_browser_that_asked(server, mails):  # noqa: F811
    confirm(ADMIN)
    owner, thief = stranger(server), stranger(server)
    owner.get("/admin")
    code = code_of(mails[0])
    assert enter(thief, code).status_code == 400                    # il n'en a pas demandé
    thief.get("/admin")
    assert enter(thief, code).status_code == 400                    # ni celui d'un autre navigateur
    assert enter(owner, code).status_code == 303
    # un compte ordinaire n'a rien à faire ici, et ne fait partir aucun e-mail
    simon = login(server, "simon")
    count = len(mails)
    assert simon.get("/admin").status_code == 403 and enter(simon, code).status_code == 403
    assert simon.post("/admin/code/renvoyer").status_code == 403 and len(mails) == count
    assert browser(server).post("/admin/code", data={"code": code}).headers["location"] == "/connexion"


def test_five_tries_then_a_new_code_and_five_codes_an_hour(server, mails):  # noqa: F811
    confirm(ADMIN)
    client = stranger(server)
    client.get("/admin")
    good = code_of(mails[0])
    bad = f"{(int(good) + 1) % 10 ** 6:06d}"
    for _ in range(5):
        last = enter(client, bad)
    assert "Demande un nouveau code" in last.text
    assert enter(client, good).status_code == 400                   # le bon, trop tard
    for n in range(2, 6):
        res = client.post("/admin/code/renvoyer")
        assert res.status_code == 200 and "Nouveau code envoyé" in res.text and len(mails) == n
    assert enter(client, code_of(mails[3])).status_code == 400      # seul le dernier compte
    refused = client.post("/admin/code/renvoyer")
    assert refused.status_code == 429 and "dans une heure" in refused.text and len(mails) == 5
    assert enter(client, code_of(mails[4])).status_code == 303


def test_the_device_is_kept_thirty_days(server, mails):  # noqa: F811
    confirm(ADMIN)
    client = stranger(server)
    client.get("/admin")
    enter(client, code_of(mails[0]))
    start = store.local_now()

    def aged(days):
        with store.session() as conn:
            conn.execute("UPDATE admin_appareils SET expire_le = ?",
                         ((start + timedelta(days=30 - days)).isoformat(sep=" ", timespec="seconds"),))
    aged(29)
    assert client.get("/api/en-ligne/admin").status_code == 200
    aged(31)
    assert client.get("/api/en-ligne/admin").status_code == 403 and "Un code pour entrer" in client.get("/admin").text
    # un mot de passe changé (peut-être volé) les oublie tous
    enter(client, code_of(mails[-1]))
    assert client.get("/api/en-ligne/admin").status_code == 200
    client.post("/api/coach/mot-de-passe", json={"actuel": PASSWORD, "nouveau": "un-autre-mot-de-passe"})
    assert client.get("/api/bootstrap").status_code == 200 and client.get("/api/en-ligne/admin").status_code == 403


def test_the_address_does_not_follow_a_stolen_password(server, mails):  # noqa: F811
    """Avec le mot de passe, on change l'adresse des notifications : les codes, eux, partent toujours à celle d'avant."""
    confirm(ADMIN)
    owner = stranger(server)
    owner.get("/admin")
    enter(owner, code_of(mails[0]))
    me = account_id(ADMIN)
    with store.session() as conn:
        notifs.signup_email(conn, me, "voleur@exemple.fr", verified=True)
    thief = stranger(server)
    page = thief.get("/admin")
    assert mails[-1]["To"] == f"{ADMIN}@exemple.fr" and "voleur" not in page.text
    # l'administrateur, chez lui, voit les deux adresses, et choisit
    access = owner.get("/api/en-ligne/admin/acces").json()
    assert access["adresse"] == f"{ADMIN}@exemple.fr" and access["autre"] == "voleur@exemple.fr"
    assert [d["nom"] for d in access["appareils"] if d["ici"]] == ["Chrome sur Windows"]
    assert owner.put("/api/en-ligne/admin/acces/adresse").json()["adresse"] == "voleur@exemple.fr"


def test_forgetting_a_device(server, mails):  # noqa: F811
    confirm(ADMIN)
    first, second = login(server, ADMIN), login(server, ADMIN)
    listed = first.get("/api/en-ligne/admin/acces").json()["appareils"]
    other = next(d for d in listed if not d["ici"])
    left = first.delete(f"/api/en-ligne/admin/acces/appareils/{other['id']}").json()["appareils"]
    assert [d["ici"] for d in left] == [True]
    assert first.get("/api/en-ligne/admin").status_code == 200 and second.get("/api/en-ligne/admin").status_code == 403


def test_the_rescue_code_of_the_server(server, mails, capsys):  # noqa: F811
    client = stranger(server)
    page = client.get("/admin").text                                # aucune adresse confirmée : rien ne part
    assert not mails and "Confirme d'abord ton adresse e-mail" in page and "foulee relais code-admin" in page
    assert cli.main(["relais", "code-admin"]) == 0
    shown = capsys.readouterr().out
    code = re.search(r"\b\d{3} \d{3}\b", shown).group()
    assert ADMIN in shown and "15 minutes" in shown
    assert enter(client, code).status_code == 303 and client.get("/api/en-ligne/admin").status_code == 200
    again = stranger(server)
    assert enter(again, code).status_code == 400                    # une seule fois
    # il ne sert qu'à l'administrateur
    assert cli.main(["relais", "code-admin", "simon"]) == 1 and "administrateur" in capsys.readouterr().out


def test_when_the_mail_does_not_leave(server, mails, monkeypatch):  # noqa: F811
    from foulee.relais import courriel

    confirm(ADMIN)

    def down(data, message):
        raise OSError("réseau coupé")
    monkeypatch.setattr(courriel, "SENDER", down)
    client = stranger(server)
    page = client.get("/admin")
    assert page.status_code == 502 and "n'est pas parti" in page.text and "foulee relais code-admin" in page.text
    monkeypatch.setattr(courriel, "SENDER", lambda data, message: mails.append(message))
    client.get("/admin")
    assert len(mails) == 1                                          # l'essai raté ne compte pas : le suivant repart


@pytest.mark.parametrize(("agent", "name"), [
    (CHROME, "Chrome sur Windows"),
    (CHROME + " Edg/143.0.0.0", "Edge sur Windows"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15", "Safari sur Mac"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1", "Safari sur iPhone"),
    ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36", "Chrome sur Android"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0", "Firefox sur Linux"),
    ("<script>alert(1)</script>", "Un navigateur"), ("", "Un navigateur"),
])
def test_the_name_of_a_device(agent, name):
    assert enligne_admin_code.device_name(agent) == name
