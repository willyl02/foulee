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
  la part facile de chaque semaine est calculée sur le temps, et les fractions réduites si elle passe sous la cible ;
- au choix : des côtes (au foncier, ou tout le plan), les fractions sur piste (à la distance, avec le temps de chaque
  répétition) ou sur route (au temps), des titres explicites ou techniques (« 20' + gammes + 3 LD / 5 × 1000 r2' / 10' ») ;
- la récupération après la course (« reverse taper ») : quelques jours sans courir, puis des footings qui remontent
  peu à peu, sans qualité (repère courant : un jour facile par mile couru, soit 3 semaines après un marathon).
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
          "recuperation": "Récupération",
          "course": "Semaine de course"}
# ce que vise chaque bloc (affiché quand on clique une phase du graphique)
PHASE_GOALS = {
    "foncier": "Construire la base : de l'endurance, de la force (côtes ou fartlek) et de la vitesse courte, sans "
               "chercher encore l'allure de course.",
    "developpement": "Développer la puissance aérobie : la VMA longue (3 puis 4 min) et la vitesse ou le seuil ; le "
                     "volume monte.",
    "specifique": "Courir à l'allure de l'objectif : des fractions à l'allure de course qui s'allongent, et (semi, "
                  "marathon) des blocs à l'allure dans la sortie longue.",
    "affutage": "Arriver frais : le volume baisse, l'intensité reste (allure de course, VMA courte).",
    "course": "La semaine de la course : un rappel d'allure, des footings courts, rien la veille.",
    "recuperation": "Récupérer : quelques jours sans courir, puis des footings qui remontent, sans fractions.",
}
NATURES = {"cotes": "Côtes", "cotes_longues": "Côtes longues", "fartlek": "Fartlek", "vma_courte": "VMA courte",
           "vma_longue": "VMA longue", "seuil": "Seuil", "tempo": "Tempo", "allure": "Allure de course",
           "rappel": "Rappel d'allure"}
WEEK_TYPES = {"charge": "Charge", "decharge": "Décharge", "affutage": "Affûtage", "course": "Course",
              "recup": "Récupération"}
