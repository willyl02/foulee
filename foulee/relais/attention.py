"""« À voir d'abord », dans « Mes élèves » : qui a besoin de son coach, et pourquoi. Cinq raisons, lues dans ce que l'élève
partage ; un mot du coach après coup, et il retrouve sa place parmi les autres."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from statistics import median

from . import club

HARD = 8                    # une séance notée 8 sur 10 ou plus
MISSED = 2                  # séances prévues manquées en une semaine
MORNINGS = 3                # matins de suite avec une récupération basse
SHORT_NIGHT = 6.0           # heures ; et nettement moins que d'habitude : certains dorment toujours peu
HABIT = 7                   # mesures au moins, pour parler d'habitude
RANKS = ("message", "dur", "manque", "absent", "recup")
DAY = timedelta(days=1)


def _reason(key: str, text: str, since: str, detail: str | None = None) -> dict:
    return {"cle": key, "texte": text, "depuis": since, **({"detail": detail} if detail else {})}


def _hard(sessions: list[dict], today: date) -> dict | None:
    """La dernière séance qu'il a notée, si elle est récente : un footing sans note, le lendemain, n'efface rien."""
    limit = (today - (club.ALERT_DAYS - 1) * DAY).isoformat()
    last = next((s for s in sessions if s.get("effort") and s["date"] >= limit), None)
    if last is None or last["effort"] < HARD:
        return None
    return _reason("dur", f"Séance très dure : {last['effort']:.0f} sur 10", last.get("debut") or last["date"], last.get("ressenti"))


def _missed(conn: sqlite3.Connection, student_id: int, content: dict, today: date) -> dict | None:
    """Les sept derniers jours, pas « cette semaine » : le lundi matin, celle d'avant compte encore."""
    start = today - 7 * DAY
    days = club.week(content, club.proposals(conn, student_id, start, today - DAY, content), start)
    missed = [d["date"] for d in days for p in d["prevu"] if p.get("statut") == "manque"]
    if len(missed) < MISSED:
        return None
    return _reason("manque", f"{len(missed)} séances manquées en 7 jours", (date.fromisoformat(max(missed)) + DAY).isoformat())


def _absent(student: sqlite3.Row, sessions: list[dict], received: str | None, prep: bool, today: date) -> dict | None:
    limit = club.PREP_ALERT_DAYS if prep else club.ALERT_DAYS
    if sessions:
        last = date.fromisoformat(sessions[0]["date"])
        idle = (today - last).days
        return _reason("absent", f"{idle} jours sans séance", (last + limit * DAY).isoformat()) if idle >= limit else None
    # rien du tout : une montre qui n'envoie rien, une blessure… sauf pour qui vient d'arriver
    if not received or student["cree_le"][:10] > (today - 7 * DAY).isoformat():
        return None
    return _reason("absent", "Aucune séance depuis 4 semaines", (today - club.KEEP_DAYS * DAY).isoformat())


def low_recovery(days: list[dict], today: date) -> dict | None:
    """Sommeil, VFC ou FC de repos nettement moins bons que d'habitude, trois matins de suite."""
    by = {d["date"]: d for d in days}
    # ce matin n'est pas toujours arrivé : la montre se synchronise dans la journée
    last = next((d for d in (today, today - DAY) if d.isoformat() in by), None)
    if last is None:
        return None
    before = (last - (MORNINGS - 1) * DAY).isoformat()

    def habit(key: str) -> float | None:
        values = [d[key] for d in days if d["date"] < before and d.get(key) is not None]
        return median(values) if len(values) >= HABIT else None

    sleep, hrv, heart = habit("sommeil_h"), habit("vfc"), habit("fc_repos")
    signals = {
        "Nuits courtes, {} de suite": lambda d: sleep is not None and d.get("sommeil_h") is not None
        and d["sommeil_h"] < SHORT_NIGHT and d["sommeil_h"] <= sleep - 0.75,
        "VFC basse, {} matins de suite": lambda d: hrv is not None and d.get("vfc") is not None and d["vfc"] < 0.9 * hrv,
        "FC de repos haute, {} matins de suite": lambda d: heart is not None and d.get("fc_repos") is not None and d["fc_repos"] >= heart + 4,
    }

    def streak(low) -> int:
        count = 0
        while (d := by.get((last - count * DAY).isoformat())) is not None and low(d):
            count += 1
        return count

    for text, low in (*signals.items(), ("Récupération basse, {} matins de suite", lambda d: any(low(d) for low in signals.values()))):
        if (count := streak(low)) >= MORNINGS:
            return _reason("recup", text.format(count), (last - (count - MORNINGS) * DAY).isoformat())
    return None


def reasons(conn: sqlite3.Connection, coach_id: int, student: sqlite3.Row, content: dict, *, accord: dict | None,
            received: str | None, unread: int, prep: bool, today: date) -> list[dict]:
    """Ce qui le fait passer devant, dans l'ordre où ça compte. ``vu`` : son coach lui a écrit depuis."""
    me, private = student["id"], "(fil = ? OR fil LIKE ?)"
    threads = (f"eleve-{me}", f"seance-{me}-%")

    def last_word(author: int) -> str:
        return conn.execute(f"SELECT COALESCE(MAX(cree_le), '') FROM messages WHERE coach_id = ? AND auteur_id = ? AND {private}",
                            (coach_id, author, *threads)).fetchone()[0]

    accord, sessions = accord or {}, content["seances"]
    found = [_reason("message", "T'a écrit : pas encore lu", last_word(me)) if unread else None,
             _hard(sessions, today),
             _missed(conn, me, content, today) if accord.get("seances") else None,
             _absent(student, sessions, received, prep, today) if accord.get("seances") else None,
             low_recovery(content["jours"], today)]
    answered = last_word(coach_id)
    return [{**r, "vu": r["cle"] != "message" and answered > r["depuis"]} for r in found if r]


def rank(cards: list[dict]) -> None:
    """Pose ``a_voir`` sur chaque élève : sa place parmi ceux à voir d'abord, ou None. La raison d'abord, puis leur nombre, puis
    la plus récente : une absence de trois semaines, le coach la connaît déjà."""
    waiting = []
    for card in cards:
        card["a_voir"] = None
        new = [r for r in card["raisons"] if not r["vu"]]
        if new:
            waiting.append((card, new))
    waiting.sort(key=lambda item: item[1][0]["depuis"], reverse=True)
    waiting.sort(key=lambda item: (RANKS.index(item[1][0]["cle"]), -len(item[1])))
    for place, (card, _) in enumerate(waiting):
        card["a_voir"] = place
