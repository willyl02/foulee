"""Une séance prévue, lue dans son texte (« Échauffement 20 min, 3 × 2 km à 85 % VMA, récup 2 min 30 ») : ses blocs, pour la
dessiner en petit (des barres : largeur = durée, hauteur = intensité), et sa durée quand le texte la donne vraiment.

Un calendrier Garmin Connect ne publie que des titres. Du nom seul (« Endurance fondamentale ») on tire un dessin type,
jamais une durée : elle serait inventée. « Seuil 3 × 10 min » ne donne que le cœur de la séance : pas de durée non plus.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import appariement

PLAN_CODE = re.compile(r"^\s*\d+\s*km-s\d+-\d+-", re.I)  # « 21KM-S3-4-… » : le code du plan, pas une distance

_NUM = r"(\d+(?:[.,]\d+)?)"
_REPS = re.compile(r"(?<![\d.,])(\d{1,2})\s*[x×]\s*(?=\d)", re.I)
_DIST = re.compile(_NUM + r"\s*(km|m)\b(?!\s*(?:in|n)\b|\s*/\s*h|\s*(?:de\s+)?(?:d\s*\+|d[ée]nivel))", re.I)  # ni vitesse, ni dénivelé
# « 1 h 20 », « 45 min », « 2 min 30 » (mais pas « 20 min 10 x 400 m »), « 30 s »
_TIME = re.compile(r"(\d+)\s*h\s*(\d{1,2})?\b|" + _NUM + r"\s*(?:min|mn|'|’)(?:\s*(\d{2})\b(?!\s*(?:[x×%/]|k?m|s|h\b|fois)))?|"
                   + _NUM + r"\s*(?:s|sec|\")\b", re.I)
_PCT = re.compile(r"(\d{2,3})\s*%\s*(?:de\s+(?:la\s+)?)?vma", re.I)
_ZONE = re.compile(r"\bz(?:one)?\s*(?:fc\s*)?([1-5])\b", re.I)
# Des nombres qui ne mesurent pas la séance : « boire toutes les 20 min », « rendez-vous à 9 h 30 », « de 9 h à 10 h »,
# « 5'30 au km », « D+ 300 m »
_ASIDE = re.compile(r"\btou(?:te)?s\s+les\s+" + _NUM + r"\s*(?:min|mn|km|m|h|'|’)\w*|"
                    r"\bde\s+\d{1,2}\s*h(?:\s*\d{2})?\s+à\s+\d{1,2}\s*h(?:\s*\d{2})?\b|"
                    r"\b(?:à|vers|dès|départ|rdv|rendez-vous)\s*:?\s*(?:à\s+)?\d{1,2}\s*h(?:\s*\d{2})?\b|"
                    r"\d{1,2}\s*(?:'|’|:|min|mn)\s*\d{0,2}\s*\"?\s*(?:/|au\s|par\s)\s*k\w*|\bd\s*\+\s*:?\s*\d+\s*m\b", re.I)
_NEXT = r",\s+(?!r[ée]cup|\d+\s*(?:min|mn|'|’|s|sec)\s*\d*\s*(?:de\s+)?r[ée]cup)"  # la récup reste avec son effort
_LINES = re.compile(r"[\n;]|\s\+\s|\s/\s|\bpuis\b|\.\s+(?=[A-ZÉÈÀ«\d])|" + _NEXT)
_PLUS = re.compile(r"\s\+\s|\bpuis\b", re.I)                                     # ce qui s'ajoute à la séance…
_WITH = re.compile(r"\b(?:dont|avec|incluant|y compris)\b|[(:]|" + _NEXT, re.I)  # … et ce qu'elle contient
_LABEL = re.compile(r"\b(?:dur[ée]e|distance)\b\D{0,25}(?=\d)", re.I)             # « Durée : 1 h 15 »
_SERIES = re.compile(r"(?<![\d.,])(\d)\s*(?:[x×]|s[ée]ries?(?:\s+de)?)\s*\(?\s*(?=\d{1,2}\s*[x×]\s*\d)", re.I)  # « 2 × (10 × 300 m) »
_SHORT = re.compile(r"(\d{2})\s*/\s*(\d{2})\b")                                 # « 10 × 30/30 » : des secondes, vite / lent
# « 1'-2'-3'-2'-1' », « 3 × (2 km + 1 km) » : des écritures qu'on ne lit qu'en partie
_PUZZLE = re.compile(r"(?:\d+\s*(?:'|’|min|k?m)?\s*[-/]\s*){2,}\d|[x×]\s*\((?!\s*\d{1,2}\s*[x×])", re.I)
# Une ligne qui commence par sa mesure (« 45 min en aisance »), face à « un gel à 45 min »
_PLAIN = re.compile(r"\W*(?:(?:et|enfin|environ|dur[ée]e|distance|total|courir|trotter|sortie|sortir|faire|de)\W+)*\d", re.I)
# Les mots d'une séance dure : une durée écrite à côté est celle de l'effort (« Seuil 20 min »)
_HARD = re.compile(r"\b(?:vma|pma|am|test|piste|tempo|chrono)\b|fractionn|interval|c[ôo]tes\b|seuil|\bas\s?\d|"
                   r"\ballure\b(?!\s+(?:facile|libre|footing|endurance|souple|ef\b))", re.I)
_ENDS = {"echauffement": re.compile(r"[ée]chauff|\b[ée]ch\b", re.I), "calme": re.compile(r"retour au calme|\brac\b|calme", re.I)}
MIN_WHOLE = {"duree_min": 15, "distance_m": 3000}     # en dessous, un titre parle d'un test ou d'un effort
CLOCK_MIN = 360                                       # au-delà, c'est une heure (« Entraînement 19 h »)
LONG_REST = 10                                        # une « récup » plus longue est un footing
SAME = 0.7                                            # titre et texte disent le même effort, à 30 % près

# L'intensité devinée du nom de la séance : complète les blocs sans % de VMA, ou, sans aucun chiffre, donne une
# séance type (dessinée en pointillé : approchée)
_E = {"genre": "echauffement", "duree_min": 20, "pct_vma": 65}
_C = {"genre": "calme", "duree_min": 10, "pct_vma": 60}
EASY = 65
_KEYWORDS = [
    (r"\bvma\b|fractionn|\bpiste\b|interval|c[ôo]tes", 100,
     [_E, {"genre": "corps", "repetitions": 8, "duree_min": 1.5, "pct_vma": 100, "recup_min": 1.5}, _C]),
    (r"seuil|tempo|allure semi|\bas\s?21", 85,
     [_E, {"genre": "corps", "repetitions": 2, "duree_min": 10, "pct_vma": 85, "recup_min": 3}, _C]),
    (r"allure marathon|\bam\b|\bas\s?42", 80, [_E, {"genre": "corps", "duree_min": 30, "pct_vma": 80}, _C]),
    (r"endurance active|\bea\b|\bactive\b", 75, [{"genre": "corps", "duree_min": 50, "pct_vma": 75}]),
    (r"endurance|footing|\bef\b|sortie longue|\bsl\b|r[ée]cup", EASY, [{"genre": "corps", "duree_min": 50, "pct_vma": EASY}]),
]


@dataclass(frozen=True)
class Sketch:
    blocks: list[dict]
    guessed: bool = False            # un dessin type, tiré du nom : rien n'y est vrai que l'intensité
    minutes: int | None = None       # la séance entière ; None quand le texte ne la donne pas
    distance_m: int | None = None    # quand c'est une distance que le texte donne pour toute la séance


def duration(blocks: list[dict], vma: float | None = None, running: bool = True) -> int | None:
    """La durée d'une séance écrite d'un bout à l'autre (par le coach, ou lue chez Garmin) ; None si un bloc dure « jusqu'à
    la touche Lap », ou s'il est en distance dans un sport où la VMA de course ne dit rien. Une transition à la touche Lap ne
    cache pas la durée du reste : elle compte 1 min 30."""
    if any((b.get("libre") and b.get("genre") != "transition") or (b.get("distance_m") and not running) for b in blocks):
        return None
    return round(appariement.estimated_minutes(blocks, vma)) or None


def read(title: str | None, text: str | None, vma: float | None = None, running: bool = True) -> Sketch:
    title, text = PLAN_CODE.sub("", title or ""), text or ""
    word = _keyword(title)
    labels = _labels(f"{title}\n{text}")
    whole, inside = _whole(title, text, labels)
    told, rest = _blocks(text, plain=True)
    more = [b for part in _PLUS.split(title)[1:] for b in _blocks(part)[0]]
    minutes = distance = None
    if whole:
        ends = any(b["genre"] != "corps" for b in told)
        efforts = inside or [b for b in told if _stands_out(b)]
        blocks = told if ends and not inside else [*_around(whole, efforts, vma), *more]
        parts = [whole, *more]
        if "duree_min" in whole or running:
            minutes = duration(parts, vma, running)
        distance = labels.get("distance_m") or _meters(parts)
    else:
        named, loose = _blocks(title)
        blocks, rest = told or named, rest or loose
        main = [b for b in named if b["genre"] == "corps"]
        effort = appariement.estimated_minutes([b for b in told if b["genre"] == "corps"], vma)
        if told and main and effort < SAME * appariement.estimated_minutes(main, vma):
            # « Côtes 8 × 1 min » : le corps de séance est dans le nom, l'échauffement et le retour au calme dans le texte
            at = next((i for i, b in enumerate(told) if b["genre"] == "calme"), len(told))
            blocks = [*told[:at], *main, *told[at:]]
    if not blocks:
        return Sketch([dict(b) for b in word[1]], guessed=True) if word else Sketch([])
    pct = _PCT.search(text)
    for block in blocks:
        if block["genre"] != "corps":
            continue
        if not block.get("pct_vma") and not block.get("zone_fc") and (value := int(pct.group(1)) if pct else word and word[0]):
            block["pct_vma"] = value
        if rest and block.get("repetitions") and not block.get("recup_min"):
            block["recup_min"] = rest
    if not whole and _covers(blocks, f"{title}\n{text}"):
        minutes, distance = duration(blocks, vma, running), _meters(blocks)
    return Sketch(blocks, minutes=minutes, distance_m=distance)


# ------------------------------------------------------------ la séance entière
def _whole(title: str, text: str, labels: dict) -> tuple[dict | None, list[dict]]:
    """Ce qui est annoncé pour toute la séance, et les efforts dits dedans : le titre (« Sortie longue 1 h 45 avec 3 × 10 min
    allure semi »), « Durée : 1 h 15 », ou une phrase du texte qui commence par sa mesure (« 1 h 30 en endurance »)."""
    found = _announced(title)
    if found[0]:
        return found
    if size := {k: v for k, v in labels.items() if v >= MIN_WHOLE[k]}:
        key = "duree_min" if "duree_min" in size else "distance_m"
        return {"genre": "corps", key: size[key], "pct_vma": EASY}, []
    if not _HARD.search(title):
        for line in re.split(r"[\n;]|\.\s+", text):
            if _PLAIN.match(line) and (found := _announced(line))[0]:
                return found
    return None, []


def _announced(text: str) -> tuple[dict | None, list[dict]]:
    first = _PLUS.split(text)[0]
    cut = _WITH.search(first)
    head, tail = (first[:cut.start()], first[cut.end():]) if cut else (first, "")
    block, _ = _block(head)
    inside = _blocks(tail)[0]
    if not block or block["genre"] != "corps" or not _long(block) or not (inside or _easy(head, block)):
        return None, []
    return block if _easy(head, block) else {**block, "pct_vma": EASY}, inside


def _labels(text: str) -> dict:
    """« Durée : 1 h 15 », « Distance : 10 km » : dit pour toute la séance, sauf d'un échauffement ou d'un effort."""
    out: dict = {}
    for line in re.split(r"[\n;]|\.\s+", text):
        if not _REPS.search(line) and not any(pattern.search(line) for pattern in _ENDS.values()):
            for label in _LABEL.finditer(line):
                out = {**_size(line[label.end():]), **out}
    return out


def _covers(blocks: list[dict], text: str) -> bool:
    """Des blocs lus un à un font-ils toute la séance ? Oui s'ils vont de l'échauffement au retour au calme, chiffrés l'un et
    l'autre dès qu'il en est question ; ou si elle commence par un bloc continu en aisance."""
    genres = {b["genre"] for b in blocks}
    if _PUZZLE.search(text) or "corps" not in genres:
        return False
    if len(genres) > 1:
        return all(genre in genres for genre, pattern in _ENDS.items() if pattern.search(text))
    return _long(blocks[0]) and _easy(text, blocks[0])


def _meters(blocks: list[dict]) -> int | None:
    """La distance d'une séance écrite tout en distances."""
    if not all(b.get("distance_m") for b in blocks):
        return None
    return round(sum(b["distance_m"] * b.get("repetitions", 1) for b in blocks))


