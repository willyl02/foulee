#!/usr/bin/env python3
"""Mise à jour de Foulée sur le serveur, depuis GitHub (à lancer en root).

    maj_serveur.py verifier [--canal beta]   compare la version installée et celle de GitHub
    maj_serveur.py installer [--canal beta]  installe la dernière version et relance l'interface
    maj_serveur.py installer --auto          la mise à jour de la nuit : seulement une version dont les tests ont
                                             réussi sur GitHub, et rien si elle est déjà installée
    maj_serveur.py installer --force         installe même si les tests de GitHub ont échoué
    maj_serveur.py installer --attendre      quelqu'un se sert de Foulée : attend que ce soit fini, puis installe
    maj_serveur.py installer --maintenant    installe sans regarder si quelqu'un s'en sert
    maj_serveur.py --depuis-interface        traite la demande déposée par l'interface
                                             (c'est ce que fait le service foulee-maj)

Canal « stable » : branche main du dépôt ; canal « beta » : branche beta. On ne
redescend jamais de version : en quittant la bêta, on attend que la version stable
la rattrape.

Le filet : si une étape échoue, ou si le relais ne répond pas après son redémarrage, la version d'avant est remise ;
celle qui a échoué est notée (fichier « refusee ») et la mise à jour de la nuit ne la reprend pas.

La mise à jour coupe Foulée une quinzaine de secondes. Avant de commencer, le script regarde donc qui s'en sert (le relais
l'écrit dans DONNEES/presence.json, sans l'administrateur : foulee/relais/presence.py). À la main, il prévient, et on choisit
d'attendre ou de passer outre ; la nuit, il patiente un peu, puis remet à la nuit suivante.

Où il en est s'écrit dans etat.json (dossier FOULEE_MAJ), que les Réglages affichent.
Le script n'utilise que la bibliothèque standard de Python : il continue de tourner
pendant que le code et les bibliothèques de Foulée sont remplacés.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ACTIONS = ("verifier", "installer")
BRANCHES = {"stable": "main", "beta": "beta"}
_VERSION = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-.]?(a|alpha|b|beta|rc)[-.]?(\d+)?)?$", re.IGNORECASE)
_PRE_RANK = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "rc": 2}


TESTS_WAIT = 360      # à la main : on attend la fin des tests en cours, 6 minutes au plus
HEALTH_WAIT = 60      # après le redémarrage : le relais répond en général en 10 s
ACTIVE = 5 * 60       # sans un geste depuis cinq minutes, plus personne n'est devant la page (le même dans relais/presence.py)
LOOK_EVERY = 15       # en attendant que ce soit fini
NIGHT_WAIT = 12 * 60  # la nuit, tient dans les 20 minutes du service (configurer-relais.sh), installation comprise
HAND_WAIT = 60 * 60   # à la main : au-delà d'une heure, autant réessayer plus tard


def version_key(text: str) -> tuple:
    """« 0.4.0b1 » → (0, 4, 0, 1, 1) ; une version finale passe après ses pré-versions."""
    match = _VERSION.match(text.strip())
    if not match:
        return (0, 0, 0, 0, 0)
    major, minor, patch = int(match[1]), int(match[2]), int(match[3] or 0)
    if match[4]:
        return major, minor, patch, _PRE_RANK[match[4].lower()], int(match[5] or 0)
    return major, minor, patch, 9, 0


class Failure(Exception):
    """Étape ratée, expliquée en français."""


class Later(Exception):
    """Quelqu'un se sert de Foulée : rien n'est installé, et ce n'est pas une panne."""


