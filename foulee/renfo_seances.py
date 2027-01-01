"""Mes séances de renfo : composées dans Foulée (par exemple avec les exercices conseillés pour rééquilibrer),
gardées dans la base du profil, et envoyées sur la montre (par le relais du club, s'il est relié) ou en
fichier .fit.

Une séance, telle que l'interface l'envoie et la garde :
    {"id": "…", "titre": "…", "consigne": "…", "echauffement": True, "etirements": True,
     "exercices": [{"nom": "Pont fessier", "series": 3, "reps": "15", "recup_s": 45}, …],
     "circuits": [{"tours": 4, "repos_s": 60, "cote_s": 10}, …], "cote_s": 10}
« cote_s » : le temps de se replacer entre la jambe gauche et la droite, bloc par bloc ; celui de la séance, pour les exercices hors bloc.
Un « bloc » à l'écran est un circuit : les exercices qui portent son numéro (« circuit » : 0, 1…) s'enchaînent, une série
chacun, et le tour recommence ; puis vient le bloc suivant. Un exercice sans numéro se fait en séries, comme d'habitude.
« reps » se lit comme le dosage de la bibliothèque : « 15 », « 10 par jambe », « 8 à 12 », ou une durée « 30 s » (read_reps).
Sur la montre, chaque série est une étape « jusqu'à la touche Lap » qui dit l'exercice et ses répétitions, puis la
récup ; une série en secondes est chronométrée. « 10 par jambe » : deux étapes de 10, une par côté. « recup_libre » : la récup dure elle aussi jusqu'à la touche Lap.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from datetime import date
from typing import Any

from . import db, renfo, renfo_catalogue

META_KEY = "renfo_mes_seances"
MAX_SESSIONS = 40
MAX_EXERCISES = 20
WARMUP = {"genre": "echauffement", "nom": "Échauffement", "repetitions": 1, "duree_min": 5.0,
          "note": "mobilité des hanches, montées de genoux, gainage léger"}
STRETCH = {"genre": "calme", "nom": "Étirements", "repetitions": 1, "duree_min": 5.0, "note": "doux, sans forcer"}


class SessionError(ValueError):
    pass


def _text(value: Any, size: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:size]


def parse_dosage(dosage: str) -> tuple[int, str]:
    """« 3 × 10 par jambe » → (3, « 10 par jambe ») ; sans « × » : 3 séries."""
    match = re.match(r"\s*(\d+)\s*[×x]\s*(.+)$", dosage or "")
    if not match:
        return 3, _text(dosage, 40)
    return int(match.group(1)), _text(match.group(2), 40)


REPS = re.compile(r"\s*([1-9]\d{0,2})(?:\s*(?:à|a|-|–|/)\s*([1-9]\d{0,2}))?"
                  r"\s*(secondes?|sec|s|''|\"|minutes?|min|mn|'|répétitions?|repetitions?|r[ée]ps?\.?|fois|x)?"
                  r"\s*(?:(?:par|/|pour|sur|à|de)?\s*(?:chaque|la|le)?\s*(côtés?|cotés?|cotes?|jambes?|bras|pieds?|mains?))?"
                  r"\s*([,;(].*)?$", re.I)


def read_reps(reps: str) -> dict | None:
    """Ce que dit « 15 par jambe », même mal écrit (« 15 jambe », « 30s par coté », « 8-12 », « 1 min ») : le nombre (``bas``, et
    ``haut`` pour une fourchette), en secondes ou non, le côté, et ce qui suit (« , tenir 3 s »). Pas de nombre : None.
    La même lecture que ``lire`` à l'écran (renfo-reps.js)."""
    match = REPS.match(reps or "")
    if not match:
        return None
    first, second, word, side, rest = match.group(1), match.group(2), match.group(3) or "", (match.group(4) or "").lower(), match.group(5)
    in_minutes = word != "''" and re.match(r"min|mn|'", word, re.I) is not None
    values = sorted({int(x) * (60 if in_minutes else 1) for x in (first, second) if x})
    return {"bas": values[0], "haut": values[1] if len(values) > 1 else None,
            "secondes": in_minutes or re.match(r"s|'|\"", word, re.I) is not None,
            "cote": None if not side else "côté" if side[0] == "c" else "bras" if side == "bras" else side.rstrip("s"),
            "reste": (rest or "").strip()}


