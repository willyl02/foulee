"""Les séries d'une séance de renfo, lues dans le fichier FIT de la montre : exercice, répétitions, charge, durée et
récup de chacune.

Le résumé par exercice (renfo.parse_summary) ne vient que de l'API personnelle de Garmin : l'API officielle, celle des
membres du club, ne donne pas les exercices. Le fichier de la montre, lui, arrive chez tout le monde. Quand les deux
sont là, le résumé de Garmin Connect garde la main (il porte les corrections faites dans l'appli), sauf quand la montre a
compté les récups comme des séries : elle leur devine un exercice (« Fentes », « Tractions »…) jamais fait.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from . import db, fitfile, renfo, workout_fit

LOG = logging.getLogger("foulee.renfo")
SEEN_KEY = "renfo_series_lues"   # les fichiers déjà lus sans y trouver de série : pas la peine d'y revenir
RESTS = ("rest", "recovery")
SIDE_NAMES = {side for pair in workout_fit.SIDES.values() for side in pair}


# ------------------------------------------------------------------ le fichier de la montre
def _first(value: Any) -> Any:
    """Le premier choix de la montre : elle en écrit parfois plusieurs (exercice qu'elle a deviné)."""
    values = value if isinstance(value, (list, tuple)) else [value]
    return next((v for v in values if v is not None), None)


def _exercise(category: Any, number: Any) -> tuple[str, str | None] | None:
    """(« squat », « barbell_back_squat ») d'après les numéros du FIT ; None si l'exercice n'est pas choisi."""
    from garmin_fit_sdk.profile import Profile

    if not isinstance(category, str) or category == "unknown":
        return None
    if isinstance(number, str):
        return category, number
    names = Profile["types"].get(f"{category}_exercise_name") or {}
    return category, next((v for k, v in names.items() if number is not None and int(k) == int(number)), None)


def _text(value: Any) -> str:
    return str(_first(value) or "").strip()


def read(messages: dict) -> list[dict]:
    """Les séries d'un FIT décodé, dans l'ordre : {"category", "name", "detail", "reps", "duration_s", "kg", "rest_s",
    "pauses"}.

    Une étape de récup d'un entraînement est une récup, même si la montre l'a comptée comme une série (« Récupérer,
    8 répétitions, 0 kg » : les séances envoyées par Foulée jusqu'en décembre 2026)."""
    steps = {s.get("message_index", i): s for i, s in enumerate(messages.get("workout_step_mesgs") or [])}
    recovers = any(s.get("intensity") == "recovery" for s in steps.values())
    out: list[dict] = []
    for item in messages.get("set_mesgs") or []:
        step = steps.get(item.get("wkt_step_index")) or {}
        duration = fitfile._num(item.get("duration")) or 0.0
        exercise = _exercise(_first(item.get("category")), _first(item.get("category_subtype")))
        kg = fitfile._num(item.get("weight")) or 0.0
        rest = item.get("set_type") == "rest" or step.get("intensity") in RESTS or (
            recovers and not step and exercise is None and not kg)
        if rest:
            if out:
                out[-1]["rest_s"] = round(out[-1]["rest_s"] + duration, 1)
                out[-1]["pauses"] += item.get("set_type") != "rest"
            continue
        words = [w.strip() for w in _text(step.get("notes")).split(" · ") if w.strip()]
        if exercise is None:
            exercise = _exercise(step.get("exercise_category"), step.get("exercise_name"))
        if exercise is None:  # hors de la base de Garmin : le nom écrit dans la séance, sinon « non reconnu »
            label = _text(step.get("wkt_step_name")) or (words[0] if words else "")
            exercise = ("texte", label) if 0 < len(label) <= 60 else ("unknown", None)
        # une étape au temps (gainage) : les répétitions que la montre croit compter n'y veulent rien dire
        reps = 0 if step.get("duration_type") == "time" else int(fitfile._num(item.get("repetitions")) or 0)
        out.append({"category": exercise[0], "name": exercise[1], "detail": next((w for w in words if w in SIDE_NAMES), None),
                    "reps": reps, "duration_s": round(duration, 1), "kg": round(kg, 2), "rest_s": 0.0,
                    "pauses": 0})
    return out


# ------------------------------------------------------------------ la base
def stored(conn: sqlite3.Connection, activity_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT category, name, detail, reps, duration_s, kg, rest_s, pauses FROM exercise_sets WHERE activity_id = ? ORDER BY idx",
        (activity_id,))]