class Updater:
    def __init__(self, root: Path, state_dir: Path, *, console: bool = False, channel: str = "stable",
                 auto: bool = False, force: bool = False, patient: bool = False, now: bool = False) -> None:
        self.auto, self.force = auto, force
        self.patient, self.now = patient or auto, now
        self.steps: dict = {}  # installée et disponible, rappelées à chaque étape
        self.root = root
        self.state_dir = state_dir
        self.console = console
        self.channel = channel if channel in BRANCHES else "stable"
        self.branch = BRANCHES[self.channel]
        self.uv = os.environ.get("FOULEE_UV", "/usr/local/bin/uv")
        self.systemctl = os.environ.get("FOULEE_SYSTEMCTL", "systemctl")
        self.service = os.environ.get("FOULEE_SERVICE") or "foulee-web.service"
        self.api = os.environ.get("FOULEE_GITHUB_API", "https://api.github.com")
        # l'adresse qui dit si le service va bien : celle du relais, sur la machine ; sinon rien à vérifier
        port = os.environ.get("FOULEE_PORT") or "8770"
        self.health = os.environ.get("FOULEE_SANTE") or (
            f"http://127.0.0.1:{port}/api/v1/sante" if self.service.startswith("foulee-relais") else "")

    # ------------------------------------------------------------------ outils
    def state(self, status: str, message: str, **extra: object) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        data = {"statut": status, "message": message, "horodatage": time.time(), "canal": self.channel, **extra}
        temporary = self.state_dir / "etat.json.tmp"
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.chmod(temporary, 0o644)
        os.replace(temporary, self.state_dir / "etat.json")
        if self.console:
            print(message, flush=True)

    def run(self, *command: str, env: dict | None = None) -> str:
        try:
            result = subprocess.run(command, cwd=self.root, env=env, capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Failure(f"« {' '.join(command[:2])} » impossible : {exc}") from exc
        if result.returncode != 0:
            lines = [line for line in (result.stderr or result.stdout).splitlines() if line.strip()]
            raise Failure(f"« {' '.join(command[:3])} » a échoué : {' / '.join(lines[-3:]) or result.returncode}")
        return result.stdout

    def git(self, *args: str) -> str:
        return self.run("git", "-C", str(self.root), *args)

    def version_at(self, ref: str) -> str:
        match = re.search(r'__version__\s*=\s*"([^"]+)"', self.git("show", f"{ref}:foulee/__init__.py"))
        return match.group(1) if match else "?"

    # --------------------------------------------------------- les tests de GitHub
    def _github(self, query: str) -> list[dict] | None:
        """Les passages des tests (workflow tests.yml) ; None si GitHub ne répond pas, ou si le dépôt n'y est pas."""
        found = re.search(r"github\.com[:/]+([\w.-]+/[\w.-]+?)(?:\.git)?/?$", self.git("remote", "get-url", "origin").strip())
        if not found and "FOULEE_GITHUB_API" not in os.environ:
            return None
        name = found.group(1) if found else "essai/essai"
        request = urllib.request.Request(f"{self.api}/repos/{name}/actions/workflows/tests.yml/runs?{query}",
                                         headers={"Accept": "application/vnd.github+json", "User-Agent": "Foulee"})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                runs = json.load(response).get("workflow_runs")
        except (OSError, ValueError, AttributeError):
            return None
        return runs if isinstance(runs, list) else None

    def tests_of(self, commit: str) -> str:
        """« reussis », « echoues », « en_cours », ou « inconnus » (GitHub muet, ou tests jamais lancés)."""
        runs = self._github(f"head_sha={commit}&per_page=5")
        if not runs:
            return "inconnus"
        if any(r.get("conclusion") == "success" for r in runs):
            return "reussis"
        return "en_cours" if any(r.get("status") != "completed" for r in runs) else "echoues"

    def is_ancestor(self, old: str, new: str) -> bool:
        return subprocess.run(["git", "-C", str(self.root), "merge-base", "--is-ancestor", old, new],
                              capture_output=True).returncode == 0

    def tested_commit(self, remote: str) -> str | None:
        """Pour la nuit : le commit le plus récent de la branche dont les tests ont réussi, jamais plus vieux que
        celui qui est installé."""
        runs = self._github(f"branch={self.branch}&status=success&per_page=30")
        if runs is None:
            raise Failure("GitHub ne dit pas si les tests ont réussi : rien n'est installé, nouvel essai la nuit prochaine.")
        head = self.git("rev-parse", "HEAD").strip()
        green = {r.get("head_sha") for r in runs}
        for commit in self.git("rev-list", remote, "--max-count=200").split():
            if commit in green:
                return commit if self.is_ancestor(head, commit) or not self.is_ancestor(commit, head) else head
        return None

    def wait_for_tests(self, commit: str) -> None:
        """À la main : attend la fin des tests en cours, et refuse une version dont les tests ont échoué."""
        result, end = self.tests_of(commit), time.monotonic() + TESTS_WAIT
        if result == "en_cours":
            self.state("en_cours", "Les tests de cette version tournent encore sur GitHub : j'attends leur résultat (3 min en général)…")
        while result == "en_cours" and time.monotonic() < end:
            time.sleep(10)
            result = self.tests_of(commit)
        if result in ("echoues", "en_cours"):
            why = "ont échoué" if result == "echoues" else "ne sont pas finis"
            raise Failure(f"Les tests de cette version {why} sur GitHub : elle n'est pas installée, Foulée reste comme il est. "
                          "(Pour l'installer quand même : ajoute --force.)")

    # -------------------------------------------------------- qui s'en sert en ce moment
    def present(self) -> list[tuple[str, int]]:
        """[(nom, secondes depuis son dernier geste)], sans l'administrateur ; vide si le relais n'en dit rien."""
        import sqlite3

        data = Path(os.environ.get("FOULEE_DATA") or "/var/lib/foulee")
        try:
            seen = json.loads((data / "presence.json").read_text(encoding="utf-8"))["vus"]
            active = {int(k): max(0, int(time.time() - at)) for k, at in seen.items() if time.time() - at < ACTIVE}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []
        names: dict[int, str] = {}
        try:  # immutable=1 : root ne laisse aucun fichier à lui à côté de la base (voir configured_channel)
            with sqlite3.connect(f"file:{data / 'relais.db'}?mode=ro&immutable=1", uri=True) as conn:
                names = dict(conn.execute(f"SELECT id, nom FROM comptes WHERE id IN ({','.join('?' * len(active))})", list(active)))
        except sqlite3.Error:
            pass
        return sorted(((names.get(k) or "Un membre du club", s) for k, s in active.items()), key=lambda who: who[1])

    @staticmethod
    def tell(people: list[tuple[str, int]]) -> str:
        return "\n".join(f"  {name}, " + ("à l'instant" if s < 60 else f"il y a {round(s / 60)} min") for name, s in people)

    def make_room(self) -> None:
        """Personne ne se sert de Foulée, ou on a choisi de passer outre ; sinon, on attend, ou rien ne se fait (Later)."""
        people = [] if self.now else self.present()
        if not people:
            return
        if not self.patient:
            count = "une personne se sert" if len(people) == 1 else f"{len(people)} personnes se servent"
            print(f"La mise à jour ne peut pas se faire tout de suite : {count} de Foulée.\n{self.tell(people)}\n"
                  "Elle couperait Foulée une quinzaine de secondes : ce qu'on enregistre à ce moment-là serait perdu.\n", flush=True)
            if not (self.console and sys.stdin.isatty()):
                raise Later("Rien n'est installé. Ajoute --attendre pour patienter, ou --maintenant pour passer outre.")
            print("  a       attendre la fin, puis mettre à jour (laisse cette fenêtre ouverte)\n"
                  "  m       mettre à jour maintenant quand même\n"
                  "  Entrée  arrêter là\n", flush=True)
            try:
                choice = input("Ton choix : ").strip().lower()[:1]
            except (EOFError, KeyboardInterrupt):
                choice = ""
            if choice == "m":
                self.now = True
                return
            if choice != "a":
                raise Later("D'accord, rien n'est installé.")
            self.patient = True
        self.wait_for_people(NIGHT_WAIT if self.auto else HAND_WAIT)

    def wait_for_people(self, limit: float) -> None:
        end, said = time.monotonic() + limit, None
        while people := self.present():
            if time.monotonic() >= end:
                raise Later("Quelqu'un se servait encore de Foulée : la mise à jour est remise à la nuit prochaine." if self.auto else
                            "Toujours quelqu'un après une heure : rien n'est installé, réessaie plus tard.")
            names = ", ".join(name for name, _ in people)
            if self.console and names != said:
                print(f"J'attends que ce soit fini pour : {names}. (Ctrl+C pour arrêter.)", flush=True)
            said = names
            try:
                time.sleep(float(os.environ.get("FOULEE_MAJ_REGARD") or LOOK_EVERY))
            except KeyboardInterrupt:
                raise Later("Arrêté : rien n'est installé.") from None
        if said and self.console:
            print("Plus personne : je mets à jour.", flush=True)

    # ------------------------------------------------------- le contrôle et le retour
    def answers(self, version: str) -> bool:
        """Le service redémarré répond, avec la bonne version, et tient quelques secondes."""
        if not self.health:
            return True
        end, good = time.monotonic() + float(os.environ.get("FOULEE_SANTE_ATTENTE") or HEALTH_WAIT), 0
        while time.monotonic() < end:
            try:
                with urllib.request.urlopen(self.health, timeout=5) as response:
                    good = good + 1 if json.load(response).get("version") == version else 0
            except (OSError, ValueError, AttributeError):
                good = 0
            if good >= 3:
                return True
            time.sleep(1.5)
        return False

    def apply(self, commit: str) -> None:
        """Le code de ce commit, ses bibliothèques et ses réglages système (le service n'est pas relancé)."""
        self.git("checkout", "--quiet", "--force", "-B", self.branch, commit)
        env = {**os.environ, "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR", "/opt/uv/python"),
               "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", "/opt/uv/cache")}
        if self.steps:
            self.state("en_cours", "Mise à jour des bibliothèques…", **self.steps)
        self.run(self.uv, "sync", "--no-dev", "--compile-bytecode", "--quiet", env=env)
        self.run(str(self.root / ".venv" / "bin" / "python"), "-m", "compileall", "-q", str(self.root / "foulee"))
        # Réglages système de la nouvelle version (nouveaux services, nouvelles options)
        if self.steps:
            self.state("en_cours", "Réglage des services…", **self.steps)
        # Le relais du club a ses propres réglages et son propre service (FOULEE_CONFIGURER, FOULEE_SERVICE)
        configure = os.environ.get("FOULEE_CONFIGURER") or "configurer-serveur.sh"
        self.run("bash", str(self.root / "scripts" / Path(configure).name))

    def go_back(self, commit: str, version: str, refused: str, why: str) -> None:
        """Remet la version d'avant et la relance ; la version refusée est notée pour la mise à jour de la nuit."""
        self.state("en_cours", f"{why} Je remets la version d'avant…")
        self.steps = {}
        (self.state_dir / "refusee").write_text(refused + "\n", encoding="utf-8")
        try:
            self.apply(commit)
            self.run(self.systemctl, "restart", self.service)
        except Failure as exc:
            raise Failure(f"{why} Et la version d'avant n'a pas pu être remise ({exc}) : regarde "
                          f"« journalctl -u {self.service} -n 50 ».") from exc
        back = "Foulée répond de nouveau." if self.answers(version) else \
            f"Mais Foulée ne répond toujours pas : regarde « journalctl -u {self.service} -n 50 »."
        raise Failure(f"{why} La version d'avant est remise, tes données n'ont pas bougé. {back}")

    # ----------------------------------------------------------------- actions
    def fetch(self) -> str:
        """Récupère la branche du canal ; renvoie la référence distante à suivre."""
        try:
            self.git("fetch", "--quiet", "origin", self.branch)
        except Failure as exc:
            if "couldn't find remote ref" in str(exc).lower() or "not found" in str(exc).lower():
                raise Failure(f"La branche « {self.branch} » n'existe pas encore sur GitHub.") from exc
            raise
        return f"origin/{self.branch}"

    def compare(self) -> dict:
        remote = self.fetch()
        installed, available = self.version_at("HEAD"), self.version_at(remote)
        behind = int(self.git("rev-list", "--count", f"HEAD..{remote}").strip() or 0)
        ahead = int(self.git("rev-list", "--count", f"{remote}..HEAD").strip() or 0)
        if version_key(available) < version_key(installed):
            behind = 0  # jamais de retour en arrière (ex. : on quitte la bêta)
        elif ahead and version_key(available) == version_key(installed):
            behind = 0  # autre branche, même version : rien à installer
        news = [line.strip() for line in self.git("log", "--format=%s", f"HEAD..{remote}").splitlines() if line.strip()]
        return {"installee": installed, "disponible": available, "retard": behind,
                "nouveautes": news[:20] if behind else [], "en_avance": version_key(available) < version_key(installed)}

    def verify(self) -> None:
        self.state("en_cours", "Recherche d'une nouvelle version sur GitHub…")
        info = self.compare()
        if info["retard"]:
            plural = "s" if info["retard"] > 1 else ""
            kind = " (bêta)" if self.channel == "beta" else ""
            message = f"Version {info['disponible']}{kind} disponible ({info['retard']} changement{plural})."
        elif info["en_avance"]:
            message = (f"Tu utilises une bêta ({info['installee']}) : tu repasseras sur la version stable dès "
                       f"qu'elle sera plus récente (actuelle : {info['disponible']}).")
        else:
            message = f"Foulée est à jour (version {info['installee']})."
        self.state("verifie", message, **info)

    def install(self) -> None:
        if not self.auto:
            self.make_room()  # d'entrée : inutile d'attendre les tests de GitHub pour l'apprendre
        self.state("en_cours", "Récupération de la nouvelle version…")
        before, previous = self.version_at("HEAD"), self.git("rev-parse", "HEAD").strip()
        remote = self.fetch()
        if version_key(self.version_at(remote)) < version_key(before):
            raise Failure(f"La version {self.version_at(remote)} est plus ancienne que la tienne ({before}) : "
                          "Foulée ne revient jamais en arrière.")
        target = self.git("rev-parse", remote).strip()
        if self.auto:
            target = self.tested_commit(remote)
            refused = self.state_dir / "refusee"
            if target is None:
                raise Failure("Aucune version récente n'a réussi ses tests sur GitHub : rien n'est installé.")
            if refused.exists() and refused.read_text(encoding="utf-8").strip() == target:
                raise Failure("La dernière version n'avait pas démarré ici : j'attends la suivante.")
            if target == previous:
                self.state("termine", f"Foulée est à jour (version {before}).", installee=before)
                return
        elif not self.force:
            self.wait_for_tests(target)
        self.make_room()      # et juste avant de toucher au code : les tests ont pu durer, quelqu'un a pu revenir
        after = self.version_at(target)
        self.steps = {"installee": before, "disponible": after}
        done = {"installee": after, "precedente": before}
        try:
            self.apply(target)
            if not self.health:  # l'interface se relance elle-même : le compte rendu d'abord
                self.state("termine", f"Foulée {after} est installé. L'interface redémarre (15 s au plus)…", **done)
            else:
                self.state("en_cours", f"Foulée {after} est installé. L'interface redémarre (15 s au plus)…", **done)
            self.run(self.systemctl, "restart", self.service)
        except Failure as exc:
            self.go_back(previous, before, target, f"La mise à jour a échoué ({exc}).")
        if self.health:
            if not self.answers(after):
                self.go_back(previous, before, target, "La nouvelle version ne répond pas.")
            self.state("termine", f"C'est fait : Foulée {after} répond.", **done)
        (self.state_dir / "refusee").unlink(missing_ok=True)

    def from_interface(self) -> int:
        request = self.state_dir / "demande"
        try:
            action = request.read_text(encoding="utf-8").strip().lower()
        except FileNotFoundError:
            return 0
        request.unlink(missing_ok=True)  # sinon le service se relancerait en boucle
        action, _, channel = action.partition(":")
        if action not in ACTIONS or (channel and channel not in BRANCHES):
            self.state("erreur", f"Demande inconnue : « {action[:40]} ».")
            return 1
        self.channel = channel or "stable"
        self.branch = BRANCHES[self.channel]
        self.now = True  # demandée d'un clic, dans l'interface même
        return self.do(action)

    def do(self, action: str) -> int:
        try:
            before = (self.state_dir / "etat.json").read_text(encoding="utf-8")
        except OSError:
            before = None
        try:
            self.verify() if action == "verifier" else self.install()
        except Later as exc:
            if self.auto:
                self.state("reportee", str(exc))
                return 0
            print(str(exc), flush=True)
            # l'administration retrouve le compte rendu d'avant, pas « en cours » pour toujours
            if before is not None:
                (self.state_dir / "etat.json").write_text(before, encoding="utf-8")
            else:
                (self.state_dir / "etat.json").unlink(missing_ok=True)
            return 3
        except Failure as exc:
            self.state("erreur", str(exc))
            return 1
        except Exception as exc:  # toute erreur doit apparaître dans les Réglages
            self.state("erreur", f"Erreur inattendue : {exc}")
            return 1
        return 0


