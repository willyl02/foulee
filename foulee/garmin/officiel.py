"""Les données de l'API officielle de Garmin (programme développeur : Health et Activity API) → la base Foulée.

La version locale lit l'API personnelle de chacun ; la version en ligne reçoit ce que Garmin pousse au relais.
Les deux remplissent les mêmes tables avec les mêmes métriques, pour que vues et calculs restent les mêmes.

Ce que l'API officielle ne donne pas, Foulée le calcule ou s'en passe :
- VFC : seulement la nuit (moyenne et pic sur 5 min) ; la moyenne 7 jours, la zone habituelle et le statut sont
  calculés ici à partir des nuits reçues (21 nuits pour la zone) ;
- besoin de sommeil : absent ;
- effet d'entraînement et charge de Garmin : lus dans le fichier FIT de la séance.

Un résumé peut revenir plusieurs fois, de plus en plus complet : tout est écrit pour qu'on puisse le rejouer.
"""

from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .. import analysis, config, db, fitfile, renfo_series
from . import seances
from .parse import _battery_events, clock_hours, non_negative, normalize_sport, num, positive

SOURCE = "garmin"
RAW = "api-"          # brut rangé dans « raw » : kind = api-<type de Garmin>, key = jour|summaryId

DAILY_METRICS = ["steps", "steps_km", "floors", "cal_active", "cal_resting", "cal_total", "resting_hr", "hr_min",
                 "hr_max", "int_moderate", "int_vigorous", "int_minutes", "int_goal", "steps_goal", "stress_avg",
                 "stress_max", "stress_high_s", "stress_low_s", "stress_med_s", "stress_rest_s", "stress_activity_s",
                 "bb_charged", "bb_drained"]
SLEEP_METRICS = ["sleep_s", "sleep_deep_s", "sleep_light_s", "sleep_rem_s", "sleep_awake_s", "sleep_score",
                 "sleep_start_h", "sleep_end_h", "sleep_mid_h", "nap_s", "sleep_spo2_avg", "sleep_spo2_min",
                 "sleep_resp", "sleep_resp_min", "sleep_resp_max", "sleep_deep_pct", "sleep_light_pct",
                 "sleep_rem_pct"]
HRV_METRICS = ["hrv_night", "hrv_high", "hrv_week", "hrv_bl_low", "hrv_bl_high", "hrv_status"]
STRESS_METRICS = ["bb_min", "bb_max", "bb_last", "bb_sleep_gain", "bb_activity_cost"]
USER_METRICS = ["vo2max", "vo2max_precis", "fitness_age"]
BODY_METRICS = ["weight_kg", "body_fat_pct", "muscle_kg", "bone_kg", "body_water_pct", "bmi"]
PULSE_METRICS = ["spo2_avg", "spo2_min"]
RESP_METRICS = ["resp_avg", "resp_min", "resp_max"]
HYDRATION_METRICS = ["hydration_ml"]
HRV_STATUS = {"BALANCED": 3, "UNBALANCED": 2, "LOW": 1, "POOR": 0}


# ------------------------------------------------------------------ outils
def _local(seconds: Any, offset: Any) -> datetime | None:
    start = num(seconds)
    if start is None:
        return None
    shift = num(offset) or 0
    return (datetime.fromtimestamp(start, tz=timezone.utc) + timedelta(seconds=shift)).replace(tzinfo=None)


def day_of(record: dict) -> str | None:
    if record.get("calendarDate"):
        return str(record["calendarDate"])[:10]
    for start, offset in (("startTimeInSeconds", "startTimeOffsetInSeconds"),
                          ("measurementTimeInSeconds", "measurementTimeOffsetInSeconds")):
        moment = _local(record.get(start), record.get(offset))
        if moment is not None:
            return moment.date().isoformat()
    return None


def _minutes(seconds: Any) -> float | None:
    value = non_negative(seconds)
    return round(value / 60, 1) if value is not None else None


def _kg(grams: Any) -> float | None:
    value = positive(grams)
    return round(value / 1000, 2) if value is not None else None


def _series(mapping: Any) -> list[float]:
    """Les valeurs d'une carte « décalage → valeur » de Garmin, dans l'ordre du temps (valeurs < 0 : absentes)."""
    if not isinstance(mapping, dict):
        return []
    points = []
    for key, value in mapping.items():
        offset, number = num(key), num(value)
        if offset is not None and number is not None and number >= 0:
            points.append((offset, number))
    return [value for _, value in sorted(points)]


