"""Les réglages du service en ligne, choisis par l'administrateur (page /admin) : ils valent pour tous les comptes.

Gardés dans la base du relais (table « meta », clé « service »), en JSON ; chaque valeur est contrôlée à l'écriture
et relue avec ses valeurs par défaut (un réglage absent ou illisible reprend la sienne).

- Réglages du club pour tous : ce qui part dans les nouveaux comptes et avec « Diffuser » (application partenaire,
  sites externes, club, logos).
- Inscriptions : ouvertes ou fermées, validation de chaque nouveau compte par l'administrateur, durée des codes,
  codes créés par les coachs eux-mêmes.
- Fonctions proposées en ligne : clé API Garmin personnelle, Withings, calendrier d'entraînement, connecteur Claude, parcours,
  montres COROS.
- Synchro automatique des espaces : en marche ou non, délai minimal entre deux synchros d'un même compte.
- Version du serveur : bêta ou stable (canal des mises à jour automatiques, scripts/maj_serveur.py), ou celle de
  /etc/default/foulee (FOULEE_CANAL) tant que l'administrateur n'a rien choisi. Le choix est aussi écrit dans
  DONNEES/canal-maj, que la mise à jour (root) lit sans ouvrir la base.
- Nouveautés en test (la bêta légère) : chacune fermée, à l'administrateur seul, aux testeurs ou ouverte à tous. Testeur : chaque
  compte le choisit dans ses Réglages (« Version bêta »), l'administrateur le voit et peut le changer ; il l'est
  toujours lui-même. Une nouveauté validée passe dans les fonctions (le connecteur
  Claude, claude_en_ligne.py, le 30 novembre 2026 ; les parcours, dossier parcours/, le 25 décembre ; les
  montres COROS, coros.py, le 28). En test : rien pour l'instant.
- Annonce du club : un bandeau en haut de l'Accueil de tous, jusqu'à une date.
- Maintenance : seul l'administrateur entre ; les autres voient un message (la réception Garmin continue).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

KEY = "service"
SHARED = ("partenaire", "sites_externes", "club", "logos")   # ce que « Diffuser » peut envoyer
FEATURES = ("cle_garmin", "withings", "calendrier", "claude", "parcours", "coros")  # fonctions que l'administrateur peut retirer
PREVIEWS: tuple[str, ...] = ()                               # nouveautés en test, et à qui elles sont ouvertes
PREVIEW_LEVELS = ("non", "admin", "testeurs", "tous")
SYNC_FLOOR = (30, 720)                                       # délai minimal choisi : de 30 minutes à 12 heures
CODE_DAYS = (1, 30)
MAX_TEXT = 300
MAX_MAINTENANCE = 300

DEFAULTS: dict[str, Any] = {
    "diffusion": list(SHARED),
    "diffusion_choix": {"sites": None, "logos": None, "champs": None},   # sites, logos, infos du club choisis (None : tous)
    "inscriptions": True,
    "validation": False,
    "codes_jours": 7,
    "coachs_invitent": True,
    "cle_garmin": True,
    "withings": True,
    "calendrier": True,
    "synchro_auto": True,
    "synchro_min": 30,
    "annonce": None,
    "maintenance": False,
    "message_maintenance": "",
    "claude": True,
    "parcours": True,     # à l'essai, c'était « admin », « testeurs »… : une telle valeur, encore en base, est ignorée
    "coros": True,        # … de même pour les montres COROS
    "canal": "",          # version du serveur : "beta", "stable", ou "" (celle de /etc/default/foulee)
}
CHANNELS = ("beta", "stable")
CHANNEL_FILE = "canal-maj"


class ServiceError(ValueError):
    """Réglage refusé, expliqué en français."""


# Relus à chaque requête de l'appli en ligne (maintenance, fonctions) : gardés quelques secondes en mémoire
_CACHE: dict[str, Any] = {}
_LOCK = threading.Lock()
CACHE_SECONDS = 10


def _read(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (KEY,)).fetchone()
    try:
        saved = json.loads(row["value"]) if row else {}
    except (TypeError, ValueError):
        saved = {}
    return saved if isinstance(saved, dict) else {}


def get(conn: sqlite3.Connection) -> dict:
    """Tous les réglages, chacun contrôlé (une valeur abîmée reprend sa valeur par défaut)."""
    saved = _read(conn)
    out = dict(DEFAULTS)
    for key, value in saved.items():
        if key not in DEFAULTS:
            continue
        try:
            out[key] = _clean(key, value)
        except ServiceError:
            pass
    return out


def cached(conn_factory) -> dict:
    """Les réglages, relus au plus toutes les 10 secondes (``conn_factory`` : store.session)."""
    with _LOCK:
        if _CACHE.get("at", 0) > time.monotonic() - CACHE_SECONDS and "value" in _CACHE:
            return _CACHE["value"]
    with conn_factory() as conn:
        value = get(conn)
    with _LOCK:
        _CACHE.update(at=time.monotonic(), value=value)
    return value


def forget_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def update(conn: sqlite3.Connection, payload: dict) -> dict:
    """Change les réglages donnés (les autres ne bougent pas) ; ServiceError si une valeur est refusée."""
    if not isinstance(payload, dict):
        raise ServiceError("Réglages illisibles.")
    saved = _read(conn)
    for key, value in payload.items():
        if key not in DEFAULTS:
            raise ServiceError(f"Réglage inconnu : {key}.")
        saved[key] = _clean(key, value)
    conn.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (KEY, json.dumps(saved, ensure_ascii=False)))
    forget_cache()
    return get(conn)


def write_channel(folder: Path, value: str) -> None:
    """Le canal choisi, pour la mise à jour automatique (root, qui ne doit pas ouvrir la base du relais)."""
    target = folder / CHANNEL_FILE
    if value in CHANNELS:
        temp = target.with_suffix(".tmp")
        temp.write_text(value + "\n", encoding="utf-8")
        temp.replace(target)
    else:
        target.unlink(missing_ok=True)


def server_channel(settings: dict) -> tuple[str, str]:
    """(canal suivi, d'où il vient : "administration" ou "serveur")."""
    if settings.get("canal") in CHANNELS:
        return settings["canal"], "administration"
    value = os.environ.get("FOULEE_CANAL")
    return (value if value in CHANNELS else "stable"), "serveur"


def _bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise ServiceError(f"{label} : oui ou non.")
    return value


def _int(value: Any, bounds: tuple[int, int], label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ServiceError(f"{label} : un nombre.") from None
    if not bounds[0] <= number <= bounds[1]:
        raise ServiceError(f"{label} : entre {bounds[0]} et {bounds[1]}.")
    return number


def _text(value: Any, limit: int, label: str) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        raise ServiceError(f"{label} : {limit} caractères au plus.")
    return text


def _clean(key: str, value: Any) -> Any:
    if key == "diffusion":
        if not isinstance(value, list) or any(item not in SHARED for item in value):
            raise ServiceError("Diffusion : application partenaire, sites externes, club ou logos.")
        return [item for item in SHARED if item in value]
    if key == "diffusion_choix":
        if not isinstance(value, dict):
            raise ServiceError("Choix de diffusion illisible.")
        out = {}
        for name in ("sites", "logos", "champs"):
            items = value.get(name)
            if items is not None and (not isinstance(items, list) or len(items) > 200
                                      or not all(isinstance(i, str) and 0 < len(i) <= 40 for i in items)):
                raise ServiceError("Choix de diffusion illisible.")
            out[name] = None if items is None else list(dict.fromkeys(items))
        return out
    if key == "codes_jours":
        return _int(value, CODE_DAYS, "Durée des codes d'inscription (jours)")
    if key == "synchro_min":
        return _int(value, SYNC_FLOOR, "Délai minimal de la synchro automatique (minutes)")
    if key == "annonce":
        return _announcement(value)
    if key == "message_maintenance":
        return _text(value, MAX_MAINTENANCE, "Message de maintenance")
    if key == "canal":
        if value not in ("", *CHANNELS):
            raise ServiceError("Version du serveur : bêta (beta) ou stable (stable).")
        return value
    if key in PREVIEWS:
        if value not in PREVIEW_LEVELS:
            raise ServiceError("Nouveauté en test : fermée (non), à toi seul (admin), aux testeurs (testeurs) ou à tous (tous).")
        return value
    return _bool(value, {"inscriptions": "Inscriptions ouvertes", "validation": "Validation des nouveaux comptes",
                         "coachs_invitent": "Codes créés par les coachs", "cle_garmin": "Clé API Garmin personnelle",
                         "withings": "Withings", "calendrier": "Calendrier d'entraînement", "claude": "Connecteur Claude", "parcours": "Parcours",
                         "coros": "Montres COROS",
                         "synchro_auto": "Synchro automatique", "maintenance": "Maintenance"}[key])


def _announcement(value: Any) -> dict | None:
    """{"texte", "lien" (facultatif, https), "jusqu_au" (facultatif, AAAA-MM-JJ)} ; None ou texte vide : pas d'annonce.
    Chaque nouvelle annonce a son identifiant : celle qu'un coureur a fermée ne revient pas, la suivante si."""
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise ServiceError("Annonce illisible.")
    text = _text(value.get("texte"), MAX_TEXT, "Annonce")
    if not text:
        return None
    link = str(value.get("lien") or "").strip()
    if link:
        refused = ServiceError("Lien de l'annonce : une adresse https://…")
        if "://" not in link:
            if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:(?!\d)", link):  # « javascript:… », « mailto:… »
                raise refused
            link = "https://" + link
        parts = urlsplit(link)
        if (parts.scheme != "https" or not re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", parts.netloc or "")
                or any(c.isspace() for c in link) or len(link) > 500):
            raise refused
        link = parts.geturl()
    until = str(value.get("jusqu_au") or "").strip() or None
    if until:
        try:
            date.fromisoformat(until)
        except ValueError:
            raise ServiceError("Date de fin de l'annonce illisible.") from None
    ident = str(value.get("id") or "")
    if not (ident.startswith("a") and ident[1:].isalnum() and len(ident) <= 20):
        ident = "a" + secrets.token_hex(4)
    return {"id": ident, "texte": text, "lien": link or None, "jusqu_au": until}


def active_announcement(settings: dict, today: date | None = None) -> dict | None:
    item = settings.get("annonce")
    if not item:
        return None
    if item.get("jusqu_au") and item["jusqu_au"] < (today or date.today()).isoformat():  # noqa: DTZ011 (jour du club)
        return None
    return item


def enabled(settings: dict, feature: str) -> bool:
    return bool(settings.get(feature, True))


def is_tester(account: dict | None) -> bool:
    return bool(account and (account.get("testeur") or account.get("admin")))


def open_to(settings: dict, feature: str, account: dict | None) -> bool:
    """Une nouveauté en test est-elle ouverte à ce compte ? (« testeurs » : les testeurs et l'administrateur)"""
    level = settings.get(feature, DEFAULTS.get(feature))
    if level == "admin":
        return bool(account and account.get("admin"))
    return level == "tous" or (level == "testeurs" and is_tester(account))


# Les adresses de l'interface que ferme chaque fonction retirée
FEATURE_PATHS = {
    "cle_garmin": ("/api/cle",),
    "withings": ("/api/withings", "/withings/"),
    "calendrier": ("/api/calendrier",),
    "parcours": ("/api/parcours",),
    "coros": ("/api/en-ligne/coros",),
}
PREVIEW_PATHS: dict[str, tuple[str, ...]] = {}   # … et celles d'une nouveauté pas encore ouverte
FEATURE_SOURCES = {"cle_garmin": "garmin", "withings": "withings", "calendrier": "calendrier"}


def closed_path(settings: dict, path: str, account: dict | None = None) -> bool:
    if any(path.startswith(prefixes) and not open_to(settings, name, account) for name, prefixes in PREVIEW_PATHS.items()):
        return True
    return any(path.startswith(prefix) for feature, prefixes in FEATURE_PATHS.items()
               if not enabled(settings, feature) for prefix in prefixes)


def disabled_sources(settings: dict) -> set[str]:
    return {source for feature, source in FEATURE_SOURCES.items() if not enabled(settings, feature)}
