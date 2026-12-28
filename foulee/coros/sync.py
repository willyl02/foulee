"""Synchronisation COROS → base du membre.

COROS ne prévient pas quand une séance arrive : Foulée va voir. Une synchro complète au rythme choisi dans les Réglages, et entre
deux une question légère (``something_new``) : une séance qu'on ne connaît pas, ou la nuit qui manque encore ce matin.

Chaque famille de données se lit à part ; l'une qui échoue n'empêche pas les autres. Le texte reçu est gardé (table ``raw``) :
si une tournure de COROS change, on corrige la lecture et on relit, sans rien redemander (``reread``).

Les séances, de la plus récente à la plus ancienne. Leur fichier .fit donne les courbes, les tours et les zones ; COROS en
accorde 50 par jour : un long historique se complète donc sur plusieurs jours, et tout est déjà là en résumé.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .. import analysis, config, db, fitfile
from ..workout_fit import unbranded
from . import parse, seance
from .client import CorosError, CorosSession

LOG = logging.getLogger("foulee.coros")
SOURCE = "coros"
REFUSED = "coros_refus"
FILES_KEY, TRIES_KEY, DEVICE_KEY, PROFILE_KEY = "coros_fichiers", "coros_essais", "coros_montre", "coros_profil"
ALL_SPORTS = 65535
PAGE = 100                    # séances par question
WINDOW_DAYS = 30
HISTORY_DAYS = 730            # sans date choisie : deux ans, comme Withings
EMPTY_WINDOWS = 4             # quatre mois sans rien : l'historique s'arrête là
PAST_DAYS, PAST_WINDOW = 5 * 365, 90   # une montre d'avant, rangée depuis longtemps peut-être : on remonte jusqu'à sa dernière séance
FILES_PER_DAY = 45            # COROS en accorde 50 : on garde de quoi reprendre un fichier à la main
MAX_TRIES = 3
FIRST_NIGHTS, FIRST_HRV = 112, 42
CALENDAR_AHEAD = 90
DETAILS = 25                  # séances prévues lues étape par étape, par synchro
Progress = Callable[[str, float | None], None]


def _stamp(day: date) -> str:
    return day.strftime("%Y%m%d")


def _meta(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    try:
        value = json.loads(db.get_meta(conn, key) or "null")
    except ValueError:
        value = None
    return value if isinstance(value, type(default)) else default


def refused(conn: sqlite3.Connection) -> dict | None:
    """Depuis quand COROS n'accepte plus l'accès (None si tout va bien)."""
    return _meta(conn, REFUSED, {}) or None


# ----------------------------------------------------------------- les séances
def _records(session: CorosSession, first: date, last: date) -> list[dict]:
    """Les séances de la période. Une réponse pleine peut en cacher d'autres : on coupe alors la période en deux."""
    text = session.call("querySportRecords", startDate=_stamp(first), endDate=_stamp(last), sportTypeCodes=[ALL_SPORTS],
                        minDistanceKm=0, maxDistanceKm=10000, minDurationMinutes=0, maxDurationMinutes=100000,
                        maxAveragePace="", locationKeyword="", limit=PAGE).text
    found = parse.records(text)
    if len(found) >= PAGE and first < last:
        middle = first + (last - first) // 2
        return _records(session, first, middle) + _records(session, middle + timedelta(days=1), last)
    return found


TWIN = ("SELECT 1 FROM activities o WHERE o.source != 'coros' AND o.date BETWEEN date(?, '-1 day') AND date(?, '+1 day') "
        "AND ABS(strftime('%s', o.start_local) - strftime('%s', ?)) <= 240 LIMIT 1")


def _elsewhere(conn: sqlite3.Connection, row: Any) -> bool:
    """La même sortie, déjà là par une autre montre : les deux portées ensemble, ou un historique Garmin importé dans COROS."""
    return conn.execute(TWIN, (row["date"], row["date"], row["start_local"])).fetchone() is not None


def _drop(conn: sqlite3.Connection, activity_id: str) -> None:
    for table in ("laps", "streams", "exercises", "exercise_sets"):
        conn.execute(f"DELETE FROM {table} WHERE activity_id = ?", (activity_id,))
    conn.execute("DELETE FROM activities WHERE id = ?", (activity_id,))