def _long(block: dict) -> bool:
    return not block.get("repetitions") and any(block.get(key, 0) >= least for key, least in MIN_WHOLE.items())


def _easy(text: str, block: dict) -> bool:
    return not _HARD.search(_PCT.sub("", text)) and (block.get("pct_vma") or 0) <= 75 and (block.get("zone_fc") or 0) <= 2


def _stands_out(block: dict) -> bool:
    return bool(block.get("repetitions")) or (block.get("pct_vma") or 0) > 75 or (block.get("zone_fc") or 0) > 2


def _around(whole: dict, efforts: list[dict], vma: float | None) -> list[dict]:
    """La séance entière dessinée : l'allure de base, puis les efforts qu'elle contient."""
    base = {**whole, **({} if whole.get("zone_fc") else {"pct_vma": whole.get("pct_vma") or EASY})}
    if "duree_min" in whole:
        key, taken = "duree_min", appariement.estimated_minutes(efforts, vma)
    else:
        key, taken = "distance_m", sum(b.get("distance_m", whole["distance_m"]) * b.get("repetitions", 1) for b in efforts)
    if not efforts or taken >= whole[key]:
        return [base]
    return [{**base, key: round(whole[key] - taken, 2)}, *efforts]


# ------------------------------------------------------------ un bout de texte
def _blocks(text: str, plain: bool = False) -> tuple[list[dict], float | None]:
    """Les blocs d'un texte, et la récupération qu'il donne à part. plain : dans une description, un nombre au milieu d'une
    phrase (« un gel à 45 min ») n'est pas un bloc."""
    out, rest = [], None
    for line in _LINES.split(text):
        line = (line or "").strip(" -•·*.")
        if plain and _LABEL.search(line):
            continue
        block, alone = _block(line)
        rest = rest or alone
        if block and (not plain or block["genre"] != "corps" or block.get("repetitions") or block.get("pct_vma")
                      or block.get("zone_fc") or _PLAIN.match(line)):
            out.append(block)
    return out, rest


