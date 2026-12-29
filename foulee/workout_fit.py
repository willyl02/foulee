"""Une séance proposée par le coach, en fichier d'entraînement FIT (le format natif des montres Garmin).

Le fichier se copie dans le dossier ``GARMIN/NewFiles`` de la montre, branchée en USB : elle l'importe dans
ses entraînements. Chaque bloc devient une étape ; un bloc répété devient une boucle (l'effort, la récup, et
« répéter N fois »). Les % de VMA deviennent une fourchette d'allure, calculée avec la VMA de l'élève.
"""

from __future__ import annotations

import re
import unicodedata
import zlib
from datetime import datetime, timezone
from typing import Any

from garmin_fit_sdk import Decoder, Encoder, Stream
from garmin_fit_sdk.profile import Profile

from . import renfo_catalogue

MESG = Profile["mesg_num"]
PACE_SPORTS = {"course", "trail", "marche"}  # une allure n'a de sens qu'à pied
TOLERANCE = 0.03   # fourchette d'allure : ± 3 % de vitesse autour de la cible
SPORTS = {   # famille Foulée → (sport, sous-sport) FIT
    "course": ("running", "generic"), "trail": ("running", "trail"), "velo": ("cycling", "generic"),
    "natation": ("swimming", "lap_swimming"), "renfo": ("training", "strength_training"),
    "cardio": ("training", "cardio_training"), "souplesse": ("training", "yoga"),
    "marche": ("walking", "generic"), "autre": ("generic", "generic"),
}
INTENSITY = {"echauffement": "warmup", "calme": "cooldown", "corps": "active", "libre": "active"}
GENRE_NAMES = {"echauffement": "Échauffement", "calme": "Retour au calme", "corps": "Effort", "transition": "Transition",
               "libre": "Libre"}


# Un exercice « par côté » : une étape par côté, dans l'ordre où on les fait
SIDES = {"côté": ("côté gauche", "côté droit"), "jambe": ("jambe gauche", "jambe droite"),
         "bras": ("bras gauche", "bras droit"), "pied": ("pied gauche", "pied droit"),
         "main": ("main gauche", "main droite")}


def sides(block: dict) -> tuple[str, ...]:
    """Les étapes d'une série : une seule, ou une par côté (« 10 par jambe » : jambe gauche, puis jambe droite)."""
    return SIDES.get(block.get("cote") or "", ("",))


CHANGE = "Change de côté"


def change_min(block: dict) -> float:
    """Entre les deux côtés d'une série, le temps de se replacer (« cote_s »), en minutes : la montre décompte, puis lance l'autre."""
    return float(block.get("cote_s") or 0) / 60 if block.get("cote") in SIDES else 0.0


def boucle(item: dict, block: dict | None) -> dict | None:
    """Le bloc de renfo d'où vient cette étape (« boucle » : son numéro, ses tours, le repos après chacun), ou rien. Une séance
    proposée avant les blocs n'avait qu'un « circuit », de tous ses exercices."""
    if block is None or (block.get("genre") or "corps") != "corps":
        return None
    return block.get("boucle") or ({"no": 0, **item["circuit"]} if item.get("circuit") else None)


def fin_de_boucle(item: dict, blocks: list[dict], index: int) -> bool:
    """La dernière étape d'un bloc de renfo : après elle, le repos du tour, et le tour recommence."""
    after = boucle(item, blocks[index + 1] if index + 1 < len(blocks) else None)
    return after is None or after["no"] != boucle(item, blocks[index])["no"]


class WorkoutError(ValueError):
    pass


BRAND = "Foulée Coach - "   # devant le nom de chaque séance envoyée : on la reconnaît dans Garmin et dans Strava


def branded(title: str | None, limit: int) -> str:
    """« Ma routine #1 » → « Foulée Coach - Ma routine #1 » (une seule fois), à la longueur que Garmin accepte."""
    title = (title or "Séance du coach").strip()
    return (title if title.lower().startswith(BRAND.strip(" -").lower()) else BRAND + title)[:limit].rstrip()