def _stats(values: list[float]) -> tuple[float | None, float | None, float | None]:
    if not values:
        return None, None, None
    return round(statistics.fmean(values), 1), min(values), max(values)


def _stress(value: Any) -> float | None:
    number = num(value)
    return number if number is not None and number >= 0 else None  # -1 : pas assez de mesures


# ------------------------------------------------------------- les résumés
def parse_daily(item: dict) -> dict[str, float | None]:
    moderate, vigorous = _minutes(item.get("moderateIntensityDurationInSeconds")), \
        _minutes(item.get("vigorousIntensityDurationInSeconds"))
    active, bmr = non_negative(item.get("activeKilocalories")), positive(item.get("bmrKilocalories"))
    distance = non_negative(item.get("distanceInMeters"))
    return {
        "steps": non_negative(item.get("steps")),
        "steps_km": round(distance / 1000, 2) if distance is not None else None,
        "floors": non_negative(item.get("floorsClimbed")),
        "cal_active": active,
        "cal_resting": bmr,
        "cal_total": (active or 0) + bmr if bmr is not None else None,
        "resting_hr": positive(item.get("restingHeartRateInBeatsPerMinute")),
        "hr_min": positive(item.get("minHeartRateInBeatsPerMinute")),
        "hr_max": positive(item.get("maxHeartRateInBeatsPerMinute")),
        "int_moderate": moderate,
        "int_vigorous": vigorous,
        "int_minutes": (moderate or 0) + 2 * (vigorous or 0) if (moderate is not None or vigorous is not None) else None,
        "int_goal": _minutes(item.get("intensityDurationGoalInSeconds")),
        "steps_goal": positive(item.get("stepsGoal")),
        "stress_avg": _stress(item.get("averageStressLevel")),
        "stress_max": _stress(item.get("maxStressLevel")),
        "stress_high_s": non_negative(item.get("highStressDurationInSeconds")),
        "stress_low_s": non_negative(item.get("lowStressDurationInSeconds")),
        "stress_med_s": non_negative(item.get("mediumStressDurationInSeconds")),
        "stress_rest_s": non_negative(item.get("restStressDurationInSeconds")),
        "stress_activity_s": non_negative(item.get("activityStressDurationInSeconds")),
        "bb_charged": non_negative(item.get("bodyBatteryChargedValue")),
        "bb_drained": non_negative(item.get("bodyBatteryDrainedValue")),
    }


def parse_sleep(item: dict) -> dict[str, float | None]:
    deep, light, rem = (non_negative(item.get(k)) for k in
                        ("deepSleepDurationInSeconds", "lightSleepDurationInSeconds", "remSleepInSeconds"))
    awake = non_negative(item.get("awakeDurationInSeconds"))
    window = non_negative(item.get("durationInSeconds"))
    parts = [v for v in (deep, light, rem) if v is not None]
    asleep = sum(parts) if parts else (window - (awake or 0) if window else None)
    naps = non_negative(item.get("totalNapDurationInSeconds"))
    if not asleep:
        return {"nap_s": naps or None}
    start = _local(item.get("startTimeInSeconds"), item.get("startTimeOffsetInSeconds"))
    end = start + timedelta(seconds=window) if start and window else None
    middle = start + (end - start) / 2 if start and end else None
    spo2 = _series(item.get("timeOffsetSleepSpo2"))
    resp = _stats(_series(item.get("timeOffsetSleepRespiration")))
    score = item.get("overallSleepScore") if isinstance(item.get("overallSleepScore"), dict) else {}

    def pct(value: float | None) -> float | None:
        return round(100 * value / asleep) if value is not None else None

    return {
        "sleep_s": asleep, "sleep_deep_s": deep, "sleep_light_s": light, "sleep_rem_s": rem, "sleep_awake_s": awake,
        "sleep_score": positive(score.get("value")),
        "sleep_start_h": clock_hours(start, bedtime=True), "sleep_end_h": clock_hours(end),
        "sleep_mid_h": clock_hours(middle, bedtime=True),
        "nap_s": naps or None,
        "sleep_spo2_avg": round(statistics.fmean(spo2), 1) if spo2 else None,
        "sleep_spo2_min": min(spo2) if spo2 else None,
        "sleep_resp": resp[0], "sleep_resp_min": resp[1], "sleep_resp_max": resp[2],
        "sleep_deep_pct": pct(deep), "sleep_light_pct": pct(light), "sleep_rem_pct": pct(rem),
    }


