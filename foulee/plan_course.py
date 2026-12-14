"""Le plan d'entraînement vers un objectif (5 km, 10 km, semi, marathon), semaine par semaine.

Un générateur sans base ni réseau : des paramètres en entrée (l'objectif, la VMA, le volume de départ et le pic, le
nombre de séances, la répartition des intensités, les cycles charge / décharge, l'affûtage, le renfo), des semaines
en sortie, chacune avec ses séances au format des séances proposées par le coach (blocs à % de VMA), prêtes à
envoyer dans le calendrier de l'élève, semaine par semaine.

Les repères suivis :
- des phases : foncier (aérobie, côtes, VMA courte), développement (VMA longue, seuil), spécifique (l'allure de la
  course), puis l'affûtage et la semaine de course ;
- la progression du volume plafonnée (10 % par semaine par défaut) ;
- la surcompensation : 3 semaines de charge puis une semaine allégée (décharge), réglable ;
- l'affûtage (Bosquet et al., 2007, méta-analyse) : 2 semaines en moyenne, volume réduit de 40 à 60 %,
  progressivement, en gardant l'intensité et la fréquence ;
- la répartition des intensités : polarisée (80 % facile, 20 % dur, peu de seuil) ou pyramidale (plus de seuil) ;
  la part facile de chaque semaine est calculée sur le temps, et les fractions réduites si elle passe sous la cible.
"""

from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any

from . import renfo_catalogue

DISTANCES: dict[str, dict[str, Any]] = {
    # clé → nom, km, semaines (mini, conseillé, maxi), affûtage (semaines, réduction %), allure de course (% VMA),
    # sortie longue maxi (km), pic de volume repère pour 4 séances (km / semaine)
    # sortie longue : sa part du volume de la semaine
    "5k": {"nom": "5 km", "km": 5.0, "semaines": (6, 10, 16), "affutage": (1, 35), "allure": 95, "sl_max": 14, "pic": 32,
           "sl_part": 0.3},
    "10k": {"nom": "10 km", "km": 10.0, "semaines": (8, 12, 20), "affutage": (2, 40), "allure": 90, "sl_max": 18,
            "pic": 40, "sl_part": 0.3},
    "semi": {"nom": "Semi-marathon", "km": 21.1, "semaines": (10, 14, 22), "affutage": (2, 45), "allure": 84,
             "sl_max": 22, "pic": 50, "sl_part": 0.32},
    "marathon": {"nom": "Marathon", "km": 42.195, "semaines": (12, 18, 26), "affutage": (3, 50), "allure": 78,
                 "sl_max": 32, "pic": 65, "sl_part": 0.36},
}
METHODS = {
    # clé → nom, part facile visée (% du temps), ce que ça veut dire
    "polarise": ("Polarisé 80/20", 80, "80 % du temps en endurance facile, 20 % dur (VMA, allure de course) ; très "
                 "peu de seuil. Le plus étudié chez les coureurs d'endurance."),
    "pyramidal": ("Pyramidal", 75, "Beaucoup de facile, un peu de seuil, un peu de VMA : le seuil prend la place "
                  "d'une partie de la VMA. Courant en préparation semi et marathon."),
    "seuil": ("Seuil (dominante)", 75, "Le seuil au cœur des séances de qualité (tempos, fractions au seuil), la VMA "
              "en rappel. Pour les coureurs qui aiment les allures soutenues et régulières."),
}
DEFAULT_DAYS = {3: [1, 3, 6], 4: [1, 3, 4, 6], 5: [1, 2, 3, 5, 6], 6: [0, 1, 2, 3, 5, 6], 7: [0, 1, 2, 3, 4, 5, 6]}
DAY_NAMES = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
PHASES = {"foncier": "Foncier", "developpement": "Développement", "specifique": "Spécifique", "affutage": "Affûtage",
          "course": "Semaine de course"}
WEEK_TYPES = {"charge": "Charge", "decharge": "Décharge", "affutage": "Affûtage", "course": "Course"}
EASY = 68     # endurance fondamentale (% VMA)
WARM = 65     # échauffement
CALM = 60     # retour au calme, récupérations trottées
HARD = 75     # au-delà : une allure qui compte comme « dur » dans la répartition (allure marathon, seuil compris)
RENFO_DURATIONS = (15, 20, 30, 45)
SMALL_WEEK = 25  # km : en dessous, des échauffements plus courts (une semaine de 15 km ne loge pas 30 min d'échauffement)
EASY_MAX = {"5k": 60, "10k": 70, "semi": 80, "marathon": 90}  # un footing en endurance : pas plus long (minutes)
RENFO_GEAR = {"poids": [], "elastique": ["elastique", "mini_bande"], "maison": ["elastique", "mini_bande", "halteres",
                                                                                 "kettlebell", "box"]}
