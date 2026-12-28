"""Décodage des fichiers FIT avec le SDK officiel de Garmin (garmin-fit-sdk).

Un fichier FIT contient la séance seconde par seconde (messages « record »),
les tours (« lap ») et le résumé (« session »). On en tire :
- des courbes alignées sur le temps : FC, vitesse, altitude, cadence, puissance,
  distance, GPS, température ;
- la liste des tours, avec leur intensité (échauffement, actif, récupération…).
"""

from __future__ import annotations

import gzip
import io
import json
import zipfile
from datetime import datetime
from typing import Any

from garmin_fit_sdk import Decoder, Stream

SEMICIRCLE = 180 / 2**31
STEP_SPORTS = {"running", "walking", "hiking", "trail_running", "ultra_running"}
STREAM_KEYS = ("t", "hr", "spd", "alt", "cad", "pwr", "dist", "lat", "lon", "temp")


def extract_fit(data: bytes) -> bytes | None:
    """Garmin livre l'original dans un ZIP : on en sort le premier fichier .fit."""
    if not data:
        return None
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [name for name in archive.namelist() if name.lower().endswith(".fit")]
            if not names:
                return None
            return archive.read(names[0])
    if len(data) > 12 and data[8:12] == b".FIT":
        return data
    return None


def _first(record: dict, *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value is not None and not isinstance(value, (list, dict)):
            return value
    return None


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def vo2max_of(messages: dict, sport: str | None = None) -> float | None:
    """La VO2max que la montre a écrite dans la séance (message « max_met_data » du FIT), en ml/kg/min.

    L'API personnelle de Garmin ne la donne pas ; la montre, elle, l'enregistre dans le fichier de la séance
    quand elle l'estime (course à pied, et vélo avec capteur de puissance). Celle du même sport que la séance
    d'abord, la plus récente ; None si la séance n'en contient pas."""
    found = []
    for message in messages.get("max_met_data_mesgs") or []:
        value = _num(message.get("vo2_max"))
        if value is None or not 10 <= value <= 100:
            continue
        kind = str(message.get("sport") or "").lower()
        when = message.get("update_time")
        found.append((kind == (sport or "") or not kind, when.timestamp() if isinstance(when, datetime) else 0, value))
    return round(max(found)[2], 1) if found else None


def read_vo2max(data: bytes) -> float | None:
    """Seulement la VO2max d'un fichier FIT déjà sur le disque (relecture des anciennes séances)."""
    decoder = Decoder(Stream.from_byte_array(bytearray(data)))
    if not decoder.is_fit():
        return None
    messages, _errors = decoder.read(enable_crc_check=False)
    sessions = messages.get("session_mesgs") or []
    sport = str((sessions[0] if sessions else {}).get("sport") or "").lower() or None
    return vo2max_of(messages, sport)


def messages_of(data: bytes) -> dict:
    """Les messages bruts d'un FIT."""
    decoder = Decoder(Stream.from_byte_array(bytearray(data)))
    if not decoder.is_fit():
        raise ValueError("Ce fichier n'est pas un fichier FIT")
    return decoder.read(enable_crc_check=False)[0]


FIT_EPOCH = 631065600   # le 31 décembre 1989 : le zéro des horloges FIT


def offset_of(messages: dict) -> int | None:
    """Le décalage horaire du lieu, en secondes, quand la montre a noté l'heure locale de la séance (message « activity »)."""
    for message in messages.get("activity_mesgs") or []:
        stamp, there = message.get("timestamp"), message.get("local_timestamp")
        if isinstance(stamp, datetime) and isinstance(there, (int, float)) and not isinstance(there, bool):
            shift = round((there + FIT_EPOCH - stamp.timestamp()) / 900) * 900
            if abs(shift) <= 14 * 3600:
                return shift
    return None


def decode(data: bytes) -> dict:
    """Décode un FIT (octets bruts) en dictionnaire de courbes, tours, séries de renfo et résumé."""
    from . import renfo_series  # import tardif : il lit les nombres avec ce module

    decoder = Decoder(Stream.from_byte_array(bytearray(data)))
    if not decoder.is_fit():
        raise ValueError("Ce fichier n'est pas un fichier FIT")
    messages, errors = decoder.read(enable_crc_check=False)
    records = messages.get("record_mesgs") or []
    sessions = messages.get("session_mesgs") or []
    laps_raw = messages.get("lap_mesgs") or []
    if not records and errors:
        raise ValueError(f"Décodage FIT impossible : {errors[0]}")

    session = sessions[0] if sessions else {}
    sport = str(session.get("sport") or "").lower() or None
    sub_sport = str(session.get("sub_sport") or "").lower() or None
    doubles_cadence = (sport or "") in STEP_SPORTS

    start = session.get("start_time")
    if not isinstance(start, datetime):
        stamps = [r.get("timestamp") for r in records if isinstance(r.get("timestamp"), datetime)]
        start = min(stamps) if stamps else None
    if start is None:
        raise ValueError("Séance sans horodatage")

    streams: dict[str, list] = {key: [] for key in STREAM_KEYS}
    last_t = None
    for record in records:
        stamp = record.get("timestamp")
        if not isinstance(stamp, datetime):
            continue
        t = int(round((stamp - start).total_seconds()))
        if t < 0:
            continue
        cadence = _num(_first(record, "cadence"))
        if cadence is not None and doubles_cadence:
            cadence = 2 * (cadence + (_num(record.get("fractional_cadence")) or 0))
        lat = _num(record.get("position_lat"))
        lon = _num(record.get("position_long"))
        row = {
            "t": t,
            "hr": _num(record.get("heart_rate")),
            "spd": _num(_first(record, "enhanced_speed", "speed")),
            "alt": _num(_first(record, "enhanced_altitude", "altitude")),
            "cad": round(cadence, 1) if cadence is not None else None,
            "pwr": _num(record.get("power")),
            "dist": _num(record.get("distance")),
            "lat": round(lat * SEMICIRCLE, 6) if lat is not None else None,
            "lon": round(lon * SEMICIRCLE, 6) if lon is not None else None,
            "temp": _num(record.get("temperature")),
        }
        if last_t is not None and t == last_t:
            for key in STREAM_KEYS:  # même seconde : on garde la dernière valeur connue
                if row[key] is not None:
                    streams[key][-1] = row[key]
            continue
        for key in STREAM_KEYS:
            streams[key].append(row[key])
        last_t = t

    # On retire les courbes entièrement vides pour alléger le stockage.
    streams = {k: v for k, v in streams.items() if k == "t" or any(x is not None for x in v)}

    laps = []
    for index, lap in enumerate(laps_raw):
        lap_start = lap.get("start_time")
        offset = (lap_start - start).total_seconds() if isinstance(lap_start, datetime) else None
        cadence = _num(_first(lap, "avg_running_cadence", "avg_cadence"))
        if cadence is not None and doubles_cadence:
            cadence = 2 * (cadence + (_num(lap.get("avg_fractional_cadence")) or 0))
        laps.append({
            "idx": index,
            "start_s": offset,
            "duration_s": _num(lap.get("total_timer_time")),
            "elapsed_s": _num(lap.get("total_elapsed_time")),
            "distance_m": _num(lap.get("total_distance")),
            "avg_hr": _num(lap.get("avg_heart_rate")),
            "max_hr": _num(lap.get("max_heart_rate")),
            "avg_speed": _num(_first(lap, "enhanced_avg_speed", "avg_speed")),
            "max_speed": _num(_first(lap, "enhanced_max_speed", "max_speed")),
            "avg_cadence": round(cadence, 1) if cadence is not None else None,
            "avg_power": _num(lap.get("avg_power")),
            "elev_gain_m": _num(lap.get("total_ascent")),
            "elev_loss_m": _num(lap.get("total_descent")),
            "intensity": str(lap.get("intensity")).lower() if lap.get("intensity") is not None else None,
        })

    return {
        "sport": sport,
        "sub_sport": sub_sport,
        "vo2max": vo2max_of(messages, sport),
        "start_utc": start.strftime("%Y-%m-%d %H:%M:%S"),
        "decalage_s": offset_of(messages),
        "streams": streams,
        "laps": laps,
        "sets": renfo_series.read(messages),
        # la séance que la montre a suivie, et l'étape de chaque tour : garmin/seances.py en tire le prévu
        "suivie": {"workout_mesgs": messages.get("workout_mesgs") or [], "workout_step_mesgs": messages.get("workout_step_mesgs") or [],
                   "lap_mesgs": [{"wkt_step_index": lap.get("wkt_step_index")} for lap in laps_raw]},
        "session": {
            "distance_m": _num(session.get("total_distance")),
            "timer_s": _num(session.get("total_timer_time")),
            "elapsed_s": _num(session.get("total_elapsed_time")),
            "avg_hr": _num(session.get("avg_heart_rate")),
            "max_hr": _num(session.get("max_heart_rate")),
            "ascent_m": _num(session.get("total_ascent")),
            "descent_m": _num(session.get("total_descent")),
            # effet d'entraînement et charge de la montre (l'API officielle de Garmin ne les donne que dans le FIT)
            "te_aerobic": _num(session.get("total_training_effect")),
            "te_anaerobic": _num(session.get("total_anaerobic_training_effect")),
            "garmin_load": _num(session.get("training_load_peak")),
        },
        "warnings": [str(e) for e in errors[:3]],
    }


def pack_streams(streams: dict) -> bytes:
    return gzip.compress(json.dumps(streams, separators=(",", ":")).encode("utf-8"), compresslevel=6)


def unpack_streams(blob: bytes) -> dict:
    return json.loads(gzip.decompress(blob).decode("utf-8"))