def store_records(conn: sqlite3.Connection, records: list[dict]) -> int:
    """Range les séances lues. Renvoie le nombre de nouvelles."""
    from ..garmin.sync import upsert_activity

    settings, new = db.get_settings(conn), 0
    hrp, device = analysis.hr_profile(conn, settings), db.get_meta(conn, DEVICE_KEY)
    for record in records:
        row = parse.activity_row(record)
        if row is None or _elsewhere(conn, row):
            continue
        db.put_raw(conn, SOURCE, "seance", row["source_id"], record)
        known = conn.execute("SELECT * FROM activities WHERE id = ?", (row["id"],)).fetchone()
        if known is not None and known["has_streams"] == 1:   # le fichier en dit plus que la liste : on ne garde d'elle que le nom
            conn.execute("UPDATE activities SET name = ? WHERE id = ?", (row["name"], row["id"]))
            continue
        row["extra"] = json.dumps({**({"appareil": device} if device else {}), "coros_sport": int(record.get("sport") or 0)},
                                  ensure_ascii=False)
        new += upsert_activity(conn, row)
        analysis.update_activity_derived(conn, row["id"], settings, hrp)
    return new


def sync_activities(conn: sqlite3.Connection, session: CorosSession, since: date | None, progress: Progress, past: bool = False) -> int:
    """``past`` : une montre d'avant (``relais/coros.py``, ``PAST``). Deux ans d'historique, à compter de sa dernière séance."""
    today = date.today()
    last = db.get_sync_state(conn, SOURCE, "seances")
    if since is None and last:
        records = _records(session, date.fromisoformat(last) - timedelta(days=3), today)
        new = store_records(conn, records)
    else:
        chosen = None if past else db.get_settings(conn).get("historique_depuis")
        start = since or (analysis.to_date(chosen) if chosen else today - timedelta(days=PAST_DAYS if past else HISTORY_DAYS))
        end, empty, new, found = today, 0, 0, False
        while end >= start and (past or empty < EMPTY_WINDOWS):
            first = max(start, end - timedelta(days=(PAST_WINDOW if past else WINDOW_DAYS) - 1))
            progress(f"COROS : séances depuis le {first.strftime('%d/%m/%Y')}…", None)
            records = _records(session, first, end)
            empty = 0 if records else empty + 1
            if past and records and not found and since is None:
                start, found = max(start, end - timedelta(days=HISTORY_DAYS)), True
            new += store_records(conn, records)
            conn.commit()
            end = first - timedelta(days=1)
    drop_twins(conn)
    db.set_sync_state(conn, SOURCE, "seances", today.isoformat())
    return new


def drop_twins(conn: sqlite3.Connection) -> None:
    """Une sortie ne compte qu'une fois : celle que l'autre montre a donnée après coup, le jour même ou avec tout un historique
    importé, prend la place de celle de COROS."""
    for twin in conn.execute("SELECT id, date, start_local FROM activities WHERE source = 'coros'").fetchall():
        if _elsewhere(conn, twin):
            _drop(conn, twin["id"])


# ------------------------------------------------------------------ les fichiers
def _files_left(conn: sqlite3.Connection, now: float | None = None) -> int:
    now = now or time.time()
    return FILES_PER_DAY - len([t for t in _meta(conn, FILES_KEY, []) if now - t < 86400])


def _count_file(conn: sqlite3.Connection, now: float | None = None, times: int = 1) -> None:
    now = now or time.time()
    kept = [t for t in _meta(conn, FILES_KEY, []) if now - t < 86400]
    db.set_meta(conn, FILES_KEY, json.dumps(kept + [now] * times))