def parse_stress(item: dict) -> dict[str, float | None]:
    battery = item.get("timeOffsetBodyBatteryValues")
    values = _series(battery)
    return {"bb_min": min(values) if values else None, "bb_max": max(values) if values else None,
            "bb_last": values[-1] if values else None,
            **_battery_events(item.get("bodyBatteryActivityEventList"))}


def parse_user_metrics(item: dict) -> dict[str, float | None]:
    vo2 = positive(item.get("vo2Max"))
    # Arrondie comme sur la montre ; la valeur précise seulement si Garmin l'envoie avec ses décimales
    precise = round(vo2, 1) if vo2 is not None and vo2 != round(vo2) else None
    return {"vo2max": float(round(vo2)) if vo2 is not None else None, "vo2max_precis": precise,
            "fitness_age": positive(item.get("fitnessAge"))}


def parse_body(item: dict) -> dict[str, float | None]:
    return {"weight_kg": _kg(item.get("weightInGrams")), "body_fat_pct": positive(item.get("bodyFatInPercent")),
            "muscle_kg": _kg(item.get("muscleMassInGrams")), "bone_kg": _kg(item.get("boneMassInGrams")),
            "body_water_pct": positive(item.get("bodyWaterInPercent")), "bmi": positive(item.get("bodyMassIndex"))}


# Résumés « un par jour » : (métriques, lecture) ; un nouvel envoi remplace les métriques du jour
DAILY_KINDS = {
    "dailies": (DAILY_METRICS, parse_daily),
    "sleeps": (SLEEP_METRICS, parse_sleep),
    "stressDetails": (STRESS_METRICS, parse_stress),
    "userMetrics": (USER_METRICS, parse_user_metrics),
}
# Résumés « plusieurs par jour » : la journée se recalcule à partir de tous ceux du jour
MULTI_KINDS = ("bodyComps", "pulseox", "allDayRespiration", "hydration")
ACTIVITY_KINDS = ("activities", "manuallyUpdatedActivities")


def _raw_key(day: str, record: dict) -> str:
    return f"{day}|{record.get('summaryId') or ''}"


def _day_records(conn: sqlite3.Connection, kind: str, day: str) -> list[dict]:
    rows = conn.execute("SELECT payload FROM raw WHERE source = ? AND kind = ? AND key LIKE ? ORDER BY fetched_at",
                        (SOURCE, RAW + kind, f"{day}|%")).fetchall()
    return [json.loads(row["payload"]) for row in rows]


def _multi(conn: sqlite3.Connection, kind: str, day: str) -> None:
    records = _day_records(conn, kind, day)
    if kind == "bodyComps":
        latest = max(records, key=lambda r: num(r.get("measurementTimeInSeconds")) or 0)
        metrics, values = BODY_METRICS, parse_body(latest)
    elif kind == "pulseox":
        points = [v for r in records for v in _series(r.get("timeOffsetSpo2Values"))]
        metrics = PULSE_METRICS
        values = {"spo2_avg": round(statistics.fmean(points), 1) if points else None,
                  "spo2_min": min(points) if points else None}
    elif kind == "allDayRespiration":
        metrics = RESP_METRICS
        values = dict(zip(RESP_METRICS, _stats([v for r in records for v in _series(r.get("timeOffsetEpochToBreaths"))])))
    else:  # hydration
        total = sum(num(r.get("fluidIntakeInML")) or 0 for r in records)
        metrics, values = HYDRATION_METRICS, {"hydration_ml": total if total > 0 else None}
    db.delete_daily(conn, day, metrics)
    db.put_daily(conn, day, values)


def hrv_trend(conn: sqlite3.Connection, day: str, source: str = SOURCE) -> dict[str, float | None]:
    """Moyenne 7 jours, zone habituelle (quartiles des 21 dernières nuits) et statut de la VFC, calculés par Foulée
    (l'API officielle ne donne que la nuit). Une montre à la fois : deux marques ne mesurent pas pareil."""
    end = date.fromisoformat(day)
    rows = conn.execute("SELECT date, value FROM daily WHERE metric = 'hrv_night' AND source = ? AND date > ? "
                        "AND date <= ?", (source, (end - timedelta(days=21)).isoformat(), day)).fetchall()
    nights = {row["date"]: row["value"] for row in rows}
    week = [v for d, v in nights.items() if d > (end - timedelta(days=7)).isoformat()]
    values: dict[str, float | None] = {"hrv_week": round(statistics.fmean(week)) if len(week) >= 3 else None,
                                       "hrv_bl_low": None, "hrv_bl_high": None, "hrv_status": None}
    if len(nights) >= 14:
        q1, _, q3 = statistics.quantiles(sorted(nights.values()), n=4)
        values["hrv_bl_low"], values["hrv_bl_high"] = round(q1), round(q3)
        if values["hrv_week"] is not None:
            status = "BALANCED" if q1 <= values["hrv_week"] <= q3 else ("LOW" if values["hrv_week"] < q1
                                                                          else "UNBALANCED")
            values["hrv_status"] = HRV_STATUS[status]
    return values


