"""« Télécharger mes données » (Foulée en ligne) : tout ce que Foulée garde d'un membre, dans un .zip qui s'ouvre sans Foulée.
Des tableaux pour Excel, ses parcours en GPX, ses messages, ses réglages (qui se reprennent dans un autre compte). Avec la
case « fichiers de ma montre », les .fit et les réponses brutes de Garmin et de Withings.

Jamais dedans : un mot de passe, une clé, un jeton, l'adresse secrète d'un calendrier, ni ce que d'autres partagent avec lui
(les données de santé de ses élèves, pour un coach). Le fichier se fabrique en l'envoyant : rien ne reste sur le serveur."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import sqlite3
import threading
import time
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from . import analysis, atelier, config, db, metrics, profile, reglages, renfo, renfo_seances, vault
from .enligne_compte import SPACE_DEVICE, _need, device
from .francais import day_text, de
from .relais import club, espaces, garmin, notifs, push, store

log = logging.getLogger("foulee.enligne")

PER_HOUR = 6            # par compte : de quoi recommencer, pas de quoi occuper le serveur
CHUNK = 256 * 1024
FIT, RAW = "Fichiers de la montre", "Données brutes"
NIGHT = ("Sommeil", "Récupération")
KINDS = {"seance": "séance", "course": "course", "autre": "autre"}
SHARED = {"seances": "tes séances des 4 dernières semaines", "ressenti": "ton ressenti", "objectif": "ton objectif et ta VMA", "gps": "le tracé GPS de tes séances",
          "sante": "ton sommeil, ta VFC et ta FC de repos", "poids": "ton poids", "zones": "tes zones cardio"}
ABOUT = {
    "Séances.csv": "toutes tes séances, une par ligne",
    "Tours.csv": "les tours de tes séances",
    "Renfo.csv": "les exercices de tes séances de renfo",
    "Renfo série par série.csv": "les mêmes, une ligne par série",
    "Sommeil et récupération.csv": "une ligne par nuit : sommeil, VFC, FC de repos, Body Battery",
    "Mesures du jour.csv": "une ligne par jour : pas, stress, poids, charge…",
    "Calendrier.csv": "tes séances prévues et tes courses",
    "Séances de mon coach.csv": "ce que ton coach t'a proposé",
    "Plans.json": "tes plans d'entraînement",
    "Parcours/": "tes parcours en GPX, à ouvrir dans une montre ou une appli de cartes",
    "Messages.csv": "tes conversations dans Foulée",
    "Un bug, une idée.csv": "tes messages à l'administrateur, et ses réponses (tes captures sont dans « Captures »)",
    "Séances de l'Atelier.json": "les séances que tu as composées",
    "Réglages et vues.json": "tes réglages et tes pages, à reprendre dans un autre compte (Réglages, « Sauvegarde des réglages »)",
    "Photo de profil.jpg": "ta photo",
    "Mon compte.txt": "ce que Foulée sait de ton compte",
    "Coach/": "les séances que tu as proposées, tes modèles et tes plans",
    f"{FIT}/": "les fichiers enregistrés par ta montre (.fit), avec les courbes et le tracé GPS",
    f"{RAW}/": "les réponses de Garmin, de COROS et de Withings, telles quelles",
}

File = tuple[str, "bytes | Path | Callable[[], Iterable[bytes]]"]


# ------------------------------------------------------------------ écrire un tableau qu'Excel ouvre d'un double-clic
def _number(value: float, digits: int = 2) -> str:
    text = f"{value:.{digits}f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text).replace(".", ",")


def _hms(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _pace(speed: float | None) -> str:
    """De m/s à « 0:05:51 » au kilomètre : Excel y lit une durée, et sait en faire une moyenne."""
    return _hms(1000 / speed) if speed and speed > 0 else ""


def _head(metric: metrics.Metric) -> str:
    unit = {"duration": "h:mm:ss", "pace": "h:mm:ss au km", "clock": ""}.get(metric.fmt, metric.unit).replace("/100", "sur 100")
    return f"{metric.label} ({unit})" if unit and unit != metric.label.lower() else metric.label


def _value(metric: metrics.Metric, value: float | None) -> str:
    if value is None:
        return ""
    if metric.fmt == "duration":
        return _hms(value)
    if metric.fmt == "pace":
        return _pace(value)
    if metric.fmt == "clock":
        return metrics.fmt_clock(value)
    return _number(value, {"int": 0, "dec1": 1}.get(metric.fmt, 2))


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (int, float)):
        return _number(value)
    text = str(value).replace("\r\n", "\n")
    # le nom d'une séance ou un message qui commence comme une formule : Excel l'exécuterait (« -7 », lui, est un nombre)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t") and not re.fullmatch(r"-\d+(,\d+)?", text) else text


def _table(head: list[str], rows: Iterable[Iterable[Any]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(head)
    writer.writerows([_cell(v) for v in row] for row in rows)
    return ("\ufeff" + out.getvalue()).encode()


def _text(lines: Iterable[str]) -> bytes:
    return ("\ufeff" + "\r\n".join(lines) + "\r\n").encode()


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=1).encode()


class _Names:
    """Des noms de fichiers qu'aucun ordinateur ne refuse, jamais deux fois le même."""

    def __init__(self) -> None:
        self.used: set[str] = set()

    def __call__(self, name: str, ext: str) -> str:
        from .parcours.mes_parcours import file_name

        stem = file_name(name, ext).removesuffix(f".{ext}")
        out, n = f"{stem}.{ext}", 2
        while out.lower() in self.used:
            out, n = f"{stem} ({n}).{ext}", n + 1
        self.used.add(out.lower())
        return out