def store(conn: sqlite3.Connection, activity_id: str, sets: list[dict]) -> None:
    """Range les séries d'une séance de renfo, puis refait son résumé par exercice."""
    row = conn.execute("SELECT source, source_id, sport FROM activities WHERE id = ?", (activity_id,)).fetchone()
    if row is None or row["sport"] not in renfo.SPORTS or not sets:
        return
    conn.execute("DELETE FROM exercise_sets WHERE activity_id = ?", (activity_id,))
    for idx, s in enumerate(sets):
        conn.execute("INSERT INTO exercise_sets(activity_id, idx, category, name, detail, reps, duration_s, kg, rest_s, "
                     "pauses) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (activity_id, idx, s["category"], s["name"], s["detail"], s["reps"], s["duration_s"], s["kg"], s["rest_s"],
                      s["pauses"]))
    summary = db.get_raw(conn, row["source"], "activity", row["source_id"])
    renfo.store_exercises(conn, activity_id, summary if isinstance(summary, dict) else {})


def by_exercise(sets: list[dict]) -> list[dict]:
    """Les séries résumées par exercice, sous la forme de renfo.parse_summary."""
    out: dict[tuple, dict] = {}
    for s in sets:
        e = out.setdefault((s["category"], s["name"]), {"category": s["category"], "name": s["name"], "sets": 0, "reps": 0,
                                                        "duration_s": 0.0, "max_kg": 0.0, "volume_kg": 0.0})
        e["sets"] += 1
        e["reps"] += s["reps"]
        e["duration_s"] = round(e["duration_s"] + s["duration_s"], 1)
        e["max_kg"] = max(e["max_kg"], s["kg"])
        e["volume_kg"] = round(e["volume_kg"] + s["reps"] * s["kg"], 1)
    return list(out.values())


def reconcile(conn: sqlite3.Connection, activity_id: str, summary: list[dict]) -> list[dict]:
    """Le résumé de Garmin Connect, dont les séries « sans exercice » sont relues dans le fichier de la montre ; celui
    du fichier s'il n'y en a pas, ou s'il compte les pauses comme des séries (corrigé dans l'appli, où on les a
    retirées, il redevient le bon)."""
    sets = stored(conn, activity_id)
    if any(s["pauses"] for s in sets) and sum(e["sets"] for e in summary) > len(sets):
        return by_exercise(sets)
    if not sets or (summary and all(e["category"] != "unknown" for e in summary)):
        return summary
    read_back = by_exercise(sets)
    if not summary:
        return read_back
    return [e for e in summary if e["category"] != "unknown"] + [e for e in read_back if e["category"] in ("unknown", "texte")]


def _seen(conn: sqlite3.Connection) -> set[str]:
    try:
        return set(json.loads(db.get_meta(conn, SEEN_KEY) or "[]"))
    except (TypeError, ValueError):
        return set()


def backfill(conn: sqlite3.Connection, activity_id: str | None = None, limit: int = 40) -> int:
    """Lit les séries des séances dont le fichier était déjà là (toutes, ou une seule qu'on ouvre), les plus récentes
    d'abord. Chaque fichier n'est lu qu'une fois."""
    marks = ",".join("?" * len(renfo.SPORTS))
    rows = conn.execute(
        f"SELECT id, fit_path FROM activities WHERE source = 'garmin' AND sport IN ({marks}) AND fit_path IS NOT NULL "
        "AND id NOT IN (SELECT activity_id FROM exercise_sets)" + (" AND id = ?" if activity_id else "")
        + " ORDER BY date DESC", (*renfo.SPORTS, *([activity_id] if activity_id else []))).fetchall()
    if not rows:
        return 0
    seen = _seen(conn)
    found: list[tuple[str, list[dict]]] = []
    done = 0
    for row in rows:
        if row["id"] in seen or done >= limit:
            continue
        done += 1
        sets: list[dict] = []
        try:
            sets = read(fitfile.messages_of(Path(row["fit_path"]).read_bytes()))
        except Exception as exc:  # noqa: BLE001 — fichier absent ou abîmé : la séance reste sans détail
            LOG.info("Séries illisibles dans le FIT de %s (%s)", row["id"], type(exc).__name__)
        if sets:
            found.append((row["id"], sets))
        else:
            seen.add(row["id"])
    # les fichiers d'abord, la base ensuite : elle n'est pas occupée pendant la lecture
    for ident, sets in found:
        store(conn, ident, sets)
    if done > len(found):
        db.set_meta(conn, SEEN_KEY, json.dumps(sorted(seen)))
    return len(found)


