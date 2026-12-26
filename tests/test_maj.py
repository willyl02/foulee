"""Mises à jour depuis l'interface : la demande, le service root et son compte rendu."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import version_installee

from foulee import web

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "maj_serveur.py"
WRITE = {"X-Foulee": "1"}


# ------------------------------------------------------------- côté interface
def test_interface_drops_a_request_and_reads_the_state(tmp_path, monkeypatch):
    folder = tmp_path / "maj"
    folder.mkdir()
    monkeypatch.setenv("FOULEE_MAJ", str(folder))
    version_installee(monkeypatch, "0.3.0")  # version stable installée
    client = TestClient(web.create_app())
    assert client.get("/api/bootstrap").json()["maj"] is True
    status = client.get("/api/maj").json()
    assert (status["mode"], status["disponible"], status["canal"], status["etat"], status["en_attente"]) == \
        ("serveur", True, "stable", None, False)

    assert client.post("/api/maj", json={"action": "rm -rf /"}, headers=WRITE).status_code == 400
    sent = client.post("/api/maj", json={"action": "verifier"}, headers=WRITE).json()
    assert sent["ok"] and (folder / "demande").read_text() == "verifier:stable"
    assert client.get("/api/maj").json()["en_attente"] is True

    # Le canal bêta se choisit dans les Réglages et accompagne la demande
    assert client.put("/api/settings", json={"canal_maj": "nightly"}, headers=WRITE).status_code == 400
    client.put("/api/settings", json={"canal_maj": "beta"}, headers=WRITE)
    client.post("/api/maj", json={"action": "installer"}, headers=WRITE)
    assert (folder / "demande").read_text() == "installer:beta"

    (folder / "etat.json").write_text(json.dumps({"statut": "verifie", "message": "À jour", "horodatage": 1.0}))
    assert client.get("/api/maj").json()["etat"]["statut"] == "verifie"


def test_no_update_button_without_the_service(monkeypatch):
    monkeypatch.delenv("FOULEE_MAJ", raising=False)
    client = TestClient(web.create_app())
    assert client.get("/api/bootstrap").json()["maj"] is False
    status = client.get("/api/maj").json()
    assert status["disponible"] is False and status["mode"] == "dev"
    assert client.post("/api/maj", json={"action": "verifier"}, headers=WRITE).status_code == 404


# ------------------------------------------------------- côté service (root)
def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                    *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def project(tmp_path):
    """Un dépôt « GitHub » en 0.2.0 et une installation restée en 0.1.0."""
    if sys.platform == "win32":
        pytest.skip("service de mise à jour du serveur : Linux uniquement")
    origin = tmp_path / "origin"
    (origin / "foulee").mkdir(parents=True)
    (origin / "scripts").mkdir()
    (origin / "foulee" / "__init__.py").write_text('__version__ = "0.1.0"\n')
    shutil.copy(SCRIPT, origin / "scripts" / "maj_serveur.py")
    (origin / "scripts" / "configurer-serveur.sh").write_text('#!/bin/sh\ntouch "$(dirname "$0")/../services-ok"\n')
    git(origin, "init", "-q", "-b", "main")
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", "Version 0.1.0")
    install = tmp_path / "install"
    git(tmp_path, "clone", "-q", str(origin), str(install))
    (install / ".venv" / "bin").mkdir(parents=True)
    (install / ".venv" / "bin" / "python").symlink_to(sys.executable)
    (origin / "foulee" / "__init__.py").write_text('__version__ = "0.2.0"\n')
    git(origin, "commit", "-qam", "Foulée 0.2.0 : accès par le réseau local")
    return origin, install, tmp_path / "etat"


class Watcher:
    """Le relais qui répond (ou pas) après son redémarrage, et les tests de GitHub."""

    def __init__(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        self.version, self.runs = lambda: None, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                version = outer.version()
                if self.path == "/sante":
                    code, body = (200, {"version": version}) if version else (503, {})
                else:
                    code, body = 200, {"workflow_runs": [
                        r for r in outer.runs if f"head_sha={r['head_sha']}" in self.path
                        or ("status=success" in self.path and r["conclusion"] == "success")]}
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def tests(self, commit, conclusion):
        self.runs = [r for r in self.runs if r["head_sha"] != commit]
        self.runs.append({"head_sha": commit, "status": "completed" if conclusion else "in_progress",
                          "conclusion": conclusion})


@pytest.fixture
def watcher():
    it = Watcher()
    yield it
    it.server.shutdown()


def head(repo: Path, ref: str = "HEAD") -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", ref], capture_output=True, text=True).stdout.strip()


def run_updater(install: Path, state: Path, *args: str) -> dict:
    env = {**os.environ, "FOULEE_MAJ": str(state), "FOULEE_UV": "true", "FOULEE_SYSTEMCTL": "true",
           "GIT_TERMINAL_PROMPT": "0"}
    subprocess.run([sys.executable, str(install / "scripts" / "maj_serveur.py"), *args], env=env,
                   capture_output=True, text=True, timeout=120)
    return json.loads((state / "etat.json").read_text(encoding="utf-8"))


def test_check_then_install_from_the_interface(project):
    origin, install, state = project
    checked = run_updater(install, state, "verifier")
    assert checked["statut"] == "verifie"
    assert (checked["installee"], checked["disponible"], checked["retard"]) == ("0.1.0", "0.2.0", 1)
    assert checked["nouveautes"] == ["Foulée 0.2.0 : accès par le réseau local"]
    assert (state / "etat.json").stat().st_mode & 0o004  # lisible par l'utilisateur foulee

    (state / "demande").write_text("installer")
    done = run_updater(install, state, "--depuis-interface")
    assert done["statut"] == "termine" and done["installee"] == "0.2.0" and done["precedente"] == "0.1.0"
    assert not (state / "demande").exists()
    assert '"0.2.0"' in (install / "foulee" / "__init__.py").read_text()
    assert (install / "services-ok").exists()  # les réglages système de la nouvelle version sont appliqués

    again = run_updater(install, state, "verifier")
    assert again["retard"] == 0 and "à jour" in again["message"]


def test_unknown_request_and_unreachable_github_are_reported(project):
    origin, install, state = project
    (state).mkdir()
    (state / "demande").write_text("rm -rf /")
    assert run_updater(install, state, "--depuis-interface")["statut"] == "erreur"

    shutil.rmtree(origin)  # GitHub injoignable
    failed = run_updater(install, state, "verifier")
    assert failed["statut"] == "erreur" and "a échoué" in failed["message"]


def write_version(repo: Path, version: str, message: str) -> None:
    (repo / "foulee" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    git(repo, "commit", "-qam", message)


def test_beta_channel_and_no_downgrade(project):
    origin, install, state = project
    git(origin, "checkout", "-q", "-b", "beta")
    write_version(origin, "0.3.0b1", "Foulée 0.3.0b1 : essai")
    git(origin, "checkout", "-q", "main")

    beta = run_updater(install, state, "verifier", "--canal", "beta")
    assert beta["disponible"] == "0.3.0b1" and beta["retard"] >= 1 and beta["canal"] == "beta"
    assert run_updater(install, state, "installer", "--canal", "beta")["statut"] == "termine"
    assert '"0.3.0b1"' in (install / "foulee" / "__init__.py").read_text()

    # Retour au canal stable : la 0.2.0 est plus ancienne que la bêta, on ne redescend pas
    stable = run_updater(install, state, "verifier", "--canal", "stable")
    assert stable["retard"] == 0 and stable["en_avance"] and "bêta" in stable["message"]
    refused = run_updater(install, state, "installer", "--canal", "stable")
    assert refused["statut"] == "erreur" and "jamais en arrière" in refused["message"]

    # La version stable rattrape la bêta : on repasse sur main
    write_version(origin, "0.3.0", "Foulée 0.3.0")
    assert run_updater(install, state, "verifier", "--canal", "stable")["retard"] >= 1
    assert run_updater(install, state, "installer", "--canal", "stable")["statut"] == "termine"
    assert '"0.3.0"' in (install / "foulee" / "__init__.py").read_text()
    head = subprocess.run(["git", "-C", str(install), "rev-parse", "--abbrev-ref", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    assert head == "main"


def test_missing_beta_branch_is_explained(project):
    origin, install, state = project
    missing = run_updater(install, state, "verifier", "--canal", "beta")
    assert missing["statut"] == "erreur" and "n'existe pas encore" in missing["message"]


def test_channel_is_read_without_leaving_files_behind(tmp_path, monkeypatch):
    """Le service de mise à jour tourne en root : il lit le canal sans créer de fichier à côté de la base."""
    import importlib.util

    from foulee import db

    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "donnees"))
    with db.session() as conn:
        db.set_setting(conn, "canal_maj", "beta")
        conn.commit()
    spec = importlib.util.spec_from_file_location("maj_serveur", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    before = sorted(p.name for p in (tmp_path / "donnees").iterdir())
    assert module.configured_channel() == "beta"
    assert sorted(p.name for p in (tmp_path / "donnees").iterdir()) == before

    # Jamais choisi : le canal suit la version installée (bêta → bêtas)
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "vide"))
    for version, expected in (("0.4.0", "stable"), ("0.4.0b2", "beta")):
        root = tmp_path / version
        (root / "foulee").mkdir(parents=True)
        (root / "foulee" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        assert module.configured_channel(root) == expected


def test_a_beta_install_follows_betas_until_told_otherwise(monkeypatch):
    version_installee(monkeypatch, "0.4.0b1")
    client = TestClient(web.create_app())
    assert client.get("/api/maj").json()["canal"] == "beta"
    client.put("/api/settings", json={"canal_maj": "stable"}, headers=WRITE)
    assert client.get("/api/maj").json()["canal"] == "stable"


def test_the_club_relay_uses_its_own_service_and_channel(project, watcher, monkeypatch):
    """Le relais du club : son canal vient de FOULEE_CANAL, ses réglages et son service ont leur nom."""
    origin, install, state = project
    (origin / "scripts" / "configurer-relais.sh").write_text('#!/bin/sh\ntouch "$(dirname "$0")/../relais-ok"\n')
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", "Relais")
    git(origin, "branch", "beta")
    calls = install.parent / "systemctl.txt"
    fake = install.parent / "systemctl"
    fake.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n')
    fake.chmod(0o755)
    env = {**os.environ, "FOULEE_MAJ": str(state), "FOULEE_UV": "true", "FOULEE_SYSTEMCTL": str(fake),
           "GIT_TERMINAL_PROMPT": "0", "FOULEE_CANAL": "beta", "FOULEE_SERVICE": "foulee-relais.service",
           "FOULEE_CONFIGURER": "configurer-relais.sh", "FOULEE_DATA": str(install.parent / "donnees"),
           "FOULEE_SANTE": watcher.url + "/sante"}
    watcher.version = lambda: "0.2.0"
    subprocess.run([sys.executable, str(install / "scripts" / "maj_serveur.py"), "installer"], env=env,
                   capture_output=True, text=True, timeout=120)
    done = json.loads((state / "etat.json").read_text(encoding="utf-8"))
    assert done["statut"] == "termine" and done["canal"] == "beta"
    assert (install / "relais-ok").exists() and not (install / "services-ok").exists()
    assert calls.read_text().strip() == "restart foulee-relais.service"


def test_relay_channel_chosen_in_the_admin_page_comes_first(tmp_path, monkeypatch):
    """Le relais : la version choisie dans sa page d'administration (fichier canal-maj) passe avant FOULEE_CANAL."""
    import importlib.util

    from foulee.relais import service

    spec = importlib.util.spec_from_file_location("maj_serveur", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data = tmp_path / "relais"
    data.mkdir()
    monkeypatch.setenv("FOULEE_DATA", str(data))
    monkeypatch.setenv("FOULEE_CANAL", "beta")
    assert module.configured_channel() == "beta"
    service.write_channel(data, "stable")
    assert (data / "canal-maj").read_text().strip() == "stable" and module.configured_channel() == "stable"
    assert service.server_channel({"canal": "stable"}) == ("stable", "administration")
    service.write_channel(data, "")                     # « celle de la configuration du serveur »
    assert not (data / "canal-maj").exists() and module.configured_channel() == "beta"
    assert service.server_channel({"canal": ""}) == ("beta", "serveur")
    (data / "canal-maj").write_text("n'importe quoi\n")
    assert module.configured_channel() == "beta"


# ------------------------------------------------------------------- le filet
@pytest.fixture
def night(project, watcher, monkeypatch):
    """L'installation du relais, son contrôle de santé et les tests de GitHub."""
    origin, install, state = project
    for key, value in {"FOULEE_SANTE": watcher.url + "/sante", "FOULEE_SANTE_ATTENTE": "7",
                       "FOULEE_GITHUB_API": watcher.url, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}.items():
        monkeypatch.setenv(key, value)

    def version():  # ce que répond le service « redémarré » : la version du code en place
        text = (install / "foulee" / "__init__.py").read_text()
        return None if "casse" in text else text.split('"')[1]

    watcher.version = version
    return origin, install, state, watcher


def test_the_night_only_takes_a_version_whose_tests_passed(night):
    origin, install, state, watcher = night
    start = head(install)
    watcher.tests(head(origin), "failure")
    assert run_updater(install, state, "installer", "--auto")["statut"] == "erreur" and head(install) == start
    good = head(origin)
    watcher.tests(good, "success")
    write_version(origin, "0.2.1", "Pas encore testée")
    watcher.tests(head(origin), None)
    done = run_updater(install, state, "installer", "--auto")
    assert done["statut"] == "termine" and "répond" in done["message"] and head(install) == good  # la dernière testée
    again = run_updater(install, state, "installer", "--auto")
    assert again["statut"] == "termine" and "à jour" in again["message"]
    # à la main : une version dont les tests ont échoué est refusée, sauf --force
    watcher.tests(head(origin), "failure")
    refused = run_updater(install, state, "installer")
    assert refused["statut"] == "erreur" and "--force" in refused["message"] and head(install) == good
    assert run_updater(install, state, "installer", "--force")["statut"] == "termine"
    assert head(install) == head(origin)


def test_a_version_that_does_not_answer_is_undone(night):
    origin, install, state, watcher = night
    start = head(install)
    (origin / "foulee" / "__init__.py").write_text('__version__ = "0.2.1"\n# casse\n')
    git(origin, "commit", "-qam", "Une version qui ne démarre pas")
    bad = head(origin)
    watcher.tests(bad, "success")
    done = run_updater(install, state, "installer", "--auto")
    assert done["statut"] == "erreur" and "version d'avant est remise" in done["message"]
    assert "répond de nouveau" in done["message"] and head(install) == start
    assert (state / "refusee").read_text().strip() == bad
    # la nuit suivante ne la reprend pas ; la suivante, réparée, s'installe
    assert "attends la suivante" in run_updater(install, state, "installer", "--auto")["message"]
    write_version(origin, "0.2.2", "Réparée")
    watcher.tests(head(origin), "success")
    assert run_updater(install, state, "installer", "--auto")["statut"] == "termine"
    assert not (state / "refusee").exists() and head(install) == head(origin)


def test_a_failed_step_puts_the_previous_version_back(night):
    origin, install, state, watcher = night
    start = head(install)
    (origin / "scripts" / "configurer-serveur.sh").write_text("#!/bin/sh\nexit 3\n")
    git(origin, "commit", "-qam", "Réglages cassés")
    watcher.tests(head(origin), "success")
    done = run_updater(install, state, "installer")
    assert done["statut"] == "erreur" and "a échoué" in done["message"] and head(install) == start


# ------------------------------------------------- quelqu'un se sert de Foulée
@pytest.fixture
def busy(night, tmp_path, monkeypatch):
    """Le relais dit qui s'en sert : ``here(depuis)`` pose le dernier geste de Camille, en secondes."""
    from foulee.relais import store

    origin, install, state, watcher = night
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "relais"))
    monkeypatch.setenv("FOULEE_MAJ_REGARD", "0.2")
    with store.session() as conn:
        camille = store.create_account(conn, ident="camille", name="Camille Roux", password="un-mot-de-passe", role="solo")["id"]
    watcher.tests(head(origin), "success")

    def here(since, ident=camille):
        (tmp_path / "relais" / "presence.json").write_text(json.dumps({"vus": {str(ident): time.time() - since}}))

    def update(*args):
        env = {**os.environ, "FOULEE_MAJ": str(state), "FOULEE_UV": "true", "FOULEE_SYSTEMCTL": "true", "GIT_TERMINAL_PROMPT": "0"}
        return subprocess.run([sys.executable, str(install / "scripts" / "maj_serveur.py"), "installer", "--console", *args], env=env,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    return origin, install, state, here, update


def test_an_update_never_cuts_someone_off(busy):
    """« Regarder avant si quelqu'un est connecté à son compte, et m'avertir que la mise à jour ne peut pas se faire »."""
    origin, install, state, here, update = busy
    start, before = head(install), sorted(p.name for p in (Path(os.environ["FOULEE_DATA"])).iterdir())
    here(130)
    told = update()
    assert told.returncode == 3 and head(install) == start and not (state / "etat.json").exists()
    assert "une personne se sert de Foulée" in told.stdout and "Camille Roux, il y a 2 min" in told.stdout and "--attendre" in told.stdout
    assert sorted(p.name for p in (Path(os.environ["FOULEE_DATA"])).iterdir()) == sorted({*before, "presence.json"})   # root n'a rien laissé
    # partie depuis plus de cinq minutes : on y va, sans rien demander
    here(301)
    assert update().returncode == 0 and head(install) == head(origin)


def test_passing_over_and_an_unreadable_presence(busy):
    origin, install, state, here, update = busy
    here(3)
    assert update("--maintenant").returncode == 0 and head(install) == head(origin)
    write_version(origin, "0.2.1", "La suivante")
    (Path(os.environ["FOULEE_DATA"]) / "presence.json").write_text("pas du JSON")
    assert update("--force").returncode == 0 and head(install) == head(origin)


def test_waiting_until_they_are_done(busy):
    origin, install, state, here, update = busy
    here(297)                                              # son dernier geste aura cinq minutes dans trois secondes
    told = update("--attendre")
    assert told.returncode == 0 and head(install) == head(origin)
    assert "J'attends que ce soit fini pour : Camille Roux." in told.stdout and "Plus personne : je mets à jour." in told.stdout


def _updater(monkeypatch, tmp_path, **options):
    import importlib.util

    spec = importlib.util.spec_from_file_location("maj_serveur", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path))
    return module, module.Updater(tmp_path, tmp_path / "etat", console=True, **options)