def fill(conn: sqlite3.Connection, activity_id: str, decoded: dict) -> None:
    """Ce que la liste ne dit pas et que le fichier sait : dénivelé, FC max, cadence, puissance, départ, et l'heure du lieu."""
    said, streams = decoded.get("session") or {}, decoded.get("streams") or {}

    def mean(key: str) -> float | None:
        values = [v for v in streams.get(key) or [] if v]
        return round(sum(values) / len(values), 1) if values else None

    place = next(((lat, lon) for lat, lon in zip(streams.get("lat") or [], streams.get("lon") or []) if lat is not None and lon is not None),
                 (None, None))
    def most(key: str) -> float | None:
        return max((v for v in streams.get(key) or [] if v), default=None)

    values = {"elev_gain_m": said.get("ascent_m"), "elev_loss_m": said.get("descent_m"), "max_hr": said.get("max_hr") or most("hr"),
              "avg_hr": said.get("avg_hr") or mean("hr"), "avg_cadence": mean("cad"), "avg_power": mean("pwr"), "max_speed": most("spd"),
              "start_lat": place[0], "start_lon": place[1], "lap_count": len(decoded.get("laps") or []) or None}
    for column, value in values.items():
        if value is not None:
            conn.execute(f"UPDATE activities SET {column} = COALESCE({column}, ?) WHERE id = ?", (value, activity_id))
    if decoded.get("decalage_s") is not None and decoded.get("start_utc"):
        there = datetime.strptime(decoded["start_utc"], "%Y-%m-%d %H:%M:%S") + timedelta(seconds=decoded["decalage_s"])
        conn.execute("UPDATE activities SET start_local = ?, date = ? WHERE id = ?",
                     (there.strftime("%Y-%m-%d %H:%M:%S"), there.strftime("%Y-%m-%d"), activity_id))


def _records_of(conn: sqlite3.Connection, activity_id: str, streams: dict) -> None:
    """Ses meilleurs temps au kilomètre, aux 5 km… : Garmin les donne avec la séance, ici ils se lisent dans les courbes."""
    row = conn.execute("SELECT sport, extra FROM activities WHERE id = ?", (activity_id,)).fetchone()
    if row is None or row["sport"] not in ("course", "trail"):
        return
    best = {f"best_{meters}": seconds for meters, seconds in analysis.best_efforts(streams).items()}
    if best:
        conn.execute("UPDATE activities SET extra = ? WHERE id = ?",
                     (json.dumps({**json.loads(row["extra"] or "{}"), **best}, ensure_ascii=False), activity_id))


def store_file(conn: sqlite3.Connection, activity_id: str, content: bytes) -> bool:
    """Le fichier .fit d'une séance : gardé, décodé, et la séance complétée. False : illisible."""
    from ..garmin import seances

    fit = fitfile.extract_fit(content)
    if not fit:
        return False
    path = config.fit_dir() / f"{activity_id.replace(':', '-')}.fit"
    path.write_bytes(fit)
    try:
        decoded = fitfile.decode(fit)
    except Exception:  # noqa: BLE001 — fichier abîmé : la séance reste, sans courbes
        conn.execute("UPDATE activities SET has_streams = -1, fit_path = ? WHERE id = ?", (str(path), activity_id))
        return False
    fill(conn, activity_id, decoded)
    _records_of(conn, activity_id, decoded.get("streams") or {})
    settings = db.get_settings(conn)
    analysis.store_activity_streams(conn, activity_id, decoded, str(path), settings, analysis.hr_profile(conn, settings))
    seances.follow(conn, activity_id, decoded.get("suivie"))
    return True