def activity_row(item: dict) -> dict | None:
    """Résumé de séance de l'Activity API → ligne de la table ``activities`` (mêmes identifiants qu'en local)."""
    activity_id = item.get("activityId") or item.get("summaryId")
    start = _local(item.get("startTimeInSeconds"), item.get("startTimeOffsetInSeconds"))
    if activity_id is None or start is None:
        return None
    start_utc = _local(item.get("startTimeInSeconds"), 0)
    type_key = str(item.get("activityType") or "").lower() or None
    cadence = next((item.get(k) for k in ("averageRunCadenceInStepsPerMinute", "averageBikeCadenceInRoundsPerMinute",
                                          "averageSwimCadenceInStrokesPerMinute") if item.get(k) is not None), None)
    extra = {key: item[name] for key, name in (("appareil", "deviceName"), ("pas", "steps"),
                                               ("longueurs", "numberOfActiveLengths")) if item.get(name) is not None}
    if item.get("manual"):
        extra["manuelle"] = True
    duration = positive(item.get("durationInSeconds"))
    return {
        "id": f"garmin:{activity_id}", "source": SOURCE, "source_id": str(activity_id),
        "start_local": start.strftime("%Y-%m-%d %H:%M:%S"), "start_utc": start_utc.strftime("%Y-%m-%d %H:%M:%S"),
        "date": start.strftime("%Y-%m-%d"), "sport": normalize_sport(type_key), "type_key": type_key,
        "name": item.get("activityName"), "description": item.get("activityDescription"),
        "duration_s": duration, "moving_s": duration, "elapsed_s": duration,
        "distance_m": non_negative(item.get("distanceInMeters")),
        "elev_gain_m": non_negative(item.get("totalElevationGainInMeters")),
        "elev_loss_m": non_negative(item.get("totalElevationLossInMeters")),
        "avg_hr": positive(item.get("averageHeartRateInBeatsPerMinute")),
        "max_hr": positive(item.get("maxHeartRateInBeatsPerMinute")),
        "avg_speed": positive(item.get("averageSpeedInMetersPerSecond")),
        "max_speed": positive(item.get("maxSpeedInMetersPerSecond")),
        "avg_cadence": positive(cadence), "calories": positive(item.get("activeKilocalories")),
        "extra": json.dumps(extra, ensure_ascii=False) if extra else None,
        "start_lat": num(item.get("startingLatitudeInDegree")), "start_lon": num(item.get("startingLongitudeInDegree")),
    }


def _keep_extra(conn: sqlite3.Connection, row: dict) -> str | None:
    """Les valeurs déjà connues de la séance, complétées par celles du nouvel envoi. Renommer une séance dans Garmin
    Connect la renvoie presque vide (montre « unknown », « saisie à la main ») : le reste ne doit pas s'effacer."""
    known = conn.execute("SELECT extra, fit_path FROM activities WHERE id = ?", (row["id"],)).fetchone()
    try:
        old = json.loads(known["extra"] or "{}") if known else {}
    except ValueError:
        old = {}
    new = json.loads(row["extra"] or "{}")
    if str(new.get("appareil") or "").lower() == "unknown":
        new.pop("appareil")
    merged = {**old, **new}
    if str(merged.get("appareil") or "").lower() == "unknown":
        merged.pop("appareil")
    if known and known["fit_path"]:  # la montre l'a enregistrée : elle n'est pas saisie à la main
        merged.pop("manuelle", None)
    return json.dumps(merged, ensure_ascii=False) if merged else None


