"""Le français de ce qu'on affiche : l'élision devant un nom, et les espaces qui ne se coupent pas."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre")


def day_text(day: date | str, *, weekday: bool = True, year: bool = False) -> str:
    """« vendredi 1er janvier » (« 2027 » avec ``year``) ; un texte ISO convient aussi, avec ou sans l'heure."""
    day = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
    return " ".join(filter(None, (DAYS[day.weekday()] if weekday else "", "1er" if day.day == 1 else str(day.day),
                                  MONTHS[day.month - 1], str(day.year) if year else "")))


def de(name: str | None) -> str:
    """« d'Alex », « de Camille » : le nom avec ce qui le précède. Le H se lit comme une consonne (« de Hugo »), le Y
    suivi d'une voyelle aussi (« de Yann », mais « d'Yves »). Le pendant de ``F.de`` (static/js/format.js)."""
    name = (name or "").strip()
    plain = "".join(c for c in unicodedata.normalize("NFD", name.lower().replace("œ", "oe").replace("æ", "ae"))
                    if not unicodedata.combining(c))
    return f"d'{name}" if re.match(r"[aeiou]|y[^aeiouy]", plain) else f"de {name}"


def inside(label: str) -> str:
    """Un libellé au milieu d'une phrase : « score de sommeil », mais « FC de repos » et « Body Battery au réveil »."""
    first = label.split(" ", 1)[0]
    return label[:1].lower() + label[1:] if first[1:].islower() and first != "Body" else label


NBSP = "\u00a0"
# Dans une page : ce qui n'est pas du texte (balises, et l'intérieur de celles qu'on ne lit pas), ou le texte lui-même
_MARKUP = re.compile(r"<(script|style|textarea|code|pre)\b.*?</\1>|<[^>]*>|[^<]+", re.S | re.I)


def spaces(markup: str) -> str:
    """« un mot », Pourquoi ? 80 % : une ligne ne se coupe pas là (le pendant de static/js/typographie.js, pour les
    pages écrites ici). Le code et les attributs ne bougent pas."""

    def tidy(match: re.Match) -> str:
        part = match.group(0)
        if part.startswith("<"):
            return part
        return re.sub(r" (?=[»?!;:%])", NBSP, part.replace("« ", "«" + NBSP))

    return _MARKUP.sub(tidy, markup)