def _without_file(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Les séances qui attendent leur fichier, les plus récentes d'abord ; sans celles dont COROS n'en a visiblement pas."""
    tries = _meta(conn, TRIES_KEY, {})
    return [r for r in conn.execute("SELECT id, source_id, name, extra FROM activities WHERE source = 'coros' AND has_streams = 0 "
                                    "ORDER BY start_local DESC") if tries.get(r["source_id"], 0) < MAX_TRIES]


def sync_files(conn: sqlite3.Connection, session: CorosSession, progress: Progress, limit: int | None = None) -> int:
    """Les fichiers des séances qui n'ont pas encore leurs courbes, les plus récentes d'abord."""
    tries, done = _meta(conn, TRIES_KEY, {}), 0
    rows = _without_file(conn)
    left = min(_files_left(conn), limit if limit is not None else FILES_PER_DAY)
    for index, row in enumerate(rows[:max(0, left)]):
        progress(f"COROS : courbes de « {row['name'] or 'ta séance'} »…", (index + 1) / min(len(rows), left))
        try:
            sport = int(json.loads(row["extra"] or "{}").get("coros_sport") or 0)
        except ValueError:
            sport = 0
        _count_file(conn)
        conn.commit()
        try:
            files = session.call("downloadActivityFitFiles", labelId=row["source_id"], sportType=sport).files
        except CorosError as exc:
            if exc.quota:                            # d'autres applis s'en servent aussi : on reprendra demain
                _count_file(conn, times=FILES_PER_DAY)
                conn.commit()
                break
            if exc.access_refused or exc.missing:
                raise
            files = []
        if files and store_file(conn, row["id"], files[0][1]):
            done += 1
            tries.pop(row["source_id"], None)
        else:
            tries[row["source_id"]] = tries.get(row["source_id"], 0) + 1
        db.set_meta(conn, TRIES_KEY, json.dumps(tries))
        conn.commit()                                # l'interface les voit arriver une à une
    return done


# ------------------------------------------------------------------- la santé
def _keep(conn: sqlite3.Connection, kind: str, key: str, text: str) -> None:
    db.put_raw(conn, SOURCE, kind, key, {"texte": text})


def _put(conn: sqlite3.Connection, found: dict[str, dict], metrics: list[str]) -> set[str]:
    for day, values in found.items():
        db.delete_daily(conn, day, metrics, source=SOURCE)
        db.put_daily(conn, day, values, source=SOURCE)
    return set(found)


def store_nights(conn: sqlite3.Connection, text: str) -> set[str]:
    return _put(conn, parse.nights(text), parse.SLEEP_METRICS)


def store_days(conn: sqlite3.Connection, text: str) -> set[str]:
    return _put(conn, parse.days(text), parse.DAILY_METRICS)


def store_hrv(conn: sqlite3.Connection, texts: list[str]) -> set[str]:
    """Les nuits d'abord, toutes ; puis la moyenne et la zone habituelle, qui dépendent des trois semaines d'avant : celles de COROS
    quand il les donne, sinon les nôtres."""
    from ..garmin.officiel import HRV_METRICS, hrv_trend

    found: dict[str, dict] = {}
    for text in texts:
        found.update(parse.hrv(text))
    for day, values in found.items():
        db.delete_daily(conn, day, HRV_METRICS, source=SOURCE)
        db.put_daily(conn, day, {"hrv_night": values["hrv_night"]}, source=SOURCE)
    for day, values in found.items():
        said = {k: v for k, v in values.items() if v is not None}
        db.put_daily(conn, day, {**hrv_trend(conn, day, SOURCE), **said}, source=SOURCE)
    return set(found)


def store_fitness(conn: sqlite3.Connection, text: str, day: str) -> bool:
    found = parse.fitness(text)
    if vo2 := found.get("vo2max"):
        db.put_daily(conn, day, {"vo2max": float(round(vo2)), "vo2max_precis": round(vo2, 1)}, source=SOURCE)
    if found:
        pace = found.get("seuil_s_km")
        db.set_meta(conn, PROFILE_KEY, json.dumps({"seuil_fc": found.get("seuil_fc"), "seuil_vitesse": round(1000 / pace, 3) if pace else None,
                                                   "vo2max_course": vo2, "predits": {k[7:]: v for k, v in found.items() if k.startswith("predit_")}}))
    return bool(found)


def store_recovery(conn: sqlite3.Connection, text: str, day: str) -> bool:
    found = parse.recovery(text)
    db.delete_daily(conn, day, ["co_recup"], source=SOURCE)
    db.put_daily(conn, day, {"co_recup": found.get("recup_pct")}, source=SOURCE)
    return bool(found)


def _windows(last: date, days: int, size: int):
    """Les périodes à demander, de la plus récente à la plus ancienne."""
    end = last
    while days > 0:
        yield end - timedelta(days=min(size, days) - 1), end
        end -= timedelta(days=size)
        days -= size


def sync_nights(conn: sqlite3.Connection, session: CorosSession) -> int:
    today, seen = date.today(), set()
    first = db.get_sync_state(conn, SOURCE, "nuits") is None
    for start, end in _windows(today, FIRST_NIGHTS if first else 5, 28):
        text = session.call("querySleepOverview", startDate=_stamp(start), endDate=_stamp(end)).text
        found = store_nights(conn, text)
        _keep(conn, "sommeil", end.isoformat(), text)
        conn.commit()                                # la base reste libre pendant qu'on attend la réponse suivante
        seen |= found
        if not found:
            break
    db.set_sync_state(conn, SOURCE, "nuits", today.isoformat())
    return len(seen)


def sync_hrv(conn: sqlite3.Connection, session: CorosSession) -> int:
    today, texts = date.today(), []
    first = db.get_sync_state(conn, SOURCE, "vfc") is None
    for number, (start, end) in enumerate(_windows(today, FIRST_HRV if first else 7, 7)):
        try:
            text = session.call("querySleepHrv", startDate=_stamp(start), endDate=_stamp(end), days=7).text
        except CorosError:
            if number:                               # COROS ne remonte pas si loin : on a déjà la dernière semaine
                break
            raise
        if not parse.hrv(text):
            break
        texts.append(text)
    for end, text in zip((end for _, end in _windows(today, FIRST_HRV, 7)), texts):
        _keep(conn, "vfc", end.isoformat(), text)
    seen = store_hrv(conn, texts)
    db.set_sync_state(conn, SOURCE, "vfc", today.isoformat())
    return len(seen)


def sync_days(conn: sqlite3.Connection, session: CorosSession) -> int:
    today = date.today()
    first = db.get_sync_state(conn, SOURCE, "journees") is None
    text = session.call("queryDailyHealthData", days=28 if first else 7).text
    found = store_days(conn, text)
    _keep(conn, "journee", today.isoformat(), text)
    db.set_sync_state(conn, SOURCE, "journees", today.isoformat())
    return len(found)


def sync_fitness(conn: sqlite3.Connection, session: CorosSession) -> int:
    today = date.today().isoformat()
    text = session.call("queryEvoLab", section="overview").text
    done = store_fitness(conn, text, today)
    _keep(conn, "forme", today, text)
    conn.commit()
    text = session.call("queryEvoLab", section="recovery").text
    store_recovery(conn, text, today)
    _keep(conn, "recuperation", today, text)
    return int(done)


def sync_device(conn: sqlite3.Connection, session: CorosSession) -> None:
    """Le nom de la montre, une fois par semaine : Foulée dit d'où viennent les données."""
    if (db.get_sync_state(conn, SOURCE, "montre") or "") > (date.today() - timedelta(days=7)).isoformat():
        return
    name = parse.device(session.call("queryDevices").text)
    if name:
        db.set_meta(conn, DEVICE_KEY, name)
    db.set_sync_state(conn, SOURCE, "montre", date.today().isoformat())


# --------------------------------------------------------------- le calendrier
UID = "coros:"


def arrive(conn: sqlite3.Connection) -> None:
    """Montre reliée : son calendrier vient avec elle, et la vue qui le montre. Une fois : qui retire la vue ne la voit pas revenir."""
    from .. import calendrier, views

    if db.get_meta(conn, calendrier.COROS) is None:
        views.sync_calendar_view(conn, True)
        db.set_meta(conn, calendrier.COROS, "")


def leave(conn: sqlite3.Connection) -> None:
    """Montre déliée : plus rien ne suivrait les séances à venir de son calendrier, elles s'en vont. Les jours passés restent."""
    from .. import calendrier, coach

    conn.execute("DELETE FROM calendar_events WHERE uid LIKE 'coros:%' AND date >= ?", (date.today().isoformat(),))
    db.delete_meta(conn, calendrier.COROS)
    coach.drop_empty_calendar(conn)


def sync_calendar(conn: sqlite3.Connection, session: CorosSession, ours: set[tuple[str, str]]) -> int:
    """Les séances prévues dans COROS (son plan, un coach qui y travaille, ce que le membre y a posé, de là-bas ou de l'Atelier).
    ``ours`` : (jour, numéro) de celles que Foulée a déjà dans son calendrier. Les jours passés restent tels que lus, comme pour le
    calendrier Garmin."""
    from .. import calendrier

    today = date.today()

    def here() -> dict[str, str]:
        return {r["uid"]: r["title"] for r in conn.execute("SELECT uid, title FROM calendar_events WHERE uid LIKE 'coros:%' AND date >= ?",
                                                           (today.isoformat(),))}

    known = here()
    text = session.call("queryTrainingSchedule", startDate=_stamp(today), endDate=_stamp(today + timedelta(days=CALENDAR_AHEAD))).text
    arrive(conn)
    db.set_meta(conn, calendrier.COROS, db.now_iso())
    _keep(conn, "calendrier", "dernier", text)
    items = [{**i, "titre": unbranded(i["titre"])} for i in parse.schedule(text) if i["date"] >= today.isoformat()
             and (i["date"], i["id"]) not in ours and not i["titre"].startswith(seance.CANCELLED)]
    vma, sports = db.get_settings(conn).get("vma_kmh"), _meta(conn, "coros_sports", {})
    fresh = [i for i in items if known.get(_uid(i)) != i["titre"]][:DETAILS]   # nouvelles, ou renommées : on lit leurs étapes
    for item in fresh:
        conn.commit()
        if sport := _details(conn, session, item, vma):
            sports[_uid(item)] = sport
    # Celles d'avant la question laissent la place à la réponse. Une séance envoyée de l'Atelier entre-temps (``place``) n'y est pas : elle reste
    conn.executemany("DELETE FROM calendar_events WHERE uid = ?", [(uid,) for uid in known])
    placed = here()
    for item in items:
        if _uid(item) in placed:
            continue
        sport = sports.get(_uid(item)) or calendrier.sport_of(item["titre"])
        conn.execute(calendrier.INSERT, (item["date"], None, None, 1, item["titre"], None, None, "seance", sport, _uid(item), db.now_iso()))
    db.set_meta(conn, "coros_sports", json.dumps(dict(list(sports.items())[-200:])))
    conn.commit()
    return len(items)


def place(conn: sqlite3.Connection, item: dict, day: str, ident: str, before: tuple[str, str] | None = None) -> None:
    """Une séance que Foulée vient de poser chez COROS : dans son calendrier tout de suite, sans attendre la prochaine lecture.
    ``before`` : (jour, numéro) de celle qu'elle remplace."""
    from .. import calendrier

    uid, sports = _uid({"date": day, "id": ident}), _meta(conn, "coros_sports", {})
    for old in {uid, _uid({"date": before[0], "id": before[1]}) if before else uid}:
        conn.execute("DELETE FROM calendar_events WHERE uid = ?", (old,))
    conn.execute(calendrier.INSERT, (day, None, None, 1, item["titre"][:200], None, None, "seance", item["sport"], uid, db.now_iso()))
    db.set_meta(conn, "coros_sports", json.dumps({**sports, uid: item["sport"]}))


def _uid(item: dict) -> str:
    return f"{UID}{_key(item['date'])}-{item['id']}"


def _key(day: str) -> str:
    return day.replace("-", "")


def _details(conn: sqlite3.Connection, session: CorosSession, item: dict, vma: float | None) -> str | None:
    """Les étapes d'une séance prévue : gardées avec celles que Foulée connaît par leur nom et leur jour. Renvoie son sport."""
    from .. import calendrier

    try:
        reply = session.call("queryScheduledWorkoutDetails", date=_key(item["date"]), idInPlan=item["id"])
    except CorosError as exc:
        if exc.access_refused:
            raise
        LOG.info("Séance prévue COROS sans détail : %s", exc)
        return None
    course = parse.course(reply.text, reply.data)
    if not course:
        return None
    sport, blocks = seance.family_of(course), seance.blocks_of(course, vma)
    if blocks:
        calendrier.remember_sent(conn, item["titre"], sport, item["date"], blocks)
    return sport


# ------------------------------------------------------------------ la synchro
def run(conn: sqlite3.Connection, *, since: date | None = None, fit_days: int | None = None, with_fit: bool = True,
        progress: Progress | None = None) -> dict:
    from ..relais import coros as link

    progress = progress or (lambda message, fraction=None: None)
    summary: dict[str, Any] = {"seances": 0, "fichiers": 0, "nuits": 0, "vfc": 0, "jours": 0, "prevues": 0, "erreurs": [], "appels": 0}
    progress("Connexion à COROS…", None)
    session = link.space_session()
    answered, past = False, link.only_past()
    # La montre d'abord (son nom va sur les séances), puis ce qu'on regarde en premier : la nuit, la séance du jour. Les séances
    # faites ensuite : deux ans d'historique prennent une bonne minute
    steps = [("montre", None, lambda: sync_device(conn, session)),
             ("sommeil", "nuits", lambda: sync_nights(conn, session)),
             ("VFC", "vfc", lambda: sync_hrv(conn, session)),
             ("journées", "jours", lambda: sync_days(conn, session)),
             ("forme", None, lambda: sync_fitness(conn, session)),
             ("calendrier", "prevues", lambda: sync_calendar(conn, session, link.already_planned())),
             ("séances", "seances", lambda: sync_activities(conn, session, since, progress, past)),
             *([("courbes", "fichiers", lambda: sync_files(conn, session, progress))] if with_fit else [])]
    if past:                                         # une montre d'avant : ses séances, et rien d'autre
        steps = [step for step in steps if step[0] in ("montre", "séances", "courbes")]
    for label, key, step in steps:
        progress(f"COROS : {label}…", None)
        try:
            count = step()
            answered = True
            if key:
                summary[key] = count or 0
        except CorosError as exc:
            conn.rollback()
            if exc.access_refused:
                raise
            if exc.missing:
                LOG.error("COROS a changé ses outils (%s) : %s", label, exc.detail)
            summary["erreurs"].append(f"{label} : {exc}")
        conn.commit()
    summary["appels"] = session.calls
    if not answered:
        raise CorosError(f"Aucune donnée n'a pu être lue chez COROS. {summary['erreurs'][0]}")
    analysis.recompute_daily_calc(conn)
    conn.commit()
    if past and not summary["erreurs"] and not _without_file(conn):
        link.past_read()                             # tout est là : inutile d'y retourner
    return summary


def told(conn: sqlite3.Connection) -> dict:
    """Pour la carte « Montre COROS » : ce qui est arrivé, et ce qui vient encore."""
    from .. import sync as every

    read = next((when for when, res in every._history(conn) if isinstance(res.get(SOURCE), dict) and not res[SOURCE].get("erreur")), None)
    count = conn.execute("SELECT COUNT(*) AS n, SUM(has_streams = 0) AS w, MIN(date) AS d FROM activities WHERE source = 'coros'").fetchone()
    nights = conn.execute("SELECT COUNT(*) AS n FROM daily WHERE source = 'coros' AND metric = 'sleep_s'").fetchone()["n"]
    both = conn.execute("SELECT 1 FROM activities WHERE source = 'garmin' AND garmin_load IS NOT NULL LIMIT 1").fetchone() is not None
    return {"montre": db.get_meta(conn, DEVICE_KEY), "lue_le": read, "seances": count["n"], "sans_courbes": count["w"] or 0, "depuis": count["d"], "nuits": nights,
            # deux montres, deux façons de compter la charge : la courbe de forme aurait une marche le jour du changement
            "charge_melangee": both and bool(count["n"]) and db.get_settings(conn).get("charge_source") == "garmin"}


def something_new(conn: sqlite3.Connection) -> bool:
    """Entre deux synchros : une séance encore inconnue, ou la nuit qui manque ce matin ? Une question, pas plus."""
    from ..relais import coros as link

    today, now = date.today(), datetime.now()
    nights = {r["date"] for r in conn.execute("SELECT date FROM daily WHERE metric = 'sleep_s' AND source = 'coros' AND date >= ?",
                                              ((today - timedelta(days=3)).isoformat(),))}
    asked = db.get_meta(conn, "coros_nuit") or ""
    if now.hour < 13 and nights and today.isoformat() not in nights and asked < (now - timedelta(minutes=40)).isoformat():
        db.set_meta(conn, "coros_nuit", now.isoformat())      # il dort avec sa montre : sa nuit arrive avec le petit déjeuner
        return True
    try:
        records = _records(link.space_session(), today - timedelta(days=1), today)
    except CorosError as exc:
        LOG.info("Veille COROS : %s", exc)
        return False
    rows = [r for r in (parse.activity_row(record) for record in records) if r]
    return any(conn.execute("SELECT 1 FROM activities WHERE id = ?", (r["id"],)).fetchone() is None and not _elsewhere(conn, r) for r in rows)


def reread(conn: sqlite3.Connection) -> dict[str, int]:
    """Relit les réponses gardées, après une correction de la lecture. Rien n'est demandé à COROS."""
    def texts(kind: str) -> list[sqlite3.Row]:
        return conn.execute("SELECT key, payload FROM raw WHERE source = ? AND kind = ? ORDER BY key", (SOURCE, kind)).fetchall()

    counts = {"vfc": len(store_hrv(conn, [json.loads(r["payload"])["texte"] for r in texts("vfc")]))}
    for kind, store in (("sommeil", store_nights), ("journee", store_days)):
        counts[kind] = len(set().union(*(store(conn, json.loads(r["payload"])["texte"]) for r in texts(kind))))
    for kind, one in (("forme", store_fitness), ("recuperation", store_recovery)):
        counts[kind] = sum(one(conn, json.loads(r["payload"])["texte"], r["key"]) for r in texts(kind))
    analysis.recompute_daily_calc(conn)
    conn.commit()
    return counts