# ------------------------------------------------------------------ son espace
def _activities(conn: sqlite3.Connection) -> Iterator[File]:
    rows = conn.execute("SELECT a.*, r.rpe, r.note AS mot FROM activities a LEFT JOIN ressentis r ON r.activity_id = a.id "
                        "ORDER BY a.start_local").fetchall()
    if not rows:
        return
    found = [m for m in metrics.CATALOG.values() if m.kind == "activity" and m.key != "act.count"]
    values = [[analysis._activity_value(m.key, [row]) for m in found] for row in rows]
    kept = [i for i in range(len(found)) if any(line[i] for line in values)]
    extras = [analysis._extra(row) for row in rows]
    names = {row["id"]: row["name"] or metrics.SPORTS.get(row["sport"], "Séance") for row in rows}
    yield "Séances.csv", _table(
        ["Date", "Heure", "Sport", "Nom", *(_head(found[i]) for i in kept), "Avantage principal", "Lieu", "Montre", "Description",
         "Ressenti (1 à 10)", "Mon mot"],
        ([row["date"], row["start_local"][11:16], metrics.SPORTS.get(row["sport"], row["sport"]), row["name"],
          *(_value(found[i], line[i]) for i in kept), analysis.te_benefit_text(extra.get("te_label")), extra.get("lieu"),
          extra.get("appareil") if str(extra.get("appareil") or "").lower() != "unknown" else None, row["description"], row["rpe"], row["mot"]]
         for row, line, extra in zip(rows, values, extras, strict=True)))
    laps = conn.execute("SELECT l.*, a.date FROM laps l JOIN activities a ON a.id = l.activity_id ORDER BY a.start_local, l.idx").fetchall()
    if laps:
        yield "Tours.csv", _table(
            ["Date", "Séance", "Tour", "Durée (h:mm:ss)", "Distance (km)", "Allure (h:mm:ss au km)", "FC moyenne (bpm)", "FC max (bpm)",
             "Cadence", "Puissance (W)", "Dénivelé positif (m)", "Dénivelé négatif (m)"],
            ([lap["date"], names[lap["activity_id"]], lap["idx"] + 1, _hms(lap["duration_s"] or 0), (lap["distance_m"] or 0) / 1000,
              _pace(lap["avg_speed"]), *(None if lap[k] is None else round(lap[k]) for k in
                                         ("avg_hr", "max_hr", "avg_cadence", "avg_power", "elev_gain_m", "elev_loss_m"))] for lap in laps))
    done = conn.execute("SELECT e.*, a.date FROM exercises e JOIN activities a ON a.id = e.activity_id ORDER BY a.start_local, e.idx").fetchall()
    if done:
        yield "Renfo.csv", _table(
            ["Date", "Séance", "Exercice", "Séries", "Répétitions", "Temps d'effort (h:mm:ss)", "Charge max (kg)", "Tonnage (kg)"],
            ([e["date"], names[e["activity_id"]], renfo.exercise_name(e["category"], e["name"]), e["sets"], e["reps"],
              _hms(e["duration_s"] or 0), e["max_kg"], e["volume_kg"]] for e in done))
    sets = conn.execute("SELECT s.*, a.date FROM exercise_sets s JOIN activities a ON a.id = s.activity_id ORDER BY a.start_local, s.idx").fetchall()
    if sets:
        yield "Renfo série par série.csv", _table(
            ["Date", "Séance", "Série", "Exercice", "Côté ou précision", "Répétitions", "Durée (h:mm:ss)", "Charge (kg)", "Récupération (h:mm:ss)"],
            ([s["date"], names[s["activity_id"]], s["idx"] + 1, renfo.exercise_name(s["category"], s["name"]), s["detail"], s["reps"] or None,
              _hms(s["duration_s"]), s["kg"] or None, _hms(s["rest_s"])] for s in sets))


