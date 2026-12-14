"""Les plans d'entraînement du coach : un plan par élève et par objectif, calculé par plan_course, gardé avec ses
paramètres, et envoyé semaine par semaine dans le calendrier de l'élève (des séances proposées comme les autres).

Recalculer un plan (paramètres changés) garde telles quelles les semaines déjà envoyées : l'élève les a reçues."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .. import plan_course
from . import club
from .store import RelayError, now


def _row_dict(row: sqlite3.Row, students: dict | None = None) -> dict:
    plan = json.loads(row["plan"])
    sent = json.loads(row["envois"] or "{}")
    for week in plan["semaines"]:
        week["envoi"] = sent.get(str(week["num"]))
    student = (students or {}).get(row["eleve_id"])
    return {"id": row["id"], "eleve_id": row["eleve_id"], "eleve_nom": student["nom"] if student else None,
            "titre": row["titre"], "parametres": json.loads(row["parametres"]), **plan,
            "envoyees": len(sent), "cree_le": row["cree_le"], "modifie_le": row["modifie_le"]}


def _generate(params: Any) -> dict:
    try:
        return plan_course.generate(params, club._today())
    except plan_course.PlanError as exc:
        raise RelayError(str(exc)) from None


def preview(params: Any) -> dict:
    """Le plan calculé, sans l'enregistrer (la page le redessine à chaque réglage)."""
    return _generate(params)


def _get(conn: sqlite3.Connection, coach_id: int, plan_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM plans WHERE id = ? AND coach_id = ?", (plan_id, coach_id)).fetchone()
    if row is None:
        raise RelayError("Plan introuvable.")
    return row


def plans_of(conn: sqlite3.Connection, coach_id: int) -> list[dict]:
    students = club.students_of(conn, coach_id)
    out = []
    for row in conn.execute("SELECT * FROM plans WHERE coach_id = ? ORDER BY modifie_le DESC", (coach_id,)):
        item = _row_dict(row, students)
        out.append({k: item[k] for k in ("id", "eleve_id", "eleve_nom", "titre", "envoyees", "modifie_le",
                                         "distance_nom", "resume")}
                   | {"date_course": item["parametres"]["date_course"], "total": len(item["semaines"])})
    return out


def get(conn: sqlite3.Connection, coach_id: int, plan_id: int) -> dict:
    return _row_dict(_get(conn, coach_id, plan_id), club.students_of(conn, coach_id))


def _title(payload: dict, plan: dict) -> str:
    title = str(payload.get("titre") or "").strip()[:80]
    return title or f"{plan['distance_nom']} du {plan['parametres']['date_course']}"


def save(conn: sqlite3.Connection, coach_id: int, payload: dict) -> dict:
    students = club.students_of(conn, coach_id)
    student = int(payload.get("eleve") or 0)
    if student not in students:
        raise RelayError("Choisis un élève de ton groupe.")
    plan = _generate(payload.get("parametres"))
    stamp = now()
    cur = conn.execute("INSERT INTO plans(coach_id, eleve_id, titre, parametres, plan, envois, cree_le, modifie_le) "
                       "VALUES (?,?,?,?,?,'{}',?,?)",
                       (coach_id, student, _title(payload, plan), json.dumps(plan["parametres"], ensure_ascii=False),
                        json.dumps(plan, ensure_ascii=False), stamp, stamp))
    return get(conn, coach_id, cur.lastrowid)


def update(conn: sqlite3.Connection, coach_id: int, plan_id: int, payload: dict) -> dict:
    row = _get(conn, coach_id, plan_id)
    plan = _generate(payload.get("parametres"))
    sent = json.loads(row["envois"] or "{}")
    if sent:  # les semaines déjà envoyées restent comme l'élève les a reçues
        old = {w["lundi"]: w for w in json.loads(row["plan"])["semaines"]}
        kept = {old[w["lundi"]]["num"]: w for w in plan["semaines"] if w["lundi"] in old}
        for i, week in enumerate(plan["semaines"]):
            previous = old.get(week["lundi"])
            if previous and str(previous["num"]) in sent:
                plan["semaines"][i] = {**previous, "num": week["num"]}
        sent = {str(kept[int(n)]["num"]): v for n, v in sent.items() if int(n) in kept}
    conn.execute("UPDATE plans SET titre = ?, parametres = ?, plan = ?, envois = ?, modifie_le = ? WHERE id = ?",
                 (_title(payload, plan), json.dumps(plan["parametres"], ensure_ascii=False),
                  json.dumps(plan, ensure_ascii=False), json.dumps(sent), now(), plan_id))
    return get(conn, coach_id, plan_id)


def delete(conn: sqlite3.Connection, coach_id: int, plan_id: int) -> bool:
    """Le plan disparaît ; les séances déjà envoyées restent dans le calendrier de l'élève."""
    _get(conn, coach_id, plan_id)
    conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,))
    return True


def send_week(conn: sqlite3.Connection, coach_id: int, plan_id: int, num: int) -> dict:
    """Les séances d'une semaine du plan, proposées à l'élève (sauf la course elle-même, déjà son objectif)."""
    row = _get(conn, coach_id, plan_id)
    plan = json.loads(row["plan"])
    sent = json.loads(row["envois"] or "{}")
    week = next((w for w in plan["semaines"] if w["num"] == num), None)
    if week is None:
        raise RelayError("Semaine introuvable.")
    if str(num) in sent:
        raise RelayError(f"La semaine {num} est déjà envoyée.")
    ids = []
    for s in week["seances"]:
        if s["type"] == "course":
            continue
        body: dict[str, Any] = {"eleves": [row["eleve_id"]], "date": s["date"], "titre": s["titre"],
                                "sport": s.get("sport") or "course", "consigne": s.get("consigne") or ""}
        if s.get("renfo"):
            body["renfo"] = {**s["renfo"], "consigne": s.get("consigne") or ""}
        else:
            body["blocs"] = s["blocs"]
        ids += [p["id"] for p in club.create_proposals(conn, coach_id, body)]
    sent[str(num)] = {"le": now(), "propositions": ids}
    conn.execute("UPDATE plans SET envois = ?, modifie_le = ? WHERE id = ?", (json.dumps(sent), now(), plan_id))
    return {"plan": get(conn, coach_id, plan_id), "propositions": ids}
