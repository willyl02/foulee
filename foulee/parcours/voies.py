"""Ce que la carte dit d'une voie : son sol (une lettre), et six traits (oui ou non).

Le moteur donne ces balises bout par bout, mais seulement celles que cite foulee.brf : une balise lue ici doit y servir.
Forêt, eau et bruit (« estimated_… ») sont calculés par brouter.de et ajoutés à ses cartes ; une carte faite autrement ne les a
pas, et rien n'y est alors boisé ni au bord de l'eau."""
from __future__ import annotations

from functools import lru_cache

PAVED = {"asphalt", "paved", "concrete", "paving_stones", "sett", "cobblestone", "wood", "metal"}
FIRM = {"gravel", "fine_gravel", "compacted", "pebblestone", "rock", "stone", "grass_paver", "sand"}   # sans boue
MAIN = {"primary", "primary_link", "secondary", "secondary_link"}
ROADS = {"tertiary", "tertiary_link", "unclassified", "residential", "living_street", "road"}
TRAILS = {"track", "path", "bridleway"}
LIVED_IN = {"residential", "living_street", "pedestrian"}
TOWN = {"pedestrian", "cycleway"}                    # en dur, presque toujours, quand la carte ne dit pas leur sol
ROUGH = {"very_bad", "horrible", "very_horrible", "impassable"}
SLOW = {"urban", "10", "20", "30", "40", "50"}
FAST = {"rural", "70", "80", "90", "100", "110"}

ECLAIRE, BOUE, BRUIT, BOIS, EAU, CARREFOUR = 1, 2, 4, 8, 16, 32
NAMES = {"eclaire": ECLAIRE, "boue": BOUE, "bruit": BRUIT, "bois": BOIS, "eau": EAU}
# Six oui ou non tiennent dans un caractère : un tracé porte ses traits en une chaîne, comme son sol
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
FLAGS = {letter: number for number, letter in enumerate(LETTERS)}


def tags(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.split() if "=" in part)


def _level(known: dict[str, str], name: str) -> int:
    """Une balise calculée, de 1 à 6 (7 pour le trafic) ; 0 : la carte ne dit rien."""
    value = known.get(f"estimated_{name}_class", "")
    return int(value) if value.isdigit() else 0


def _narrow(known: dict[str, str]) -> bool:
    """Un sentier : étroit, ou qui demande de regarder ses pieds."""
    return (known.get("highway") in ("path", "bridleway") and known.get("surface") not in ("compacted", "fine_gravel")
            or known.get("smoothness") in ROUGH or known.get("tracktype") == "grade5"
            or known.get("sac_scale", "hiking") not in ("hiking", "yes", "T1-hiking")
            or known.get("trail_visibility") in ("bad", "horrible", "no") or known.get("mtb:scale", "0")[0] not in "0-")


def ground(text: str | dict) -> str:
    """« c » chemin roulant, « s » sentier, « r » route, « g » grand axe, « i » inconnu.

    Le revêtement tranche s'il est écrit ; il l'est rarement, et le type de voie en dit alors assez pour une piste, une
    départementale, une piste cyclable, un trottoir. Pas pour une voie de service, ni pour une allée sans lumière (l'allée
    des bords de rivière est dessinée comme celle d'un square) : on le dit, au lieu de deviner."""
    known = text if isinstance(text, dict) else tags(text)
    way, surface = known.get("highway"), known.get("surface")
    if way in MAIN:
        return "g"
    soft = "s" if _narrow(known) else "c"
    if surface:
        return "r" if surface in PAVED else soft
    if way in ROADS or way in TOWN or way == "footway" and _lit(known):
        return "r"
    if way in TRAILS:
        return "r" if known.get("tracktype") == "grade1" else soft
    return "i"


def _lit(known: dict[str, str]) -> bool:
    """Éclairée : la carte le dit, sinon on le déduit d'une rue habitée, d'un trottoir ou d'une limite de ville."""
    lit = known.get("lit")
    if lit:
        return lit != "no"
    return (known.get("highway") in LIVED_IN or known.get("footway") in ("sidewalk", "crossing")
            or known.get("sidewalk", "no") not in ("no", "none")
            or known.get("highway") in ROADS | MAIN and known.get("maxspeed") in SLOW)


@lru_cache(maxsize=20_000)
def read(way: str, node: str = "") -> tuple[str, int]:
    """Le sol et les traits d'un bout de voie, et du carrefour qui le finit (les mêmes balises reviennent sans cesse)."""
    known, end = tags(way), tags(node)
    letter, highway = ground(known), known.get("highway")
    flags = ECLAIRE if _lit(known) else 0
    if letter in "cs" and known.get("surface") not in FIRM and not (
            "surface" not in known and known.get("tracktype") in ("grade1", "grade2")):
        flags |= BOUE                                # rien ne dit qu'il est stabilisé : après la pluie, on s'en méfie
    if (_level(known, "noise") >= 2 or highway in MAIN or highway in ROADS and known.get("maxspeed") in FAST
            or _level(known, "traffic") >= 4):
        flags |= BRUIT
    if _level(known, "forest") >= 3:
        flags |= BOIS
    if _level(known, "river") >= 3:
        flags |= EAU
    if (end.get("highway") in ("crossing", "traffic_signals") or end.get("railway") in ("level_crossing", "crossing")
            or "estimated_crossing_class" in end):    # un grand axe à traverser ; même à 0 (protégé), on peut devoir s'arrêter
        flags |= CARREFOUR
    return letter, flags


def estimated(way: str) -> set[str]:
    """Lesquelles des balises calculées ce bout porte : dit si la carte du serveur les connaît."""
    return {name for name in ("forest", "river", "noise") if f"estimated_{name}_class=" in way}