def _daily(conn: sqlite3.Connection) -> Iterator[File]:
    days: dict[str, dict[str, float]] = defaultdict(dict)
    # une mesure venue de deux sources le même jour : celle de Garmin (rangée en dernier) l'emporte
    for row in conn.execute("SELECT date, metric, value FROM daily ORDER BY date, source = 'garmin'"):
        days[row["date"]][row["metric"]] = row["value"]
    known = set().union(*days.values()) if days else set()
    order = [m for m in metrics.CATALOG.values() if m.key in known] + \
            [metrics.Metric(key, key, "", "num", "") for key in sorted(known - set(metrics.CATALOG))]
    for name, chosen in (("Sommeil et récupération.csv", [m for m in order if m.category in NIGHT]),
                         ("Mesures du jour.csv", [m for m in order if m.category not in NIGHT])):
        rows = [(day, values) for day, values in sorted(days.items()) if any(m.key in values for m in chosen)]
        if rows:
            yield name, _table(["Date", *map(_head, chosen)], ([day, *(_value(m, values.get(m.key)) for m in chosen)] for day, values in rows))


def _routes(conn: sqlite3.Connection) -> Iterator[File]:
    from .parcours import mes_parcours, moteur

    kept, names = mes_parcours.liste(conn), _Names()
    for item in kept:
        full = mes_parcours.get(conn, item["id"])
        yield f"Parcours/{names(item['nom'], 'gpx')}", mes_parcours.gpx(moteur.Trace(full["points"], full["sol"]), item["nom"]).encode()
    if kept:
        yield "Parcours/Mes parcours.csv", _table(
            ["Nom", "Distance (km)", "Dénivelé positif (m)", "Favori", "Note", "Prévu le", "Fois couru", "Dernière fois", "Meilleur temps (h:mm:ss)", "Gardé le"],
            ([p["nom"], p["mesures"].get("distance_m", 0) / 1000, round(p["mesures"].get("dplus") or 0), p["favori"], p["note"], p["date_prevue"],
              (p["passages"] or {}).get("nombre"), (p["passages"] or {}).get("dernier"),
              _hms(p["passages"]["meilleur_s"]) if (p["passages"] or {}).get("meilleur_s") else None, p["cree_le"][:10]] for p in kept))
    places = {
        "zones": [{"nom": r["nom"], "contour": json.loads(r["contour"]), "depart": json.loads(r["depart"] or "null"), "a_eviter": json.loads(r["interdits"])}
                  for r in conn.execute("SELECT * FROM parcours_zones ORDER BY cree_le")],
        "departs": [{k: r[k] for k in ("nom", "lat", "lon")} for r in conn.execute("SELECT * FROM parcours_lieux ORDER BY cree_le")],
        "endroits_a_eviter": [{k: r[k] for k in ("lat", "lon")} for r in conn.execute("SELECT * FROM parcours_evites ORDER BY cree_le")],
        "reglages_gardes": [{"nom": r["nom"], "reglages": json.loads(r["reglages"])} for r in conn.execute("SELECT * FROM parcours_recettes ORDER BY cree_le")],
    }
    if any(places.values()):
        yield "Parcours/Zones et lieux.json", _json(places)


