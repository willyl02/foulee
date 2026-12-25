"""« foulee relais drive » : donner l'accès créé chez Google, vérifier la dernière copie, tout remettre (cli_drive.py)."""

import os

import pytest
from faux_google import ID, SECRET
from test_cadenas import KEY
from test_copies import club, clock, note, sent  # noqa: F401 — les fixtures
from test_drive import google, linked  # noqa: F401 — les fixtures

from foulee import cli, db
from foulee.relais import cadenas, copies, drive, espaces, sauvegarde, service, store


@pytest.fixture
def typed(monkeypatch):
    """Ce que l'administrateur tape : à l'écran, puis à l'aveugle."""
    box = {"shown": [], "hidden": []}
    monkeypatch.setattr("builtins.input", lambda prompt="": box["shown"].pop(0))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": box["hidden"].pop(0))
    return box


def command(*words):
    return cli.main(["relais", "drive", *words])


def test_the_access_is_typed_here_and_never_shown(typed, capsys):
    typed.update(shown=["pas-un-identifiant"], hidden=[SECRET])
    assert command() == 1 and "apps.googleusercontent.com" in capsys.readouterr().out
    typed.update(shown=[ID], hidden=[SECRET])
    assert command() == 0
    out = capsys.readouterr().out
    assert "✓ Accès enregistré" in out and "Administration → Sauvegardes" in out and SECRET not in out
    assert drive.settings()["client_secret"] == SECRET
    typed.update(shown=["non"], hidden=[])                                 # déjà là : l'état, sans rien changer
    assert command() == 0
    out = capsys.readouterr().out
    assert ID in out and "pas encore relié" in out and "pas encore créée" in out and SECRET not in out
    assert command("n'importe quoi") == 1 and "Usage" in capsys.readouterr().out


def test_a_paste_that_did_not_take_is_asked_again(typed, capsys):
    typed.update(shown=[ID], hidden=["", SECRET])
    assert command() == 0
    assert "Ctrl+V ne colle pas" in capsys.readouterr().out and drive.settings()["client_secret"] == SECRET


def test_the_state_once_everything_is_set(club, typed, capsys):  # noqa: F811
    sent()
    typed["shown"] = ["non"]
    assert command() == 0
    out = capsys.readouterr().out
    assert "relié (admin@exemple.fr)" in out and "Clé de secours : créée" in out and "10 janvier 2027 à 4 h 31" in out


def test_the_last_copy_is_checked_with_the_key(club, typed, capsys):  # noqa: F811
    sent()
    typed["hidden"] = [KEY]
    assert command("verifier") == 0
    out = capsys.readouterr().out
    assert "✓ Ta clé l'ouvre" in out and "2 comptes, 2 espaces, 2 séances, 1 montre reliée" in out
    assert KEY not in out
    typed["hidden"] = [cadenas.secrete(os.urandom(32))]
    assert command("verifier") == 1 and "Cette clé n'ouvre pas" in capsys.readouterr().out
    club["google"].files.clear()
    assert command("verifier") == 1 and "sudo install -o foulee" in capsys.readouterr().out


def test_a_google_problem_gives_the_page_that_solves_it(club, typed, capsys):  # noqa: F811
    club["google"].api_on = False
    assert command("verifier") == 1
    assert "https://console.cloud.google.com/apis/library/drive.googleapis.com" in capsys.readouterr().out


def test_one_night_is_put_with_the_backups(club, typed, capsys):  # noqa: F811
    sent()
    typed.update(shown=["1"], hidden=[KEY])
    assert command("restaurer") == 0
    out = capsys.readouterr().out
    assert "Une seule copie" in out and "10 janvier 2027 à 4 h 31" in out
    name = "foulee-sauvegarde-2027-01-10-043100-complete-drive.zip"
    assert name in out and [b["nom"] for b in sauvegarde.listing()] == [name]


def test_everything_is_put_back(club, typed, capsys, tmp_path, monkeypatch):  # noqa: F811
    sent()
    (kept,) = club["google"].backups()
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "neuf"))
    monkeypatch.setenv("FOULEE_SECRETS", str(tmp_path / "neuf" / "secrets"))
    service.forget_cache()
    assert command("restaurer") == 1 and "Aucune copie" in capsys.readouterr().out
    (sauvegarde.folder() / kept["name"]).write_bytes(kept["content"])
    typed.update(shown=["2", "restaurer"], hidden=[KEY])                   # il faut l'écrire en capitales
    assert command("restaurer") == 1 and "Rien n'a changé" in capsys.readouterr().out
    typed.update(shown=["2", "RESTAURER"], hidden=[KEY])
    assert command("restaurer") == 0
    out = capsys.readouterr().out
    assert "✓ Restauration terminée" in out and "systemctl restart foulee-relais" in out and KEY not in out
    with store.session() as conn:
        assert store.find(conn, "lea")["id"] == club["lea"]
    assert note(club["lea"]) == "séance de Léa" and copies.ready()
    # l'archive ouverte n'est pas restée ; celle posée à la main, toujours fermée, si
    assert not [p for p in sauvegarde.folder().glob("*-drive*")] and (sauvegarde.folder() / kept["name"]).exists()


def test_the_night_is_chosen_in_the_list(club, clock, typed, capsys):  # noqa: F811
    sent()
    clock["now"] = club["google"].now = clock["now"].replace(day=11)
    sent()
    typed.update(shown=["2", "1"], hidden=[KEY])
    assert command("restaurer") == 0
    out = capsys.readouterr().out
    assert "1. 11 janvier 2027 à 4 h 31" in out and "2. 10 janvier 2027 à 4 h 31" in out
    assert [b["nom"] for b in sauvegarde.listing()] == ["foulee-sauvegarde-2027-01-10-043100-complete-drive.zip"]


@pytest.mark.parametrize("answers", [["9"], ["abc"], ["1", "3"]])
def test_a_wrong_answer_changes_nothing(club, clock, typed, capsys, answers):  # noqa: F811
    sent()
    clock["now"] = club["google"].now = clock["now"].replace(day=11)
    sent()
    with espaces.using(club["lea"]), db.session() as conn:
        db.set_meta(conn, "note_test", "aujourd'hui")
    typed["shown"] = answers
    assert command("restaurer") == 1 and "Je n'ai pas compris" in capsys.readouterr().out
    assert note(club["lea"]) == "aujourd'hui" and sauvegarde.listing() == []