RENFO_FOCUS = ("coureur", "arriere", "pieds", "gainage", "bas")


class PlanError(ValueError):
    """Des paramètres de plan impossibles, expliqués en français."""


# ------------------------------------------------------------------ les paramètres
def distance_key(km: float | None) -> str | None:
    """La distance type la plus proche d'un objectif (15 km → 10 km, 30 km → semi) ; None au-delà de 60 km."""
    if not km or km > 60:
        return None
    return min(DISTANCES, key=lambda k: abs(DISTANCES[k]["km"] - km))


def parse_time(text: Any) -> int | None:
    """« 45:00 », « 1:45:00 », « 3h30 », « 3 h 30 » → secondes ; None si illisible."""
    if not text:
        return None
    raw = str(text).strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})h(\d{1,2})?(?:m(?:in)?)?(?:(\d{1,2})s?)?", raw)
    if m:
        return int(m[1]) * 3600 + int(m[2] or 0) * 60 + int(m[3] or 0)
    parts = raw.split(":")
    if 2 <= len(parts) <= 3 and all(p.isdigit() for p in parts):
        nums = [int(p) for p in parts]
        return nums[0] * 60 + nums[1] if len(nums) == 2 else nums[0] * 3600 + nums[1] * 60 + nums[2]
    return None