# ------------------------------------------------------------------ le résumé à coller dans Strava
def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _time(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{rest} s" if not minutes else f"{minutes} min" + (f" {rest:02d}" if rest else "")


def _count(n: int) -> str:
    return f"{n} série{'s' if n > 1 else ''}"


def _one(s: dict) -> str:
    """« 10 × 68 kg », « 10 répétitions », « 40 s »."""
    if s["reps"]:
        return f"{s['reps']} × {_number(s['kg'])} kg" if s["kg"] else f"{s['reps']} répétition{'s' if s['reps'] > 1 else ''}"
    return _time(s["duration_s"]) + (f" × {_number(s['kg'])} kg" if s["kg"] else "")


def _runs(sets: list[dict]) -> str:
    """« 10x(10 × 68 kg) », « 3x(10 × 68 kg), 2x(8 × 70 kg) » : les séries pareilles qui se suivent, ensemble."""
    runs: list[list] = []
    for s in map(_one, sets):
        if runs and runs[-1][0] == s:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])
    return ", ".join(f"{n}x({s})" for s, n in runs)


def texts(conn: sqlite3.Connection, activity_id: str, exercises: list[dict]) -> dict[str, str] | None:
    """La séance en clair, à coller dans la description de Strava : « detaille » (une ligne par série) et « compact »
    (une ligne par exercice). Si l'appli Garmin Connect a été corrigée depuis (le fichier ne dit plus la même chose),
    les séries ne sont plus connues une à une : seulement « compact »."""
    if not exercises:
        return None
    row = conn.execute("SELECT duration_s FROM activities WHERE id = ?", (activity_id,)).fetchone()
    reps, volume = sum(e["reps"] or 0 for e in exercises), sum(e["volume_kg"] or 0 for e in exercises)
    head = ["Renfo", _time(60 * round(row["duration_s"] / 60)) if row and row["duration_s"] else "",
            _count(sum(e["sets"] for e in exercises)), f"{reps} répétitions" if reps else "",
            f"{round(volume):,} kg soulevés".replace(",", " ") if volume else ""]
    title = " · ".join(x for x in head if x)
    full, short = [title], []
    sets = stored(conn, activity_id)

    def shape(items: list[dict]) -> Counter:
        return Counter({(e["category"], e["name"]): e["sets"] for e in items})

    detailed = bool(sets) and shape(by_exercise(sets)) == shape(exercises)
    for e in exercises:
        name = renfo.exercise_name(e["category"], e["name"])
        if not detailed:
            info = renfo._per_set(e)
            each = (f"{e['sets']} × {info['par_serie']} répétitions" if info.get("par_serie")
                    else f"{e['sets']} × {_time(info['par_serie_s'])}" if info.get("par_serie_s")
                    else f"{_count(e['sets'])}" + (f", {info['texte']}" if info.get("texte") else ""))
            short.append(f"-{name} : {each}" + (f", {_number(e['max_kg'])} kg" if e["max_kg"] else ""))
            continue
        mine = [s for s in sets if (s["category"], s["name"]) == (e["category"], e["name"])]
        rests = [s["rest_s"] for s in mine if s["rest_s"] >= 10]
        rest = f", récup {_time(5 * round(sum(rests) / len(rests) / 5))}" if rests else ""
        line = f"{name} : {_count(len(mine))}{rest}"
        full.append("\n".join([line, *(f"{n}. {_one(s)}" + (f" ({s['detail']})" if s["detail"] else "")
                                       for n, s in enumerate(mine, 1))]))
        short.append(f"-{line} - {_runs(mine)}")
    compact = {"compact": f"{title}\n\n" + "\n".join(short)}
    return {"detaille": "\n\n".join(full), **compact} if detailed else compact


# ------------------------------------------------------------------ effort et récupération
BEST_REPS = 12   # au-delà, la formule d'Epley ne dit plus rien de la force


def _heart(sets: list[dict], streams: dict, duration: float) -> tuple[int, int] | None:
    """(FC en fin de série, baisse pendant la récup), valeurs du milieu ; None sans assez de séries suivies d'une récup.

    Les séries n'ont pas d'heure en base, mais elles se suivent : leur somme fait la séance, sinon on ne dit rien."""
    if not streams.get("hr") or abs(sum(s["duration_s"] + s["rest_s"] for s in sets) - duration) > 0.05 * duration:
        return None
    beats = [(t, hr) for t, hr in zip(streams["t"], streams["hr"]) if hr]
    ends, drops, clock = [], [], 0.0
    for s in sets:
        end = clock + s["duration_s"]
        clock = end + s["rest_s"]
        if s["rest_s"] < 30:
            continue
        # le cœur monte encore quelques secondes après la dernière répétition
        top = [hr for t, hr in beats if end - 5 <= t <= end + 15]
        low = [hr for t, hr in beats if clock - 10 <= t <= clock]
        if top and low:
            ends.append(max(top))
            drops.append(max(top) - min(low))
    return (round(statistics.median(ends)), round(statistics.median(drops))) if len(ends) >= 3 else None