def write_reps(reps: str) -> str:
    """Le même, écrit toujours de la même façon : « 15 par jambe ». C'est ce texte que tout le reste relit."""
    read = read_reps(reps)
    if read is None:
        return reps
    text = f"{read['bas']}" + (f" à {read['haut']}" if read["haut"] else "") + (" s" if read["secondes"] else "")
    text += f" par {read['cote']}" if read["cote"] else ""
    return (text + (" " if read["reste"].startswith("(") else "") + read["reste"])[:40]


def _reps_note(reps: str) -> str:
    if not reps:
        return ""
    if re.match(r"^\d+(\s*à\s*\d+)?$", reps):
        return f"{reps} répétitions"
    return reps


def clean(raw: Any) -> dict:
    """Une séance lisible et bornée (titre, exercices…) ; l'identifiant est créé au besoin."""
    if not isinstance(raw, dict):
        raise SessionError("Séance illisible.")
    title = _text(raw.get("titre"), 80)
    if not title:
        raise SessionError("Donne un nom à ta séance (par exemple « Renfo arrière »).")
    exercises = []
    for item in (raw.get("exercices") or [])[:MAX_EXERCISES]:
        if not isinstance(item, dict) or not _text(item.get("nom"), 60):
            continue
        try:
            sets = max(1, min(10, int(item.get("series") or 1)))
        except (TypeError, ValueError):
            sets = 1
        try:
            rest = max(0, min(600, int(float(item.get("recup_s") or 0))))
        except (TypeError, ValueError):
            rest = 0
        exercise = {"nom": _text(item.get("nom"), 60), "series": sets, "reps": write_reps(_text(item.get("reps"), 40)),
                    "recup_s": rest, "circuit": item.get("circuit")}  # le numéro de son bloc : _circuits le vérifie
        # l'exercice de la base de Garmin (catalogue de l'Atelier) : la montre l'affiche, et ses muscles sont connus
        if item.get("garmin") and renfo_catalogue.garmin_key_ok(item["garmin"]):
            exercise["garmin"] = str(item["garmin"])
        load = _load(item.get("charge_kg"))
        if item.get("recup_libre") is True:
            exercise["recup_libre"] = True  # la récup dure jusqu'à la touche Lap (recup_s : gardé si on y revient)
        if load:
            exercise["charge_kg"] = load  # la charge (par haltère, ou la barre chargée), pour la montre et la progression
        exercises.append(exercise)
    if not exercises:
        raise SessionError("Ajoute au moins un exercice à ta séance.")
    circuits = _circuits(raw, exercises)
    ident = str(raw.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,24}", ident):
        ident = secrets.token_urlsafe(8)
    return {"id": ident, "titre": title, "consigne": _text(raw.get("consigne"), 500),
            "echauffement": bool(raw.get("echauffement", True)), "etirements": bool(raw.get("etirements", True)),
            "exercices": exercises, "circuits": circuits, "cote_s": _side_change(raw),
            # visible depuis mes autres comptes Foulée ouverts dans ce navigateur (en ligne)
            **({"partage": True} if raw.get("partage") is True else {})}


def _load(value: Any) -> float | None:
    """Une charge en kg, au demi-kilo : « 12,5 » → 12.5 ; rien, zéro ou illisible → None."""
    try:
        kg = float(str(value).replace(",", ".")) if value not in (None, "") else 0.0
    except ValueError:
        return None
    return round(min(kg, 500.0) * 2) / 2 if kg > 0 else None


def _circuits(raw: dict, exercises: list[dict]) -> list[dict]:
    """Les blocs de la séance, renumérotés dans l'ordre de leurs exercices ; un bloc sans exercice disparaît. Avant les blocs, une
    séance avait un seul « circuit », de tous ses exercices : gardée ainsi, elle se lit toujours."""
    given = raw.get("circuits")
    known = [_circuit(c) for c in given] if isinstance(given, list) else []
    alone = _circuit(raw.get("circuit")) if not isinstance(given, list) else None
    out: list[dict] = []
    before = None
    for e in exercises:
        number = e.pop("circuit", None)
        found = alone or (known[number] if isinstance(number, int) and 0 <= number < len(known) else None)
        number = (0 if alone else number) if found else None
        if found and number != before:
            out.append(dict(found))
        if found:
            e["circuit"] = len(out) - 1
        before = number
    return out


