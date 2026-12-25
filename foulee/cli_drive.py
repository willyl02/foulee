"""« foulee relais drive » : la copie de chaque nuit sur le Google Drive de l'administrateur (relais/copies.py), côté serveur.

Seul ce qui ne doit pas passer par la page d'administration se fait ici : donner l'accès créé chez Google, et tout ce qui demande la
clé de secours. Elle se tape sans s'afficher, sert le temps de la commande, et n'est écrite nulle part.
"""

from __future__ import annotations

import getpass
import time
from collections.abc import Callable
from datetime import datetime

from .francais import day_text
from .relais import cadenas, copies, drive, sauvegarde

PASTE = "ne s'affiche pas ; colle avec un clic droit ou Ctrl+Maj+V, puis Entrée"
WHERE = "Administration → Sauvegardes → « Copie sur ton Google Drive »"
BY_HAND = """Aucune copie à lire d'ici. Prends la dernière dans ton Google Drive, dossier « Foulée », puis :
  1. depuis ton ordinateur : scp NOM.zip.age UTILISATEUR@ADRESSE-DE-LA-VM:
  2. ici : sudo install -o foulee -m 600 ~/NOM.zip.age /var/lib/foulee/sauvegardes/
  3. relance cette commande : elle la trouvera."""


def run(sub: str | None, say: Callable[[str], None], ask: Callable[..., str]) -> int:
    """``say`` et ``ask`` : ceux de cli.py."""
    actions = {None: _access, "verifier": _check, "restaurer": _restore}
    if sub not in actions:
        say("Usage : foulee relais drive [verifier | restaurer]")
        return 1
    try:
        return actions[sub](say, ask)
    except (drive.DriveError, sauvegarde.BackupError, cadenas.CadenasError) as exc:
        say(f"✗ {exc}")
        if getattr(exc, "link", None):
            say(f"  {exc.link}")
        return 1
    except OSError as exc:                                  # le plus souvent : plus de place sur le disque
        say(f"✗ Le disque du serveur a dit non : {exc.strerror or exc}.")
        return 1


def _when(moment: str | None) -> str:
    if not moment:
        return "?"
    at = datetime.fromisoformat(moment)
    return f"{day_text(at.date(), weekday=False, year=True)} à {at.hour} h {at:%M}"


def _size(size: int) -> str:
    return f"{size / 1e9:.1f} Go".replace(".", ",") if size >= 1e9 else f"{size / 1e6:.0f} Mo" if size >= 1e6 else f"{size / 1e3:.0f} ko"


def _hidden(say, question: str) -> str:
    """Ce qui se tape à l'aveugle. Un collage raté ne se voit pas : on le dit, et on redemande."""
    for _ in range(3):
        typed = getpass.getpass(f"{question} ({PASTE}) : ").strip()
        if typed:
            return typed
        say("Rien reçu : dans un terminal, Ctrl+V ne colle pas. Clic droit, ou Ctrl+Maj+V.")
    return ""


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {(many or one + 's') if n >= 2 else one}"


# ------------------------------------------------------------------ l'accès créé chez Google
def _access(say, ask) -> int:
    known = drive.public()
    if known["client_id"]:
        last = copies.state().get("dernier")
        say(f"Accès Google : {known['client_id']}")
        say(f"Google Drive : {'relié (' + (known['compte'] or 'compte inconnu') + ')' if known['relie'] else 'pas encore relié'}")
        say(f"Clé de secours : {'créée' if known['cle'] else 'pas encore créée'}")
        say(f"Dernière copie : {_when(last['le']) + ', ' + _size(last['taille']) if last else 'aucune'}")
        if ask("Remplacer l'accès Google ? (oui/non)", "non").lower() != "oui":
            return 0
    say("L'identifiant et le secret de l'accès que tu viens de créer chez Google (« ID client » et « Code secret du client »).")
    client_id = ask("ID client :").strip()
    secret = _hidden(say, "Code secret du client")
    drive.save_app(client_id, secret)
    say(f"✓ Accès enregistré : secret de {len(secret)} caractères, dans un fichier lisible par le relais seul.")
    say(f"La suite est dans ton navigateur : {WHERE}.")
    return 0


# ------------------------------------------------------------------ la clé de secours
def _key(say) -> str:
    return _hidden(say, "Ta clé de secours, AGE-SECRET-KEY-1…")


