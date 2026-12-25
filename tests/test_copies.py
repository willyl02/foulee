"""La copie chiffrée de chaque nuit sur le Google Drive de l'administrateur (relais/copies.py) : ce qu'elle contient, ce qui reste
quatorze nuits, l'e-mail quand elle ne part plus, et le jour où il faut tout remettre sur un serveur vide."""

import errno
import io
import json
import os
import zipfile
from datetime import datetime, timedelta

import pytest
from faux_google import Answer
from test_cadenas import KEY, LOCK
from test_drive import google, linked  # noqa: F401 — les fixtures

from foulee import db, vault
from foulee.relais import cadenas, copies, departs, drive, espaces, garmin, sauvegarde, service, store

NIGHT = datetime(2027, 1, 10, 4, 31)


@pytest.fixture
def clock(monkeypatch):
    """L'heure du serveur, que le test avance."""
    box = {"now": NIGHT}
    monkeypatch.setattr(store, "local_now", lambda: box["now"])
    return box


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(copies.courriel, "send", lambda to, subject, text, **extra: sent.append((to, subject, text, extra)))
    monkeypatch.setattr(copies.courriel, "ready", lambda: True)
    return sent


@pytest.fixture
def club(linked, clock):  # noqa: F811
    """Un serveur qui vit : deux comptes, leurs espaces, des secrets ; un Drive relié et une clé de secours."""
    with store.session() as conn:
        boss = store.create_account(conn, ident="admin.club", name="Alex", password="un-mot-de-passe-solide", role="coach", admin=True)
        lea = store.create_account(conn, ident="lea", name="Léa", password="un-mot-de-passe-solide", role="eleve", coach_id=boss["id"])
        conn.execute("INSERT INTO admin_adresses(compte_id, adresse, depuis) VALUES (?,?,?)", (boss["id"], "alex@exemple.fr", store.now()))
    for account, note in ((boss, "séance d'Alex"), (lea, "séance de Léa")):
        with espaces.using(account["id"]), db.session() as conn:
            db.set_meta(conn, "note_test", note)
            conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, name, sport) VALUES (?,?,?,?,?,?,?)",
                         ("garmin:1", "garmin", "1", "2027-01-09", "2027-01-09 10:00:00", note, "course"))
    with store.session() as conn:                                          # la montre de Léa est reliée
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le) VALUES (?,?,?,?)",
                     (lea["id"], "montre-de-lea", garmin._seal({"refresh_token": "autorisation-de-lea"}), store.now()))
    vault.set_secret("relais-email", "clé-des-e-mails")
    copies.use_lock(LOCK)
    return {"google": linked, "boss": boss["id"], "lea": lea["id"]}


def sent(expected="termine"):
    copies.start()
    job = sauvegarde.wait(60)
    assert job["etat"] == expected, job
    return job


def note(account_id):
    with espaces.using(account_id), db.session() as conn:
        return conn.execute("SELECT value FROM meta WHERE key = 'note_test'").fetchone()[0]


def test_the_copy_holds_everything_and_only_the_key_opens_it(club):
    job = sent()
    assert job["action"] == "envoi" and "Drive" in job["message"]
    (kept,) = club["google"].backups()
    assert kept["name"] == "foulee-sauvegarde-2027-01-10-043100-complete.zip.age"
    # rien de lisible n'est sorti d'ici, ni ne reste sur le disque
    for clear in ("Léa", "clé-des-e-mails", "manifest.json", "PK\x03\x04"):
        assert clear.encode() not in kept["content"]
    assert [p.name for p in sauvegarde.folder().iterdir()] == ["drive.json"]
    with pytest.raises(cadenas.MauvaiseCle):
        b"".join(cadenas.ouvrir(io.BytesIO(kept["content"]), cadenas.secrete(os.urandom(32))))
    with zipfile.ZipFile(io.BytesIO(b"".join(cadenas.ouvrir(io.BytesIO(kept["content"]), KEY)))) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["parties"] == list(sauvegarde.PARTS) and manifest["origine"] == "drive"
        # les secrets ont leur propre cadenas : l'archive ouverte les garde fermés
        assert "clé-des-e-mails".encode() not in b"".join(archive.read(n) for n in archive.namelist())
        inside = json.loads(b"".join(cadenas.ouvrir(io.BytesIO(archive.read("secrets/secrets.age")), KEY)))
        assert "relais-garmin-cle.txt" in inside and "relais-drive.txt" in inside
    last = copies.state()["dernier"]
    assert last["le"] == "2027-01-10 04:31:00" and last["taille"] == len(kept["content"])


