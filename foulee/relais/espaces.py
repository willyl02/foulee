"""L'espace de chaque compte sur le serveur : un dossier à lui, avec sa base Foulée, comme un profil de la version
locale. Les données que Garmin pousse pour le coureur y sont rangées (garmin_recus.py) ; l'appli en ligne y lit.

Une base par compte : deux comptes ne peuvent pas se mêler, et exporter ou effacer un compte revient à un dossier.
"""

from __future__ import annotations

import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .. import config
from . import store


def folder(account_id: int) -> Path:
    return store.db_path().parent / "comptes" / f"compte-{int(account_id)}"


def profile(account_id: int) -> dict:
    """Le « profil » Foulée du compte : tout ce qui touche au disque, dans ce bloc, vise son dossier."""
    return {"id": f"compte-{int(account_id)}", "nom": f"compte {int(account_id)}", "dossier": str(folder(account_id))}


@contextmanager
def using(account_id: int) -> Iterator[None]:
    with config.using_profile(profile(account_id)):
        yield


def exists(account_id: int) -> bool:
    return folder(account_id).exists()


def erase(account_id: int) -> bool:
    """Efface l'espace du compte (sa base, ses fichiers FIT). Renvoie True s'il existait."""
    path = folder(account_id)
    base = (store.db_path().parent / "comptes").resolve()
    if not path.exists():
        return False
    if path.resolve().parent != base:  # garde-fou : jamais rien en dehors de « comptes/ »
        raise RuntimeError(f"Espace de compte inattendu : {path}")
    shutil.rmtree(path)
    return True