# --------------------------------------------------------------- l'import
def import_records(conn: sqlite3.Connection, kind: str, records: list[dict]) -> set[str]:
    """Range des résumés d'un même type dans la base du profil courant. Renvoie les jours touchés."""
    from .sync import upsert_activity

    days: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        day = day_of(record)
        if not day:
            continue
        if kind in DAILY_KINDS:
            metrics, parser = DAILY_KINDS[kind]
            db.put_raw(conn, SOURCE, RAW + kind, day, record)
            db.delete_daily(conn, day, metrics)
            db.put_daily(conn, day, parser(record))
        elif kind == "hrv":
            db.put_raw(conn, SOURCE, RAW + kind, day, record)
            db.delete_daily(conn, day, ["hrv_night", "hrv_high"])
            db.put_daily(conn, day, {"hrv_night": positive(record.get("lastNightAvg")),
                                     "hrv_high": positive(record.get("lastNight5MinHigh"))})
        elif kind in MULTI_KINDS:
            db.put_raw(conn, SOURCE, RAW + kind, _raw_key(day, record), record)
            _multi(conn, kind, day)
        elif kind in ACTIVITY_KINDS:
            row = activity_row(record)
            if row is None:
                continue
            db.put_raw(conn, SOURCE, RAW + "activities", row["source_id"], record)
            row["extra"] = _keep_extra(conn, row)
            upsert_activity(conn, row)
            settings = db.get_settings(conn)
            hrp = analysis.hr_profile(conn, settings)
            fit = config.fit_dir() / f"{row['source_id']}.fit"
            state = conn.execute("SELECT has_streams FROM activities WHERE id = ?", (row["id"],)).fetchone()
            if fit.exists() and state and not state["has_streams"]:
                store_fit(conn, row["source_id"], fit.read_bytes())  # le fichier était arrivé avant le résumé
            else:
                analysis.update_activity_derived(conn, row["id"], settings, hrp)
        else:
            continue
        days.add(day)
    if kind == "hrv" and days:
        # la moyenne, la zone et le statut d'une nuit dépendent des nuits d'avant : on reprend à partir de la
        # plus ancienne nuit reçue (Garmin en envoie parfois plusieurs, dans le désordre)
        for row in conn.execute("SELECT date FROM daily WHERE metric = 'hrv_night' AND source = ? AND date >= ? "
                                "ORDER BY date", (SOURCE, min(days))).fetchall():
            db.delete_daily(conn, row["date"], HRV_METRICS[2:])
            db.put_daily(conn, row["date"], hrv_trend(conn, row["date"]))
    return days


def store_fit(conn: sqlite3.Connection, activity_id: str, content: bytes) -> str:
    """Le fichier FIT d'une séance : gardé sur le disque du compte, puis décodé (courbes, tours, effet
    d'entraînement) si la séance est déjà connue ; sinon il attend son résumé."""
    fit = fitfile.extract_fit(content or b"")
    if not fit:
        return "pas de fichier FIT"
    path = config.fit_dir() / f"{activity_id}.fit"
    path.write_bytes(fit)
    full_id = f"{SOURCE}:{activity_id}"
    if conn.execute("SELECT 1 FROM activities WHERE id = ?", (full_id,)).fetchone() is None:
        return "en attente du résumé"
    try:
        decoded = fitfile.decode(fit)
    except Exception:  # noqa: BLE001 — fichier abîmé : la séance reste, sans courbes
        conn.execute("UPDATE activities SET has_streams = -1, fit_path = ? WHERE id = ?", (str(path), full_id))
        return "FIT illisible"
    session = decoded.get("session") or {}
    conn.execute("UPDATE activities SET te_aerobic = COALESCE(te_aerobic, ?), te_anaerobic = COALESCE(te_anaerobic, ?),"
                 " garmin_load = COALESCE(garmin_load, ?) WHERE id = ?",
                 (session.get("te_aerobic"), session.get("te_anaerobic"), session.get("garmin_load"), full_id))
    settings = db.get_settings(conn)
    analysis.store_activity_streams(conn, full_id, decoded, str(path), settings, analysis.hr_profile(conn, settings))
    seances.follow(conn, full_id, decoded.get("suivie"))
    return "ok"


def finish(conn: sqlite3.Connection, received: dict | None = None) -> None:
    """Après un envoi de Garmin : charge, forme et fatigue recalculées, et la « dernière synchro » de l'interface
    (c'est l'heure de l'envoi de Garmin : la montre vient d'être synchronisée)."""
    renfo_series.backfill(conn, limit=3)  # les séances d'avant, quelques fichiers à chaque envoi
    analysis.recompute_daily_calc(conn)
    stamp = db.now_iso()
    conn.execute("INSERT INTO sync_log(started_at, finished_at, source, status, summary) VALUES (?, ?, ?, 'ok', ?)",
                 (stamp, stamp, SOURCE, json.dumps({SOURCE: {"envoi": received or {}}}, ensure_ascii=False)))
    conn.execute("DELETE FROM sync_log WHERE id NOT IN (SELECT id FROM sync_log ORDER BY id DESC LIMIT 200)")
    db.set_meta(conn, "last_sync", stamp)