def as_done(session: Any) -> dict:
    """La séance avec, pour chaque exercice, les séries qu'on fera vraiment : dans un bloc, une par tour. Pour les bilans, qui
    lisent une séance en cours de composition, telle quelle."""
    session = dict(session) if isinstance(session, dict) else {}
    items = session.get("exercices")
    items = [dict(e) for e in items if isinstance(e, dict)] if isinstance(items, list) else []
    try:
        circuits = _circuits(session, items)
    except SessionError:
        circuits = []
    for e in items:
        e["reps"] = write_reps(_text(e.get("reps"), 40))
        if circuits and "circuit" in e:
            e["series"] = circuits[e["circuit"]]["tours"]
    return {**{k: v for k, v in session.items() if k != "circuit"}, "exercices": items, "circuits": circuits}


def _side_change(value: dict) -> int:
    """Le temps pour changer de côté, en secondes ; pas dit (séance d'avant ce réglage) : 10, l'autre jambe ne se place pas d'un coup."""
    given = value.get("cote_s")
    try:
        return renfo_catalogue.SIDE_S if given is None else max(0, min(120, int(float(given))))
    except (TypeError, ValueError):
        return renfo_catalogue.SIDE_S


def _circuit(value: Any) -> dict | None:
    """Les tours d'un bloc (2 à 10), le repos après chacun, et le temps pour changer de côté."""
    if not isinstance(value, dict) or not value.get("tours"):
        return None
    try:
        rounds = max(2, min(10, int(value.get("tours"))))
        rest = max(0, min(600, int(float(value.get("repos_s") or 0))))
    except (TypeError, ValueError):
        raise SessionError("Bloc : un nombre de tours (2 à 10) et un repos après chaque tour, en secondes.") from None
    return {"tours": rounds, "repos_s": rest, "cote_s": _side_change(value)}


def to_item(session: dict, day: str | None = None) -> dict:
    """La séance au format des séances proposées (titre, sport, blocs, consigne) : pour la montre ou le .fit."""
    session = clean(session)
    blocks = [dict(WARMUP)] if session["echauffement"] else []
    for e in session["exercices"]:
        block: dict[str, Any] = {"genre": "corps", "nom": e["nom"], "repetitions": e["series"]}
        if "circuit" in e:
            # chaque exercice d'un bloc ne fait qu'une série par tour : c'est le tour qui se répète
            loop = session["circuits"][e["circuit"]]
            block.update({"repetitions": 1, "boucle": {"no": e["circuit"], "tours": loop["tours"],
                                                       "repos_min": round(loop["repos_s"] / 60, 2)}})
        known = renfo_catalogue.by_name(e["nom"]) or {}
        # un exercice que Garmin ne connaît pas : le rattachement d'aujourd'hui, même si la séance a été gardée avec un autre
        key = known["cle"] if known.get("cle_partagee") else e.get("garmin") or known.get("cle")
        if key:
            block["garmin"] = key  # sur la montre (fichier .fit) : l'exercice de Garmin, son nom et son animation
        # « par côté » : la montre fait une étape par côté, chacune avec son compte
        read = read_reps(e["reps"]) or {}
        if read.get("cote"):
            block["cote"] = read["cote"]
            if change := (session["circuits"][e["circuit"]] if "circuit" in e else session)["cote_s"]:
                block["cote_s"] = change
        if read.get("secondes"):
            block["duree_min"] = round(read["bas"] / 60, 2)
        else:
            block["libre"] = True  # jusqu'à la touche Lap : la série finie, on appuie
            if read and not read["haut"] and block.get("garmin"):
                block["reps"] = read["bas"]  # la montre compte les répétitions (fichier .fit)
            note = _reps_note(e["reps"])
            if note:
                block["note"] = note
        if e.get("charge_kg"):
            block["charge_kg"] = e["charge_kg"]
            block["note"] = " · ".join(x for x in (block.get("note"), f"{e['charge_kg']:g} kg".replace(".", ",")) if x)
        if e.get("recup_libre"):
            block["recup_libre"] = True
        elif e["recup_s"]:
            block["recup_min"] = round(e["recup_s"] / 60, 2)  # dans un bloc : la transition vers l'exercice suivant
        blocks.append(block)
    if session["etirements"]:
        blocks.append(dict(STRETCH))
    return {"titre": session["titre"], "sport": "renfo", "blocs": blocks, "consigne": session["consigne"] or None,
            "date": day or date.today().isoformat()}


