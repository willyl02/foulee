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


def erase_source(account_id: int, source: str) -> bool:
    """Efface de l'espace ce qui vient d'une montre, et d'elle seule : ses séances (courbes, tours, fichiers), ses journées. Les
    réglages, les vues, les parcours et l'autre montre restent. Renvoie True s'il y avait un espace."""
    from .. import analysis, db, vault

    if not exists(account_id):
        return False
    with using(account_id):
        files = []
        with db.session() as conn:
            rows = conn.execute("SELECT id, fit_path FROM activities WHERE source = ?", (source,)).fetchall()
            files = [row["fit_path"] for row in rows if row["fit_path"]]
            tables = [t["name"] for t in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()]
            linked = [t for t in tables if any(c["name"] == "activity_id" for c in conn.execute(f"PRAGMA table_info({t})").fetchall())]
            for table in linked:
                conn.execute(f"DELETE FROM {table} WHERE activity_id LIKE ?", (f"{source}:%",))
            for table in ("activities", "daily", "raw", "sync_state"):
                conn.execute(f"DELETE FROM {table} WHERE source = ?", (source,))
            # la carte de chaleur et la fraîcheur des chemins mélangent toutes les sorties : elles se refont avec celles qui restent
            for table in ("parcours_traces", "parcours_decouvertes", "parcours_sens", "parcours_cases", "parcours_cases_vues"):
                conn.execute(f"DELETE FROM {table}")
            if source == "garmin":
                for key in ("garmin_hr_zones", "garmin_profil"):
                    db.delete_meta(conn, key)
                if "garmin_workouts" in tables:
                    conn.execute("DELETE FROM garmin_workouts")
            else:
                conn.execute("DELETE FROM calendar_events WHERE uid LIKE ?", (f"{source}:%",))
                conn.execute("DELETE FROM meta WHERE substr(key, 1, ?) = ?", (len(source) + 1, f"{source}_"))
            analysis.recompute_daily_calc(conn)
            conn.commit()
        for path in files:
            Path(path).unlink(missing_ok=True)
        if source == "garmin" and vault.has_key():   # sans quoi la synchro suivante ferait tout revenir
            vault.delete_key()
    return True