def test_every_night_and_only_once(club, clock):
    assert copies.due()                                                    # tout juste réglée : la première n'attend pas la nuit
    copies.tick()
    assert not copies.due() and copies.missed() == 0 and len(club["google"].backups()) == 1
    clock["now"] = NIGHT + timedelta(hours=20)
    assert not copies.due()
    clock["now"] = datetime(2027, 1, 11, 4, 29)
    assert not copies.due()
    clock["now"] = datetime(2027, 1, 11, 4, 30)
    assert copies.due() and copies.missed() == 1
    copies.tick()
    assert not copies.due() and len(club["google"].backups()) == 2
    clock["now"] = datetime(2027, 1, 12, 9, 0)                             # serveur éteint la nuit : à son retour
    assert copies.due()


def test_without_the_key_or_the_link_nothing_leaves(club, clock):
    clock["now"] += timedelta(days=1)
    drive._keep(verrou=None)
    assert not copies.ready() and not copies.due()
    with pytest.raises(sauvegarde.BackupError, match="clé de secours"):
        copies.start()
    copies.use_lock(LOCK)
    drive.unlink()
    assert not copies.due()
    with pytest.raises(sauvegarde.BackupError, match="[Rr]elie"):
        copies.start()


def test_a_wrong_half_of_key_is_refused(club):
    for wrong in ("", "age1", KEY, LOCK[:-1]):
        with pytest.raises(cadenas.CadenasError):
            copies.use_lock(wrong)
    assert drive.public()["cle"] == LOCK


def test_fourteen_nights_are_kept(club, clock):
    fake = club["google"]
    where = drive.folder()["id"]
    for back in range(1, 21):                                              # vingt nuits déjà là
        day = NIGHT - timedelta(days=back)
        fake._add({"name": f"foulee-sauvegarde-{day:%Y-%m-%d}-043012-complete.zip.age", "parents": [where],
                   "appProperties": {"foulee": "sauvegarde"}}, b"x", when=day)
    fake._add({"name": "foulee-sauvegarde-2027-01-05-160000-complete.zip.age", "parents": [where],
               "appProperties": {"foulee": "sauvegarde"}}, b"x", when=datetime(2027, 1, 5, 16))
    fake._add({"name": "mes-vacances.txt", "parents": [where]}, b"pas a nous")
    fake.now = NIGHT
    sent()
    days = [f["name"][18:28] for f in fake.backups()]
    assert len(days) == len(set(days)) == 14 and days[0] == "2026-12-28" and days[-1] == "2027-01-10"
    assert any("2027-01-05-16" in f["name"] for f in fake.backups())       # deux le même jour : la dernière
    assert any(f["name"] == "mes-vacances.txt" for f in fake.files.values())
    # une copie de plus aujourd'hui n'efface pas celle de la nuit : on vient peut-être de casser quelque chose
    clock["now"] = fake.now = NIGHT + timedelta(hours=10)
    sent()
    assert [f["name"][29:35] for f in fake.backups()][-2:] == ["043100", "143100"]


