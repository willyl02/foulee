"""Le déroulé d'une séance, écrit en clair : le commentaire de la séance dans Garmin Connect.

Son calendrier ne montre que le nom. Sans ce texte, « Seuil 3 × 10 min » y est une boîte noire : ni échauffement, ni allures, ni
récups. Une ligne par bloc, puis la consigne :

    Environ 1 h 04
    • Échauffement : 20 min à 6:09 /km (65 % VMA)
    • Seuil : 3 × 10 min à 4:33 /km (88 % VMA), récup 2 min trot
    • Retour au calme : 10 min à 6:40 /km (60 % VMA)

Le point en tête de ligne sépare encore les blocs là où les retours à la ligne ne s'afficheraient pas.
"""

from __future__ import annotations

import re
from typing import Any

from . import appariement
from .workout_fit import GENRE_NAMES, PACE_SPORTS, boucle, change_min

LIMIT = 1024          # caractères : au-delà, Garmin coupe le commentaire
SIDES = {"côté": "côté", "jambe": "jambe", "bras": "bras", "pied": "pied", "main": "main"}


def temps(minutes: float) -> str:
    """45 s · 1 min 30 · 25 min · 1 h 05"""
    seconds = round(float(minutes) * 60)
    if seconds < 60:
        return f"{seconds} s"
    whole, rest = divmod(seconds, 60)
    if whole >= 60:
        return f"{whole // 60} h {whole % 60:02d}" if whole % 60 else f"{whole // 60} h"
    return f"{whole} min {rest:02d}" if rest else f"{whole} min"


def _metres(meters: float, repeated: bool) -> str:
    if repeated and meters < 5000 or meters < 1000:
        return f"{round(meters)} m"
    return f"{meters / 1000:g} km".replace(".", ",")


def _effort(block: dict, sport: str, vma: float | None) -> str:
    if pct := block.get("pct_vma"):
        if vma and sport in PACE_SPORTS:
            seconds = round(3600 / (vma * float(pct) / 100))
            return f" à {seconds // 60}:{seconds % 60:02d} /km ({pct:g} % VMA)"
        return f" à {pct:g} % VMA"
    return f" en zone FC {block['zone_fc']:g}" if block.get("zone_fc") else ""


def _rest(block: dict, always: bool = False) -> str:
    if not always and int(block.get("repetitions") or 1) < 2:
        return ""
    how = f" {block['recup_texte']}" if block.get("recup_texte") else ""
    if block.get("recup_min"):
        return f", récup {temps(block['recup_min'])}{how}"
    return ", récup à la touche Lap" if block.get("recup_libre") else f", récup{how}" if how else ""


def _line(block: dict, sport: str, vma: float | None, circuit: bool = False) -> str:
    genre, reps = block.get("genre") or "corps", int(block.get("repetitions") or 1)
    name = str(block.get("nom") or GENRE_NAMES.get(genre, "Effort")).strip()
    notes = [x.strip() for x in str(block.get("note") or "").split(" · ") if x.strip()]
    side = f" par {SIDES[block['cote']]}" if block.get("cote") in SIDES else ""
    if block.get("duree_min"):
        size = temps(block["duree_min"]) + side
    elif block.get("distance_m"):
        size = _metres(float(block["distance_m"]), reps > 1)
    elif block.get("libre") and notes and sport == "renfo":
        size = notes.pop(0)                                    # « 12 répétitions », ce que la montre compte
    else:
        size = ""
    if sport == "renfo":                                       # la charge, avec la dose : « 3 × 12 répétitions, 20 kg »
        size, notes = ", ".join([size, *notes]) if size else ", ".join(notes), []
    dose = (f"{reps} × {size}" if reps > 1 else size) if size else \
        f"{reps} fois, à la touche Lap" if reps > 1 else "jusqu'à la touche Lap"
    text = f"{dose}{_effort(block, sport, vma)}{_rest(block) if not circuit else ''}"
    text += "".join(f". {note}" for note in notes)
    # « 400 m : 10 × 400 m » se répète : un nom qui n'est qu'une mesure ne s'écrit pas
    return text if re.match(r"\d", name) else f"{name} : {text}"


def lignes(item: dict[str, Any], vma: float | None) -> list[str]:
    """Une ligne par étape de la séance (``item`` : sport, blocs). Un bloc de renfo s'annonce avec ses tours, et ses exercices
    portent un tiret : on voit où il finit."""
    sport = item.get("sport") or "course"
    out: list[str] = []
    number, inside = 0, None
    blocks = item.get("blocs") or []
    for block in blocks:
        loop = boucle(item, block)
        change = ""
        if loop and loop["no"] != inside:
            number += 1
            pause = f", {temps(loop['repos_min'])} de repos après chacun" if loop.get("repos_min") else ""
            inner = next((b for b in blocks if b.get("cote_s") and (boucle(item, b) or {}).get("no") == loop["no"]), {})
            out.append(f"• Bloc {number} : {int(loop['tours'])} tours{pause}{_change(inner)}")
        elif not loop:
            change = _change(block)
        inside = loop["no"] if loop else None
        out.append(f"{'–' if loop else '•'} {_line(block, sport, vma, bool(loop))}{change}")
    return out


def _change(block: dict) -> str:
    return f", {temps(change_min(block))} pour changer de côté" if change_min(block) else ""


def commentaire(item: dict[str, Any], vma: float | None, *, avant: str | None = None, en_plus: float = 0) -> str | None:
    """Le commentaire de la séance : sa durée, ses blocs, puis la consigne. ``avant`` : le nom entier, quand Garmin le coupe ;
    ``en_plus`` : les minutes que la montre ajoute à la séance (coros.seance.build)."""
    blocks, sport = item.get("blocs") or [], item.get("sport") or "course"
    if not blocks:
        return item.get("consigne") or None
    lines = [avant] if avant else []
    # la durée se calcule sans deviner : pas d'effort « jusqu'à la touche Lap », ni de distance hors de la course à pied
    known = all(b.get("duree_min") or b.get("genre") == "transition" or (b.get("distance_m") and sport in PACE_SPORTS) for b in blocks)
    if known and not item.get("circuit") and (minutes := round(appariement.estimated_minutes(blocks, vma) + en_plus)):
        lines.append(f"Environ {temps(minutes)}")
    lines += lignes(item, vma)
    if item.get("consigne"):
        lines += ["", str(item["consigne"]).strip()]
    text = "\n".join(lines)
    return text if len(text) <= LIMIT else text[:LIMIT - 1].rstrip() + "…"
