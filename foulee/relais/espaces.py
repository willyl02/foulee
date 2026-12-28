"""L'espace de chaque compte sur le serveur : un dossier à lui, avec sa base Foulée, comme un profil de la version
locale. Les données que Garmin pousse pour le coureur y sont rangées (garmin_recus.py) ; l'appli en ligne y lit.

Une base par compte : deux comptes ne peuvent pas se mêler, et exporter ou effacer un compte revient à un dossier.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .. import config
from . import store

log = logging.getLogger("foulee.relais.espaces")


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


def left_by(account_id: int, source: str) -> dict | None:
    """Ce qu'une montre a laissé dans l'espace : ses séances, depuis quand, et ses journées. None : rien."""
    from .. import db

    if not exists(account_id):
        return None
    with using(account_id), db.session(readonly=True) as conn:
        runs = conn.execute("SELECT COUNT(*) AS n, MIN(date) AS d FROM activities WHERE source = ?", (source,)).fetchone()
        days = conn.execute("SELECT COUNT(DISTINCT date) AS n FROM daily WHERE source = ?", (source,)).fetchone()["n"]
    return {"seances": runs["n"], "depuis": runs["d"], "jours": days} if runs["n"] or days else None


def erase_source(relay: sqlite3.Connection, account_id: int, source: str) -> bool:
    """Efface ce qui vient d'une montre, et d'elle seule : ses séances (courbes, tours, fichiers), ses journées, et l'extrait que
    voyait son coach, qui se refait avec ce qui reste. Les réglages, les vues, les parcours et l'autre montre ne sont pas à elle.
    Renvoie True s'il y avait un espace."""
    from .. import analysis, db, vault

    relay.execute("DELETE FROM partages WHERE eleve_id = ?", (account_id,))
    if source == "garmin":
        relay.execute("DELETE FROM garmin_recus WHERE compte_id = ?", (account_id,))
    relay.commit()                                   # la suite peut durer quelques secondes : le relais n'attend pas après elle
    if not exists(account_id):
        return False
    with using(account_id):
        with db.session() as conn:
            files = [r["fit_path"] for r in conn.execute("SELECT fit_path FROM activities WHERE source = ? AND fit_path IS NOT NULL", (source,))]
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
            kept = {Path(r["fit_path"]).name for r in conn.execute("SELECT fit_path FROM activities WHERE fit_path IS NOT NULL")}
            _compact(conn)
        # un fichier arrivé avant le résumé de sa séance n'est rattaché à rien : ceux de COROS portent son nom, ceux de Garmin un numéro
        files += [p for p in config.fit_dir().glob("*.fit") if p.name not in kept and p.name.startswith("coros-") == (source == "coros")]
        for path in files:
            Path(path).unlink(missing_ok=True)
        if source == "garmin" and vault.has_key():   # sans quoi la synchro suivante ferait tout revenir
            vault.delete_key()
    return True


def _compact(conn: sqlite3.Connection) -> None:
    """Une ligne supprimée reste lisible dans le fichier de la base tant que rien ne passe dessus : la base se réécrit sans elle."""
    try:
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError as exc:          # une autre page lit l'espace au même moment
        log.warning("Base non réécrite après un effacement : %s", exc)