def test_two_failed_nights_and_an_email_tells_it(club, clock, mails, monkeypatch):
    monkeypatch.setenv("FOULEE_DOMAINE", "foulee.test")
    sent()
    fake = club["google"]
    fake.refresh = "retiré"                                                # il a retiré l'accès dans son compte Google
    fake.access.clear()
    for day in (1, 2):
        clock["now"] = datetime(2027, 1, 10 + day, 4, 31)
        copies.tick()
        assert copies.state()["erreur"]["message"].startswith("Google ne laisse plus entrer Foulée")
        assert len(mails) == day - 1                                       # rien la première nuit
    (to, subject, text, extra), = mails
    assert to == "alex@exemple.fr" and "Drive" in subject and "2 nuits" in text and "10 janvier" in text
    assert "Relie-le" in text and extra["button"][1] == "https://app.foulee.test/admin#/sauvegardes"
    clock["now"] = datetime(2027, 1, 13, 4, 31)
    copies.tick()
    assert len(mails) == 1                                                 # un seul e-mail, puis un par semaine
    clock["now"] = datetime(2027, 1, 19, 4, 31)
    copies.tick()
    assert len(mails) == 2 and "9 nuits" in mails[1][2]
    # il le relie : tout repart, et l'alerte aussi repart de zéro
    back = fake.consent(drive.authorize("https://app.foulee.test/admin/drive", club["boss"]))
    drive.finish(back["state"], back["code"], club["boss"])
    clock["now"] = datetime(2027, 1, 20, 4, 31)
    copies.tick()
    assert "erreur" not in copies.state() and copies.missed() == 0 and len(fake.backups()) == 2


def test_after_a_failure_it_tries_again_but_less_and_less_often(club, clock):
    sent()
    club["google"].pannes = [lambda m, u: Answer(503)] * 500
    clock["now"] = datetime(2027, 1, 11, 4, 31)
    tries = []
    for _minute in range(20 * 60):
        before = copies.state().get("essais", 0)
        copies.tick()
        if copies.state().get("essais", 0) > before:
            tries.append(clock["now"])
        clock["now"] += timedelta(minutes=1)
    gaps = [round((b - a).total_seconds() / 60) for a, b in zip(tries, tries[1:], strict=False)]
    assert gaps == [10, 30, 60, 120, 240, 240, 240, 240]
    club["google"].pannes = []
    clock["now"] = datetime(2027, 1, 12, 4, 30)                            # une nouvelle nuit n'attend pas
    copies.tick()
    assert copies.state()["dernier"]["le"].startswith("2027-01-12") and "essais" not in copies.state()


def test_a_copy_that_left_counts_even_if_the_sweep_fails(club, monkeypatch):
    monkeypatch.setattr(copies, "_sweep", lambda: (_ for _ in ()).throw(drive.DriveError("panne")))
    sent()
    assert len(club["google"].backups()) == 1 and "erreur" not in copies.state()


def test_no_room_here_or_there_is_said_before_the_work(club, monkeypatch):
    sent()
    made = []
    monkeypatch.setattr(sauvegarde, "create", lambda *a, **k: made.append(1))
    club["google"].limit = club["google"].used() + 10
    assert "plein" in sent("erreur")["message"]
    club["google"].limit = None
    monkeypatch.setattr(sauvegarde, "estimate", lambda parts: 10 ** 18)
    assert "disque du serveur" in sent("erreur")["message"]
    assert not made


def test_the_copy_is_read_again_from_end_to_end(club, clock):
    sent()
    (item,) = copies.nights()
    assert item["le"] == "2027-01-10 04:31:00" and item["cle_actuelle"]
    seen = copies.check(item, KEY)
    assert {k: seen[k] for k in ("comptes", "espaces", "seances", "montres")} == {"comptes": 2, "espaces": 2, "seances": 2, "montres": 1}
    assert seen["secrets"] >= 3 and copies.state()["verifie_le"] == store.now()
    assert [p.name for p in sauvegarde.folder().iterdir()] == ["drive.json"]     # rien ne traîne
    club["google"].calls.clear()
    with pytest.raises(cadenas.MauvaiseCle):
        copies.check(item, cadenas.secrete(os.urandom(32)))
    with pytest.raises(cadenas.CadenasError, match="clé"):
        copies.check(item, "AGE-SECRET-KEY-1TRONQUÉE")
    assert not club["google"].calls                                        # dit tout de suite, sans rien rapatrier
    fichier = club["google"].files[item["id"]]
    fichier["content"] = fichier["content"][:-40]                          # abîmée là-bas
    (item,) = copies.nights()
    with pytest.raises(cadenas.CadenasError, match="abîmée"):
        copies.check(item, KEY)
    assert [p.name for p in sauvegarde.folder().iterdir()] == ["drive.json"]