def _block(text: str) -> tuple[dict | None, float | None]:
    """Le bloc que décrit un bout de texte ; à défaut, la récupération quand il ne donne qu'elle (« Récup 1 min 30 »)."""
    text = _ASIDE.sub(" ", text)
    genre = next((name for name, pattern in _ENDS.items() if pattern.search(text)), "corps")
    head, rest = _rest(text)
    reps = _REPS.search(head)
    each = head[reps.end():] if reps else head                              # la mesure d'un effort suit son « 3 × »
    size = _size(each)
    if reps and (short := _SHORT.match(each)):
        size, rest = {"duree_min": int(short.group(1)) / 60}, rest or int(short.group(2)) / 60
    elif reps and not size and (bare := re.match(r"\d{3,5}\b", each)):      # « 3 x 3000 » : des mètres
        size = {"distance_m": int(bare.group())}
    if not size and rest and rest >= LONG_REST:                             # « Footing de récupération 40 min »
        size, rest = {"duree_min": rest}, None
    if not size:
        return None, rest
    series = int(outer.group(1)) if reps and (outer := _SERIES.search(head)) else 1
    block = {"genre": genre, **({"repetitions": max(1, min(50, series * int(reps.group(1))))} if reps else {}), **size}
    if pct := _PCT.search(text):
        block["pct_vma"] = int(pct.group(1))
    elif zone := _ZONE.search(text):
        block["zone_fc"] = int(zone.group(1))
    elif genre == "corps" and (word := _keyword(re.sub(r"r[ée]cup.*", "", text, flags=re.I) if reps else text)):
        block["pct_vma"] = word[0]
    if rest:
        block["recup_min"] = rest
    return block, None