def _space(conn: sqlite3.Connection) -> Iterator[File]:
    yield from _activities(conn)
    yield from _daily(conn)
    events = conn.execute("SELECT * FROM calendar_events ORDER BY date, start_local").fetchall()
    if events:
        yield "Calendrier.csv", _table(
            ["Date", "Heure", "Titre", "Type", "Sport", "Lieu", "Description"],
            ([e["date"], (e["start_local"] or "")[11:16], e["title"], KINDS.get(e["kind"], e["kind"]),
              metrics.SPORTS.get(e["sport"], e["sport"]), e["location"], e["description"]] for e in events))
    yield from _routes(conn)
    made = {"course": atelier.saved(conn), "renfo": renfo_seances.saved(conn)}
    if any(made.values()):
        yield "Séances de l'Atelier.json", _json(made)
    yield "Réglages et vues.json", _json(reglages.export(conn))
    if profile.photo_path().exists():
        yield "Photo de profil.jpg", profile.photo_path()


def _fits(conn: sqlite3.Connection) -> list[tuple[sqlite3.Row, Path]]:
    """Les fichiers de la montre, d'après le dossier : une séance reçue sans son résumé y a déjà le sien."""
    known = {f"coros-{row['source_id']}" if row["source"] == "coros" else row["source_id"]: row
             for row in conn.execute("SELECT source, source_id, date, name FROM activities WHERE source IN ('garmin', 'coros')")}
    return [(known.get(path.stem), path) for path in sorted(config.fit_dir().glob("*.fit"))]


def _heavy(conn: sqlite3.Connection) -> Iterator[File]:
    names, base = _Names(), config.db_path()
    for row, path in _fits(conn):
        yield f"{FIT}/{names(f'''{row['date']} {row['name'] or ''}''' if row else path.stem, 'fit')}", path
    for source, kind in conn.execute("SELECT DISTINCT source, kind FROM raw ORDER BY source, kind").fetchall():
        # lues une à une pendant l'envoi : des années de réponses ne tiennent pas en mémoire
        yield f"{RAW}/{names(f'{source} {kind}', 'jsonl')}", lambda s=source, k=kind: _raw(base, s, k)


def _raw(base: Path, source: str, kind: str) -> Iterator[bytes]:
    conn = db.connect(base, readonly=True)
    try:
        for row in conn.execute("SELECT key, fetched_at, payload FROM raw WHERE source = ? AND kind = ? ORDER BY key", (source, kind)):
            yield (f'{{"cle": {json.dumps(row["key"], ensure_ascii=False)}, "recu_le": "{row["fetched_at"]}", '
                   f'"contenu": {row["payload"]}}}\n').encode()
    finally:
        conn.close()


# ------------------------------------------------------------------ son compte et le club
def _blocks(blocks: list[dict]) -> str:
    """« Échauffement 20 min, VMA 10 × 400 m à 100 % de VMA (récup 1 min) »."""
    def minutes(value: float) -> str:
        return f"{_number(value, 1)} min" if value >= 1 else f"{round(value * 60)} s"

    out = []
    for b in blocks:
        size = minutes(b["duree_min"]) if b.get("duree_min") else (
            f"{_number(b['distance_m'], 0)} m" if (b.get("distance_m") or 0) < 5000 else f"{_number(b['distance_m'] / 1000)} km") \
            if b.get("distance_m") else f"{b['reps']} répétitions" if b.get("reps") else ""
        times = f"{b['repetitions']} × " if (b.get("repetitions") or 1) > 1 else ""
        rest = minutes(b["recup_min"]) if b.get("recup_min") else b.get("recup_texte")
        out.append(" ".join(filter(None, (b.get("nom"), f"{times}{size}", f"à {round(b['pct_vma'])} % de VMA" if b.get("pct_vma") else "",
                                          f"{_number(b['charge_kg'], 1)} kg" if b.get("charge_kg") else "",
                                          f"(récup {rest})" if rest and times else "", f": {b['note']}" if b.get("note") else ""))))
    return ", ".join(out)