def unbranded(title: str) -> str:
    """Le retour : « Foulée Coach - Ma routine #1 » → « Ma routine #1 ». Dans Foulée, on sait bien d'où elle vient."""
    return title[len(BRAND):].strip() or title if title.lower().startswith(BRAND.lower()) else title


def _pace(speed_ms: float) -> str:
    seconds = round(1000 / speed_ms)
    return f"{seconds // 60}:{seconds % 60:02d} /km"


def _duration(block: dict) -> tuple[str, int]:
    if block.get("duree_min"):
        return "time", round(float(block["duree_min"]) * 60 * 1000)        # millisecondes
    if block.get("distance_m"):
        return "distance", round(float(block["distance_m"]) * 100)          # centimètres
    return "open", 0                                                         # jusqu'au bouton « tour »


def _target(block: dict, sport: str, vma: float | None) -> tuple[dict, str]:
    """La cible de l'étape, et la même en clair pour la note."""
    if block.get("pct_vma") and vma and sport in PACE_SPORTS:
        speed = vma * float(block["pct_vma"]) / 100 / 3.6
        low, high = speed * (1 - TOLERANCE), speed * (1 + TOLERANCE)
        return ({"target_type": "speed", "target_value": 0,
                 "custom_target_value_low": round(low * 1000), "custom_target_value_high": round(high * 1000)},
                f"{block['pct_vma']:g} % VMA · {_pace(speed)}")
    if block.get("zone_fc"):
        zone = max(1, min(5, int(block["zone_fc"])))
        return {"target_type": "heart_rate", "target_value": zone}, f"zone FC {zone}"
    text = f"{block['pct_vma']:g} % VMA" if block.get("pct_vma") else ""
    return {"target_type": "open"}, text


def rest_intensity(sport: str | None) -> str:
    """En renfo, un repos : la montre compterait une « récupération » comme une série, avec ses répétitions à 0 kg.
    Ailleurs, une récupération : on y trotte."""
    return "rest" if sport == "renfo" else "recovery"


def intensity(genre: str, sport: str | None) -> str:
    """Ce que la montre fait d'une étape. Une transition (rejoindre la piste, souffler entre deux séries) est une récup : elle ne
    compte pas comme un effort."""
    return rest_intensity(sport) if genre == "transition" else INTENSITY.get(genre, "active")


def _rest_step(minutes: float, sport: str, text: str | None = None, name: str = "Récup") -> dict:
    return {"wkt_step_name": name, "intensity": rest_intensity(sport), "target_type": "open",
            "duration_type": "time" if minutes else "open",
            "duration_value": round(minutes * 60 * 1000) if minutes else 0,
            **({"notes": text[:80]} if text else {})}


def _effort_step(block: dict, sport: str, vma: float | None, side: str = "") -> dict:
    genre = block.get("genre") or "corps"
    kind, value = _duration(block)
    target, said = _target(block, sport, vma)
    notes = " · ".join(x for x in (side, said, block.get("note")) if x)
    step = {"wkt_step_name": (block.get("nom") or GENRE_NAMES.get(genre, "Étape"))[:32],
            "duration_type": kind, "duration_value": value, **target,
            "intensity": intensity(genre, sport), **({"notes": notes[:80]} if notes else {})}
    # Renfo : l'exercice de la base de Garmin (la montre l'affiche avec son animation), les répétitions qu'elle
    # compte quand le nombre est simple, et la charge
    ids = renfo_catalogue.fit_ids(block.get("garmin")) if block.get("garmin") else None
    if ids:
        step["exercise_category"], step["exercise_name"] = ids
        if block.get("reps") and kind == "open":
            step["duration_type"], step["duration_value"] = "reps", int(block["reps"])
    if block.get("charge_kg"):
        step["exercise_weight"], step["weight_display_unit"] = float(block["charge_kg"]), "kilogram"
    return step


def _efforts(block: dict, sport: str, vma: float | None) -> list[dict]:
    """Une série : une étape, ou une par côté avec le temps de changer."""
    out: list[dict] = []
    for side in sides(block):
        if out and change_min(block):
            out.append(_rest_step(change_min(block), sport, name=CHANGE))
        out.append(_effort_step(block, sport, vma, side))
    return out


