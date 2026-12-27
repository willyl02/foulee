"""Mes parcours : ceux que le coureur garde, avec un nom, une note et une étoile ; et le fichier GPX."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
from datetime import date, timedelta
from typing import Any
from xml.sax.saxutils import escape

from .. import calendrier, db
from . import geo, passages, voies
from .moteur import ParcoursError, Trace

MAX_ROUTES, MAX_POINTS = 300, 20_000
AHEAD_DAYS = 730
INFOS = ("source", "course", "blocs")   # d'où il vient ; la course dont c'est le parcours ; où tombent les blocs d'une séance
TRAIL = 0.5                  # plus de la moitié en chemin : du trail


def read_trace(raw: Any, least: float = 100) -> Trace:
    """Le tracé qu'envoie la page, contrôlé point par point. ``least`` : un bout de tracé peut être plus court qu'un parcours."""
    wrong = ParcoursError("Ce parcours est illisible : recharge la page et recommence.")
    points, sol, traits = (raw.get("points"), raw.get("sol"), raw.get("traits") or "") if isinstance(raw, dict) else (None,) * 3
    if not isinstance(points, list) or not isinstance(sol, str) or not 2 <= len(points) <= MAX_POINTS \
            or len(sol) != len(points) - 1 or not re.fullmatch(r"[csrgi]+", sol) or not isinstance(traits, str) \
            or (traits and (len(traits) != len(sol) or set(traits) - set(voies.LETTERS))):
        raise wrong
    out = []
    try:
        for p in points:
            lat, lon = float(p[0]), float(p[1])
            alt = float(p[2]) if len(p) > 2 and p[2] is not None else None
            if not (-85 <= lat <= 85 and -180 <= lon <= 180) or (alt is not None and not -500 <= alt <= 9000):
                raise wrong
            out.append((round(lat, 6), round(lon, 6), None if alt is None else round(alt, 1)))
    except (TypeError, ValueError, IndexError):
        raise wrong from None
    trace = Trace(out, sol, traits)
    if not least <= trace.mesures()["distance_m"] <= 200_000:
        raise ParcoursError("Un parcours fait entre 100 m et 200 km.")
    return trace


def _row(row: sqlite3.Row, points: bool = False) -> dict:
    item = {"id": row["id"], "nom": row["nom"], "note": row["note"] or "", "favori": bool(row["favori"]),
            "mesures": json.loads(row["mesures"]), "date_prevue": row["date_prevue"], "seance": row["seance"],
            "envoi": json.loads(row["envoi"]) if row["envoi"] else None, "cree_le": row["cree_le"],
            "infos": json.loads(row["infos"]) if row["infos"] else {}}
    if points:
        item.update(points=json.loads(row["points"]), sol=row["sol"], traits=row["traits"] or "")
    else:                                            # de quoi le reconnaître d'un coup d'œil dans la liste
        item["forme"] = [[round(p[0], 5), round(p[1], 5)] for p in geo.simplify(json.loads(row["points"]), 40)]
    return item


def liste(conn: sqlite3.Connection) -> list[dict]:
    """Du plus récent au plus ancien, avec ce qu'on sait déjà de ses passages (« Couru le… »)."""
    done = passages.resume(conn)
    return [{**_row(r), "passages": done.get(r["id"])} for r in conn.execute("SELECT * FROM parcours ORDER BY cree_le DESC, id")]


def get(conn: sqlite3.Connection, ident: str) -> dict:
    row = conn.execute("SELECT * FROM parcours WHERE id = ?", (ident,)).fetchone()
    if row is None:
        raise ParcoursError("Ce parcours n'est plus dans ta liste.")
    return _row(row, points=True)