def _num(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(v) else min(hi, max(lo, v))


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def defaults(distance: str, sessions: int = 4, start_km: float | None = None) -> dict:
    """Les valeurs conseillées d'une distance, pour pré-remplir le formulaire."""
    d = DISTANCES[distance]
    peak = round(d["pic"] * (sessions / 4) ** 0.7)
    if start_km:
        peak = max(peak, round(start_km * 1.15))
    return {"semaines_conseillees": d["semaines"][1], "affutage_semaines": d["affutage"][0],
            "affutage_reduction": d["affutage"][1], "volume_pic_km": peak, "allure_pct": d["allure"]}


def clean(params: Any, today: date | None = None) -> dict:
    """Contrôle et complète les paramètres d'un plan ; PlanError en français s'ils ne tiennent pas."""
    if not isinstance(params, dict):
        raise PlanError("Paramètres du plan illisibles.")
    today = today or date.today()
    distance = params.get("distance") if params.get("distance") in DISTANCES else None
    if not distance:
        raise PlanError("Choisis la distance de l'objectif : 5 km, 10 km, semi-marathon ou marathon.")
    d = DISTANCES[distance]
    race = _day(params.get("date_course"))
    if not race:
        raise PlanError("Indique la date de la course.")
    start = _day(params.get("debut")) or today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    start -= timedelta(days=start.weekday())  # toujours un lundi
    race_monday = race - timedelta(days=race.weekday())
    weeks = (race_monday - start).days // 7 + 1
    if race <= start:
        raise PlanError("La course doit tomber après le début du plan.")
    if weeks < 3:
        raise PlanError("Il faut au moins 3 semaines entre le début du plan et la course.")
    if weeks > 30:
        raise PlanError("Un plan de plus de 30 semaines : commence-le plus tard (une préparation dure 6 à 26 "
                        "semaines selon la distance).")
    vma = _num(params.get("vma_kmh"), 8, 25, 0)
    if not vma:
        raise PlanError("Indique la VMA de l'élève (km/h) : les allures en dépendent.")
    sessions = int(_num(params.get("seances"), 3, 7, 4))
    days = sorted({int(x) for x in params.get("jours") or [] if str(x).isdigit() and 0 <= int(x) <= 6})
    if len(days) != sessions:
        days = DEFAULT_DAYS[sessions]
    long_day = int(_num(params.get("jour_sortie_longue"), 0, 6, 6))
    if long_day not in days:
        long_day = days[-1]
    method = params.get("methode") if params.get("methode") in METHODS else "polarise"
    goal_time = parse_time(params.get("temps_cible"))
    pace_pct = None
    if goal_time:
        pace_pct = round(d["km"] / (goal_time / 3600) / vma * 100, 1)
        if not 55 <= pace_pct <= 110:
            raise PlanError(f"Le temps visé ({params.get('temps_cible')}) demande {pace_pct:.0f} % de la VMA : "
                            "vérifie la VMA ou le temps.")
    hint = defaults(distance, sessions, _num(params.get("volume_depart_km"), 0, 250, 0) or None)
    start_km = _num(params.get("volume_depart_km"), 5, 250, max(10.0, hint["volume_pic_km"] * 0.6))
    peak_km = _num(params.get("volume_pic_km"), 5, 300, hint["volume_pic_km"])
    renfo = params.get("renfo") if isinstance(params.get("renfo"), dict) else {}
    taper_weeks = int(_num(params.get("affutage_semaines"), 0, 4, d["affutage"][0]))
    out = {
        "distance": distance, "date_course": race.isoformat(), "debut": start.isoformat(), "semaines": weeks,
        "vma_kmh": vma, "temps_cible": params.get("temps_cible") if goal_time else None,
        "allure_pct": pace_pct or float(_num(params.get("allure_pct"), 55, 110, d["allure"])),
        "methode": method, "part_facile": int(_num(params.get("part_facile"), 60, 95, METHODS[method][1])),
        "seances": sessions, "jours": days, "jour_sortie_longue": long_day,
        "volume_depart_km": round(start_km, 1), "volume_pic_km": round(max(peak_km, start_km), 1),
        "progression_max": int(_num(params.get("progression_max"), 3, 20, 10)),
        "semaines_charge": int(_num(params.get("semaines_charge"), 0, 5, 3)),
        "decharge_reduction": int(_num(params.get("decharge_reduction"), 10, 50, 30)),
        "affutage_semaines": min(taper_weeks, weeks - 1),
        "affutage_reduction": int(_num(params.get("affutage_reduction"), 10, 70, d["affutage"][1])),
        "cotes": bool(params.get("cotes", True)),
        # les séances glissées à la main vers un autre jour de leur semaine (gardées quand on recalcule)
        "deplacements": [{"semaine": int(m["semaine"]), "de": int(m["de"]), "vers": int(m["vers"]),
                          "type": str(m.get("type") or "")[:20]}
                         for m in (params.get("deplacements") or [])[:300]
                         if isinstance(m, dict) and all(str(m.get(k, "")).isdigit() for k in ("semaine", "de", "vers"))
                         and 0 <= int(m["de"]) <= 6 and 0 <= int(m["vers"]) <= 6 and m["de"] != m["vers"]],
        "renfo": {"inclus": bool(renfo.get("inclus")), "seances": int(_num(renfo.get("seances"), 1, 3, 1)),
                  "mode": renfo.get("mode") if renfo.get("mode") in ("seances", "rappel") else "seances",
                  "duree_min": min(RENFO_DURATIONS, key=lambda x: abs(x - _num(renfo.get("duree_min"), 10, 60, 20))),
                  "materiel": renfo.get("materiel") if renfo.get("materiel") in RENFO_GEAR else "poids",
                  "niveau": renfo.get("niveau") if renfo.get("niveau") in ("debutant", "intermediaire", "confirme")
                  else "intermediaire"},
    }
    return out


# ------------------------------------------------------------------ les allures
def km_at(minutes: float, pct: float, vma: float) -> float:
    return minutes / 60 * vma * pct / 100


def min_for(km: float, pct: float, vma: float) -> float:
    return km / (vma * pct / 100) * 60


def pace_text(pct: float, vma: float) -> str:
    sec = round(3600 / (vma * pct / 100))
    return f"{sec // 60}:{sec % 60:02d} /km"


# ------------------------------------------------------------------ les semaines
def _shape(p: dict) -> tuple[list[dict], float]:
    """Le squelette : pour chaque semaine, la phase, le type (charge, décharge, affûtage, course) et le volume ; et la
    progression appliquée d'une semaine de charge à l'autre (sous le plafond si le pic est proche)."""
    n, taper = p["semaines"], p["affutage_semaines"]
    build = n - max(taper, 1)  # la semaine de course est toujours à part
    taper_weeks = max(taper, 1)
    base = max(1, round(build * 0.35)) if build >= 3 else build
    dev = max(1, round(build * 0.35)) if build >= 3 else 0
    cycle = p["semaines_charge"]
    kinds = []
    for j in range(build):
        deload = cycle > 0 and (j + 1) % (cycle + 1) == 0 and j < build - 1
        kinds.append("decharge" if deload else "charge")
    charge_idx = [j for j, k in enumerate(kinds) if k == "charge"]
    v0, peak, cap = p["volume_depart_km"], p["volume_pic_km"], p["progression_max"] / 100
    steps = max(len(charge_idx) - 1, 1)
    rate = min(cap, (peak / v0) ** (1 / steps) - 1) if peak > v0 else 0.0
    volumes: list[float] = []
    level = v0
    first = True
    for j in range(build):
        if kinds[j] == "charge":
            if not first:
                level = min(peak, level * (1 + rate))
            first = False
            volumes.append(level)
        else:
            volumes.append(level * (1 - p["decharge_reduction"] / 100))
    top = max([volumes[j] for j in charge_idx], default=v0)
    out = []
    for j in range(build):
        phase = "foncier" if j < base else "developpement" if j < base + dev else "specifique"
        out.append({"phase": phase, "type": kinds[j], "volume_km": volumes[j]})
    for k in range(1, taper_weeks + 1):
        last = k == taper_weeks
        cut = p["affutage_reduction"] / 100 * (k / taper_weeks if taper else 1)
        out.append({"phase": "course" if last else "affutage", "type": "course" if last else "affutage",
                    "volume_km": top * (1 - cut)})
    return out, rate


def _block(nom: str, genre: str, *, minutes: float | None = None, meters: float | None = None, pct: float,
           reps: int = 1, rest: float | None = None, rest_text: str | None = None, note: str | None = None) -> dict:
    b: dict[str, Any] = {"nom": nom, "genre": genre, "repetitions": reps, "pct_vma": round(pct)}
    if minutes is not None:
        b["duree_min"] = round(minutes, 2) if minutes < 1 else round(minutes)
    if meters is not None:
        b["distance_m"] = int(meters)
    if rest:
        b["recup_min"] = rest
        b["recup_texte"] = rest_text or "trot"
    if note:
        b["note"] = note
    return b


def _minutes(blocks: list[dict], vma: float, hard_at: float = HARD) -> tuple[float, float, float]:
    """(minutes faciles, minutes dures, km) d'une séance. hard_at : le % de VMA d'où l'on compte « dur »."""
    easy = hard = km = 0.0
    for b in blocks:
        reps = b.get("repetitions", 1)
        pct = b.get("pct_vma") or EASY
        mins = b.get("duree_min") or (min_for(b["distance_m"] / 1000, pct, vma) if b.get("distance_m") else 0)
        effort = mins * reps
        rest = (b.get("recup_min") or 0) * max(reps - 1, 0)
        if pct >= hard_at:
            hard += effort
        else:
            easy += effort
        easy += rest
        km += km_at(effort, pct, vma) + km_at(rest, CALM, vma)
    return easy, hard, km


def _quality(kind: str, p: dict, scale: float, small: bool = False) -> tuple[str, list[dict], str]:
    """Une séance de qualité : (titre, blocs, consigne). scale : la part du volume (0,5 en décharge … 1 au pic) ;
    small : une petite semaine (échauffement de 15 min, retour au calme de 5)."""
    vma, race = p["vma_kmh"], p["allure_pct"]
    d = p["distance"]
    n = lambda lo, hi: max(lo, round(lo + (hi - lo) * scale))  # noqa: E731
    warm = _block("Échauffement", "echauffement", minutes=15 if small else 20, pct=WARM)
    calm = _block("Retour au calme", "calme", minutes=5 if small else 10, pct=CALM)
    if kind == "cotes":
        reps = n(6, 12)
        return (f"Côtes {reps} × 45 s", [warm, _block("Côtes", "corps", minutes=0.75, pct=100, reps=reps, rest=1.5,
                                                         rest_text="retour en trottinant", note="En côte, foulée "
                                                         "dynamique, buste droit"), calm],
                "La force du coureur : montée tonique, descente en récupération.")
    if kind == "vma_courte":
        reps = n(8, 16)
        return (f"VMA courte {reps} × 30/30", [warm, _block("30/30", "corps", minutes=0.5, pct=105, reps=reps,
                                                               rest=0.5), calm],
                "30 s vite, 30 s trottiné : relâché, régulier du premier au dernier.")
    if kind == "vma_longue":
        reps = n(4, 7)
        return (f"VMA longue {reps} × 3 min", [warm, _block("3 min", "corps", minutes=3, pct=95, reps=reps, rest=2),
                                                  calm], "Allure tenue jusqu'au bout : le dernier comme le premier.")
    if kind == "seuil":
        reps = n(2, 4)
        length = 8 if scale < 0.5 else 10
        return (f"Seuil {reps} × {length} min", [warm, _block("Seuil", "corps", minutes=length, pct=87, reps=reps,
                                                                 rest=2), calm],
                "Au seuil : soutenu mais contrôlé, on pourrait dire quelques mots.")
    if kind == "tempo":
        mins = n(15, 30)
        return (f"Tempo {mins} min", [warm, _block("Tempo", "corps", minutes=mins, pct=82), calm],
                "Une allure soutenue et régulière, sans s'asphyxier.")
    # allure de course
    if d == "5k":
        reps, meters, rest = n(4, 6), 1000, 2
    elif d == "10k":
        reps, meters, rest = n(3, 5), 2000, 2
    elif d == "semi":
        reps, meters, rest = n(2, 4), 3000, 2
    else:
        reps, meters, rest = n(2, 3), 5000, 3
    if kind == "rappel":
        reps = max(2, reps - 2)
        meters = min(meters, 1000 if d in ("5k", "10k") else 2000)
    title = f"{'Rappel ' if kind == 'rappel' else ''}Allure {DISTANCES[d]['nom']} {reps} × {meters // 1000 if meters >= 1000 else meters} {'km' if meters >= 1000 else 'm'}"
    return (title, [warm, _block(f"Allure {DISTANCES[d]['nom']}", "corps", meters=meters, pct=race, reps=reps, rest=rest),
                    calm], f"À l'allure visée ({pace_text(race, vma)}) : ni plus vite, ni moins vite.")


def _quality_kinds(p: dict, phase: str, wtype: str, count: int) -> list[str]:
    """Les séances de qualité de la semaine, selon la phase et la répartition des intensités."""
    method, d = p["methode"], p["distance"]
    short = d in ("5k", "10k")
    if wtype == "course":
        return ["rappel"][:count]
    if phase == "foncier":
        first = "cotes" if p["cotes"] else "vma_courte"
        second = "seuil" if method == "seuil" else "tempo" if method == "pyramidal" else "vma_courte"
        kinds = [first, second]
    elif phase == "developpement":
        if method == "polarise":
            kinds = ["vma_longue", "vma_courte" if short else "allure"]
        elif method == "seuil":
            kinds = ["seuil", "vma_longue"]
        else:
            kinds = ["vma_longue", "seuil"]
    else:  # spécifique, affûtage
        if method == "polarise":
            kinds = ["allure", "vma_longue" if short else "vma_courte"]
        else:
            kinds = ["allure", "seuil" if not short else "vma_longue"]
    if wtype == "decharge":
        return kinds[:1][:count]
    return kinds[:count]


def _place(days: list[int], long_day: int, quality: int) -> tuple[list[int], list[int]]:
    """Les jours de qualité : le plus loin possible de la sortie longue et entre eux (48 h au moins si on peut)."""
    others = [x for x in days if x != long_day]
    chosen: list[int] = []
    for _ in range(min(quality, len(others))):
        def gap(x: int) -> int:
            taken = [long_day, *chosen]
            return min(min(abs(x - t), 7 - abs(x - t)) for t in taken)
        best = max((x for x in others if x not in chosen), key=lambda x: (gap(x), -x))
        chosen.append(best)
    return sorted(chosen), [x for x in others if x not in chosen]


def _renfo_session(p: dict, week: int, minutes: int) -> tuple[dict, str]:
    r = p["renfo"]
    settings = {"renfo": {"materiel": RENFO_GEAR[r["materiel"]], "niveau": r["niveau"]}}
    focus = RENFO_FOCUS[week % len(RENFO_FOCUS)]
    got = renfo_catalogue.suggest(focus, minutes, settings, seed=week * 7 + minutes)
    for e in got["exercices"]:  # le dessin de chaque exercice (vignette, animation) et ses muscles en couleur
        entry = renfo_catalogue.by_key(e.get("garmin")) or renfo_catalogue.by_name(e["nom"]) or {}
        e["anim"] = renfo_catalogue.anim_of(e.get("garmin"), e["nom"])
        e["muscles"] = entry.get("muscles") or {}
    return {"exercices": got["exercices"], "echauffement": True, "etirements": True, "circuit": None,
            "consigne": got["consigne"]}, got["titre"]


def generate(params: Any, today: date | None = None) -> dict:
    """Le plan complet : les paramètres retenus, les semaines (phase, type, volume, séances), un résumé et les
    avertissements (pic trop haut pour le temps disponible, plan trop court…)."""
    p = clean(params, today)
    vma, d = p["vma_kmh"], DISTANCES[p["distance"]]
    start = date.fromisoformat(p["debut"])
    race = date.fromisoformat(p["date_course"])
    warnings = []
    lo, _, hi = d["semaines"]
    if p["semaines"] < lo:
        warnings.append(f"{p['semaines']} semaines pour un {d['nom'].lower()} : c'est court (au moins {lo} "
                        "conseillées). Le plan va à l'essentiel.")
    if p["volume_pic_km"] > p["volume_depart_km"] * 2.2:
        warnings.append("Le pic visé dépasse deux fois le volume de départ : progression prudente, il ne sera "
                        "peut-être pas atteint.")
    shape, rate = _shape(p)
    # l'allure de course compte comme « pas facile » même sous 75 % de VMA (allure marathon d'un coureur à l'aise) :
    # dans le modèle à 3 zones, elle est au-dessus du premier seuil
    hard_at = min(HARD, math.floor(p["allure_pct"]))  # les blocs gardent un % arrondi
    weeks = []
    targets: list[float] = []
    too_much = False
    for i, w in enumerate(shape):
        monday = start + timedelta(weeks=i)
        wtype, phase = w["type"], w["phase"]
        target = w["volume_km"]
        days = list(p["jours"])
        if wtype == "course":
            days = [x for x in days if monday + timedelta(days=x) < race - timedelta(days=1)]
        quality_n = 1 if p["seances"] <= 3 else 2
        kinds = _quality_kinds(p, phase, wtype, quality_n)
        long_day = p["jour_sortie_longue"] if wtype != "course" and p["jour_sortie_longue"] in days else None
        q_days, easy_days = _place(days, long_day if long_day is not None else -9, len(kinds))
        q_days = q_days[:len(kinds)]
        scale = min(1.0, max(0.3, target / max(p["volume_pic_km"], 1)))
        if wtype == "decharge":
            scale *= 0.7
        load = scale  # la charge de la semaine, avant que les fractions ne s'adaptent
        # la sortie longue garde sa part (et reste la plus longue de la semaine), chaque footing ses 25 à 30 min :
        # les séances de qualité s'adaptent
        long_share = min(d["sl_max"], target * d["sl_part"]) if long_day is not None else 0.0
        # la sortie longue spécifique (semi, marathon) : une part à l'allure visée, qui grandit avec la charge
        spec = (long_day is not None and phase == "specifique" and p["distance"] in ("semi", "marathon")
                and wtype == "charge")
        # la répartition visée : on retire des fractions tant que la part facile est sous la cible, ou tant que
        # la qualité ne laisse pas la place à la sortie longue et aux footings
        while True:
            sessions = []
            for day_i, kind in zip(q_days, kinds):
                title, blocks, tip = _quality(kind, p, scale, target < SMALL_WEEK)
                sessions.append({"jour": day_i, "type": "qualite", "titre": title, "blocs": blocks, "consigne": tip})
            per = [_minutes(s["blocs"], vma, hard_at) for s in sessions]
            q_easy, q_hard, q_km = (sum(x[k] for x in per) for k in range(3))
            q_max = max((x[2] for x in per), default=0.0)
            rest_km = max(0.0, target - q_km - (d["km"] if wtype == "course" else 0))
            total = q_easy + q_hard + min_for(rest_km, EASY, vma)
            spec_hard = min_for(long_share, EASY, vma) * min(0.25, 0.1 + 0.15 * load) if spec else 0.0
            share_ok = scale <= 0 or q_hard + spec_hard <= total * (1 - p["part_facile"] / 100)
            need = (max(long_share, q_max + 0.5) if long_day is not None else 0.0) + 4.5 * len(easy_days)
            room_ok = scale <= 0 or wtype == "course" or rest_km >= need
            if share_ok and room_ok:
                break
            # par paliers, puis les séances les plus courtes de leur type (le nombre de répétitions minimum)
            scale = 0.0 if scale <= 0.31 else max(0.3, scale * 0.8)
        long_km = 0.0
        if long_day is not None:
            # la plus longue de la semaine (au moins la séance de qualité la plus longue), une part du volume
            # (plafonnée), jamais plus courte qu'un footing
            long_km = min(d["sl_max"], max(6.0, long_share, q_max + 0.5, rest_km / (len(easy_days) + 1) * 1.3))
            if wtype in ("decharge", "affutage"):
                long_km = min(long_km, d["sl_max"] * 0.75)
            long_km = min(long_km, max(6.0, rest_km - 4 * len(easy_days)))
        easy_each = (rest_km - long_km) / len(easy_days) if easy_days else 0.0
        easy_each = max(easy_each, 4.0) if easy_days else 0.0  # 25 à 30 min au moins : sinon, autant se reposer
        cap = km_at(EASY_MAX[p["distance"]], EASY, vma)  # un footing reste un footing
        if easy_each > cap or (not easy_days and rest_km - long_km > 1):
            easy_each = min(easy_each, cap)
            too_much = True
        if wtype == "course":
            easy_each = min(easy_each, 8.0)  # la semaine de course : des footings courts, frais pour le jour J
        if long_day is not None:
            long_min = min_for(long_km, EASY, vma)
            if spec:
                part = min(0.25, 0.1 + 0.15 * load)  # une part de la sortie à l'allure visée, qui grandit
                spec_min = round(long_min * part / 2 / 5) * 5 or 10
                blocks = [_block("Endurance", "echauffement", minutes=round((long_min - 2 * spec_min) * 0.6), pct=EASY),
                          _block(f"Allure {d['nom']}", "corps", minutes=spec_min, pct=p["allure_pct"], reps=2, rest=3,
                                 rest_text="endurance"),
                          _block("Endurance", "calme", minutes=round((long_min - 2 * spec_min) * 0.4), pct=EASY)]
                title, tip = f"Sortie longue {long_km:.0f} km avec allure {d['nom']}", "Les blocs à l'allure visée, le reste tranquille."
            else:
                blocks = [_block("Sortie longue", "corps", minutes=round(long_min), pct=EASY)]
                title, tip = f"Sortie longue {long_km:.0f} km", "En aisance respiratoire tout du long."
            sessions.append({"jour": long_day, "type": "sortie_longue", "titre": title, "blocs": blocks, "consigne": tip})
        for day_i in easy_days:
            mins = round(min_for(easy_each, EASY, vma))
            strides = phase != "foncier" and wtype == "charge" and day_i == (easy_days[-1] if easy_days else -1)
            blocks = [_block("Endurance fondamentale", "corps", minutes=mins, pct=EASY)]
            if strides:
                blocks.append(_block("Lignes droites", "corps", minutes=0.33, pct=100, reps=5, rest=1,
                                     rest_text="marche"))
            sessions.append({"jour": day_i, "type": "endurance", "titre": f"Footing {mins} min" +
                             (" + lignes droites" if strides else ""), "blocs": blocks,
                             "consigne": "En endurance fondamentale : on peut parler en courant."})
        if wtype == "course":
            sessions.append({"jour": race.weekday(), "type": "course", "titre": f"Objectif : {d['nom']}",
                             "blocs": [], "consigne": f"Le jour J. Allure visée : {pace_text(p['allure_pct'], vma)}."})
        # le renfo
        r = p["renfo"]
        if r["inclus"] and wtype != "course":
            count = 1 if wtype in ("decharge", "affutage") else r["seances"]
            minutes = r["duree_min"] if wtype == "charge" else min(r["duree_min"], 20)
            # sur un jour facile de préférence (ou sans course) ; jamais la veille d'une qualité si on peut
            free = [x for x in range(7) if x not in p["jours"]]
            spots = [x for x in easy_days if (x + 1) % 7 not in q_days] + [x for x in free if (x + 1) % 7 not in q_days] \
                + easy_days + free + q_days
            seen: list[int] = []
            for x in spots:
                if x not in seen:
                    seen.append(x)
            for k, day_i in enumerate(seen[:count]):
                if r["mode"] == "seances":
                    content, title = _renfo_session(p, i * 3 + k, minutes)
                    sessions.append({"jour": day_i, "type": "renfo", "sport": "renfo", "titre": title,
                                     "renfo": content, "consigne": content["consigne"], "blocs": []})
                else:
                    sessions.append({"jour": day_i, "type": "renfo", "sport": "renfo",
                                     "titre": f"Renfo ≈ {minutes} min (à composer)", "blocs": [
                                         _block("Renfo", "corps", minutes=minutes, pct=40,
                                                note="Compose ta séance dans l'Atelier → Renfo")],
                                     "consigne": "À composer toi-même dans l'Atelier (Renfo du coureur, gainage…)."})
        # les déplacements faits à la main (jamais la course, jamais après elle)
        for m in p["deplacements"]:
            if m["semaine"] != i + 1:
                continue
            if wtype == "course" and m["vers"] >= race.weekday():
                continue
            moved = next((s for s in sessions if s["jour"] == m["de"] and s["type"] != "course"
                          and (not m["type"] or s["type"] == m["type"])), None)
            if moved:
                moved["jour"] = m["vers"]
        # les chiffres de la semaine
        easy_min = hard_min = km = 0.0
        for s in sessions:
            s["date"] = (monday + timedelta(days=s["jour"])).isoformat()
            s["jour_nom"] = DAY_NAMES[s["jour"]]
            s.setdefault("sport", "course")
            if s["sport"] == "course" and s["type"] != "course":
                e, h, k_ = _minutes(s["blocs"], vma, hard_at)
                s["km"], s["duree_min"] = round(k_, 1), round(e + h)
                easy_min, hard_min, km = easy_min + e, hard_min + h, km + k_
            elif s["type"] == "course":
                s["km"] = d["km"]
                km += d["km"]
            else:
                s["duree_min"] = r["duree_min"] if wtype == "charge" else min(r["duree_min"], 20)
            for b in s.get("blocs") or []:
                if b.get("pct_vma") and b["pct_vma"] >= 50:
                    b["allure"] = pace_text(b["pct_vma"], vma)
        sessions.sort(key=lambda s: (s["jour"], 0 if s["sport"] == "course" else 1))
        total = easy_min + hard_min
        targets.append(target)
        weeks.append({"num": i + 1, "lundi": monday.isoformat(), "phase": phase, "phase_nom": PHASES[phase],
                      "type": wtype, "type_nom": WEEK_TYPES[wtype], "volume_km": round(km, 1),
                      "duree_min": round(total), "part_facile": round(easy_min / total * 100) if total else None,
                      "seances": sessions})
    if too_much:
        warnings.append(f"{p['volume_pic_km']:.0f} km par semaine en {p['seances']} séances : les footings seraient trop "
                        "longs. Ils sont plafonnés, et le volume réel est plus bas : ajoute une séance ou baisse le pic.")
    # le plancher : les séances les plus courtes font plus que le volume visé (petit volume, beaucoup de séances)
    over = [w for w, t in zip(weeks, targets) if w["type"] != "course" and w["volume_km"] > t * 1.2 and w["volume_km"] - t > 3]
    if over:
        floor = min(w["volume_km"] for w in weeks if w["type"] != "course")
        warnings.append(f"Avec {p['seances']} séances, une semaine ne descend pas sous ≈ {floor:.0f} km (les séances les plus "
                        f"courtes) : {len(over)} semaine{'s' if len(over) > 1 else ''} sur {len(weeks)} restent au-dessus du "
                        "volume visé, et la décharge comme l'affûtage y changent peu. "
                        + ("Monte le volume." if p["seances"] <= 3 else "Monte le volume, ou enlève une séance."))
    peak = max(w["volume_km"] for w in weeks)
    charge = [w["volume_km"] for w in weeks if w["type"] == "charge"]
    deload = next((w for w in weeks if w["type"] == "decharge"), None)
    before = next((w for w in reversed(weeks[:deload["num"] - 1]) if w["type"] == "charge"), None) if deload else None
    race_week = weeks[-1]
    effects = {
        # ce que chaque curseur change vraiment dans ce plan (affiché sous le curseur)
        "progression_pct": round(rate * 100, 1),
        "progression_plafonnee": rate >= p["progression_max"] / 100 - 1e-9 and rate > 0,
        "decharge_km": deload["volume_km"] if deload else None,
        "avant_decharge_km": before["volume_km"] if before else None,
        "course_semaine_km": round(race_week["volume_km"] - (d["km"] if race_week["type"] == "course" else 0), 1),
        "pic_reel_km": round(max(charge, default=peak), 1),
    }
    return {"parametres": p, "semaines": weeks, "distance_nom": d["nom"],
            "methode_nom": METHODS[p["methode"]][0], "methode_texte": METHODS[p["methode"]][2],
            "resume": {"semaines": len(weeks), "pic_km": peak, "total_km": round(sum(w["volume_km"] for w in weeks)),
                       "allure": pace_text(p["allure_pct"], vma), "allure_pct": p["allure_pct"],
                       "part_facile": round(sum((w["part_facile"] or 0) * w["duree_min"] for w in weeks)
                                            / max(1, sum(w["duree_min"] for w in weeks))), **effects},
            "avertissements": warnings}
