"""Les plans d'entraînement : un plan par coureur et par objectif, calculé par plan_course, gardé avec ses
paramètres, et envoyé semaine par semaine.

Qui fait quoi :
- le coach fait le plan d'un de ses élèves ; « Envoyer la semaine » en fait des séances proposées (calendrier de
  l'élève, et sa montre) ;
- le coureur (élève ou compte sans coach) fait son propre plan ; « Envoyer la semaine » marque la semaine, et Foulée
  la met dans son calendrier (et sur sa montre) de son côté ;
- le coach voit aussi les plans que ses élèves se font, comme les siens (« fait par l'élève »), et peut les ajuster ;
  l'élève voit ceux de son coach, sans les modifier.

Recalculer un plan (paramètres changés) garde telles quelles les semaines déjà envoyées."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .. import plan_course
from . import club
from .store import RelayError, now


def _author(row: sqlite3.Row) -> int:
    return row["auteur_id"] or row["coach_id"]


def _row_dict(conn: sqlite3.Connection, row: sqlite3.Row, me: sqlite3.Row) -> dict:
    plan = json.loads(row["plan"])
    sent = json.loads(row["envois"] or "{}")
    for week in plan["semaines"]:
        week["envoi"] = sent.get(str(week["num"]))
    student = conn.execute("SELECT nom FROM comptes WHERE id = ?", (row["eleve_id"],)).fetchone()
    by_runner = _author(row) == row["eleve_id"]
    return {"id": row["id"], "eleve_id": row["eleve_id"], "eleve_nom": student["nom"] if student else None,
            "titre": row["titre"], "parametres": json.loads(row["parametres"]), **plan,
            "par_eleve": by_runner, "modifiable": by_runner or (me["role"] == "coach" and row["eleve_id"] != me["id"]),
            "envoyees": len(sent), "cree_le": row["cree_le"], "modifie_le": row["modifie_le"]}


def _generate(params: Any) -> dict:
    try:
        return plan_course.generate(params, club._today())
    except plan_course.PlanError as exc:
        raise RelayError(str(exc)) from None


def preview(params: Any) -> dict:
    """Le plan calculé, sans l'enregistrer (la page le redessine à chaque réglage)."""
    return _generate(params)


def _mine(conn: sqlite3.Connection, me: sqlite3.Row) -> set[int]:
    """Les coureurs dont je vois les plans : moi, et mes élèves si je suis coach (un coach court aussi)."""
    return ({me["id"]} | set(club.students_of(conn, me["id"]))) if me["role"] == "coach" else {me["id"]}


def _get(conn: sqlite3.Connection, me: sqlite3.Row, plan_id: int, *, edit: bool = False) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if row is None or row["eleve_id"] not in _mine(conn, me):
        raise RelayError("Plan introuvable.")
    # le plan d'un coureur : à lui, ou à son coach ; celui qu'un coach a fait pour moi (double casquette comprise),
    # je le lis seulement
    if edit and _author(row) != me["id"] and not (me["role"] == "coach" and row["eleve_id"] != me["id"]):
        raise RelayError("Ce plan, c'est ton coach qui l'a fait : demande-lui de l'ajuster.")
    return row


def plans_of(conn: sqlite3.Connection, me: sqlite3.Row, own: bool = False) -> list[dict]:
    """Les plans de mes élèves (coach), ou les miens (own, et toujours pour un coureur)."""
    runners = {me["id"]} if own or me["role"] != "coach" else _mine(conn, me) - {me["id"]}
    if not runners:
        return []
    rows = conn.execute(f"SELECT * FROM plans WHERE eleve_id IN ({','.join('?' * len(runners))}) "
                        "ORDER BY modifie_le DESC", sorted(runners))
    out = []
    for row in rows:
        item = _row_dict(conn, row, me)
        out.append({k: item[k] for k in ("id", "eleve_id", "eleve_nom", "titre", "envoyees", "modifie_le",
                                         "distance_nom", "resume", "par_eleve", "modifiable")}
                   | {"date_course": item["parametres"]["date_course"], "total": len(item["semaines"])})
    return out


