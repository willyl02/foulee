"""Des montres COROS dans la démonstration (demo_en_ligne.py), pour les captures de leur guide (captures_coros.py) : Léna n'a qu'une
COROS, Camille a les deux montres, Hugo peut en relier une. COROS est joué par le faux des tests (tests/fake_coros.py).

    FOULEE_COROS=1 uv run python scripts/notice/demo_en_ligne.py DOSSIER [PORT]
"""

import random
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fit_demo import loop, step, workout_file

from foulee import db, sync
from foulee.coros import client
from foulee.relais import espaces, garmin, service, store

sys.path.append(str(Path(__file__).resolve().parents[2] / "tests"))

EASY = ("6:20", "5:50")
WEEK = {1: "vma", 3: "footing", 5: "seuil", 6: "longue"}      # mardi, jeudi, samedi, dimanche


class Coros:
    """COROS, un compte par membre : son jeton commence par son nom (« lena|acces-0 »)."""

    def __init__(self, **accounts):
        self.accounts = accounts

    def __call__(self, method, url, *, headers, form=None, body=None):
        path = urlsplit(url).path
        who, _, token = headers.get("Authorization", "")[7:].partition("|")
        if path == "/connect/register" or not token:
            return next(iter(self.accounts.values()))(method, url, headers=headers, form=form, body=body)
        return self.accounts[who](method, url, headers={**headers, "Authorization": f"Bearer {token}"}, form=form, body=body)


def session(kind: str, rng: random.Random) -> tuple[str, list, list]:
    """Le nom d'une séance, ses étapes et ce qui a été couru."""
    if kind == "footing":
        return "Footing", [step("active", 3000, *EASY)], [(0, 60 * rng.randint(42, 58), "6:02", 138)]
    if kind == "longue":
        return "Sortie longue", [step("active", 5400, *EASY)], [(0, 60 * rng.randint(82, 105), "5:58", 142)]
    warm, calm = step("warmup", 1200, *EASY), step("cooldown", 600, *EASY)
    if kind == "vma":
        fast = [x for _ in range(10) for x in ((1, 60, rng.choice(("3:52", "3:56", "4:00")), 172), (2, 60, "6:40", 150))]
        return "VMA 10 × 1 min", [warm, step("active", 60, "4:05", "3:45"), step("rest", 60, *EASY), loop(1, 10), calm], \
            [(0, 1200, "6:05", 132), *fast, (4, 600, "6:15", 136)]
    blocks = [x for _ in range(3) for x in ((1, 600, rng.choice(("4:32", "4:36", "4:40")), 168), (2, 120, "6:40", 146))]
    return "Seuil 3 × 10 min", [warm, step("active", 600, "4:45", "4:25"), step("rest", 120, *EASY), loop(1, 3), calm], \
        [(0, 1200, "6:05", 134), *blocks, (4, 600, "6:15", 138)]


def history(fake, night, days: int, seed: int) -> None:
    """Quatre sorties par semaine, les nuits, la VFC, les pas."""
    rng = random.Random(seed)
    for back in range(days, -1, -1):
        day = date.today() - timedelta(days=back)  # noqa: DTZ011 (le jour local)
        iso = day.isoformat()
        fake.nights[iso] = night(score=rng.randint(68, 92), asleep=f"{rng.randint(6, 8)}h {rng.randint(0, 59)}min", awake=f"{rng.randint(6, 38)} min")
        fake.hrv[iso] = f"HRV Avg: {round(58 + rng.gauss(0, 5))} ms"
        fake.days[iso] = (f"Steps: {rng.randint(5200, 17800):,} | Calories: {rng.randint(320, 1100)} kcal | Exercise: {rng.randint(0, 90)} min\n"
                          f"Average Stress: {rng.randint(18, 44)} | Resting HR: {round(49 + rng.gauss(0, 1.6))} bpm")
        if kind := WEEK.get(day.weekday()):
            start = datetime(day.year, day.month, day.day, 17 if day.weekday() < 5 else 8, rng.randint(2, 50), tzinfo=timezone.utc)
            name, steps, runs = session(kind, rng)
            content, total = workout_file(start, name, steps, runs)
            fake.activity(start.replace(tzinfo=None), name=name, minutes=round(total["duree_s"] / 60), km=round(total["distance_m"] / 1000, 2),
                          hr=round(total["fc"]), fit=content)


def brancher(ids: dict[str, int]) -> None:
    """``ids`` : le numéro de chaque compte de la démonstration."""
    from fake_coros import FakeCoros, night

    lena, camille = FakeCoros(), FakeCoros()
    history(lena, night, 100, 5)
    history(camille, night, 9, 8)
    client.transport = Coros(lena=lena, camille=camille)
    with store.session() as conn:
        service.update(conn, {"coros": "tous"})
        conn.execute("DELETE FROM garmin_liens WHERE compte_id = ?", (ids["lena"],))
        for who in ("lena", "camille"):
            tokens = garmin._seal({"access": f"{who}|acces-0", "refresh": f"{who}|renouv-0", "expire": 9e12, "client_id": "appli-1"})  # noqa: SLF001
            conn.execute("INSERT INTO coros_liens(compte_id, jetons, relie_le) VALUES (?,?,?)", (ids[who], tokens, store.now()))
    with espaces.using(ids["lena"]), db.session() as conn:      # elle n'a jamais eu de Garmin
        for table in ("laps", "streams", "exercises", "exercise_sets", "activities", "daily", "raw", "calendar_events", "sync_log"):
            conn.execute(f"DELETE FROM {table}")
        db.delete_meta(conn, "last_sync")
    for who in ("lena", "camille"):
        with espaces.using(ids[who]):
            sync.run(sources=["coros"])