def _infos(raw: Any, old: dict) -> dict:
    """D'où vient le parcours, et ce qu'on y a attaché : seulement ce que Foulée connaît, et court."""
    raw = raw if isinstance(raw, dict) else {}
    out = {k: v for k, v in {**old, **raw}.items() if k in INFOS and v not in (None, "", [], {})}
    if "course" in out:
        race = out["course"] if isinstance(out["course"], dict) else {}
        seconds = race.get("secondes")
        out["course"] = {**{k: str(race.get(k) or "")[:80] for k in ("id", "nom", "date")},
                         "secondes": round(seconds) if isinstance(seconds, (int, float)) and 60 <= seconds <= 360_000 else None}
    if len(json.dumps(out)) > 6000:
        raise ParcoursError("Ce parcours est illisible : recharge la page et recommence.")
    return out


def save(conn: sqlite3.Connection, raw: Any) -> dict:
    """Enregistre un nouveau parcours, ou ce qui change dans un parcours gardé (son nom, sa note, son étoile, son tracé)."""
    if not isinstance(raw, dict):
        raise ParcoursError("Ce parcours est illisible : recharge la page et recommence.")
    now = db.now_iso()
    old = get(conn, str(raw["id"])) if raw.get("id") else None
    name = " ".join(str(raw["nom"] if "nom" in raw else (old or {}).get("nom") or "").split())[:80]     # une ligne, espaces simples
    if not name:
        raise ParcoursError("Donne un nom à ton parcours.")
    note = str(raw["note"] if "note" in raw else (old or {}).get("note") or "").strip()[:1000]
    star = bool(raw["favori"] if "favori" in raw else (old or {}).get("favori"))
    before = dict((old or {}).get("infos") or {})
    if "points" in raw:                              # un tracé retouché : les blocs d'avant ne tombent plus au même endroit
        before.pop("blocs", None)
    infos = json.dumps(_infos(raw.get("infos"), before), ensure_ascii=False)
    if old and "points" not in raw:
        conn.execute("UPDATE parcours SET nom = ?, note = ?, favori = ?, infos = ?, modifie_le = ? WHERE id = ?",
                     (name, note, star, infos, now, old["id"]))
        _refresh_event(conn, old["id"])
        return get(conn, old["id"])
    trace = read_trace(raw)
    values = (name, note, star, infos, json.dumps(trace.points), trace.sol, trace.traits or None,
              json.dumps({**trace.mesures(), "pente_max": trace.pente_max}), now)
    if old:
        conn.execute("UPDATE parcours SET nom = ?, note = ?, favori = ?, infos = ?, points = ?, sol = ?, traits = ?, mesures = ?, "
                     "modifie_le = ? WHERE id = ?", (*values, old["id"]))
        passages.forget(conn, old["id"])
        _refresh_event(conn, old["id"])
        return get(conn, old["id"])
    if conn.execute("SELECT COUNT(*) FROM parcours").fetchone()[0] >= MAX_ROUTES:
        raise ParcoursError(f"{MAX_ROUTES} parcours au plus : supprime ceux qui ne servent plus.")
    ident = "p" + secrets.token_hex(6)
    conn.execute("INSERT INTO parcours(nom, note, favori, infos, points, sol, traits, mesures, modifie_le, cree_le, id) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (*values, now, ident))
    return get(conn, ident)


def delete(conn: sqlite3.Connection, ident: str) -> None:
    conn.execute("DELETE FROM calendar_events WHERE uid = ?", (f"parcours:{ident}",))
    conn.execute("DELETE FROM parcours WHERE id = ?", (ident,))
    passages.forget(conn, ident)


# ------------------------------------------------------------------ à une date
def sport_of(measures: dict) -> str:
    return "trail" if (measures.get("chemin") or 0) > TRAIL else "course"


def summary(measures: dict) -> str:
    """« 12,1 km, 118 m de D+, 54 % de chemin »"""
    out = f"{measures['distance_m'] / 1000:.1f} km".replace(".", ",")
    if measures.get("dplus") is not None:
        out += f", {round(measures['dplus'])} m de D+"
    return f"{out}, {round((measures.get('chemin') or 0) * 100)} % de chemin"


def sessions(conn: sqlite3.Connection, day: str) -> list[dict]:
    """Les séances de course déjà prévues ce jour-là, auxquelles un parcours peut s'attacher."""
    when = _day(day)
    keys = {r["id"]: calendrier.event_key(r) for r in conn.execute("SELECT * FROM calendar_events WHERE date = ?",
                                                                   (when.isoformat(),))}
    return [{"cle": keys[p["id"]], "titre": p["titre"]} for p in calendrier.plan(conn, when, when)
            if p["type"] == "seance" and p["sport"] in ("course", "trail") and not p.get("sortie") and p["id"] in keys]


def _day(raw: Any) -> date:
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        raise ParcoursError("Cette date est illisible.") from None


def _refresh_event(conn: sqlite3.Connection, ident: str) -> None:
    """La sortie du calendrier suit le parcours : sa date, son nom, son contenu. Attaché à une séance, il n'en crée pas."""
    conn.execute("DELETE FROM calendar_events WHERE uid = ?", (f"parcours:{ident}",))
    item = get(conn, ident)
    if item["date_prevue"] and not item["seance"]:
        conn.execute(calendrier.INSERT, (item["date_prevue"], None, None, 1, item["nom"], "Parcours de " + summary(item["mesures"]),
                                         None, "seance", sport_of(item["mesures"]), f"parcours:{ident}", db.now_iso()))


def plan(conn: sqlite3.Connection, ident: str, day: Any, session: str | None = None, today: date | None = None) -> dict:
    """Prévoit le parcours ce jour-là : attaché à ``session`` (sa clé, calendrier.event_key), ou en sortie à part."""
    get(conn, ident)
    when, today = _day(day), today or date.today()
    if not today <= when <= today + timedelta(days=AHEAD_DAYS):
        raise ParcoursError("Choisis une date à partir d'aujourd'hui.")
    if session and session not in {s["cle"] for s in sessions(conn, when.isoformat())}:
        raise ParcoursError("Cette séance n'est plus dans ton calendrier ce jour-là : recharge la page.")
    conn.execute("UPDATE parcours SET date_prevue = ?, seance = ? WHERE id = ?", (when.isoformat(), session or None, ident))
    _refresh_event(conn, ident)
    return get(conn, ident)


def unplan(conn: sqlite3.Connection, ident: str) -> dict:
    get(conn, ident)
    conn.execute("UPDATE parcours SET date_prevue = NULL, seance = NULL WHERE id = ?", (ident,))
    _refresh_event(conn, ident)
    return get(conn, ident)


def sent(conn: sqlite3.Connection, ident: str, info: dict | None) -> None:
    """Son envoi sur la montre ({"envoye_le"}), ou None : il n'y est plus."""
    conn.execute("UPDATE parcours SET envoi = ? WHERE id = ?", (json.dumps(info) if info else None, ident))


def gpx(trace: Trace, name: str) -> str:
    rows = "\n".join(f'      <trkpt lat="{lat}" lon="{lon}">' + (f"<ele>{alt}</ele>" if alt is not None else "") + "</trkpt>"
                     for lat, lon, alt in trace.points)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<gpx version="1.1" creator="Foulée" xmlns="http://www.topografix.com/GPX/1/1">\n'
            f"  <metadata><name>{escape(name)}</name>"
            '<copyright author="OpenStreetMap contributors"><license>https://www.openstreetmap.org/copyright</license>'
            "</copyright></metadata>\n"
            f"  <trk><name>{escape(name)}</name><type>running</type><trkseg>\n{rows}\n  </trkseg></trk>\n</gpx>\n")


def file_name(name: str, ext: str) -> str:
    """Un nom de fichier qu'aucun ordinateur ne refuse."""
    clean = re.sub(r"\s+", " ", re.sub(r"[^\w .-]", " ", name)).strip(" .")
    return f"{(clean or 'parcours')[:60]}.{ext}"