def get(conn: sqlite3.Connection, me: sqlite3.Row, plan_id: int) -> dict:
    return _row_dict(conn, _get(conn, me, plan_id), me)


def _title(payload: dict, plan: dict) -> str:
    title = str(payload.get("titre") or "").strip()[:80]
    return title or f"{plan['distance_nom']} du {plan['parametres']['date_course']}"


def save(conn: sqlite3.Connection, me: sqlite3.Row, payload: dict) -> dict:
    student = int(payload.get("eleve") or 0) if me["role"] == "coach" else 0
    if student and student != me["id"]:
        if student not in club.students_of(conn, me["id"]):
            raise RelayError("Choisis un élève de ton groupe.")
    else:
        student = me["id"]  # un coureur (ou un coach, pour lui-même) fait son propre plan
    plan = _generate(payload.get("parametres"))
    stamp = now()
    cur = conn.execute("INSERT INTO plans(coach_id, eleve_id, titre, parametres, plan, envois, cree_le, modifie_le, "
                       "auteur_id) VALUES (?,?,?,?,?,'{}',?,?,?)",
                       (me["id"], student, _title(payload, plan), json.dumps(plan["parametres"], ensure_ascii=False),
                        json.dumps(plan, ensure_ascii=False), stamp, stamp, me["id"]))
    return get(conn, me, cur.lastrowid)


def update(conn: sqlite3.Connection, me: sqlite3.Row, plan_id: int, payload: dict) -> dict:
    row = _get(conn, me, plan_id, edit=True)
    plan = _generate(payload.get("parametres"))
    sent = json.loads(row["envois"] or "{}")
    if sent:  # les semaines déjà envoyées restent comme le coureur les a reçues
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
    return get(conn, me, plan_id)


def delete(conn: sqlite3.Connection, me: sqlite3.Row, plan_id: int) -> bool:
    """Le plan disparaît ; les séances déjà envoyées restent dans le calendrier."""
    _get(conn, me, plan_id, edit=True)
    conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,))
    return True


def send_week(conn: sqlite3.Connection, me: sqlite3.Row, plan_id: int, num: int) -> dict:
    """Une semaine du plan : le coach en fait des séances proposées à l'élève (sauf la course, déjà son objectif) ;
    le coureur la marque envoyée et reçoit ses séances, que Foulée met dans son calendrier."""
    row = _get(conn, me, plan_id, edit=True)
    plan = json.loads(row["plan"])
    sent = json.loads(row["envois"] or "{}")
    week = next((w for w in plan["semaines"] if w["num"] == num), None)
    if week is None:
        raise RelayError("Semaine introuvable.")
    if str(num) in sent:
        raise RelayError(f"La semaine {num} est déjà envoyée.")
    ids = []
    for_student = me["role"] == "coach" and row["eleve_id"] != me["id"]  # mon propre plan : pas de proposition
    if for_student:
        for s in week["seances"]:
            if s["type"] == "course":
                continue
            body: dict[str, Any] = {"eleves": [row["eleve_id"]], "date": s["date"], "titre": s["titre"],
                                    "sport": s.get("sport") or "course", "consigne": s.get("consigne") or ""}
            if s.get("renfo"):
                body["renfo"] = {**s["renfo"], "consigne": s.get("consigne") or ""}
            else:
                body["blocs"] = s["blocs"]
            ids += [p["id"] for p in club.create_proposals(conn, me["id"], body)]
    sent[str(num)] = {"le": now(), "propositions": ids, "par": "coach" if for_student else "eleve"}
    conn.execute("UPDATE plans SET envois = ?, modifie_le = ? WHERE id = ?", (json.dumps(sent), now(), plan_id))
    return {"plan": get(conn, me, plan_id), "propositions": ids, "semaine": week}