def steps_for(item: dict, vma: float | None) -> list[dict]:
    sport = item.get("sport") or "course"
    steps: list[dict] = []
    blocks = item.get("blocs") or []
    loop_start: int | None = None
    for index, block in enumerate(blocks):
        reps = max(1, min(50, int(block.get("repetitions") or 1)))
        if circuit := boucle(item, block):
            # Un bloc de renfo : les exercices s'enchaînent, une série chacun (avec la transition), puis le tour se répète
            if loop_start is None:
                loop_start = len(steps)
            steps += _efforts(block, sport, vma)
            last = fin_de_boucle(item, blocks, index)
            if not last and (block.get("recup_min") or block.get("recup_libre")):
                steps.append(_rest_step(float(block.get("recup_min") or 0), sport, name="Transition"))
            if last:
                rest = float(circuit.get("repos_min") or 0)
                if rest:
                    steps.append(_rest_step(rest, sport, name="Repos du tour"))
                steps.append({"duration_type": "repeat_until_steps_cmplt", "duration_value": loop_start,
                              "target_type": "open", "target_value": max(2, min(10, int(circuit["tours"])))})
                loop_start = None
            continue
        first = len(steps)
        steps += _efforts(block, sport, vma)
        if reps > 1:
            rest = float(block.get("recup_min") or 0)
            if rest or block.get("recup_texte") or block.get("recup_libre"):
                steps.append(_rest_step(rest, sport, block.get("recup_texte")))
            steps.append({"duration_type": "repeat_until_steps_cmplt", "duration_value": first,
                          "target_type": "open", "target_value": reps})
    if not steps:
        raise WorkoutError("Cette séance n'a aucun bloc.")
    return steps


def build(item: dict, vma: float | None, *, created: datetime | None = None) -> bytes:
    """Le fichier FIT d'une séance proposée (``item`` : titre, sport, blocs, consigne)."""
    sport, sub_sport = SPORTS.get(item.get("sport") or "course", SPORTS["autre"])
    steps = steps_for(item, vma)
    created = created or datetime.now(timezone.utc)
    encoder = Encoder()
    encoder.write_mesg({"mesg_num": MESG["FILE_ID"], "type": "workout", "manufacturer": "development",
                        "product": 0, "serial_number": zlib.crc32(str(item.get("id", item.get("titre"))).encode()) or 1,
                        "time_created": created})
    workout = {"mesg_num": MESG["WORKOUT"], "sport": sport, "sub_sport": sub_sport,
               "wkt_name": branded(item.get("titre"), 40), "num_valid_steps": len(steps)}
    if sport == "swimming":
        workout.update({"pool_length": 25, "pool_length_unit": "metric"})
    if item.get("consigne"):
        workout["wkt_description"] = item["consigne"][:120]
    encoder.write_mesg(workout)
    for index, step in enumerate(steps):
        encoder.write_mesg({"mesg_num": MESG["WORKOUT_STEP"], "message_index": index, **step})
    return encoder.close()


def decode(data: bytes) -> dict[str, list[dict[str, Any]]]:
    """Relit un fichier (pour les tests, et pour vérifier ce qu'on donne à la montre)."""
    check = Decoder(Stream.from_byte_array(bytearray(data)))
    if not check.is_fit() or not check.check_integrity():
        raise WorkoutError("Fichier FIT invalide.")
    messages, errors = Decoder(Stream.from_byte_array(bytearray(data))).read(convert_datetimes_to_dates=False)
    if errors:
        raise WorkoutError(f"Fichier FIT illisible : {errors[0]}")
    return messages


def file_name(item: dict) -> str:
    """« 2026-11-14-seuil-3-x-10-min.fit » : sans accents ni espaces, pour toutes les montres."""
    title = unicodedata.normalize("NFKD", item.get("titre") or "seance").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:40] or "seance"
    return f"{item.get('date', '')}-{slug}.fit".lstrip("-")