def _talks(conn: sqlite3.Connection, account: sqlite3.Row) -> list[tuple]:
    sides = [account] if account["role"] != "solo" else []
    if store.is_double(account):
        sides.append(store.as_student(account))
    names, out = {r["id"]: r["nom"] for r in conn.execute("SELECT id, nom FROM comptes")}, []
    for side in sides:
        group = side["id"] if side["role"] == "coach" else side["coach_id"]
        for thread in club.threads(conn, side):
            out += [(thread["titre"], m["cree_le"], names.get(m["auteur_id"], "Compte supprimé"), m["texte"]) for m in conn.execute(
                "SELECT * FROM messages WHERE coach_id = ? AND fil = ? ORDER BY id", (group, thread["fil"]))]
    return out


def _proposals(conn: sqlite3.Connection, where: str, account_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT p.*, k.nom AS coach, e.nom AS eleve FROM propositions p JOIN comptes k ON k.id = p.coach_id "
                        f"JOIN comptes e ON e.id = p.eleve_id WHERE {where} = ? ORDER BY p.date, p.id", (account_id,)).fetchall()


def _club(conn: sqlite3.Connection, account: sqlite3.Row) -> Iterator[File]:
    from . import enligne_retours

    me = account["id"]
    for where, name, who in (("p.eleve_id", "Séances de mon coach.csv", "coach"), ("p.coach_id", "Coach/Séances proposées.csv", "eleve")):
        rows = [(row, json.loads(row["contenu"])) for row in _proposals(conn, where, me)]
        if rows:
            yield name, _table(["Date", "Coach" if who == "coach" else "Élève", "Titre", "Sport", "Contenu", "Consigne", "Proposée le"],
                               ([row["date"], row[who], row["titre"], metrics.SPORTS.get(row["sport"], row["sport"]), _blocks(content.get("blocs") or []),
                                 content.get("consigne"), row["cree_le"]] for row, content in rows))
    for where, name in (("p.eleve_id = :me", "Plans.json"), ("p.coach_id = :me AND p.eleve_id != :me", "Coach/Plans.json")):
        plans = [{"titre": r["titre"], "pour": r["nom"], "cree_le": r["cree_le"], "reglages": json.loads(r["parametres"]), "plan": json.loads(r["plan"])}
                 for r in conn.execute(f"SELECT p.*, c.nom FROM plans p JOIN comptes c ON c.id = p.eleve_id WHERE {where} ORDER BY p.id", {"me": me})]
        if plans:
            yield name, _json(plans)
    models = [{"titre": m["titre"], "sport": m["sport"], **{k: m[k] for k in ("blocs", "consigne") if m.get(k)}} for m in club.templates(conn, me)]
    if models:
        yield "Coach/Modèles.json", _json(models)
    talks = _talks(conn, account)
    if talks:
        yield "Messages.csv", _table(["Conversation", "Date", "De", "Message"], talks)
    asked = conn.execute("SELECT * FROM retours WHERE compte_id = ? ORDER BY id", (me,)).fetchall()
    if asked:
        yield "Un bug, une idée.csv", _table(
            ["Date", "Sujet", "Titre", "Message", "Réponse", "Répondu le"],
            ([r["cree_le"], enligne_retours.KINDS.get(r["genre"], r["genre"]), r["titre"], r["message"], r["reponse"], r["repondu_le"]] for r in asked))
        for row in asked:
            for path in enligne_retours._files(row):
                if path.exists():
                    yield f"Captures/{path.name}", path


