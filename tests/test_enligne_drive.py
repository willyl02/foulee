"""Administration → Sauvegardes → « Copie sur ton Google Drive » (enligne_drive.py) : relier, donner la moitié de clé qui ferme, envoyer,
savoir quand ça ne part plus."""

import re
from pathlib import Path

import pytest
from faux_google import ID, SECRET, Answer
from test_cadenas import KEY, LOCK
from test_drive import google  # noqa: F401 — la fixture
from test_enligne import ADMIN, login
from test_enligne_admin import server  # noqa: F401 — la fixture

from foulee.relais import copies, drive, sauvegarde, store, supervision

STATE = "/api/en-ligne/admin/drive"
JS = Path(__file__).resolve().parent.parent / "foulee" / "static" / "js"


@pytest.fixture
def admin(server, google):  # noqa: F811
    client = login(server, ADMIN)
    client.follow_redirects = False
    yield client
    sauvegarde.wait(60)


def link(admin, google):  # noqa: F811
    """« Relier mon Google Drive », jusqu'au retour dans l'administration."""
    url = admin.post(f"{STATE}/relier").json()["adresse"]
    return admin.get("/admin/drive", params=google.consent(url))


def test_step_by_step_until_the_first_copy(admin, google):  # noqa: F811
    state = admin.get(STATE).json()
    assert state["retour"] == "https://app.foulee.test/admin/drive"        # ce qu'il colle chez Google
    assert not state["appli"] and not state["cle"] and not state["relie"] and state["etat"] == {}
    refused = admin.post(f"{STATE}/relier")
    assert refused.status_code == 400 and "sudo foulee relais drive" in refused.json()["detail"]
    drive.save_app(ID, SECRET)                                             # tapé sur le serveur
    state = admin.get(STATE).json()
    assert state["appli"] and state["projet"] == "123456789012"
    # la clé naît dans son navigateur : ici n'arrive que la moitié qui ferme
    assert admin.put(f"{STATE}/cle", json={"verrou": KEY}).status_code == 400
    assert admin.put(f"{STATE}/cle", json={}).status_code == 400
    assert admin.put(f"{STATE}/cle", json={"verrou": LOCK}).json()["cle"] == LOCK
    back = link(admin, google)
    assert back.status_code == 303 and back.headers["location"] == "/admin#/sauvegardes"
    assert sauvegarde.wait(60)["etat"] == "termine"                        # la première copie part toute seule
    state = admin.get(STATE).json()
    assert state["relie"] and state["compte"] == "admin@exemple.fr" and state["dit"]["bon"] and "relié" in state["dit"]["texte"]
    assert state["etat"]["dernier"]["taille"] > 1000 and state["nuits_ratees"] == 0
    assert "dit" not in admin.get(STATE).json()                            # dit une fois
    nights = admin.get(f"{STATE}/nuits").json()
    assert len(nights["nuits"]) == 1 and nights["place"]["compte"] == "admin@exemple.fr"
    assert nights["dossier"].startswith("https://drive.google.com/") and nights["garde"] == 14


def test_the_key_after_the_link_works_too(admin, google):  # noqa: F811
    drive.save_app(ID, SECRET)
    link(admin, google)
    assert google.backups() == []                                          # sans cadenas, rien ne sort
    admin.put(f"{STATE}/cle", json={"verrou": LOCK})
    assert sauvegarde.wait(60)["etat"] == "termine" and len(google.backups()) == 1


def test_only_the_administrator_and_only_his_own_request(server, admin, google):  # noqa: F811
    drive.save_app(ID, SECRET)
    other = login(server, "simon")
    other.follow_redirects = False
    for method, path in (("GET", ""), ("GET", "/nuits"), ("PUT", "/cle"), ("POST", "/relier"), ("POST", "/envoyer"), ("DELETE", "")):
        assert other.request(method, STATE + path, json={} if method == "PUT" else None).status_code == 403, path
    url = admin.post(f"{STATE}/relier").json()["adresse"]
    assert other.get("/admin/drive", params=google.consent(url)).status_code == 403
    assert not drive.public()["relie"]
    # une adresse de retour fabriquée par quelqu'un d'autre ne relie pas SON Drive à ce serveur
    assert admin.get("/admin/drive", params={"code": "4/le-sien", "state": "inventé"}).status_code == 303
    said = admin.get(STATE).json()["dit"]
    assert not said["bon"] and "plus valable" in said["texte"] and not drive.public()["relie"]


def test_saying_no_to_google_changes_nothing(admin, google):  # noqa: F811
    drive.save_app(ID, SECRET)
    admin.post(f"{STATE}/relier")
    assert admin.get("/admin/drive", params={"error": "access_denied", "state": "x"}).headers["location"] == "/admin#/sauvegardes"
    said = admin.get(STATE).json()["dit"]
    assert not said["bon"] and "pas relié" in said["texte"]