def test_the_choice_at_the_keyboard(monkeypatch, tmp_path, capsys):
    module, it = _updater(monkeypatch, tmp_path)
    (tmp_path / "presence.json").write_text(json.dumps({"vus": {"4": time.time() - 5, "9": time.time() - 200}}))
    monkeypatch.setattr(module.sys.stdin, "isatty", lambda: True, raising=False)
    answers = iter(["", "a", "M"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    waited = []
    monkeypatch.setattr(it, "wait_for_people", waited.append)
    with pytest.raises(module.Later):                      # Entrée : on arrête là
        it.make_room()
    said = capsys.readouterr().out
    assert "2 personnes se servent de Foulée" in said and "Un membre du club, à l'instant" in said and "il y a 3 min" in said
    it.make_room()
    assert waited == [module.HAND_WAIT] and it.patient
    it.patient = False
    it.make_room()
    assert it.now and it.make_room() is None               # « m » : plus rien n'est redemandé


def test_the_night_waits_a_little_then_leaves_it_for_tomorrow(monkeypatch, tmp_path):
    module, it = _updater(monkeypatch, tmp_path, auto=True)
    (tmp_path / "presence.json").write_text(json.dumps({"vus": {"4": time.time() + 60}}))
    monkeypatch.setenv("FOULEE_MAJ_REGARD", "0.05")
    monkeypatch.setattr(module, "NIGHT_WAIT", 0.2)
    monkeypatch.setattr(it, "install", it.make_room)
    assert it.do("installer") == 0
    done = json.loads((tmp_path / "etat" / "etat.json").read_text(encoding="utf-8"))
    assert done["statut"] == "reportee" and "nuit prochaine" in done["message"]
    assert module.NIGHT_WAIT < 20 * 60 and "TimeoutStartSec=20min" in (SCRIPT.parent / "configurer-relais.sh").read_text(encoding="utf-8")