EASY = 68     # endurance fondamentale (% VMA)
WARM = 65     # échauffement
CALM = 60     # retour au calme, récupérations trottées
HARD = 75     # au-delà : une allure qui compte comme « dur » dans la répartition (allure marathon, seuil compris)
RENFO_DURATIONS = (15, 20, 30, 45)
SMALL_WEEK = 25  # km : en dessous, des échauffements plus courts (une semaine de 15 km ne loge pas 30 min d'échauffement)
EASY_MAX = {"5k": 60, "10k": 70, "semi": 80, "marathon": 90}
# la durée conseillée du bloc spécifique (semaines), par distance : assez pour s'installer à l'allure de course, pas
# au point d'émousser la fraîcheur
SPEC_WEEKS = {"5k": (3, 5), "10k": (3, 5), "semi": (4, 6), "marathon": (5, 8)}
# les courses secondaires (avant le jour J) : comment on les court
RACE_MODES = {"fond": "à fond", "seance": "comme une séance", "tranquille": "tranquille"}
RACE_BEFORE = ("rien", "jours", "semaine")
SHORT_NAME = {"5k": "5 km", "10k": "10 km", "semi": "semi", "marathon": "marathon"}
HILLS = ("non", "foncier", "souvent")  # pas de côte · des côtes au foncier · aussi en développement et spécifique
# la récupération après la course : jours sans courir, puis le volume de chaque semaine (part du pic de charge)
RECOVERY = {"5k": {"repos": 2, "volumes": (0.6,)}, "10k": {"repos": 3, "volumes": (0.55,)},
            "semi": {"repos": 4, "volumes": (0.4, 0.65)}, "marathon": {"repos": 6, "volumes": (0.25, 0.45, 0.65)}}  # un footing en endurance : pas plus long (minutes)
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
        # les anciens plans gardent un booléen : vrai = des côtes au foncier
        "cotes": (params.get("cotes") if params.get("cotes") in HILLS
                  else "non" if params.get("cotes") is False else "foncier"),
        "lieu": "piste" if params.get("lieu") == "piste" else "route",
        "gammes": params.get("gammes") is not False,
        "titres": "technique" if params.get("titres") == "technique" else "explicite",
        "recup_apres": bool(params.get("recup_apres")),
        # les courses secondaires intégrées au plan (avant le jour J)
        "courses": [c for c in _clean_races(params.get("courses"), race) if c["date"] >= start.isoformat()],
        # la durée des blocs choisie à la main (semaines) ; le spécifique prend le reste
        "foncier_semaines": int(params["foncier_semaines"]) if str(params.get("foncier_semaines", "")).isdigit() else None,
        "developpement_semaines": (int(params["developpement_semaines"])
                                   if str(params.get("developpement_semaines", "")).isdigit() else None),
        # quand le volume visé est trop petit pour toutes les séances : en retirer (le volume compte) ou les garder
        "priorite": "seances" if params.get("priorite") == "seances" else "volume",
        # les volumes réglés à la main, semaine par semaine (clé : le lundi de la semaine)
        "volumes": {k: round(_num(v, 3, 300, 0), 1) for k, v in list((params.get("volumes") or {}).items())[:60]
                    if isinstance(params.get("volumes"), dict) and _day(k) and _num(v, 3, 300, 0)},
        # les séances glissées à la main vers un autre jour de leur semaine (gardées quand on recalcule)
        "deplacements": [{"semaine": int(m["semaine"]), "de": int(m["de"]), "vers": int(m["vers"]),
                          "type": str(m.get("type") or "")[:20]}
                         for m in (params.get("deplacements") or [])[:300]
                         if isinstance(m, dict) and all(str(m.get(k, "")).isdigit() for k in ("semaine", "de", "vers"))
                         and 0 <= int(m["de"]) <= 6 and 0 <= int(m["vers"]) <= 6 and m["de"] != m["vers"]],
        "renfo": {"inclus": bool(renfo.get("inclus")), "seances": int(_num(renfo.get("seances"), 1, 3, 1)),
                  # les jours choisis pour le renfo (autant que de séances au plus) ; sans jour, Foulée choisit
                  "jours": sorted({int(x) for x in renfo.get("jours") or [] if str(x).isdigit() and 0 <= int(x) <= 6})
                  [:int(_num(renfo.get("seances"), 1, 3, 1))],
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
def dur_text(minutes: float) -> str:
    """Une durée à la façon des coachs : 45'' · 1'30 · 25' · 1h05."""
    sec = int(round(minutes * 60))
    if sec < 60:
        return f"{sec}''"
    m, sec = divmod(sec, 60)
    if m >= 60:
        return f"{m // 60}h{m % 60:02d}"
    return f"{m}'{sec:02d}" if sec else f"{m}'"


def dist_text(meters: int) -> str:
    """800 m · 2 km · 2,5 km."""
    if meters < 1000:
        return f"{meters} m"
    km = meters / 1000
    return f"{km:g} km".replace(".", ",")


def rep_time(meters: float, pct: float, vma: float) -> float:
    """Le temps d'une répétition (secondes)."""
    return meters / 1000 / (vma * pct / 100) * 3600


def _track(minutes: float, pct: float, vma: float, choices: tuple[int, ...]) -> int:
    """Sur piste : la distance usuelle la plus proche de ce que l'on courrait en `minutes` à `pct` % de VMA."""
    meters = minutes / 60 * vma * pct / 100 * 1000
    return min(choices, key=lambda c: abs(c - meters))


def race_pct(km: float) -> float:
    """Le % de VMA que l'on tient à fond sur une distance (repères du plan : 5 km 95, 10 km 90, semi 84,
    marathon 78 ; au-delà, de moins en moins)."""
    points = [(1.5, 105), (5, 95), (10, 90), (21.1, 84), (42.2, 78), (100, 62)]
    if km <= points[0][0]:
        return points[0][1]
    for (a, pa), (b, pb) in zip(points, points[1:]):
        if km <= b:
            return pa + (pb - pa) * (km - a) / (b - a)
    return points[-1][1]


def race_defaults(km: float, mode: str) -> tuple[str, int]:
    """(allègement avant, jours de récupération après) conseillés : à fond, 3 jours légers (la semaine dès le semi)
    et un jour facile par mile couru ; comme une séance, 2 jours faciles ; tranquille, 1."""
    if mode == "fond":
        return ("semaine" if km >= 15 else "jours"), max(2, min(21, round(km / 1.6)))
    return "rien", (2 if mode == "seance" else 1)


def _clean_races(raw: Any, race: date) -> list[dict]:
    """Les courses secondaires : avant le jour J (6 au plus), chacune avec sa façon de la courir, l'allègement avant
    et les jours de récupération après (les conseils de race_defaults si rien n'est dit)."""
    out = []
    for c in raw if isinstance(raw, list) else []:
        if not isinstance(c, dict):
            continue
        when = _day(c.get("date"))
        km = _num(c.get("distance_km"), 0.5, 250, 0)
        if not when or not km or when >= race - timedelta(days=6):
            continue
        mode = c.get("mode") if c.get("mode") in RACE_MODES else "seance"
        before, after = race_defaults(km, mode)
        out.append({"nom": str(c.get("nom") or "Course")[:60].strip() or "Course", "date": when.isoformat(),
                    "distance_km": round(km, 1), "d_plus_m": int(_num(c.get("d_plus_m"), 0, 20000, 0)) or None,
                    "mode": mode, "avant": c.get("avant") if c.get("avant") in RACE_BEFORE else before,
                    "recup_jours": int(_num(c.get("recup_jours"), 0, 21, after))
                    if str(c.get("recup_jours", "")).strip() != "" else after})
    return sorted(out, key=lambda c: c["date"])[:6]


def _race_calendar(p: dict) -> tuple[dict, dict]:
    """Les jours de course secondaire, et les jours calmes autour (avant : allègement ; après : récupération)."""
    on: dict[date, dict] = {}
    calm: dict[date, tuple[str, dict]] = {}
    for c in p["courses"]:
        when = date.fromisoformat(c["date"])
        on[when] = c
        # avant : les 3 jours, ou toute la semaine depuis le lundi ; sans allègement, la veille si on la court à fond
        before = (3 if c["avant"] == "jours" else max(1, when.weekday()) if c["avant"] == "semaine"
                  else 1 if c["mode"] == "fond" else 0)
        for k in range(1, before + 1):
            calm.setdefault(when - timedelta(days=k), ("avant", c))
        for k in range(1, c["recup_jours"] + 1):
            calm[when + timedelta(days=k)] = ("apres", c)
    return on, calm


def _apply_races(sessions: list[dict], monday: date, on: dict, calm: dict, p: dict) -> None:
    """Une semaine avec ou autour d'une course secondaire : la course remplace une séance (la sortie longue si on la
    court tranquille, une séance de qualité sinon), et les jours calmes autour n'ont ni fractions ni sortie longue,
    seulement des footings courts."""
    vma, techn = p["vma_kmh"], p["titres"] == "technique"
    here = [c for d0, c in on.items() if monday <= d0 <= monday + timedelta(days=6)]

    def easy(s: dict, mins: int, side: str, c: dict) -> None:
        # un titre court (le nom de la course est dans la consigne)
        s.update(type="endurance", titre=(f"{dur_text(mins)} EF" if techn else f"Footing {mins} min")
                 + (" (avant la course)" if side == "avant" else " (récup)"),
                 blocs=[_block("Endurance fondamentale", "corps", minutes=mins, pct=EASY)],
                 consigne=(f"Court et facile : des jambes fraîches pour {c['nom']}." if side == "avant"
                           else f"Court et facile : le corps récupère de {c['nom']}."))
        s.pop("nature", None)

    replaced: dict[date, dict] = {}
    for s in list(sessions):
        when = monday + timedelta(days=s["jour"])
        if s.get("sport", "course") != "course" or s["type"] == "course":
            continue
        if when in on:
            sessions.remove(s)  # le jour de la course : elle seule
            replaced[when] = s
            continue
        if when in calm:
            side, c = calm[when]
            cap = 30 if side == "avant" else 40
            mins = round(_minutes(s["blocs"], vma)[0] + _minutes(s["blocs"], vma)[1])
            if s["type"] in ("qualite", "sortie_longue") or mins > cap:
                easy(s, min(cap, max(20, mins)) if s["type"] == "endurance" else cap, side, c)
    for c in here:
        when = date.fromisoformat(c["date"])
        # la course prend la place de la séance de son jour ; courue tranquille, elle est la sortie longue de la
        # semaine ; courue à fond ou comme une séance, elle est une séance dure : la semaine n'en garde qu'une autre
        gone = replaced.get(when)
        victim = None
        if c["mode"] == "tranquille":
            if not gone or gone["type"] != "sortie_longue":
                victim = next((s for s in sessions if s["type"] == "sortie_longue"), None)
        else:
            quality = [s for s in sessions if s["type"] == "qualite"]
            if len(quality) >= 2:
                victim = next((s for s in quality if s.get("nature") == "allure"), quality[0])
        if victim:
            sessions.remove(victim)
        km = c["distance_km"]
        if c["mode"] == "fond":
            pct = race_pct(km)
        elif c["mode"] == "seance":  # en contrôle : l'allure de l'objectif, ou un tempo si la course est plus longue
            pct = min(race_pct(km) - 3, p["allure_pct"])
        else:
            pct = EASY + 2
        blocks = ([_block("Échauffement", "echauffement", minutes=15, pct=WARM)] if c["mode"] != "tranquille" else []) \
            + [_block("La course", "corps", meters=round(km * 1000), pct=pct)]
        tip = {"fond": f"Course B, à fond : vers {pace_text(pct, vma)}. Après : {c['recup_jours']} jours faciles, sans fractions.",
               "seance": f"Comme une séance : {pace_text(pct, vma)} ({round(pct)} % de VMA), en contrôle, pas à fond.",
               "tranquille": "En endurance, comme une sortie longue : profite, ne te laisse pas emporter."}[c["mode"]]
        title = f"{c['nom']} · {km:g} km {RACE_MODES[c['mode']]}" if techn \
            else f"Course : {c['nom']} ({km:g} km, {RACE_MODES[c['mode']]})"
        sessions.append({"jour": when.weekday(), "type": "course", "secondaire": True, "titre": title,
                         "distance_course": km, "mode_course": c["mode"], "blocs": blocks, "consigne": tip})


def _race_warnings(p: dict, race: date, taper_start: date) -> list[str]:
    """Une course secondaire qui gêne l'objectif : courue à fond trop près du jour J, ou plus longue que lui."""
    out = []
    main_km = DISTANCES[p["distance"]]["km"]
    for c in p["courses"]:
        when = date.fromisoformat(c["date"])
        gap = (race - when).days
        if c["mode"] == "fond" and (gap < 14 or (c["distance_km"] >= 15 and gap < 28)):
            out.append(f"{c['nom']} à fond {gap} jours avant l'objectif : sa récupération empiète sur l'affûtage. "
                       "Plutôt comme une séance, ou tranquille.")
        elif c["mode"] == "fond" and when >= taper_start:
            out.append(f"{c['nom']} à fond pendant l'affûtage : la fraîcheur du jour J en pâtit.")
        if c["mode"] == "fond" and c["distance_km"] > main_km * 1.1:
            out.append(f"{c['nom']} ({c['distance_km']:g} km) à fond, plus long que l'objectif : une grosse fatigue "
                       "pour peu de bénéfice ; plutôt tranquille.")
    return out


def split_blocks(p: dict) -> tuple[int, int, int, int]:
    """(semaines avant l'affûtage, foncier, développement, spécifique) : la durée choisie ; sinon le spécifique prend
    sa durée conseillée pour la distance (≈ 30 % des semaines, dans ses bornes), et le foncier et le développement se
    partagent le reste (le foncier d'abord)."""
    build = p["semaines"] - max(p["affutage_semaines"], 1)  # la semaine de course est toujours à part
    if build >= 3:
        lo, hi = SPEC_WEEKS[p["distance"]]
        spec = max(1, min(hi, max(lo, round(build * 0.3)), build - 2))
        base = math.ceil((build - spec) / 2)
        dev = build - spec - base
    else:
        base, dev = build, 0
    if p.get("foncier_semaines") is not None:
        base = max(0, min(p["foncier_semaines"], build))
    if p.get("developpement_semaines") is not None:
        dev = p["developpement_semaines"]
    dev = max(0, min(dev, build - base))
    return build, base, dev, build - base - dev


def blocks_advice(p: dict) -> tuple[dict, dict, list[str]]:
    """La durée de chaque bloc, la durée conseillée (bornes, en semaines) et ce qui s'écarte d'un plan classique."""
    build, base, dev, spec = split_blocks(p)
    lo_s, hi_s = SPEC_WEEKS[p["distance"]]
    advice = {"foncier": [max(2, round(build * 0.25)), max(2, round(build * 0.45))],
              "developpement": [max(2, round(build * 0.2)), max(2, round(build * 0.4))],
              "specifique": [min(lo_s, build), min(hi_s, build)]}
    now = {"foncier": base, "developpement": dev, "specifique": spec}
    why = {
        ("foncier", "court"): "la base aérobie et la force manquent : les fractions arrivent sur des jambes peu préparées "
                              "(le risque de blessure monte).",
        ("foncier", "long"): "le travail de VMA et d'allure arrive tard, avec peu de temps pour s'y installer.",
        ("developpement", "court"): "peu de VMA longue et de seuil avant l'allure de course : le moteur aérobie a peu "
                                    "progressé.",
        ("developpement", "long"): "il reste peu de temps pour l'allure de l'objectif.",
        ("specifique", "court"): "peu de semaines à l'allure de l'objectif : elle risque de ne pas être acquise le jour J.",
        ("specifique", "long"): "l'allure de course répétée trop longtemps fatigue et émousse la fraîcheur ; mieux "
                                "vaut plus de développement.",
    }
    alerts = []
    need = sum(lo for lo, _ in advice.values())
    if need > build:  # un plan trop court ne loge pas des blocs complets : un seul mot, pas trois
        return now, advice, [f"Le plan est court pour des blocs complets : il faudrait au moins {need} semaines avant "
                             f"l'affûtage (il y en a {build}). Les blocs sont raccourcis."]
    for k, n in now.items():
        lo, hi = advice[k]
        if n < lo or n > hi:
            side = "court" if n < lo else "long"
            text = why[(k, side)]
            alerts.append(f"{PHASES[k]} : {n} semaine{'s' if n > 1 else ''} (conseillé : "
                          f"{lo if lo == hi else f'{lo} à {hi}'}). {text[0].upper()}{text[1:]}")
    return now, advice, alerts


def _shape(p: dict) -> tuple[list[dict], float]:
    """Le squelette : pour chaque semaine, la phase, le type (charge, décharge, affûtage, course) et le volume ; et la
    progression appliquée d'une semaine de charge à l'autre (sous le plafond si le pic est proche)."""
    taper = p["affutage_semaines"]
    taper_weeks = max(taper, 1)
    build, base, dev, _spec = split_blocks(p)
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
    b: dict[str, Any] = {"nom": nom, "genre": genre, "repetitions": reps}
    if pct:
        b["pct_vma"] = round(pct)
    if minutes is not None:
        # 1 min 30 reste 1,5 (une côte longue), une durée entière reste entière
        b["duree_min"] = round(minutes, 2) if minutes != int(minutes) else int(minutes)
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
        # un bloc sans allure (les gammes) : du temps facile, peu de distance (des éducatifs sur place ou presque)
        km += km_at(effort, pct if b.get("pct_vma") else 25, vma) + km_at(rest, CALM, vma)
    return easy, hard, km


def _quality(kind: str, p: dict, scale: float, small: bool = False, pos: int = 0,
             length: int = 1) -> tuple[str, list[dict], str, str]:
    """Une séance de qualité : (titre explicite, blocs, consigne, titre technique). scale : la part du volume (0,5 en
    décharge … 1 au pic) ; small : une petite semaine (échauffement de 15 min, retour au calme de 5) ; pos, length :
    la place de la semaine dans son bloc (la VMA courte alterne 30/30 et 45/45, la VMA longue passe de 3 à 4 min à
    mi-bloc). Sur piste, les
    fractions se courent à la distance (le temps de chaque répétition en note) ; sur route, au temps."""
    vma, race = p["vma_kmh"], p["allure_pct"]
    d = p["distance"]
    track = p["lieu"] == "piste"
    # une petite semaine : une répétition de moins au plus court (2 au moins), pour que la séance tienne dans le volume
    def n(lo: int, hi: int) -> int:
        lo = max(2, lo - 1) if small and scale <= 0 else lo
        return max(lo, round(lo + (hi - lo) * scale))
    warm_min, calm_min = (15, 5) if small else (20, 10)
    warm = [_block("Échauffement", "echauffement", minutes=warm_min, pct=WARM)]
    if p["gammes"]:  # l'échauffement du club : footing, gammes (éducatifs), quelques lignes droites
        warm += [_block("Gammes", "echauffement", minutes=5, pct=0,  # des éducatifs : pas d'allure
                        note="Montées de genoux, talons-fesses, pas chassés, foulées bondissantes"),
                 _block("Lignes droites", "echauffement", minutes=0.33, pct=90, reps=3, rest=1,
                        rest_text="retour en marchant", note="Accélérations progressives sur 80 m")]
    calm = _block("Retour au calme", "calme", minutes=calm_min, pct=CALM)

    def lap(meters: int, pct: float) -> str:  # la note d'une répétition sur piste : son temps (et au tour si long)
        t = rep_time(meters, pct, vma)
        return f"En {dur_text(t / 60)}" + (f" ({dur_text(t / 60 * 400 / meters)} au tour)" if meters > 400 else "")

    if kind in ("cotes", "cotes_longues"):
        long_ = kind == "cotes_longues"
        reps, length, rest = (n(5, 8), 1.5, 2.5) if long_ else (n(6, 12), 0.75, 1.5)
        body = _block("Côtes", "corps", minutes=length, pct=95 if long_ else 100, reps=reps, rest=rest,
                      rest_text="retour en trottinant", note="En côte, foulée dynamique, buste droit")
        title = f"Côtes {'longues ' if long_ else ''}{reps} × {dur_text(length).replace(chr(39) * 2, ' s')}"
        tech = f"{reps} × {dur_text(length)} en côte r descente"
        tip = ("La puissance aérobie en côte : montée longue et tonique, descente en récupération." if long_
               else "La force du coureur : montée tonique, descente en récupération.")
    elif kind == "vma_courte" and pos % 2 == 1:  # une semaine sur deux : 45/45, un peu moins vite
        reps = n(6, 12)
        if track:
            meters = _track(0.75, 100, vma, (200, 250, 300))
            body = _block("Fractions", "corps", meters=meters, pct=100, reps=reps, rest=0.75, note=lap(meters, 100))
            title, tech = f"VMA courte {reps} × {meters} m", f"{reps} × {meters} r45'' (100 %)"
        else:
            body = _block("45/45", "corps", minutes=0.75, pct=100, reps=reps, rest=0.75)
            title, tech = f"VMA courte {reps} × 45/45", f"{reps} × 45/45 (100 %)"
        tip = "45 s vite, 45 s trottiné : régulier, la foulée ample."
    elif kind == "vma_courte":
        reps = n(8, 16)
        if track:
            meters = _track(0.5, 105, vma, (100, 150, 200))
            body = _block("Fractions", "corps", meters=meters, pct=105, reps=reps, rest=0.5, note=lap(meters, 105))
            title, tech = f"VMA courte {reps} × {meters} m", f"{reps} × {meters} r30'' (105 %)"
        else:
            body = _block("30/30", "corps", minutes=0.5, pct=105, reps=reps, rest=0.5)
            title, tech = f"VMA courte {reps} × 30/30", f"{reps} × 30/30 (105 %)"
        tip = "Vite, puis trottiné : relâché, régulier du premier au dernier."
    elif kind == "vma_longue" and length > 2 and pos >= length / 2:  # la seconde moitié du bloc : plus long
        reps = n(3, 6)
        if track:
            meters = _track(4, 93, vma, (1000, 1200, 1500))
            body = _block("Fractions", "corps", meters=meters, pct=93, reps=reps, rest=2.5, note=lap(meters, 93))
            title, tech = f"VMA longue {reps} × {dist_text(meters)}", f"{reps} × {meters} (93 %) r2'30"
        else:
            body = _block("4 min", "corps", minutes=4, pct=93, reps=reps, rest=2.5)
            title, tech = f"VMA longue {reps} × 4 min", f"{reps} × 4' (93 %) r2'30"
        tip = "Plus long qu'en début de bloc : une allure un peu moins vive, tenue jusqu'au bout."
    elif kind == "vma_longue":
        reps = n(4, 7)
        if track:
            meters = _track(3, 95, vma, (600, 800, 1000, 1200))
            body = _block("Fractions", "corps", meters=meters, pct=95, reps=reps, rest=2, note=lap(meters, 95))
            title, tech = f"VMA longue {reps} × {dist_text(meters)}", f"{reps} × {meters} (95 %) r2'"
        else:
            body = _block("3 min", "corps", minutes=3, pct=95, reps=reps, rest=2)
            title, tech = f"VMA longue {reps} × 3 min", f"{reps} × 3' (95 %) r2'"
        tip = "Allure tenue jusqu'au bout : le dernier comme le premier."
    elif kind == "fartlek":  # le foncier sans côte : des changements de rythme, sans chrono serré
        reps = n(8, 12)
        if track:
            meters = _track(1, 95, vma, (200, 300, 400))
            body = _block("Fractions", "corps", meters=meters, pct=95, reps=reps, rest=1, note=lap(meters, 95))
            title, tech = f"Fartlek {reps} × {meters} m", f"{reps} × {meters} r1' (95 %)"
        else:
            body = _block("Fartlek", "corps", minutes=1, pct=95, reps=reps, rest=1)
            title, tech = f"Fartlek {reps} × 1 min", f"{reps} × 1'/1' fartlek (95 %)"
        tip = "1 min vite, 1 min trottinée, au feeling : relancer sans s'épuiser."
    elif kind == "seuil":
        reps = n(2, 4)
        length = 8 if scale < 0.5 else 10
        if track:
            meters = max(1500, round(length / 60 * vma * 0.87 * 1000 / 500) * 500)
            body = _block("Seuil", "corps", meters=meters, pct=87, reps=reps, rest=2, note=lap(meters, 87))
            title, tech = f"Seuil {reps} × {dist_text(meters)}", f"{reps} × {meters} seuil r2'"
        else:
            body = _block("Seuil", "corps", minutes=length, pct=87, reps=reps, rest=2)
            title, tech = f"Seuil {reps} × {length} min", f"{reps} × {length}' seuil r2'"
        tip = "Au seuil : soutenu mais contrôlé, on pourrait dire quelques mots."
    elif kind == "tempo":
        mins = n(15, 30)
        if track:
            meters = max(3000, round(mins / 60 * vma * 0.82) * 1000)
            body = _block("Tempo", "corps", meters=meters, pct=82, note=lap(meters, 82))
            title, tech = f"Tempo {dist_text(meters)}", f"{meters // 1000} km tempo"
        else:
            body = _block("Tempo", "corps", minutes=mins, pct=82)
            title, tech = f"Tempo {mins} min", f"{mins}' tempo"
        tip = "Une allure soutenue et régulière, sans s'asphyxier."
    else:  # allure de course (et son rappel, la semaine de course)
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
        body = _block(f"Allure {DISTANCES[d]['nom']}", "corps", meters=meters, pct=race, reps=reps, rest=rest,
                      note=lap(meters, race) if track else None)
        title = f"{'Rappel ' if kind == 'rappel' else ''}Allure {DISTANCES[d]['nom']} {reps} × {dist_text(meters)}"
        tech = f"{reps} × {meters} allure {SHORT_NAME[d]} r{rest}'"
        tip = f"À l'allure visée ({pace_text(race, vma)}) : ni plus vite, ni moins vite."
    head = f"{warm_min}'" + (" + gammes + 3 LD" if p["gammes"] else "")
    return title, [*warm, body, calm], tip, f"{head} / {tech} / {calm_min}'"


def _quality_kinds(p: dict, phase: str, wtype: str, count: int, week: int = 0) -> list[str]:
    """Les séances de qualité de la semaine, selon la phase et la répartition des intensités."""
    method, d = p["methode"], p["distance"]
    short = d in ("5k", "10k")
    if wtype == "course":
        return ["rappel"][:count]
    if wtype == "recup":
        return []
    # chaque bloc a ses séances : le foncier la force et la vitesse courte, le développement la puissance aérobie,
    # le spécifique l'allure de l'objectif, l'affûtage l'allure et la vivacité (l'intensité reste, le volume baisse)
    if phase == "foncier":
        first = "cotes" if p["cotes"] != "non" else "fartlek"
        second = "seuil" if method == "seuil" else "tempo" if method == "pyramidal" else "vma_courte"
        kinds = [first, second]
    elif phase == "developpement":
        if method == "polarise":
            kinds = ["vma_longue", "vma_courte"]
        elif method == "seuil":
            kinds = ["seuil", "vma_longue"]
        else:
            kinds = ["vma_longue", "seuil"]
    elif phase == "affutage":
        kinds = ["allure", "vma_courte"]
    else:  # spécifique
        if method == "polarise":
            kinds = ["allure", "vma_longue" if short else "vma_courte"]
        else:
            kinds = ["allure", "seuil" if not short else "vma_longue"]
    if wtype == "decharge":
        return kinds[:1][:count]
    # une côte près de chez soi, toute la préparation : des côtes longues une semaine de charge sur trois (à la
    # place de la séance de VMA ou de seuil ; l'allure de course reste)
    if p["cotes"] == "souvent" and phase in ("developpement", "specifique") and week % 3 == 0:
        k = next((j for j in range(min(count, len(kinds)) - 1, -1, -1) if kinds[j] != "allure"), None)
        if k is not None:
            kinds = [*kinds[:k], "cotes_longues", *kinds[k + 1:]]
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
    return {"exercices": got["exercices"], "echauffement": got["echauffement"], "etirements": got["etirements"],
            "circuit": None, "consigne": got["consigne"]}, got["titre"]


def _recovery(p: dict, k: int, monday: date, race: date, target: float) -> tuple[list[dict], list[int], list[int]]:
    """Une semaine de récupération après la course (k : 0 la première) : (séances, jours de qualité, jours faciles).
    Rien les premiers jours, puis des footings courts qui remontent ; une sortie tranquille et des lignes droites la
    dernière semaine, pour repartir. Pas de fractions."""
    vma, rec = p["vma_kmh"], RECOVERY[p["distance"]]
    last = k == len(rec["volumes"]) - 1
    techn = p["titres"] == "technique"
    open_days = [x for x in p["jours"] if monday + timedelta(days=x) > race + timedelta(days=rec["repos"])]
    want = max(1, len(p["jours"]) - (2 if k == 0 else 1))
    if len(open_days) > want:  # des jours espacés plutôt que collés
        open_days = [open_days[round(j * (len(open_days) - 1) / (want - 1))] for j in range(want)] if want > 1 \
            else [open_days[-1]]
    sessions: list[dict] = []
    long_day = (p["jour_sortie_longue"] if last and p["distance"] in ("semi", "marathon")
                and p["jour_sortie_longue"] in open_days and len(open_days) > 1 else None)
    rest_km = target
    if long_day is not None:
        long_km = min(DISTANCES[p["distance"]]["sl_max"] * 0.5, target * 0.35)
        rest_km -= long_km
        mins = round(min_for(long_km, EASY, vma))
        sessions.append({"jour": long_day, "type": "sortie_longue",
                         "titre": f"SL {dur_text(mins)} EF tranquille" if techn else f"Sortie tranquille {long_km:.0f} km",
                         "blocs": [_block("Endurance", "corps", minutes=mins, pct=EASY)],
                         "consigne": "La première sortie un peu longue depuis la course : tranquille, sans montre si tu veux."})
    easy_days = [x for x in open_days if x != long_day]
    # des footings courts qui s'allongent : 30 min la première semaine, 45 la deuxième, 60 la troisième (40 quand la
    # récupération tient en une semaine) ; le volume visé n'est qu'un plafond
    cap = min(EASY_MAX[p["distance"]] * 0.75, 40 if len(rec["volumes"]) == 1 else 30 + 15 * k)
    for j, day_i in enumerate(easy_days):
        mins = round(min(cap, max(20, min_for(rest_km / max(1, len(easy_days)), EASY, vma))) / 5) * 5
        first = k == 0 and j == 0
        # quelques lignes droites au dernier footing, pour retrouver de la vivacité avant de reprendre la qualité
        strides = last and j == len(easy_days) - 1 and (k > 0 or len(easy_days) > 1)
        blocks = [_block("Endurance fondamentale", "corps", minutes=mins, pct=EASY)]
        if strides:
            blocks.append(_block("Lignes droites", "corps", minutes=0.33, pct=100, reps=5, rest=1, rest_text="marche"))
        if techn:
            title = f"{dur_text(mins)} EF{' récup' if k == 0 else ''}" + (" + 5 LD" if strides else "")
        else:
            title = ("Footing de reprise" if first else "Footing récup") + f" {mins} min" + (" + lignes droites" if strides else "")
        sessions.append({"jour": day_i, "type": "endurance", "titre": title, "blocs": blocks,
                         "consigne": ("Très lent, sur du plat. Si les jambes tirent encore, remplace-le par du vélo, "
                                      "de la natation ou de la marche." if first else
                                      "En endurance fondamentale, sans forcer : la forme revient avant les jambes.")})
    return sessions, [], easy_days


def _run_km(sessions: list[dict], vma: float, hard_at: float) -> float:
    return sum(_minutes(s["blocs"], vma, hard_at)[2] for s in sessions
               if s.get("sport", "course") == "course" and s["type"] != "course")


def _long_title(p: dict, minutes: float, km: float) -> str:
    """Le titre d'une sortie longue simple (en endurance du début à la fin)."""
    if p["titres"] == "technique":
        return f"SL {dur_text(round(minutes / 5) * 5)} EF"
    return f"Sortie longue {km:.0f} km"


def _fit_volume(sessions: list[dict], target: float, p: dict, hard_at: float, wtype: str = "charge") -> int:
    """Ramène une semaine près de son volume visé : retire la seconde séance de qualité (pas l'allure de course),
    puis des footings, et allonge la sortie longue s'il manque ensuite du volume. Renvoie le nombre de séances
    retirées."""
    vma, d = p["vma_kmh"], DISTANCES[p["distance"]]
    removed = 0
    while _run_km(sessions, vma, hard_at) > target * 1.12 + 0.5:
        easy = [s for s in sessions if s["type"] == "endurance"]
        quality = [s for s in sessions if s["type"] == "qualite"]
        if len(quality) > 1:
            # d'abord la seconde séance de qualité (une petite semaine ne porte pas deux séances dures) ; l'allure de
            # course reste (titre explicite ou technique) : c'est la plus utile à l'objectif
            victim = next((s for s in reversed(quality) if "allure" not in s["titre"].lower()), quality[-1])
        elif easy:
            victim = easy[-1]
        else:
            break
        sessions.remove(victim)
        removed += 1
    long_run = next((s for s in sessions if s["type"] == "sortie_longue"), None)
    # une semaine allégée (décharge, affûtage) va plus loin : une sortie longue raccourcie (4 km au moins), puis
    # sans séance de qualité, toute en endurance. Une semaine de charge garde sa qualité et sa sortie longue.
    if wtype in ("decharge", "affutage") and _run_km(sessions, vma, hard_at) > target * 1.12 + 0.5:
        quality = [s for s in sessions if s["type"] == "qualite"]
        if long_run and len(long_run["blocs"]) == 1:
            others = _run_km([s for s in sessions if s is not long_run], vma, hard_at)
            km = max(4.0, target - others)
            if km < _minutes(long_run["blocs"], vma, hard_at)[2]:
                long_run["blocs"][0]["duree_min"] = round(min_for(km, EASY, vma))
                long_run["titre"] = _long_title(p, long_run["blocs"][0]["duree_min"], km)
        if quality and _run_km(sessions, vma, hard_at) > target * 1.12 + 0.5:
            sessions.remove(quality[0])
            removed += 1
            if long_run and len(long_run["blocs"]) == 1:
                km = max(4.0, min(target, d["sl_max"]))
                long_run["blocs"][0]["duree_min"] = round(min_for(km, EASY, vma))
                long_run["titre"] = _long_title(p, long_run["blocs"][0]["duree_min"], km)
    missing = target - _run_km(sessions, vma, hard_at)
    if removed and long_run and missing > 0.8:
        block = long_run["blocs"][0]  # la partie en endurance (la seule, ou celle d'avant les blocs à l'allure)
        km_now = _minutes(long_run["blocs"], vma, hard_at)[2]
        add = min(missing, max(0.0, d["sl_max"] - km_now))
        block["duree_min"] = round(block["duree_min"] + min_for(add, EASY, vma))
        if len(long_run["blocs"]) == 1:
            long_run["titre"] = _long_title(p, block["duree_min"], km_now + add)
    return removed


def _ranges(nums: list[int]) -> str:
    """[1, 2, 3, 5] → « S1 à S3, S5 »."""
    out: list[str] = []
    for n in nums:
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return ", ".join(f"S{a}" if a == b else f"S{a} et S{b}" if b == a + 1 else f"S{a} à S{b}" for a, b in out)


def _drift(weeks: list[dict], p: dict, warnings: list[str]) -> None:
    """Les écarts à un plan classique, quand des semaines sont réglées à la main : une progression trop raide, une
    décharge qui n'allège pas, un affûtage qui remonte, une semaine au-dessus du pic visé."""
    limit = max(p["progression_max"], 10) + 5
    last_charge = None
    for i, w in enumerate(weeks):
        prev = weeks[i - 1] if i else None
        v = w["volume_vise"]
        if w["type"] == "charge":
            if last_charge and v > last_charge["volume_vise"] * (1 + limit / 100):
                up = round((v / last_charge["volume_vise"] - 1) * 100)
                w["alertes"].append(f"+{up} % sur la semaine de charge d'avant : au-delà de 10 à 15 %, le risque de "
                                    "blessure grimpe.")
            last_charge = w
        elif w["type"] == "decharge" and prev and v >= prev["volume_vise"] * 0.95:
            w["alertes"].append("La semaine de décharge n'est pas plus légère que celle d'avant : la récupération "
                                "(et la surcompensation) n'a pas lieu.")
        elif w["type"] in ("affutage", "course") and prev and prev["type"] in ("affutage", "charge", "decharge") \
                and v > prev["volume_vise"] * 1.05 and w["type"] == "affutage":
            w["alertes"].append("Le volume remonte pendant l'affûtage : il devrait baisser jusqu'à la course.")
        if w["type"] in ("charge", "decharge", "affutage") and v > p["volume_pic_km"] * 1.1:
            w["alertes"].append(f"Au-dessus du pic visé ({p['volume_pic_km']:g} km).")
        if w["type"] == "recup" and v > p["volume_pic_km"] * 0.8:
            w["alertes"].append("Beaucoup pour une semaine de récupération.")
    flagged = [w for w in weeks if w["alertes"]]
    if flagged:
        warnings.append(f"Réglé à la main, loin d'un plan classique : {_ranges([w['num'] for w in flagged])} "
                        "(le détail est sur chaque semaine).")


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
    if p["recup_apres"]:  # après la course : des semaines de récupération, à une part du pic de charge
        top = max((w["volume_km"] for w in shape if w["type"] == "charge"), default=p["volume_pic_km"])
        shape += [{"phase": "recuperation", "type": "recup", "volume_km": top * frac, "k": k}
                  for k, frac in enumerate(RECOVERY[p["distance"]]["volumes"])]
    techn = p["titres"] == "technique"
    # l'allure de course compte comme « pas facile » même sous 75 % de VMA (allure marathon d'un coureur à l'aise) :
    # dans le modèle à 3 zones, elle est au-dessus du premier seuil
    hard_at = min(HARD, math.floor(p["allure_pct"]))  # les blocs gardent un % arrondi
    weeks = []
    targets: list[float] = []
    too_much = False
    race_on, race_calm = _race_calendar(p)
    phase_of = [w["phase"] for w in shape]
    for i, w in enumerate(shape):
        pos = phase_of[:i].count(w["phase"])  # la place de la semaine dans son bloc
        block_len = phase_of.count(w["phase"])
        monday = start + timedelta(weeks=i)
        wtype, phase = w["type"], w["phase"]
        computed = w["volume_km"]
        manual = monday.isoformat() in p["volumes"] and wtype != "course"
        target = p["volumes"][monday.isoformat()] if manual else computed
        aim = target  # le volume visé, course comprise
        here = [c for d0, c in race_on.items() if monday <= d0 <= monday + timedelta(days=6)]
        if here and wtype not in ("course", "recup"):
            if any(c["avant"] == "semaine" for c in here):
                target *= 0.8  # la semaine allégée avant une course secondaire courue à fond
            aim = target
            # le reste de la semaine, autour de la course (qui compte dans le volume)
            target = max(target * 0.35, target - sum(c["distance_km"] for c in here))
        days = list(p["jours"])
        if wtype == "course":
            days = [x for x in days if monday + timedelta(days=x) < race - timedelta(days=1)]
        quality_n = 1 if p["seances"] <= 3 else 2
        kinds = _quality_kinds(p, phase, wtype, quality_n, i)
        if wtype == "recup":
            sessions, q_days, easy_days = _recovery(p, w["k"], monday, race, target)
        else:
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
            small = target < SMALL_WEEK
            while True:
                sessions = []
                for day_i, kind in zip(q_days, kinds):
                    title, blocks, tip, tech = _quality(kind, p, scale, small, pos, block_len)
                    sessions.append({"jour": day_i, "type": "qualite", "titre": tech if techn else title,
                                     "nature": kind, "blocs": blocks, "consigne": tip})
                per = [_minutes(s["blocs"], vma, hard_at) for s in sessions]
                q_easy, q_hard, q_km = (sum(x[k] for x in per) for k in range(3))
                q_max = max((x[2] for x in per), default=0.0)
                rest_km = max(0.0, target - q_km - (d["km"] if wtype == "course" else 0))
                total = q_easy + q_hard + min_for(rest_km, EASY, vma)
                spec_hard = min_for(long_share, EASY, vma) * min(0.25, 0.1 + 0.15 * load) if spec else 0.0
                share_ok = scale <= 0 or q_hard + spec_hard <= total * (1 - p["part_facile"] / 100)
                need = (max(long_share, q_max + 0.5) if long_day is not None else 0.0) + 4.5 * len(easy_days)
                room_ok = wtype == "course" or rest_km >= need
                if scale <= 0 and not room_ok and not small:
                    small = True  # dernier recours : l'échauffement de 15 min et le retour au calme de 5
                    continue
                if share_ok and (room_ok or scale <= 0):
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
                    title = (f"SL {dur_text(round(long_min / 5) * 5)} dont 2 × {spec_min}' allure {SHORT_NAME[p['distance']]} r3'"
                             if techn else f"Sortie longue {long_km:.0f} km avec allure {d['nom']}")
                    tip = "Les blocs à l'allure visée, le reste tranquille."
                else:
                    blocks = [_block("Sortie longue", "corps", minutes=round(long_min), pct=EASY)]
                    title = _long_title(p, long_min, long_km)
                    tip = "En aisance respiratoire tout du long."
                sessions.append({"jour": long_day, "type": "sortie_longue", "titre": title, "blocs": blocks, "consigne": tip})
            for day_i in easy_days:
                mins = round(min_for(easy_each, EASY, vma))
                strides = phase != "foncier" and wtype == "charge" and day_i == (easy_days[-1] if easy_days else -1)
                blocks = [_block("Endurance fondamentale", "corps", minutes=mins, pct=EASY)]
                if strides:
                    blocks.append(_block("Lignes droites", "corps", minutes=0.33, pct=100, reps=5, rest=1,
                                         rest_text="marche"))
                sessions.append({"jour": day_i, "type": "endurance",
                                 "titre": (f"{dur_text(mins)} EF" + (" + 5 LD" if strides else "")) if techn
                                 else f"Footing {mins} min" + (" + lignes droites" if strides else ""), "blocs": blocks,
                                 "consigne": "En endurance fondamentale : on peut parler en courant."})
            if wtype == "course":
                sessions.append({"jour": race.weekday(), "type": "course", "titre": f"Objectif : {d['nom']}",
                                 "blocs": [], "consigne": f"Le jour J. Allure visée : {pace_text(p['allure_pct'], vma)}."})
        # le volume visé d'abord : une semaine trop chargée pour lui perd un footing, puis une séance de qualité
        # (comme un coach allège une semaine : moins de séances, pas des séances de 10 min) ; la sortie longue
        # reprend ensuite ce qui manque
        if wtype != "course" and (here or any(monday <= d0 <= monday + timedelta(days=6) for d0 in race_calm)):
            _apply_races(sessions, monday, race_on, race_calm, p)
        removed = 0
        if p["priorite"] == "volume" and wtype not in ("course", "recup"):
            removed = _fit_volume(sessions, target, p, hard_at, wtype)
        # le renfo
        r = p["renfo"]
        if r["inclus"] and wtype != "course" and not (wtype == "recup" and w["k"] == 0):
            count = 1 if wtype in ("decharge", "affutage", "recup") else r["seances"]
            minutes = r["duree_min"] if wtype == "charge" else min(r["duree_min"], 20)
            # sur un jour facile de préférence (ou sans course) ; jamais la veille d'une qualité si on peut
            free = [x for x in range(7) if x not in p["jours"]]
            spots = [x for x in easy_days if (x + 1) % 7 not in q_days] + [x for x in free if (x + 1) % 7 not in q_days] \
                + easy_days + free + q_days
            if r["jours"]:  # les jours choisis d'abord (le moins mauvais en premier quand il en faut moins), puis Foulée
                mine = sorted(r["jours"], key=lambda x: ((x + 1) % 7 in q_days, x))
                spots = mine + [x for x in spots if x not in mine]
            blocked = {(d0 - monday).days for d0 in race_on if 0 <= (d0 - monday).days < 7}
            blocked |= {(d0 - monday).days for d0, (side, c) in race_calm.items()
                        if 0 <= (d0 - monday).days < 7 and c["mode"] == "fond" and (side == "avant" or (d0 - date.fromisoformat(c["date"])).days <= 2)}
            seen: list[int] = []
            for x in spots:
                if x not in seen and x not in blocked:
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
                s["km"] = s.get("distance_course", d["km"])
                km += s["km"]
            else:
                s["duree_min"] = r["duree_min"] if wtype == "charge" else min(r["duree_min"], 20)
            for b in s.get("blocs") or []:
                if b.get("pct_vma") and b["pct_vma"] >= 50:
                    b["allure"] = pace_text(b["pct_vma"], vma)
        sessions.sort(key=lambda s: (s["jour"], 0 if s["sport"] == "course" else 1))
        total = easy_min + hard_min
        targets.append(aim)
        weeks.append({"num": i + 1, "lundi": monday.isoformat(), "phase": phase, "phase_nom": PHASES[phase],
                      "type": wtype, "type_nom": WEEK_TYPES[wtype], "volume_km": round(km, 1),
                      "duree_min": round(total), "part_facile": round(easy_min / total * 100) if total else None,
                      "volume_vise": round(aim, 1), "volume_calcule": round(computed, 1), "manuel": manual,
                      "retirees": removed, "alertes": [], "seances": sessions})
    if too_much:
        warnings.append(f"{p['volume_pic_km']:.0f} km par semaine en {p['seances']} séances : les footings seraient trop "
                        "longs. Ils sont plafonnés, et le volume réel est plus bas : ajoute une séance ou baisse le pic.")
    fewer = [w for w in weeks if w["retirees"]]
    if fewer:
        lo_n, hi_n = (min(p["seances"] - w["retirees"] for w in fewer), max(p["seances"] - w["retirees"] for w in fewer))
        warnings.append(f"{_ranges([w['num'] for w in fewer])} : {lo_n if lo_n == hi_n else f'{lo_n} à {hi_n}'} séances "
                        f"au lieu de {p['seances']}, pour rester au volume visé. Elles reviennent quand le volume monte ; "
                        "« Garder toutes les séances » (Le volume) les remet, et le volume monte.")
    # le plancher : même avec moins de séances (ou en les gardant toutes), les plus courtes dépassent le volume visé
    over = [w for w, t in zip(weeks, targets) if w["type"] not in ("course", "recup") and w["volume_km"] > t * 1.2
            and w["volume_km"] - t > 3]
    if over:
        floor = min(w["volume_km"] for w in over)
        warnings.append(f"{_ranges([w['num'] for w in over])} : la semaine ne descend pas sous ≈ {floor:.0f} km "
                        + ("(une séance de qualité et la sortie longue, au plus court)." if p["priorite"] == "volume"
                           else f"avec {p['seances']} séances (les plus courtes) : la décharge et l'affûtage y changent "
                                "peu. Monte le volume, ou laisse Foulée retirer des séances."))
    if any(w["manuel"] for w in weeks):
        _drift(weeks, p, warnings)
    taper_start = next((date.fromisoformat(w["lundi"]) for w in weeks if w["type"] in ("affutage", "course")), race)
    warnings.extend(_race_warnings(p, race, taper_start))
    split_now, split_advice, split_alerts = blocks_advice(p)
    if split_alerts:
        warnings.append("La durée des blocs s'écarte d'un plan classique (le détail : Volume et cycles → Les blocs).")
    peak = max(w["volume_km"] for w in weeks)
    charge = [w["volume_km"] for w in weeks if w["type"] == "charge"]
    deload = next((w for w in weeks if w["type"] == "decharge"), None)
    before = next((w for w in reversed(weeks[:deload["num"] - 1]) if w["type"] == "charge"), None) if deload else None
    race_week = next(w for w in weeks if w["type"] == "course")
    effects = {
        # ce que chaque curseur change vraiment dans ce plan (affiché sous le curseur)
        "progression_pct": round(rate * 100, 1),
        "progression_plafonnee": rate >= p["progression_max"] / 100 - 1e-9 and rate > 0,
        "decharge_km": deload["volume_km"] if deload else None,
        "avant_decharge_km": before["volume_km"] if before else None,
        "course_semaine_km": round(race_week["volume_km"] - (d["km"] if race_week["type"] == "course" else 0), 1),
        "pic_reel_km": round(max(charge, default=peak), 1),
        "recup_semaines": sum(1 for w in weeks if w["type"] == "recup"),
        "blocs_semaines": split_now, "blocs_conseil": split_advice, "blocs_alertes": split_alerts,
        "recup_repos_jours": RECOVERY[p["distance"]]["repos"],
    }
    # les blocs : leurs semaines, leur volume, ce qu'ils visent et leurs séances de qualité
    blocks: list[dict] = []
    for w in weeks:
        if not blocks or blocks[-1]["phase"] != w["phase"]:
            blocks.append({"phase": w["phase"], "nom": PHASES[w["phase"]], "objectif": PHASE_GOALS[w["phase"]],
                           "debut": w["num"], "fin": w["num"], "km_min": w["volume_km"], "km_max": w["volume_km"],
                           "seances": {}})
        b = blocks[-1]
        b["fin"], b["km_min"], b["km_max"] = w["num"], min(b["km_min"], w["volume_km"]), max(b["km_max"], w["volume_km"])
        for x in w["seances"]:
            if x.get("nature"):
                b["seances"][NATURES[x["nature"]]] = b["seances"].get(NATURES[x["nature"]], 0) + 1
    for b in blocks:
        b["seances"] = [{"nom": k, "fois": v} for k, v in b["seances"].items()]
    return {"parametres": p, "semaines": weeks, "blocs": blocks, "distance_nom": d["nom"],
            "methode_nom": METHODS[p["methode"]][0], "methode_texte": METHODS[p["methode"]][2],
            "resume": {"semaines": len(weeks), "pic_km": peak, "total_km": round(sum(w["volume_km"] for w in weeks)),
                       "allure": pace_text(p["allure_pct"], vma), "allure_pct": p["allure_pct"],
                       "part_facile": round(sum((w["part_facile"] or 0) * w["duree_min"] for w in weeks)
                                            / max(1, sum(w["duree_min"] for w in weeks))), **effects},
            "avertissements": warnings}