def test_the_api_to_switch_on_is_told_with_its_page(admin, google):  # noqa: F811
    drive.save_app(ID, SECRET)
    google.api_on = False
    link(admin, google)
    said = admin.get(STATE).json()["dit"]
    assert not said["bon"] and "activée" in said["texte"] and said["lien"].endswith("project=123456789012")
    nights = admin.get(f"{STATE}/nuits").json()
    assert nights["nuits"] == [] and "activée" in nights["erreur"]["message"] and nights["erreur"]["lien"]


def test_send_now_and_what_goes_wrong(admin, google):  # noqa: F811
    refused = admin.post(f"{STATE}/envoyer")
    assert refused.status_code == 400 and "Relie d'abord" in refused.json()["detail"]
    drive.save_app(ID, SECRET)
    copies.use_lock(LOCK)
    link(admin, google)
    sauvegarde.wait(60)
    google.pannes = [lambda m, u: Answer(503)] * 100
    assert admin.post(f"{STATE}/envoyer").json()["travail"]["action"] == "envoi"
    sauvegarde.wait(60)
    state = admin.get(STATE).json()
    assert state["travail"]["etat"] == "erreur" and "ne répond pas" in state["etat"]["erreur"]["message"]
    google.pannes = []
    admin.post(f"{STATE}/envoyer")
    sauvegarde.wait(60)
    assert "erreur" not in admin.get(STATE).json()["etat"]


def test_linking_again_sends_the_copy_that_was_missing(admin, google):  # noqa: F811
    drive.save_app(ID, SECRET)
    copies.use_lock(LOCK)
    link(admin, google)
    sauvegarde.wait(60)
    google.refresh = "retiré"
    google.access.clear()
    admin.post(f"{STATE}/envoyer")
    sauvegarde.wait(60)
    assert "Relie-le" in admin.get(STATE).json()["etat"]["erreur"]["message"]
    link(admin, google)
    assert sauvegarde.wait(60)["etat"] == "termine" and "erreur" not in admin.get(STATE).json()["etat"]


def test_unlinking_keeps_the_copies_and_the_key(admin, google):  # noqa: F811
    drive.save_app(ID, SECRET)
    copies.use_lock(LOCK)
    link(admin, google)
    sauvegarde.wait(60)
    state = admin.delete(STATE).json()
    assert not state["relie"] and state["cle"] and google.refresh is None and len(google.backups()) == 1
    assert not copies.due()


def test_it_says_whether_someone_would_be_told(admin, google, monkeypatch):  # noqa: F811
    assert admin.get(STATE).json()["prevenu"] is False                     # ni service d'envoi, ni adresse
    monkeypatch.setattr(copies.courriel, "ready", lambda: True)
    assert admin.get(STATE).json()["prevenu"] is False
    with store.session() as conn:
        conn.execute("INSERT INTO admin_adresses(compte_id, adresse, depuis) VALUES (?,?,?)",
                     (store.find(conn, ADMIN)["id"], "admin@exemple.fr", store.now()))
    assert admin.get(STATE).json()["prevenu"] is True


def test_the_server_map_knows_the_drive(admin, google, monkeypatch):  # noqa: F811
    supervision.forget()
    monkeypatch.setattr(supervision, "_outside", lambda host, path: {"adresse": host, "joignable": True, "code": 200, "delai_ms": 1})
    assert admin.get("/api/en-ligne/admin/supervision").json()["voisins"]["drive"] == {"pret": False, "dernier": None, "nuits_ratees": 0}
    drive.save_app(ID, SECRET)
    copies.use_lock(LOCK)
    link(admin, google)
    sauvegarde.wait(60)
    seen = admin.get("/api/en-ligne/admin/supervision").json()["voisins"]["drive"]
    assert seen["pret"] and seen["dernier"][:10] == store.now()[:10] and seen["nuits_ratees"] == 0


def test_the_page_and_its_scripts(admin):
    page = admin.get("/admin").text
    assert 'id="drive"' in page and re.search(r'src="/static/v-[0-9a-f]{12}/js/admin-drive.js"', page)
    script = (JS / "admin-drive.js").read_text(encoding="utf-8")
    for path in (STATE, "/nuits", "/cle", "/relier", "/envoyer"):
        assert path in script
    # au serveur, la page ne donne que la moitié qui ferme
    assert re.findall(r'call\("PUT", `\$\{API\}/cle`, (.+?)\)', script) == ["{ verrou: made.publique }"]
    schema = (JS / "admin-serveur.js").read_text(encoding="utf-8")
    assert "Google Drive" in schema and "Proxmox" not in schema