# ------------------------------------------------------------------ bibliothèque et séances gardées
def library() -> list[dict]:
    """Les exercices conseillés, famille par famille (ceux de « exercices pour rééquilibrer »)."""
    out = []
    for family, exercises in renfo.EXERCISE_LIBRARY.items():
        name, chain = renfo.CHAIN_FAMILIES[family][0], renfo.CHAIN_FAMILIES[family][1]
        out.append({"famille": family, "nom": name, "chaine": chain,
                    "exercices": [{"nom": n, "materiel": m, "dosage": d, "consigne": c,
                                   "series": parse_dosage(d)[0], "reps": parse_dosage(d)[1]}
                                  for n, m, d, c in exercises]})
    return out


def saved(conn: sqlite3.Connection) -> list[dict]:
    try:
        items = json.loads(db.get_meta(conn, META_KEY) or "[]")
    except ValueError:
        return []
    out = []
    for item in items if isinstance(items, list) else []:
        try:
            out.append(clean(item))
        except SessionError:
            continue
    return out


def save(conn: sqlite3.Connection, sessions: Any) -> list[dict]:
    if not isinstance(sessions, list):
        raise SessionError("Liste de séances illisible.")
    if len(sessions) > MAX_SESSIONS:
        raise SessionError(f"{MAX_SESSIONS} séances au plus : supprime celles qui ne servent plus.")
    cleaned = [clean(s) for s in sessions]
    db.set_meta(conn, META_KEY, json.dumps(cleaned, ensure_ascii=False))
    return cleaned


# ------------------------------------------------------------------ séances toutes faites (l'Atelier)
# Des points de départ, à reprendre, modifier et enregistrer sous un autre nom. Les noms sont ceux des exercices
# conseillés (bibliothèque) : chacun se range du bon côté de l'équilibre avant / arrière. « 3 » séries est adapté
# au niveau des réglages (2 pour un débutant, 4 pour un confirmé). La durée se calcule (templates) : écrite à la main,
# elle ne comptait ni l'échauffement, ni les étirements, ni le niveau.
def _ex(nom: str, reps: str, series: int = 3, recup_s: int = 45) -> dict:
    return {"nom": nom, "series": series, "reps": reps, "recup_s": recup_s}