def _progress(say) -> Callable[[int, int], None]:
    seen = {"tenth": -1}

    def shown(done: int, total: int) -> None:
        tenth = 10 * done // max(1, total)
        if tenth > seen["tenth"]:
            seen["tenth"] = tenth
            say(f"  {tenth * 10} %")
    return shown


def _line(item: dict) -> str:
    place = "sur ce serveur" if item.get("chemin") else "sur ton Drive"
    other = "" if item.get("chemin") or item.get("cle_actuelle") else ", fermée avec une clé d'avant"
    return f"{_when(item['le'])}, {_size(item['taille'])}, {place}{other}"


def _check(say, ask) -> int:
    found = copies.choices()
    if not found:
        say(BY_HAND)
        return 1
    say(f"Je vérifie la dernière copie : {_line(found[0])}.")
    key = _key(say)
    say("Je l'ouvre et je la lis en entier…" if found[0].get("chemin") else "Je la rapatrie, je l'ouvre et je la lis en entier…")
    seen = copies.check(found[0], key, _progress(say))
    say(f"✓ Ta clé l'ouvre, et tout s'y lit : {_count(seen['comptes'], 'compte')}, {_count(seen['espaces'], 'espace')}, "
        f"{_count(seen['seances'], 'séance')}, {_count(seen['montres'], 'montre reliée', 'montres reliées')}, "
        f"{_count(seen['secrets'], 'fichier')} de clés.")
    if seen["montres_illisibles"]:
        say(f"  À part : {_count(seen['montres_illisibles'], 'montre')} à relier de toute façon, dont l'autorisation ne se lit déjà plus sur le serveur.")
    say("Rien n'a changé sur ce serveur, et ta clé n'y est pas restée.")
    return 0


def _choose(say, ask) -> dict | None:
    found = copies.choices()
    if not found:
        say(BY_HAND)
        return None
    if len(found) == 1:
        say(f"Une seule copie à lire d'ici : {_line(found[0])}.")
        return found[0]
    say("Les copies que je peux lire :")
    for number, item in enumerate(found, 1):
        say(f"  {number}. {_line(item)}")
    picked = ask(f"Laquelle ? (1 à {len(found)}, Entrée pour la 1)", "1").strip()
    if not picked.isdigit() or not 1 <= int(picked) <= len(found):
        say("Je n'ai pas compris : un numéro de la liste.")
        return None
    return found[int(picked) - 1]


def _restore(say, ask) -> int:
    item = _choose(say, ask)
    if item is None:
        return 1
    say("Qu'est-ce que tu veux en faire ?")
    say("  1. La ranger avec tes sauvegardes, et choisir dans l'administration ce que tu reprends (un membre, les réglages…)")
    say("  2. Tout remettre : ce serveur est neuf, ou il a tout perdu")
    what = ask("1 ou 2 ?", "1").strip()
    if what not in ("1", "2"):
        say("Je n'ai pas compris : 1 ou 2.")
        return 1
    if what == "2":
        say("Tout ce qui est sur ce serveur (comptes, réglages, données des membres, clés) sera remplacé par ce que contient la copie.")
        if ask("Pour confirmer, tape RESTAURER :").strip() != "RESTAURER":
            say("Rien n'a changé.")
            return 1
    key = _key(say)
    say("Je l'ouvre…" if item.get("chemin") else "Je la rapatrie, puis je l'ouvre…")
    name = copies.bring(item, key, _progress(say))
    if what == "1":
        say(f"✓ Elle est rangée : {name}")
        say("Pour en reprendre une partie : Administration → Sauvegardes, sa ligne, « Restaurer… ». Supprime-la ensuite, elle n'est plus chiffrée.")
        return 0
    try:
        sauvegarde.start_restore(name, list(sauvegarde.PARTS), passphrase=key)
        told = ""
        while (job := sauvegarde.job()).get("etat") == "en_cours":
            if job.get("message") != told:
                told = job.get("message")
                say(f"  {told}")
            time.sleep(0.2)
        if job.get("etat") != "termine":
            raise sauvegarde.BackupError(job.get("message") or "La restauration s'est arrêtée.")
    finally:
        sauvegarde.delete(name)                             # ouverte, elle n'a rien à faire ici
    say(f"✓ {job['message']}")
    say("Il reste à relancer le relais : sudo systemctl restart foulee-relais")
    return 0