def _identity(conn: sqlite3.Connection, account: sqlite3.Row, linked: dict[str, bool]) -> bytes:
    me, choices = account["id"], notifs.settings(conn, account["id"])
    coach = conn.execute("SELECT nom FROM comptes WHERE id = ?", (account["coach_id"],)).fetchone() if account["coach_id"] else None
    role = "coach, et élève" if store.is_double(account) else {"coach": "coach", "eleve": "élève", "solo": "sans coach"}[account["role"]]
    mail, watch, accord = choices["email"], garmin.status(conn, account), club.get_accord(conn, me)
    parent = conn.execute("SELECT * FROM accords_parentaux WHERE compte_id = ?", (me,)).fetchone()
    shared = ", ".join(text for key, text in SHARED.items() if accord and accord.get(key)) or "rien"
    out = [f"Ton compte Foulée, le {day_text(store.now(), weekday=False, year=True)}", "",
           f"Identifiant : {account['identifiant']}", f"Nom affiché : {account['nom']}",
           f"Compte : {role}{f' {de(coach[0])}' if coach else ''}{', administrateur' if account['admin'] else ''}",
           f"Créé le : {day_text(account['cree_le'], weekday=False, year=True)}",
           f"Dernière connexion : {account['derniere_connexion'] or 'jamais'}",
           f"Adresse e-mail : {mail['adresse'] or 'aucune'}{'' if not mail['adresse'] or mail['verifiee_le'] else ' (pas confirmée)'}"]
    if parent:
        out.append(f"Accord d'un parent : {parent['courriel']}, {'donné le ' + parent['accepte_le'] if parent['accepte_le'] else 'attendu'}")
    if account["role"] == "eleve" or store.is_double(account):
        out.append(f"Ce que tu partages avec ton coach : {shared}")
    out += [f"Montre Garmin : {'reliée le ' + day_text(watch['relie_le'], weekday=False, year=True) if watch['relie'] else 'pas reliée'}",
            *(f"{name} : {'relié' if on else 'pas relié'}" for name, on in linked.items()),
            f"Claude : {'relié' if conn.execute('SELECT 1 FROM claude_jetons WHERE compte_id = ?', (me,)).fetchone() else 'pas relié'}",
            f"Foulée t'écrit par e-mail : {'oui' if mail['actif'] else 'non'}",
            "", "Tes appareils connectés :",
            *(f"- {s['appareil'].removesuffix(' (en ligne)') or 'appareil'}, depuis le {s['cree_le']}, vu le {s['vu_le']}" for s in
              # sans celle de son espace, qui n'est pas un appareil (enligne_compte.link_relay)
              conn.execute("SELECT * FROM sessions WHERE compte_id = ? AND appareil != ? ORDER BY cree_le", (me, SPACE_DEVICE)))]
    if warned := push.devices(conn, me):
        out += ["", "Les appareils que Foulée avertit :", *(f"- {d['appareil']}, depuis le {d['cree_le']}" for d in warned)]
    return _text(out)


def _read_me(account: sqlite3.Row, files: list[File], watch: str | None) -> bytes:
    names = {name for name, _ in files}
    folders = {f"{name.split('/')[0]}/" for name in names if "/" in name}
    lines = [f"- {name.rstrip('/')} : {text}{'' if text.endswith('…') else '.'}" for name, text in ABOUT.items() if name in names | folders]
    return _text([
        f"Les données de {account['nom']} dans Foulée, le {day_text(store.now(), weekday=False, year=True)}", "",
        "Ce fichier contient des données de santé : garde-le pour toi, et efface-le d'un ordinateur partagé.", "",
        *lines, "",
        "Les tableaux (.csv) s'ouvrent d'un double-clic dans Excel, Numbers ou LibreOffice. Une allure y est écrite comme une durée : "
        "0:05:30 veut dire 5 min 30 au kilomètre.",
        *([] if f"{FIT}/" in folders else [f"Les fichiers de ta montre ne sont pas dedans : coche « {FIT} » au moment de télécharger."]),
        "Ne sont jamais dedans : ton mot de passe, tes clés et l'adresse secrète de ton calendrier.",
        *([f"Mesures prises par ta montre : {watch}."] if watch else []),
        *(["Tes parcours s'appuient sur la carte d'OpenStreetMap : © les contributeurs d'OpenStreetMap."] if "Parcours/" in folders else [])])