def measures(conn: sqlite3.Connection, row: Any, extra: dict, streams: dict | None) -> list[dict]:
    """Tout ce qu'on sait d'autre d'une séance de renfo, par thème : [{"titre", "aide", "lignes": [{"cle", "label",
    "affiche"}]}]. Les séries viennent du fichier de la montre, le reste de Garmin."""
    sets = stored(conn, row["id"])
    exercises = conn.execute("SELECT * FROM exercises WHERE activity_id = ? ORDER BY idx", (row["id"],)).fetchall()
    duration = row["duration_s"] or 0
    effort = sum(s["duration_s"] for s in sets) or sum(e["duration_s"] or 0 for e in exercises)
    rests = [s["rest_s"] for s in sets if s["rest_s"] >= 10]
    volume = sum(e["volume_kg"] or 0 for e in exercises)
    loaded = [s for s in sets if s["kg"] and s["reps"]]
    heart = _heart(sets, streams or {}, duration) if sets and duration else None

    def minutes(seconds: float) -> str:
        return _time(60 * round(seconds / 60)) if seconds >= 60 else _time(seconds)

    work = [("effort", "Temps en série", minutes(effort) + (f" ({round(100 * effort / duration)} %)" if duration else "")
             if effort else None),
            ("repos", "Temps de récup", minutes(sum(rests)) if rests else None),
            ("serie", "Une série dure", _time(statistics.median(s["duration_s"] for s in sets)) if sets else None),
            ("recup", "Une récup dure", _time(statistics.median(rests)) if rests else None),
            ("densite", "Tonnage par minute", f"{round(volume / duration * 60)} kg" if volume and duration else None)]
    if loaded:
        top = max(loaded, key=lambda s: s["reps"] * s["kg"])
        mean = sum(s["reps"] * s["kg"] for s in loaded) / sum(s["reps"] for s in loaded)
        work += [("charge", "Charge moyenne", f"{_number(round(mean, 1))} kg"),
                 ("lourde", "Plus grosse série", _one(top))]
    strength: dict[tuple, float] = {}
    for s in loaded:
        if s["reps"] <= BEST_REPS:
            key = (s["category"], s["name"])
            strength[key] = max(strength.get(key, 0), s["kg"] * (1 + s["reps"] / 30) if s["reps"] > 1 else s["kg"])
    intense = (extra.get("im_mod") or 0) + 2 * (extra.get("im_vig") or 0)
    temp = (extra.get("temp_min"), extra.get("temp_max"))
    groups = [
        ("Travail et récup", None, work),
        ("Cœur", "FC à la fin de tes séries, et ce qu'elle perd pendant la récup : plus elle baisse, mieux tu récupères.", [
            ("fc_serie", "FC en fin de série", f"{heart[0]} bpm" if heart else None),
            ("fc_recup", "Baisse pendant la récup", f"{'−' if heart[1] > 0 else ''}{abs(heart[1])} bpm" if heart else None),
            ("resp", "Respiration", f"{_number(round(extra['resp'], 1))} resp/min" if extra.get("resp") else None)]),
        ("Ce que ça t'a coûté", None, [
            ("bb_impact", "Body Battery", f"{extra['bb_impact']:+.0f}".replace("-", "−")
             if extra.get("bb_impact") is not None else None),
            ("calories", "Calories", f"{round(row['calories'])} kcal" if row["calories"] else None),
            ("sweat", "Eau perdue (estimation)", f"{_number(round(extra['sweat'] / 1000, 2))} l" if extra.get("sweat") else None),
            ("intensite", "Minutes d'intensité", f"{round(intense)} min" if intense else None),
            ("steps", "Pas", f"{round(extra['steps']):,}".replace(",", "\u202f") if extra.get("steps") else None),
            ("temp", "Température au poignet", f"{temp[0]:.0f} à {temp[1]:.0f} °C" if None not in temp else None)]),
        ("Force estimée", "La charge que tu soulèverais une seule fois, d'après ta meilleure série (formule d'Epley). C'est un "
                          "minimum si tu gardais des répétitions en réserve.",
         [(f"force:{c}/{n}", renfo.exercise_name(c, n), f"≈ {round(kg)} kg") for (c, n), kg in strength.items()]),
    ]
    out = []
    for title, hint, lines in groups:
        lines = [{"cle": k, "label": label, "affiche": value} for k, label, value in lines if value]
        if lines:
            out.append({"titre": title, "aide": hint, "lignes": lines})
    return out