def test_watches_that_would_not_open_are_not_called_fine(club):
    """La base et la clé des montres doivent aller ensemble : sinon chacun devrait relier la sienne."""
    from cryptography.fernet import Fernet

    vault.set_secret("relais-garmin-cle", Fernet.generate_key().decode())
    sent()
    (item,) = copies.nights()
    with pytest.raises(sauvegarde.BackupError, match="montre"):
        copies.check(item, KEY)


def test_a_watch_already_lost_does_not_hide_the_others(club):
    with store.session() as conn:
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le) VALUES (?,?,?,?)",
                     (club["boss"], "montre-d-alex", "une autorisation d'une clé d'avant", store.now()))
    sent()
    seen = copies.check(copies.nights()[0], KEY)
    assert seen["montres"] == 1 and seen["montres_illisibles"] == 1


def test_a_new_key_says_which_nights_the_old_one_opens(club, clock):
    sent()
    copies.use_lock(cadenas.publique(cadenas.secrete(b"\x07" * 32)))
    clock["now"] = club["google"].now = NIGHT + timedelta(days=1)
    sent()
    assert [n["cle_actuelle"] for n in copies.nights()] == [True, False]


@pytest.mark.parametrize("by_hand", [False, True])
def test_everything_comes_back_on_an_empty_server(club, clock, tmp_path, monkeypatch, by_hand):
    """Le serveur a disparu. Un neuf, vide : l'accès au Drive redonné, ou le fichier téléchargé à la main et posé là."""
    sent()
    (kept,) = club["google"].backups()
    accounts = {k: club[k] for k in ("boss", "lea")}
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "neuf"))
    monkeypatch.setenv("FOULEE_SECRETS", str(tmp_path / "neuf" / "secrets"))
    service.forget_cache()
    drive.forget_access()
    with store.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM comptes").fetchone()[0] == 0
    if by_hand:
        (sauvegarde.folder() / kept["name"]).write_bytes(kept["content"])
    else:
        from faux_google import ID, SECRET
        drive.save_app(ID, SECRET)
        back = club["google"].consent(drive.authorize("https://app.foulee.test/admin/drive", 0))
        drive.finish(back["state"], back["code"], 0)
    (item,) = copies.choices()
    name = copies.bring(item, KEY)
    assert name == "foulee-sauvegarde-2027-01-10-043100-complete-drive.zip"
    sauvegarde.start_restore(name, list(sauvegarde.PARTS), passphrase=KEY)
    job = sauvegarde.wait(60)
    assert job["etat"] == "termine", job
    with store.session() as conn:
        assert store.find(conn, "lea")["id"] == accounts["lea"] and store.find(conn, "admin.club")["admin"] == 1
        assert service.get(conn)["maintenance"] is False
    assert note(accounts["lea"]) == "séance de Léa" and note(accounts["boss"]) == "séance d'Alex"
    assert vault.get_secret("relais-email") == "clé-des-e-mails"
    with store.session() as conn:                                          # les montres restent reliées, sans rien redemander
        (sealed,) = conn.execute("SELECT jetons FROM garmin_liens").fetchone()
    assert garmin._open(sealed) == {"refresh_token": "autorisation-de-lea"}
    # et les copies de nuit reprennent toutes seules
    assert copies.ready() and copies.due()