def _keyword(text: str) -> tuple[int, list[dict]] | None:
    return next(((pct, model) for pattern, pct, model in _KEYWORDS if re.search(pattern, text, re.I)), None)


def _size(text: str) -> dict:
    """La première durée ou distance écrite."""
    dist, time = _DIST.search(text), _TIME.search(text)
    if dist and (not time or dist.start() < time.start()):
        value = float(dist.group(1).replace(",", "."))
        return {"distance_m": round(value * 1000 if dist.group(2).lower() == "km" else value)}
    minutes = _minutes(time) if time else 0
    return {"duree_min": minutes} if 0 < minutes <= CLOCK_MIN else {}


def _rest(text: str) -> tuple[str, float | None]:
    """Le texte sans sa récupération, et ses minutes : « récup 1 min 30 », « r=1'30 », « 2 min 30 de récupération »."""
    word = re.search(r"r[ée]cup\w*|\br\s*(?=[=:])", text, re.I)
    if not word:
        return text, None
    after = re.sub(r"^\s*(?:[:=]|de\b)?\s*", "", text[word.end():])
    if time := _TIME.match(after):
        return text[:word.start()], _minutes(time)
    if bare := re.match(r"(\d{1,2})(?![\d.,]|\s*(?:%|k?m\b))", after):       # sans unité : « récup 2 », « récup 45 »
        return text[:word.start()], int(bare.group(1)) / (1 if int(bare.group(1)) < 10 else 60)
    before = re.sub(r"\s*(?:\bde)?\s*$", "", text[:word.start()])
    if time := next((t for t in _TIME.finditer(before) if t.end() == len(before)), None):
        return before[:time.start()], _minutes(time)
    return text, None


def _minutes(time: re.Match) -> float:
    hours, mins, num, secs, alone = time.groups()
    number = lambda value: float(value.replace(",", "."))  # noqa: E731
    if hours:
        return int(hours) * 60 + int(mins or 0)
    return round(number(num) + int(secs or 0) / 60 if num else number(alone) / 60, 2)