TEMPLATES: list[dict] = [
    {"id": "tpl-express", "titre": "Renfo coureur express", "etirements": False,
     "pour": "Deux fois par semaine, après un footing ou à la maison : l'essentiel du coureur en une vingtaine de minutes.",
     "consigne": "Enchaîne sans traîner : la qualité d'exécution d'abord.",
     "exercices": [_ex("Pont fessier", "15", 2), _ex("Squat", "12", 2),
                   _ex("Élévations des mollets sur une jambe", "15 par jambe", 2), _ex("Bird dog", "10 par côté", 2),
                   _ex("Planche", "30 s", 2, recup_s=30)]},
    {"id": "tpl-arriere", "titre": "Chaîne postérieure",
     "pour": "Fessiers, ischios, dos et mollets : ce qui manque le plus souvent aux coureurs.",
     "consigne": "Dos plat sur les mouvements de hanche ; descentes lentes.",
     "exercices": [_ex("Pont fessier sur une jambe", "10 par jambe"), _ex("Soulevé de terre roumain", "10"),
                   _ex("Rowing inversé", "10"), _ex("Superman", "10, tenir 3 s"),
                   _ex("Élévations des mollets genoux fléchis", "15")]},
    {"id": "tpl-gainage", "titre": "Gainage du coureur",
     "pour": "Le bassin tenu à chaque foulée, et le dos qui ne s'affaisse pas en fin de course.",
     "consigne": "Respire pendant les maintiens ; arrête la série si le dos se creuse.",
     "exercices": [_ex("Planche", "45 s", recup_s=30), _ex("Dead bug", "10 par côté"), _ex("Bird dog", "10 par côté"),
                   _ex("Planche latérale", "30 s par côté", recup_s=30), _ex("Planche inversée", "30 s", recup_s=30)]},
    {"id": "tpl-pieds", "titre": "Pieds, chevilles et mollets",
     "pour": "Tendon d'Achille, voûte plantaire et tibias : la prévention des blessures de fond.",
     "consigne": "Pieds nus si possible ; descentes en 3 secondes.",
     "exercices": [_ex("Élévations des mollets sur une jambe", "15 par jambe"),
                   _ex("Élévations des mollets genoux fléchis", "15"), _ex("Élévations des orteils", "20"),
                   _ex("Équilibre sur une jambe", "30 s par jambe", recup_s=30), _ex("Fente arrière", "10 par jambe")]},
    {"id": "tpl-trail", "titre": "Trail : cuisses et descentes",
     "pour": "Quadriceps et fessiers pour encaisser les descentes et relancer en montée.",
     "consigne": "Genoux dans l'axe des pieds ; contrôle la descente de chaque répétition.",
     "exercices": [_ex("Squat", "15"), _ex("Fente arrière", "10 par jambe"), _ex("Step-up", "10 par jambe"),
                   _ex("Squat bulgare", "8 par jambe"), _ex("Chaise contre le mur", "45 s", recup_s=30),
                   _ex("Pont fessier", "15")]},
    {"id": "tpl-haut", "titre": "Haut du corps et posture",
     "pour": "Le haut du dos et les épaules qui tiennent la posture quand la fatigue arrive.",
     "consigne": "Serre les omoplates sur les tirages ; corps gainé sur les pompes.",
     "exercices": [_ex("Rowing inversé", "12"), _ex("Pompes", "10"), _ex("Tirage horizontal à l'élastique", "15"),
                   _ex("Oiseau", "12"), _ex("Planche", "30 s", recup_s=30)]},
    {"id": "tpl-halteres", "titre": "Avec haltères",
     "pour": "À la salle ou à la maison avec deux haltères : force de base pour courir plus solide.",
     "consigne": "Charge qui laisse 2 répétitions en réserve à la fin de chaque série.",
     "exercices": [_ex("Soulevé de terre roumain", "10", recup_s=60), _ex("Squat", "12 (goblet)", recup_s=60),
                   _ex("Rowing haltère un bras", "10 par bras"), _ex("Développé militaire", "10"),
                   _ex("Hip thrust", "10", recup_s=60), _ex("Planche", "45 s", recup_s=30)]},
]


def templates(settings: dict | None = None) -> list[dict]:
    """Les séances toutes faites, au niveau et au matériel des réglages (séries ; exercices sans le matériel)."""
    conf = renfo.settings_of(settings)
    series = renfo.LEVELS[conf["niveau"]][1]
    out = []
    for t in TEMPLATES:
        exercises = [{**e, "series": series if e["series"] == 3 else e["series"]} for e in t["exercices"]]
        missing = [e["nom"] for e in exercises if not renfo.has_gear(e["nom"], conf["materiel"])]
        session = {**t, "exercices": exercises, "materiel_manquant": missing, "echauffement": conf["echauffement"],
                   "etirements": conf["etirements"] and t.get("etirements", True)}
        out.append({**session, "duree_min": renfo_catalogue.minutes_of(session)})
    return out


def planned_effort(exercise: dict, family: str | None) -> float:
    """Le poids d'une série prévue (renfo.effort), d'après ses répétitions ou sa durée, et sa charge. Une fourchette : son milieu.
    « 10 par jambe » : chaque jambe en fait 10, comme dans un squat à deux jambes."""
    read = read_reps(str(exercise.get("reps") or ""))
    count = (read["bas"] + (read["haut"] or read["bas"])) / 2 if read else None
    if read is None and (number := re.match(r"\s*(\d+)", str(exercise.get("reps") or ""))):
        count = int(number.group(1))                 # « 1000 » : trop long pour read_reps, mais ça se compte
    try:
        kg = float(exercise.get("charge_kg") or 0)
    except (TypeError, ValueError):
        kg = 0.0
    return renfo.effort(None if read and read["secondes"] else count, count if read and read["secondes"] else None, kg, family)