def test_who_left_does_not_come_back_through_a_new_server(club, clock, tmp_path, monkeypatch):
    """Léa supprime son compte. Le serveur disparaît, un neuf repart de la copie ; plus tard, on y remet une sauvegarde d'avant son départ."""
    before = sauvegarde.create(["relais"])
    older = before.read_bytes()
    before.unlink()
    with store.session() as conn:
        departs.close(conn, conn.execute("SELECT * FROM comptes WHERE id = ?", (club["lea"],)).fetchone())
    clock["now"] += timedelta(days=8)
    assert departs.purge() == 1
    sent()
    (kept,) = club["google"].backups()
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "neuf"))
    monkeypatch.setenv("FOULEE_SECRETS", str(tmp_path / "neuf" / "secrets"))
    service.forget_cache()
    (sauvegarde.folder() / kept["name"]).write_bytes(kept["content"])
    sauvegarde.start_restore(copies.bring(copies.choices()[0], KEY), list(sauvegarde.PARTS), passphrase=KEY)
    assert sauvegarde.wait(60)["etat"] == "termine"
    sauvegarde.start_restore(sauvegarde.receive([older], "avant.zip"), ["relais"])
    assert sauvegarde.wait(60)["etat"] == "termine"
    with store.session() as conn:
        assert store.find(conn, "lea")["actif"] == 0 and departs.pending(conn, club["lea"]) is not None


def test_the_secrets_of_a_brought_back_copy_need_the_key(club):
    sent()
    (item,) = copies.nights()
    name = copies.bring(item, KEY)
    listed, = sauvegarde.listing()
    assert listed["nom"] == name and listed["origine"] == "drive" and "secrets" in listed["parties"]
    with pytest.raises(sauvegarde.BackupError, match="clé de secours"):
        sauvegarde.start_restore(name, ["secrets"], passphrase="un-mot-de-passe-quelconque")
    # le reste se choisit comme dans n'importe quelle sauvegarde
    with espaces.using(club["lea"]), db.session() as conn:
        db.set_meta(conn, "note_test", "abîmée depuis")
    sauvegarde.start_restore(name, ["espaces"], accounts=[club["lea"]])
    assert sauvegarde.wait(60)["etat"] == "termine" and note(club["lea"]) == "séance de Léa"


@pytest.mark.parametrize("renamed", ["{} (1).zip.age", "Ma copie.zip.age"])
def test_a_copy_renamed_by_the_browser_is_still_taken(club, renamed):
    sent()
    (kept,) = club["google"].backups()
    drive.unlink()
    (sauvegarde.folder() / renamed.format(kept["name"].removesuffix(".zip.age"))).write_bytes(kept["content"])
    (item,) = copies.choices()
    name = copies.bring(item, KEY)
    assert [b["nom"] for b in sauvegarde.listing()] == [name] and sauvegarde.path_of(name)


def test_a_failed_copy_leaves_nothing_on_the_disk(club, monkeypatch):
    """Sans quoi une panne qui dure remplirait le disque, un reste après l'autre."""
    def full(source, target):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(sauvegarde, "_snapshot", full)
    assert "Plus de place sur le disque du serveur" in sent("erreur")["message"]
    assert [p.name for p in sauvegarde.folder().iterdir()] == ["drive.json"]
    monkeypatch.setattr(sauvegarde, "_snapshot", lambda source, target: 1 / 0)
    assert "ZeroDivisionError" in sent("erreur")["message"]
    assert [p.name for p in sauvegarde.folder().iterdir()] == ["drive.json"]


def test_what_a_crash_left_is_cleaned_but_not_what_was_put_there(club):
    mine, his = sauvegarde.folder() / "foulee-sauvegarde-2027-01-09-043000-complete-drive.zip.age", \
        sauvegarde.folder() / "foulee-sauvegarde-2027-01-08-043000-complete.zip.age"
    half = sauvegarde.folder() / "foulee-sauvegarde-2027-01-09-043000-complete-drive.zip.age.tmp"
    for path in (mine, his, half):
        path.write_bytes(b"x")
    sauvegarde.clean_leftovers()
    assert not mine.exists() and not half.exists() and his.exists()