def configured_channel(root: Path | None = None) -> str:
    """Canal choisi dans les Réglages de Foulée (lu directement dans sa base).

    Jamais choisi : une bêta installée continue de suivre les bêtas, sinon canal stable. Le relais du club, qui
    n'a pas de Réglages, suit la version choisie dans sa page d'administration (fichier DONNEES/canal-maj, écrit
    par le relais), sinon le canal de FOULEE_CANAL.
    """
    import sqlite3

    chosen = Path(os.environ.get("FOULEE_DATA") or "/var/lib/foulee") / "canal-maj"
    try:
        value = chosen.read_text(encoding="utf-8").strip()
        if value in BRANCHES:
            return value
    except OSError:
        pass
    if os.environ.get("FOULEE_CANAL") in BRANCHES:
        return os.environ["FOULEE_CANAL"]

    root = root or Path(__file__).resolve().parent.parent
    match = re.search(r'__version__\s*=\s*"([^"]+)"', (root / "foulee" / "__init__.py").read_text(encoding="utf-8"))
    default = "beta" if match and version_key(match.group(1))[3] < 9 else "stable"
    database = Path(os.environ.get("FOULEE_DATA") or "/var/lib/foulee") / "foulee.db"
    if not database.exists():
        return default
    try:
        # immutable=1 : root ne crée aucun fichier à côté de la base (des -wal/-shm appartenant à root
        # empêcheraient l'utilisateur foulee de l'ouvrir ensuite)
        with sqlite3.connect(f"file:{database}?mode=ro&immutable=1", uri=True) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'canal_maj'").fetchone()
        value = json.loads(row[0]) if row else default
    except (sqlite3.Error, ValueError):
        value = default
    return value if value in BRANCHES else "stable"


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    state_dir = Path(os.environ.get("FOULEE_MAJ") or "/var/lib/foulee/maj")
    if "--depuis-interface" in argv:
        return Updater(root, state_dir).from_interface()
    actions = [arg for arg in argv if arg in ACTIONS]
    if "--canal" in argv and argv.index("--canal") + 1 < len(argv):
        channel = argv[argv.index("--canal") + 1]
    else:
        channel = configured_channel()
    if len(actions) != 1 or channel not in BRANCHES:
        print(__doc__)
        return 2
    return Updater(root, state_dir, console="--console" in argv, channel=channel, auto="--auto" in argv,
                   force="--force" in argv, patient="--attendre" in argv, now="--maintenant" in argv).do(actions[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