def composed_balance(session: Any, settings: dict | None = None) -> dict:
    """L'équilibre avant / arrière et les muscles d'une séance composée (les noms tels qu'écrits)."""
    rows = []
    for e in as_done(session)["exercices"]:
        name = _text(e.get("nom"), 60)
        if not name:
            continue
        try:
            sets = max(1, min(10, int(e.get("series") or 1)))
        except (TypeError, ValueError):
            sets = 1
        # l'exercice du catalogue (par sa clé Garmin, ou par son nom) : ses muscles et sa famille exacts ;
        # sinon, ce que le nom écrit laisse deviner
        entry = renfo_catalogue.entry_of(e.get("garmin"), name)
        if entry and entry["categorie"] and not entry["conseille"]:
            row = {"category": entry["categorie"], "name": entry["cle"].split("/", 1)[1], "sets": sets}
        else:
            row = {"category": "texte", "name": name, "sets": sets}
        row["muscles"] = entry["muscles"] if entry else renfo.text_muscles(name)
        row["effort"] = planned_effort(e, renfo.chain_family(row["category"], row["name"]))
        rows.append(row)
    target = renfo.target_of(settings)
    muscles: dict[str, float] = {}
    for r in rows:
        for muscle, weight in r["muscles"].items():
            muscles[muscle] = muscles.get(muscle, 0.0) + renfo.worth(r) * weight
    return {"equilibre": renfo.balance(rows, target), "cible": target,
            "muscles": [{"cle": m, "nom": renfo.MUSCLE_LABELS[m], "series": round(muscles[m], 1)}
                        for m, _ in renfo.MUSCLES if muscles.get(m)],
            "series": sum(r["sets"] for r in rows)}


def done_sessions(conn: sqlite3.Connection, limit: int = 12) -> list[dict]:
    """Les dernières séances de renfo faites (avec leurs exercices), à reprendre comme point de départ."""
    rows = conn.execute(
        "SELECT a.id, a.date, a.name, a.duration_s FROM activities a WHERE a.sport IN ('renfo', 'cardio') AND EXISTS "
        "(SELECT 1 FROM exercises e WHERE e.activity_id = a.id AND (e.category NOT IN ('unknown', 'warm_up') OR e.name = 'ankle_dorsiflexion_with_band')) "
        "ORDER BY a.start_local DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        exercises = []
        for e in conn.execute("SELECT * FROM exercises WHERE activity_id = ? ORDER BY idx", (r["id"],)):
            e = dict(e)
            if not renfo.counts(e) or renfo.chain_family(e["category"], e["name"]) is None \
                    and e["category"] in renfo.LIGHT:
                continue
            info = renfo.describe(e)
            detail = info["detail"]
            if detail.get("mode") == "temps":
                reps = f"{detail['par_serie_s']} s"
            elif detail.get("par_serie"):
                reps = str(detail["par_serie"])
            else:
                reps = ""
            exercise = {"nom": info["nom"][:60], "series": max(1, min(10, int(e["sets"] or 1))),
                        "reps": reps[:40], "recup_s": 45}
            if info["charge_max_kg"]:
                exercise["charge_kg"] = _load(info["charge_max_kg"])  # la charge a sa colonne dans l'Atelier
            # l'exercice de la base de Garmin (sans « weighted_ » : la charge dit déjà qu'il est lesté)
            name = (e["name"] or "").removeprefix("weighted_")
            for key in (f"{e['category']}/{e['name']}", f"{e['category']}/{name}"):
                if e["name"] and renfo_catalogue.garmin_key_ok(key):
                    exercise["garmin"] = key
                    # le nom du catalogue, celui de l'Atelier : la séance reprise retrouve la vignette de chaque
                    # exercice, son ▷ et le bouton « Remplacer »
                    entry = renfo_catalogue.by_key(key)
                    if entry:
                        exercise["nom"] = entry["nom"][:60]
                    break
            exercises.append(exercise)
        if exercises:
            out.append({"id": r["id"], "date": r["date"], "nom": r["name"] or "Séance de renfo",
                        "duree_s": r["duration_s"], "exercices": exercises[:MAX_EXERCISES]})
    return out