# ------------------------------------------------------------------ le fichier
def collect(account_id: int, full: bool) -> list[File]:
    """Tout est lu ici, avant le premier octet envoyé : une erreur donne un message, pas un fichier coupé en deux."""
    with espaces.using(account_id), db.session(readonly=True) as conn:
        files = list(_space(conn))
        heavy = list(_heavy(conn)) if full else []
        watch = device(conn) if any(name == "Séances.csv" for name, _ in files) else None
        linked = {"Withings": bool(vault.get_secret("withings")), "Calendrier Garmin": bool(vault.get_secret("calendrier"))}
    with store.session() as conn:
        account = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
        files += [*_club(conn, account), ("Mon compte.txt", _identity(conn, account, linked)), *heavy]
    order = [name.rstrip("/") for name in ABOUT]
    files.sort(key=lambda f: order.index(f[0].split("/")[0]) if f[0].split("/")[0] in order else len(order))
    return [("Lis-moi.txt", _read_me(account, files, watch)), *files]


def summary(account_id: int) -> dict:
    """Ce qu'il va emporter, dit avant de télécharger."""
    with espaces.using(account_id), db.session(readonly=True) as conn:
        def count(sql: str) -> int:
            return conn.execute(sql).fetchone()[0]

        fits = [path.stat().st_size for _, path in _fits(conn)]
        out = {"seances": count("SELECT COUNT(*) FROM activities"), "jours": count("SELECT COUNT(DISTINCT date) FROM daily"),
               "parcours": count("SELECT COUNT(*) FROM parcours"), "fichiers": len(fits),
               "poids": sum(fits) + count("SELECT COALESCE(SUM(LENGTH(payload)), 0) FROM raw")}
    with store.session() as conn:
        account = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
        return {**out, "messages": len(_talks(conn, account))}


class _Pipe(io.RawIOBase):
    """Où le .zip s'écrit : ce qui vient d'y entrer repart aussitôt vers le navigateur."""

    def __init__(self) -> None:
        self.waiting, self.size = [], 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self.waiting.append(bytes(data))
        self.size += len(data)
        return len(data)

    def take(self) -> bytes:
        out, self.waiting, self.size = b"".join(self.waiting), [], 0
        return out


def _pieces(content: Any) -> Iterator[bytes]:
    if isinstance(content, bytes):
        yield content
    elif isinstance(content, Path):
        with open(content, "rb") as file:
            while piece := file.read(CHUNK):
                yield piece
    else:
        yield from content()


def pack(files: list[File], moment: datetime) -> Iterator[bytes]:
    """Le .zip, au fur et à mesure : des années de fichiers de montre passent sans remplir la mémoire ni le disque."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            entry = zipfile.ZipInfo(name, moment.timetuple()[:6])
            entry.compress_type, entry.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            try:
                with archive.open(entry, "w") as out:
                    for piece in _pieces(content):
                        out.write(piece)
                        if pipe.size >= CHUNK:
                            yield pipe.take()
            except FileNotFoundError:       # effacé entre-temps (la montre vient d'être déliée) : le reste continue
                log.warning("Fichier disparu pendant un téléchargement de données")
    yield pipe.take()


def install(app: FastAPI) -> None:
    recent: dict[int, list[float]] = defaultdict(list)
    lock = threading.Lock()

    @app.get("/api/en-ligne/mes-donnees")
    def my_data(request: Request) -> dict:
        return summary(_need(request)["id"])

    @app.get("/api/en-ligne/mes-donnees.zip")
    def my_data_file(request: Request, complet: int = 0) -> StreamingResponse:
        account = _need(request)
        with lock:
            stamps = recent[account["id"]] = [t for t in recent[account["id"]] if t > time.time() - 3600]
            if len(stamps) >= PER_HOUR:
                raise HTTPException(429, "Tu viens de le télécharger plusieurs fois : réessaie dans une heure.")
            stamps.append(time.time())
        moment = store.local_now()
        files = collect(account["id"], bool(complet))
        log.info("%s télécharge ses données (%d fichiers)", account["identifiant"], len(files))
        return StreamingResponse(pack(files, moment), media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="foulee-mes-donnees-{moment.date().isoformat()}.zip"',
            "Cache-Control": "no-store"})
