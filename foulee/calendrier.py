"""Calendrier d'entraînement : les séances prévues et les courses d'un agenda iCal, lu par son lien de
publication (calendrier Garmin Connect publié, adresse secrète d'un agenda Google, calendrier du club…).

Le lien donne le calendrier à quiconque le connaît : il va dans le coffre, comme la clé Garmin, et ne sort
jamais vers l'interface (seulement une version masquée), ni vers Claude, ni dans les exports des réglages,
ni dans les messages d'erreur ou le journal.

Le calendrier publié par Garmin Connect ne contient que ce qui vient : les séances prévues (journée entière,
au nom de l'entraînement) et les événements (courses : heure, lieu). Foulée garde donc les jours passés tels
qu'il les a lus, pour dire ensuite « fait » ou « manqué », et remplace le reste à chaque lecture. Un agenda
qui publie aussi son passé (Google…) est remplacé sur toute la période qu'il couvre.

Quelques jours sans lecture (ordinateur éteint, sauvegarde ancienne remise en place) laissent donc un trou que Garmin
ne rendra jamais : fill_gaps le comble avec les séances suivies sur la montre, dont l'activité garde le nom.
"""

from __future__ import annotations

import contextvars
import html
import json
import logging
import re
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from urllib.parse import urlsplit

from . import __version__, appariement, config, db, esquisse, metrics, reseau, vault

LOG = logging.getLogger("foulee.calendrier")

SECRET = "calendrier"
COROS = "coros_calendrier"     # là dès que la montre COROS est reliée : quand son calendrier a été lu (vide : pas encore)
REFUSED = "calendrier_refus"  # le lien ne répond plus (publication annulée) : il faut en coller un nouveau
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 30
WINDOW_BACK = 400      # récurrences dépliées : jusqu'à 400 jours en arrière…
WINDOW_AHEAD = 400     # …et 400 jours en avant
HISTORY_DAYS = 800     # séances prévues passées gardées (pour « fait » ou « manqué »)
MAX_OCCURRENCES = 500  # au plus par événement récurrent


class CalendarError(Exception):
    """Erreur de lecture du calendrier, expliquée en français (jamais le lien dedans : il est secret)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status
        self.detail = ""
        # 404 / 410 : la publication a été annulée, réessayer ne sert à rien tant qu'on n'a pas un nouveau lien
        self.access_refused = status in (404, 410)


# ------------------------------------------------------------------ le lien
def clean_url(text: Any) -> str:
    value = str(text or "").strip().strip("\"'«»<> ")
    if not value:
        raise ValueError("Colle le lien du calendrier : il commence par https:// ou webcal://.")
    if not re.match(r"(?i)(https?|webcals?)://", value):
        raise ValueError("Ce texte n'est pas un lien de calendrier : il doit commencer par https:// (ou webcal://).")
    if re.search(r"\s", value):
        raise ValueError("Le lien ne doit pas contenir d'espace : recopie-le d'un seul bloc.")
    if value.lower().startswith("webcals://"):
        value = "https://" + value[len("webcals://"):]
    if value.lower().startswith("webcal://"):
        value = "https://" + value[len("webcal://"):]
    scheme, host = "", None
    try:
        parts = urlsplit(value)
        scheme, host = parts.scheme.lower(), parts.hostname
    except ValueError:
        pass
    if scheme not in ("http", "https") or not host:
        raise ValueError("Ce texte n'est pas un lien de calendrier : il doit commencer par https:// (ou webcal://).")
    if len(value) > 2000:
        raise ValueError("Ce lien est trop long pour un lien de calendrier.")
    return value


def masked(url: str | None) -> str:
    """« connect.garmin.com/…052b » : de quoi reconnaître le lien sans le révéler."""
    if not url:
        return ""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        host = ""
    tail = re.sub(r"[^0-9A-Za-z]", "", url)[-4:]
    return f"{host}/…{tail}"


def load_url() -> str | None:
    return vault.get_secret(SECRET)


def linked() -> bool:
    return bool(load_url())


def mine(conn: sqlite3.Connection) -> bool:
    """Un calendrier à soi : le lien d'un agenda, ou celui qui vient avec une montre COROS."""
    return linked() or db.get_meta(conn, COROS) is not None


def save_url(url: str) -> str:
    return vault.set_secret(SECRET, url)


def forget_url() -> None:
    vault.delete_secret(SECRET)


# ---------------------------------------------------------------- lecture
_READING = contextvars.ContextVar("calendrier_lecture", default=False)


class _HideLink(logging.Filter):
    """Pendant la lecture du calendrier, urllib3 ne note rien : ses messages de débogage recopient l'adresse
    demandée, c'est-à-dire le lien secret."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not _READING.get()


for _name in ("urllib3.connectionpool", "urllib3.connection", "urllib3.util.retry", "urllib3.response", "requests"):
    logging.getLogger(_name).addFilter(_HideLink())


def fetch(url: str) -> str:
    """Télécharge le calendrier (texte iCal). Les messages d'erreur ne contiennent jamais le lien."""
    token = _READING.set(True)
    try:
        return _fetch(url)
    finally:
        _READING.reset(token)


def _fetch(url: str) -> str:
    headers = {"User-Agent": f"Foulee/{__version__} (calendrier iCal)",
               "Accept": "text/calendar, text/plain;q=0.8, */*;q=0.5"}
    try:
        response = reseau.get(url, headers=headers, timeout=TIMEOUT, stream=True)
    except reseau.InternalAddress:
        raise CalendarError("Ce lien mène à une adresse interne, pas à un calendrier publié sur Internet : colle le lien "
                            "de publication de ton agenda.") from None
    except Exception as exc:  # le message d'origine (requests, urllib3) recopie l'adresse : jamais affiché
        raise CalendarError(f"Calendrier injoignable ({type(exc).__name__}) : vérifie la connexion à Internet, "
                            "puis réessaie.") from None
    with response:
        code = response.status_code
        if code in (404, 410):
            raise CalendarError(f"Le lien du calendrier ne répond plus (HTTP {code}) : la publication a peut-être été "
                                "annulée. Publie de nouveau le calendrier, puis colle le nouveau lien.", code)
        if code in (401, 403):
            raise CalendarError(f"Accès refusé au calendrier (HTTP {code}) : ce lien n'est pas public. Il faut le lien "
                                "de publication (ou l'adresse secrète au format iCal).", code)
        if code >= 400:
            raise CalendarError(f"Le serveur du calendrier répond une erreur (HTTP {code}) : réessaie plus tard.", code)
        chunks, size = [], 0
        deadline = time.monotonic() + 2 * TIMEOUT  # un serveur qui envoie au compte-gouttes ne bloque pas la synchro
        try:
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise CalendarError("Calendrier trop volumineux (plus de 5 Mo) : est-ce bien un agenda "
                                        "d'entraînement ?")
                if time.monotonic() > deadline:
                    raise CalendarError("Le serveur du calendrier répond trop lentement : réessaie plus tard.")
                chunks.append(chunk)
        except CalendarError:
            raise
        except Exception as exc:
            raise CalendarError(f"Lecture du calendrier interrompue ({type(exc).__name__}) : réessaie plus tard.") \
                from None
        charset = re.search(r"charset=\"?([\w-]+)", response.headers.get("Content-Type", ""), re.I)
    raw = b"".join(chunks)
    try:
        text = raw.decode(charset.group(1) if charset else "utf-8")
    except (LookupError, UnicodeDecodeError):
        text = raw.decode("latin-1")
    if "BEGIN:VCALENDAR" not in text.lstrip("﻿")[:4096].upper():
        raise CalendarError("Ce lien ne donne pas un calendrier iCal : vérifie que tu as copié le lien de publication "
                            "(il commence souvent par webcal://, ou finit par .ics).")
    return text


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw)
    return lines


def _split(line: str) -> tuple[str, dict[str, str], str]:
    """« DTSTART;TZID=Europe/Paris:20261205T100000 » → (« DTSTART », {« TZID »: …}, « 20261205T100000 »)."""
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            head, value = line[:index], line[index + 1:]
            break
    else:
        return line.strip().upper(), {}, ""
    parts = re.split(r';(?=(?:[^"]*"[^"]*")*[^"]*$)', head)
    params = {}
    for part in parts[1:]:
        if "=" in part:
            key, val = part.split("=", 1)
            params[key.strip().upper()] = val.strip().strip('"')
    return parts[0].strip().upper(), params, value


def _text(value: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value).strip()


def _plain(value: str) -> str:
    """Description d'agenda parfois en HTML (Google) : du texte simple, avec ses retours à la ligne."""
    text = re.sub(r"<\s*(br|/p|/div|/li)\s*/?>", "\n", value, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _zone(name: str | None):
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name.strip())
    except Exception:  # fuseau inconnu (nom Microsoft…) : l'heure est gardée telle quelle
        return None


def _when(value: str, params: dict[str, str], home) -> tuple[datetime | date, bool]:
    """Date (journée entière) ou heure locale. Une heure UTC (« Z ») passe à l'heure du calendrier ; une heure
    avec fuseau (TZID) reste l'heure affichée par l'agenda (une course à 10:00 reste à 10:00)."""
    text = value.strip()
    if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", text):
        return date(int(text[:4]), int(text[4:6]), int(text[6:8])), True
    match = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?(Z?)", text)
    if not match:
        raise ValueError(text)
    moment = datetime(*(int(match.group(i)) for i in range(1, 6)), int(match.group(6) or 0))
    if match.group(7):
        utc = moment.replace(tzinfo=timezone.utc)
        moment = (utc.astimezone(home) if home else utc.astimezone()).replace(tzinfo=None)
    return moment, False


def _duration(text: str) -> timedelta | None:
    match = re.fullmatch(r"([+-]?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", text.strip())
    if not match:
        return None
    sign = -1 if match.group(1) == "-" else 1
    w, d, h, m, s = (int(match.group(i) or 0) for i in range(2, 7))
    return sign * timedelta(weeks=w, days=d, hours=h, minutes=m, seconds=s)


def _day(moment: datetime | date) -> date:
    return moment.date() if isinstance(moment, datetime) else moment


DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def _add_months(day: date, months: int) -> date | None:
    year, month = divmod(day.month - 1 + months, 12)
    try:
        return day.replace(year=day.year + year, month=month + 1)
    except ValueError:  # 31 d'un mois de 30 jours : pas d'occurrence ce mois-là
        return None


def _weekdays_of_month(year: int, month: int, weekday: int, nth: int | None) -> list[date]:
    first = date(year, month, 1)
    days = [first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * k) for k in range(5)]
    days = [d for d in days if d.month == month]
    if nth is None:
        return days  # « tous les lundis du mois »
    if 0 < nth <= len(days):
        return [days[nth - 1]]
    if 0 < -nth <= len(days):
        return [days[nth]]
    return []


def _recur(start: datetime | date, rule: str, stop: date) -> Iterable[datetime | date]:
    """Occurrences d'une règle RRULE courante (DAILY, WEEKLY, MONTHLY, YEARLY ; INTERVAL, COUNT, UNTIL, BYDAY,
    BYMONTHDAY), dans l'ordre, jusqu'à ``stop``. Les règles plus rares donnent au moins la première date."""
    parts = dict(p.split("=", 1) for p in rule.upper().split(";") if "=" in p)
    freq = parts.get("FREQ", "")
    interval = int(parts["INTERVAL"]) if parts.get("INTERVAL", "").isdigit() and int(parts["INTERVAL"]) > 0 else 1
    count = int(parts["COUNT"]) if parts.get("COUNT", "").isdigit() else None
    until = None
    if parts.get("UNTIL"):
        try:
            until = _day(_when(parts["UNTIL"], {}, None)[0])
        except ValueError:
            until = None
    byday = [d.strip() for d in parts.get("BYDAY", "").split(",") if d.strip()]
    bymonthday = [int(d) for d in parts.get("BYMONTHDAY", "").split(",") if re.fullmatch(r"-?\d{1,2}", d.strip())]
    clock = start.time() if isinstance(start, datetime) else None
    first = _day(start)
    produced = 0

    def at(day: date):
        return datetime.combine(day, clock) if clock else day

    def over(day: date) -> bool:
        return (count is not None and produced >= count) or (until is not None and day > until) or day > stop

    if freq == "DAILY":
        day = first
        while not over(day):
            produced += 1
            yield at(day)
            day += timedelta(days=interval)
    elif freq == "WEEKLY":
        weekdays = sorted({DAYS.index(d[-2:]) for d in byday if d[-2:] in DAYS} or {first.weekday()})
        week = first - timedelta(days=first.weekday())
        while week <= stop:
            for weekday in weekdays:
                day = week + timedelta(days=weekday)
                if day < first:
                    continue
                if over(day):
                    return
                produced += 1
                yield at(day)
            week += timedelta(weeks=interval)
    elif freq == "MONTHLY":
        step = 0
        while True:
            anchor = _add_months(first.replace(day=1), step)
            if anchor is None or anchor > stop:
                return
            days: set[date] = set()
            for spec in byday:
                match = re.fullmatch(r"([+-]?\d)?(MO|TU|WE|TH|FR|SA|SU)", spec)
                if match:
                    nth = int(match.group(1)) if match.group(1) else None
                    days.update(_weekdays_of_month(anchor.year, anchor.month, DAYS.index(match.group(2)), nth))
            for number in bymonthday:
                try:
                    days.add(anchor.replace(day=number) if number > 0 else
                             _add_months(anchor, 1) - timedelta(days=-number))
                except (ValueError, TypeError):
                    pass
            if not byday and not bymonthday:
                same = _add_months(first, step)
                if same:
                    days.add(same)
            for day in sorted(days):
                if day < first:
                    continue
                if over(day):
                    return
                produced += 1
                yield at(day)
            step += interval
    elif freq == "YEARLY":
        step = 0
        while first.year + step <= stop.year:
            try:
                day = first.replace(year=first.year + step)
            except ValueError:  # 29 février
                step += interval
                continue
            if over(day):
                return
            produced += 1
            yield at(day)
            step += interval
    else:
        yield start


def _order(event: dict) -> tuple:
    """Journées entières d'abord, puis les heures fixes dans l'ordre."""
    start = event["start"]
    timed = isinstance(start, datetime)
    return _day(start), timed, start.time() if timed else datetime.min.time()


def parse_feed(text: str, today: date | None = None) -> tuple[list[dict], dict]:
    """Événements d'un calendrier iCal (titre, début, fin, lieu, description) et ce qu'on sait du calendrier
    (nom, publié par Garmin Connect ou non)."""
    today = today or date.today()
    lines = _unfold(text)
    info: dict[str, Any] = {"nom": None, "garmin": False}
    home = None
    for line in lines[:60]:
        name, _, value = _split(line)
        if name == "BEGIN" and value.upper() == "VEVENT":
            break
        if name == "PRODID":
            info["garmin"] = "garmin" in value.lower()
        elif name == "X-WR-TIMEZONE":
            home = _zone(value)
        elif name == "X-WR-CALNAME":
            info["nom"] = _text(value)[:80] or None
    blocks: list[dict] = []
    current: dict | None = None
    depth = 0
    for line in lines:
        name, params, value = _split(line)
        if name == "BEGIN":
            if value.upper() == "VEVENT" and current is None:
                current = {"props": {}, "exdates": [], "params": {}}
                depth = 0
            elif current is not None:
                depth += 1  # VALARM… dans l'événement : ignoré
            continue
        if name == "END":
            if current is not None and depth:
                depth -= 1
            elif current is not None and value.upper() == "VEVENT":
                blocks.append(current)
                current = None
            continue
        if current is None or depth:
            continue
        if name == "EXDATE":
            for part in value.split(","):
                try:
                    current["exdates"].append(_day(_when(part, params, home)[0]))
                except ValueError:
                    pass
            continue
        current["props"][name] = value
        current["params"][name] = params
    moved: dict[str, set[date]] = {}  # occurrences d'une série modifiées à part (RECURRENCE-ID)
    for block in blocks:
        props = block["props"]
        if "RECURRENCE-ID" in props and props.get("UID"):
            try:
                moved.setdefault(props["UID"], set()).add(
                    _day(_when(props["RECURRENCE-ID"], block["params"]["RECURRENCE-ID"], home)[0]))
            except ValueError:
                pass
    events: list[dict] = []
    window = (today - timedelta(days=WINDOW_BACK), today + timedelta(days=WINDOW_AHEAD))
    for block in blocks:
        props, params = block["props"], block["params"]
        if props.get("STATUS", "").upper() == "CANCELLED" or "DTSTART" not in props:
            continue
        try:
            start, all_day = _when(props["DTSTART"], params["DTSTART"], home)
        except ValueError:
            continue
        end = None
        if "DTEND" in props:
            try:
                end = _when(props["DTEND"], params["DTEND"], home)[0]
            except ValueError:
                end = None
        elif "DURATION" in props:
            span = _duration(props["DURATION"])
            end = start + span if span else None
        length = end - start if end is not None and type(end) is type(start) and end > start else None
        base = {
            "uid": props.get("UID", ""), "title": " ".join(_text(props.get("SUMMARY", "")).split()) or "Sans titre",
            "description": _plain(_text(props.get("DESCRIPTION", ""))) or None,
            "location": _text(props.get("LOCATION", "")) or None, "all_day": all_day, "garmin": info["garmin"],
        }
        if props.get("RRULE") and "RECURRENCE-ID" not in props:
            skip = set(block["exdates"]) | moved.get(props.get("UID", ""), set())
            kept = 0
            for occurrence in _recur(start, props["RRULE"], window[1]):
                day = _day(occurrence)
                if day in skip or day < window[0]:
                    continue
                events.append({**base, "start": occurrence, "end": occurrence + length if length else None})
                kept += 1
                if kept >= MAX_OCCURRENCES:
                    break
        else:
            events.append({**base, "start": start, "end": start + length if length else None})
    events.sort(key=_order)
    return events, info


def parse(text: str, today: date | None = None) -> list[dict]:
    return parse_feed(text, today)[0]


# ------------------------------------------------------------- classement
RACE_WORDS = re.compile(
    r"\b(trail|marathon|semi|ultra|cross\b|corrida|triathlon|duathlon|aquathlon|ekiden|relais|race|foulées|"
    r"swimrun|raid|grand prix|championnats?|compétition|competition|dossard|course (?:de|des|du|nature|sur route)|"
    r"\d+\s?km\b|\d+k\b|saint[- ]?sylvestre|granfondo|gran fondo|cyclosportive)", re.I)
# Une course sans heure ni lieu dans le calendrier Garmin : son titre seul la trahit (jamais celui d'une séance du
# plan, « Course de base », « Allure marathon 3 × 5 km »…)
STRONG_RACE_WORDS = re.compile(
    r"\b(marathon|semi[- ]marathon|ultra[- ]?trail|trail (?:de|des|du|d')|corrida|triathlon|duathlon|aquathlon|ekiden|"
    r"swimrun|cross (?:de|des|du|d')|\d+\s?km (?:de|des|du|d')|foulées|saint[- ]?sylvestre|championnats?|grand prix)",
    re.I)
WORKOUT_WORDS = re.compile(
    r"(footing|fractionn|endurance|seuil|vma|sortie|\bsl\b|\bef\b|renfo|renforcement|muscu|gainage|\bppg\b|"
    r"côtes|\bcotes\b|tempo|récup|recup|séance|seance|entraînement|entrainement|workout|interval|fartlek|"
    r"pyramide|allure|\bas\d+|\bvélo\b|\bvelo\b|natation|piscine|yoga|étirement|etirement|mobilit|\bhiit\b|"
    r"cardio|home ?trainer|\brun\b|jogging|échauffement|echauffement|squat|hip ?thrust|fentes?\b|pompes|"
    r"\d+\s?x\s?\d+)", re.I)
SPORT_WORDS = [
    (None, r"triathlon|duathlon|aquathlon|swimrun|\braid\b|multisport"),  # plusieurs sports : toute séance compte
    ("renfo", r"renfo|renforcement|muscu|musculation|gainage|\bppg\b|strength|abdos|\bcore\b|circuit|crossfit|"
              # le nom des exercices suffit (« 5x10 Squat arrière avec poids(65kg) + 5x10 Hip thrust(47kg) »)
              r"squat|hip ?thrust|fentes?\b|lunges?|soulev[ée] de terre|deadlift|d[ée]velopp[ée]|bench|pompes|"
              r"push[- ]?ups?|tractions|pull[- ]?ups?|kettlebell|halt[èe]res?|dumbbell|burpees?|planche|plank|"
              r"pont fessier|glute|mollets|chaise|step[- ]?ups?|presse|leg press|\d+\s?kg\b"),
    ("velo", r"\bv[ée]lo\b|\bbike\b|cyclisme|\bcycling\b|spinning|\bvtt\b|home ?trainer|zwift|\bride\b|gravel|"
             r"granfondo|gran fondo|cyclosportive"),
    ("natation", r"natation|\bnage\b|\bswim|piscine"),
    ("rando", r"rando|\bhike\b|hiking"),
    ("marche", r"\bmarche\b|\bwalk"),
    ("souplesse", r"yoga|pilates|étirement|etirement|stretching|mobilité|mobilite|mobility"),
    ("cardio", r"\bhiit\b|cardio|elliptique|elliptical|rameur|rowing"),
    ("trail", r"trail"),
]


def classify(event: dict) -> tuple[str, str | None]:
    """(type, sport) : « course » pour une compétition, « seance » pour un entraînement prévu, « autre » sinon.

    Calendrier Garmin Connect : une séance prévue y est une journée entière ; un événement (course) a une heure
    ou un lieu, ou à défaut un nom de course. Ailleurs : les mots du titre (« Footing », « Renfo »… ; « Trail
    de… », « 10 km de… »)."""
    title = event["title"]
    if event.get("garmin"):
        planned = event["all_day"] and not event.get("location") and not (
            STRONG_RACE_WORDS.search(title) and not WORKOUT_WORDS.search(title))
        kind = "seance" if planned else "course"
    elif WORKOUT_WORDS.search(title):
        kind = "seance"
    elif RACE_WORDS.search(title):
        kind = "course"
    elif WORKOUT_WORDS.search(event.get("description") or ""):
        kind = "seance"
    else:
        return "autre", None
    return kind, sport_of(title)


# ------------------------------------------------------------------ base
def ready(conn: sqlite3.Connection) -> bool:
    """La table existe-t-elle ? (base d'un autre profil ouverte en lecture seule, pas encore mise à niveau)"""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'calendar_events'").fetchone() \
        is not None


def _iso(moment: datetime | date | None) -> str | None:
    if moment is None:
        return None
    return moment.isoformat(sep=" ") if isinstance(moment, datetime) else moment.isoformat()


def _end(event: dict) -> str | None:
    """Fin d'un événement : l'heure de fin, ou le dernier jour d'un événement de plusieurs jours (une journée
    entière se termine, en iCal, le lendemain à 0 h : rien à noter pour une seule journée)."""
    start, end = event["start"], event["end"]
    if end is None:
        return None
    if event["all_day"]:
        last = _day(end) - timedelta(days=1)
        return last.isoformat() if last > _day(start) else None
    return _iso(end)


# les séances venues du coach (coach:ID), celles de mon plan d'entraînement (plan:…) et mes parcours prévus
# (parcours:ID), celles de l'Atelier envoyées sur la montre (atelier:…) : pas celles du calendrier relié, qu'une relecture remplace
OURS = ("coach:", "plan:", "parcours:", "atelier:", "coros:")   # celles du calendrier COROS ont leur propre lecture (coros/sync.py)
TO_THE_WATCH = ("coach", "plan", "atelier")   # celles que Foulée envoie sur la montre : le calendrier Garmin les rend, sous le même nom
NOT_COACH = " AND ".join(f"COALESCE(uid, '') NOT LIKE '{prefix}%'" for prefix in OURS)
INSERT = ("INSERT INTO calendar_events(date, start_local, end_local, all_day, title, description, location, kind, "
          "sport, uid, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")


def _still_today(conn: sqlite3.Connection, gone: list, rows: list[tuple[dict, date]], today: date, garmin: bool) -> list:
    """Parmi les séances d'aujourd'hui que le calendrier ne donne plus, celles que Foulée garde.

    Garmin publie toute la journée d'aujourd'hui, séances faites comprises (relevé sur un mois de lectures, jusqu'à minuit) :
    celle qui en sort a été supprimée, elle part. Sauf si elle a été faite : reliée à la main, ou répondant à une séance que
    rien d'autre ne réclame. Un autre agenda qui ne publie que l'avenir peut la retirer parce que son heure est passée : elle
    reste, pour dire ce soir « fait » ou « manqué »."""
    known = {stable_uid(event["uid"][:200]) for event, _ in rows if event["uid"]}
    gone = [r for r in gone if not (r["uid"] and stable_uid(r["uid"]) in known)]   # changée de jour, ou de nom
    if not gone:
        return []
    done = conn.execute("SELECT id, sport FROM activities WHERE date = ?", (today.isoformat(),)).fetchall()
    if garmin:
        taken = {p["seance_id"] for p in plan(conn, today, today, today)}
        mine = {(link["event_key"], link["event_date"]) for link in _links(conn, today, today) if link["lie"]}
        return [r for r in gone if (event_key(r), r["date"]) in mine
                or any(a["id"] not in taken and _fits(r["sport"], a["sport"]) for a in done)]
    # recréée un autre jour plutôt que déplacée : le même titre dans les six jours qui viennent, sans rien de fait pour elle
    later = {event["title"][:200] for event, day in rows if today < day <= today + timedelta(days=6)}
    return [r for r in gone if r["title"] not in later or any(_fits(r["sport"], a["sport"]) for a in done)]


def store(conn: sqlite3.Connection, events: list[dict], today: date | None = None, garmin: bool | None = None) -> dict:
    """Remplace les événements à partir du premier jour couvert par le calendrier (aujourd'hui pour Garmin) ;
    les jours d'avant restent tels que Foulée les a lus. ``garmin`` : publié par Garmin Connect (dit par les événements,
    sauf s'il n'y en a plus). Renvoie {"evenements", "a_venir", "courses"}."""
    today = today or date.today()
    garmin = any(event.get("garmin") for event in events) if garmin is None else garmin
    oldest = today - timedelta(days=HISTORY_DAYS)
    rows = [(event, _day(event["start"])) for event in events]
    rows = [(event, day) for event, day in rows if day >= oldest]
    since = min([today, *(day for _, day in rows)])
    gone: list[sqlite3.Row] = []
    if since == today:                               # le calendrier ne publie que l'avenir
        fresh = {(event["title"][:200], None if event["all_day"] else _iso(event["start"]))
                 for event, day in rows if day == today}
        gone = [r for r in conn.execute("SELECT * FROM calendar_events WHERE date = ? AND " + NOT_COACH,
                                        (today.isoformat(),)) if (r["title"], r["start_local"]) not in fresh]
    now = db.now_iso()
    # Les séances proposées par le coach (uid « coach:… ») ont leur propre mise à jour (coach.py)
    conn.execute("DELETE FROM calendar_events WHERE (date >= ? OR date < ?) AND " + NOT_COACH,
                 (since.isoformat(), oldest.isoformat()))
    upcoming = races = 0
    for event, day in rows:
        kind, sport = classify(event)
        conn.execute(INSERT, (
            day.isoformat(), None if event["all_day"] else _iso(event["start"]), _end(event), int(event["all_day"]),
            event["title"][:200], (event["description"] or "")[:2000] or None, (event["location"] or "")[:300] or None,
            kind, sport, (event["uid"] or "")[:200], now))
        if day >= today and kind != "autre":
            upcoming += 1
            races += kind == "course"
    for row in _still_today(conn, gone, rows, today, garmin) if gone else []:
        conn.execute(INSERT, (row["date"], row["start_local"], row["end_local"], row["all_day"], row["title"],
                              row["description"], row["location"], row["kind"], row["sport"], row["uid"],
                              row["fetched_at"]))
    if garmin:
        _gone_from_garmin(conn, today)
    resort(conn)
    return {"evenements": len(rows), "a_venir": upcoming, "courses": races}


def sport_of(title: str) -> str | None:
    for sport, pattern in SPORT_WORDS:
        if re.search(pattern, title, re.I):
            return sport
    return "course"


SENT_KEY = "seances_envoyees"   # les séances que Foulée a envoyées sur la montre : [{titre, sport, date}]


def _sent(conn: sqlite3.Connection) -> list[dict]:
    try:
        return [x for x in json.loads(db.get_meta(conn, SENT_KEY) or "[]") if isinstance(x, dict) and x.get("titre")]
    except (TypeError, ValueError):
        return []


def remember_sent(conn: sqlite3.Connection, title: str, sport: str, day: str, blocks: list[dict] | None = None) -> None:
    """Une séance envoyée sur la montre par Foulée : le calendrier de Garmin ne la rendra que par son nom (« Ma
    routine #1 »), on retient son vrai sport, et ses blocs : lus dans un nom, « 5 × 1000 r2' » devenait 5 × 2 min."""
    sent = [x for x in _sent(conn) if not (x["titre"] == title and x.get("date") == day)]
    sent.append({"titre": title, "sport": sport, "date": day, **({"blocs": blocks} if blocks and sport != "renfo" else {})})
    db.set_meta(conn, SENT_KEY, json.dumps(sent[-300:], ensure_ascii=False))


def _sent_blocks(sent: list[dict], title: str, day: str) -> list[dict] | None:
    """Les blocs d'une séance envoyée par Foulée pour ce jour-là, reconnue à son nom, même coupé par Garmin."""
    name = appariement.norm(title)
    for item in reversed(sent):
        full = appariement.norm(item["titre"])
        if item.get("blocs") and item.get("date") == day and name and (full == name or (len(name) >= 15 and full.startswith(name))):
            return item["blocs"]
    return None


PLACED_KEY = "atelier_posees"   # les séances de l'Atelier posées dans le calendrier : {uid: {"vue": revenue par Garmin, "renfo": son contenu}}


def _placed(conn: sqlite3.Connection) -> dict[str, dict]:
    try:
        found = json.loads(db.get_meta(conn, PLACED_KEY) or "{}")
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _keep_placed(conn: sqlite3.Connection, placed: dict[str, dict]) -> None:
    db.set_meta(conn, PLACED_KEY, json.dumps(dict(list(placed.items())[-200:]), ensure_ascii=False))


def place(conn: sqlite3.Connection, item: dict, day: str, renfo: dict | None = None) -> None:
    """Une séance de l'Atelier que Foulée vient d'envoyer : dans le calendrier tout de suite, avec son contenu, sans attendre que
    Garmin la rende (``plan`` reconnaît alors la même, à son nom et son jour). Renvoyée le même jour, elle remplace la précédente.
    ``renfo`` : ses exercices et ses blocs."""
    title = item["titre"][:200]
    uid = f"atelier:{item.get('cle') or appariement.norm(title)}:{day}"
    old = [r["title"] for r in conn.execute("SELECT title FROM calendar_events WHERE uid = ?", (uid,))]
    placed = _placed(conn)
    placed.pop(uid, None)
    conn.execute("DELETE FROM calendar_events WHERE uid = ?", (uid,))
    for row in conn.execute("SELECT id, title FROM calendar_events WHERE date = ? AND " + NOT_COACH, (day,)).fetchall():
        # renommée depuis : son ancien nom, que Garmin avait rendu, vient d'en être retiré par l'envoi
        if any(name != title and appariement.same_session(name, day, row["title"], day) for name in old):
            conn.execute("DELETE FROM calendar_events WHERE id = ?", (row["id"],))
    conn.execute(INSERT, (day, None, None, 1, title, item.get("consigne") or None, None, "seance", item["sport"], uid, db.now_iso()))
    placed[uid] = {"renfo": renfo} if renfo else {}
    _keep_placed(conn, placed)


def _gone_from_garmin(conn: sqlite3.Connection, today: date) -> None:
    """Les séances de l'Atelier que Garmin rendait, et ne rend plus : supprimées ou déplacées là-bas, elles partent d'ici aussi.
    Une séance pas encore revenue attend : Garmin met parfois un moment à publier. Une séance faite reste."""
    placed = _placed(conn)
    rows = conn.execute("SELECT id, date, title, uid FROM calendar_events WHERE uid LIKE 'atelier:%' AND date >= ?",
                        (today.isoformat(),)).fetchall()
    changed = False
    for row in rows:
        back = any(appariement.same_session(row["title"], row["date"], other["title"], row["date"]) for other in conn.execute(
            "SELECT title FROM calendar_events WHERE date = ? AND " + NOT_COACH, (row["date"],)))
        note = placed.setdefault(row["uid"], {})
        if back and not note.get("vue"):
            note["vue"] = changed = True
        elif not back and note.get("vue"):
            day = date.fromisoformat(row["date"])
            if any(p["id"] == row["id"] and p["statut"] == "fait" for p in plan(conn, day, day, today)):
                continue
            conn.execute("DELETE FROM calendar_events WHERE id = ?", (row["id"],))
            placed.pop(row["uid"])
            changed = True
    if changed:
        _keep_placed(conn, placed)


def _atelier_key(uid: str | None) -> str | None:
    """L'identifiant de la séance dans l'Atelier, gardé dans « atelier:IDENTIFIANT:JOUR » (à défaut, c'est son nom : sans espace, ou rien)."""
    key = (uid or "").removeprefix("atelier:").rsplit(":", 1)[0] if (uid or "").startswith("atelier:") else ""
    return key if re.fullmatch(r"[A-Za-z0-9_-]{6,24}", key) else None


def _composed(conn: sqlite3.Connection, events: list[dict], today: date) -> dict[int, dict]:
    """{séance prévue : ses exercices et ses blocs} pour le renfo : ce qui a été envoyé. À défaut (envoyée avant que Foulée ne le
    retienne), la séance gardée dans l'Atelier sous ce nom, pour celles à venir : elle a pu changer depuis une ancienne."""
    from . import renfo_seances

    wanted = [r for r in events if r["kind"] == "seance" and r["sport"] == "renfo" and not (r["uid"] or "").startswith("coach:")]
    if not wanted:
        return {}
    placed, saved = _placed(conn), None
    out = {}
    for row in wanted:
        content = placed.get(row["uid"] or "", {}).get("renfo")
        if content is None and row["date"] >= today.isoformat():
            if saved is None:
                saved = {appariement.norm(s["titre"]): s for s in renfo_seances.saved(conn)}
            content = saved.get(appariement.norm(row["title"]))
        if content:
            out[row["id"]] = {k: content.get(k) for k in ("exercices", "circuits", "cote_s", "echauffement", "etirements", "consigne")}
            out[row["id"]]["id"] = content.get("id") or _atelier_key(row["uid"])    # pour la reprendre dans l'Atelier, la même
    return out


def known_sports(conn: sqlite3.Connection) -> dict[str, str]:
    """Le vrai sport des séances que Foulée connaît par leur nom, pour corriger le calendrier de Garmin (qui ne
    donne que le nom : « Ma routine #1 » y passait pour une course à pied). Du moins sûr au plus sûr : mes séances
    de l'Atelier, celles que Foulée a envoyées sur la montre, celles que la montre a suivies (Garmin le dit)."""
    from . import atelier, renfo_seances

    out: dict[str, str] = {}
    try:
        for item in atelier.saved(conn):
            out[appariement.norm(item.get("titre"))] = item.get("sport") or "course"
        for item in renfo_seances.saved(conn):
            out[appariement.norm(item.get("titre"))] = "renfo"
    except Exception:  # une séance illisible ne casse pas le calendrier
        LOG.exception("Séances de l'Atelier illisibles pour le calendrier")
    for item in _sent(conn):
        if item.get("sport"):
            out[appariement.norm(item["titre"])] = item["sport"]
    from .garmin import seances as garmin_seances
    try:
        rows = conn.execute("SELECT json FROM garmin_workouts WHERE id LIKE 'activite:%' AND status = 200").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for row in rows:
        try:
            workout = json.loads(row["json"] or "null")
        except (TypeError, ValueError):
            continue
        if isinstance(workout, dict) and workout.get("workoutName") and (sport := garmin_seances.sport_of(workout)):
            out[appariement.norm(workout["workoutName"])] = sport
    out.pop("", None)
    return out


def resort(conn: sqlite3.Connection) -> int:
    """Les séances déjà passées gardent le sport lu à l'époque : on le relit avec les règles d'aujourd'hui (0.8.2 :
    « 5x10 Squat… + 5x10 Hip thrust » était rangée en course à pied, et la séance de renfo faite ne s'y
    rattachait pas)."""
    changed = 0
    for row in conn.execute("SELECT id, title, sport FROM calendar_events WHERE kind = 'seance' AND "
                            + NOT_COACH).fetchall():
        sport = sport_of(row["title"])
        if sport != row["sport"]:
            conn.execute("UPDATE calendar_events SET sport = ? WHERE id = ?", (sport, row["id"]))
            changed += 1
    return changed


GAPS_KEY = "calendrier_trous"   # les périodes sans lecture du calendrier : [[premier jour, dernier jour], …]
REBUILT = "fait:"               # uid d'une séance prévue retrouvée d'après l'activité qui l'a suivie
MOVE_DAYS = 6                   # une séance faite à quelques jours de sa date prévue : la même, déplacée


def _note_gap(conn: sqlite3.Connection, today: date) -> None:
    """Retient les jours passés sans aucune lecture depuis la dernière : l'activité peut n'arriver qu'après."""
    try:
        last = date.fromisoformat((db.get_meta(conn, "calendrier_lu_le") or "")[:10])
    except ValueError:  # première lecture
        return
    first, end = last + timedelta(days=1), today - timedelta(days=1)
    if first > end:
        return
    gaps = _noted_gaps(conn)
    gaps.append([first.isoformat(), end.isoformat()])
    db.set_meta(conn, GAPS_KEY, json.dumps(gaps[-20:]))


def _noted_gaps(conn: sqlite3.Connection) -> list[list[str]]:
    try:
        return [g for g in json.loads(db.get_meta(conn, GAPS_KEY) or "[]") if isinstance(g, list) and len(g) == 2]
    except (TypeError, ValueError):
        return []


def _gap_days(conn: sqlite3.Connection, today: date) -> set[str]:
    """Les jours passés où le calendrier n'a pas été lu : ceux qu'on a notés, et ceux que trahit une séance lue avant
    son jour et jamais relue ce jour-là (les trous d'avant cette note)."""
    spans = _noted_gaps(conn)
    rows = conn.execute("SELECT date, substr(fetched_at, 1, 10) AS lu FROM calendar_events WHERE date < ? AND "
                        "fetched_at IS NOT NULL AND COALESCE(uid, '') NOT LIKE ? AND " + NOT_COACH,
                        (today.isoformat(), REBUILT + "%")).fetchall()
    reads = sorted({r[0] for r in conn.execute(
        "SELECT DISTINCT substr(fetched_at, 1, 10) FROM calendar_events WHERE fetched_at IS NOT NULL AND "
        "COALESCE(uid, '') NOT LIKE ? AND " + NOT_COACH, (REBUILT + "%",))})
    for read in {r["lu"] for r in rows if r["date"] > r["lu"]}:
        following = next((x for x in reads if x > read), today.isoformat())
        spans.append([(date.fromisoformat(read) + timedelta(days=1)).isoformat(),
                      (date.fromisoformat(following) - timedelta(days=1)).isoformat()])
    days: set[str] = set()
    for first, last in spans:
        day, end = date.fromisoformat(first), min(date.fromisoformat(last), today - timedelta(days=1))
        while day <= end:
            days.add(day.isoformat())
            day += timedelta(days=1)
    return days


def fill_gaps(conn: sqlite3.Connection, today: date | None = None) -> int:
    """Remet les séances prévues des jours où le calendrier n'a pas été lu, d'après l'entraînement que la montre a
    suivi. Une séance prévue lue avant le trou et faite un autre jour y est déplacée. Une séance manquée pendant le
    trou reste inconnue : plus rien n'en parle. Renvoie le nombre de séances remises ou déplacées."""
    conn.execute("DELETE FROM calendar_events WHERE uid LIKE ? AND substr(uid, ?) NOT IN (SELECT id FROM activities)",
                 (REBUILT + "%", len(REBUILT) + 1))
    days = _gap_days(conn, today or date.today())
    if not days or conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'garmin_workouts'"
                                ).fetchone() is None:  # créée à la première synchro Garmin
        return 0
    span = (min(days), max(days))
    done = []
    for row in conn.execute("SELECT a.id, a.date, a.sport, a.name, w.json FROM activities a JOIN garmin_workouts w ON w.id = "
                            "'activite:' || a.id WHERE w.status = 200 AND a.date BETWEEN ? AND ? ORDER BY a.start_local",
                            span).fetchall():
        try:
            workout = json.loads(row["json"] or "null")
        except (TypeError, ValueError):
            continue
        # sans le FIT, le « nom de l'entraînement » n'est que celui de l'activité : il ne prouve rien
        if row["date"] not in days or not isinstance(workout, dict) or workout.get("_source") == "intervalles":
            continue
        title = " ".join(str(workout.get("workoutName") or "").split())
        # la montre coupe le nom à une trentaine de caractères ; celui de l'activité est entier
        full = row["name"] or ""
        if len(title) >= 30 and title in full:
            title = full[full.index(title):]
        if appariement.norm(title):
            done.append((row, title))
    events = [r for r in conn.execute("SELECT * FROM calendar_events WHERE date BETWEEN ? AND ? AND kind <> 'autre' "
                                      "ORDER BY date, id", span).fetchall() if r["date"] in days]
    used: set[int] = set()

    def take(title: str, fits) -> sqlite3.Row | None:
        found = next((e for e in events if e["id"] not in used and fits(e)
                      and appariement.norm(e["title"]) == appariement.norm(title)), None)
        if found is not None:
            used.add(found["id"])
        return found

    missing = [(row, title) for row, title in done if take(title, lambda e, d=row["date"]: e["date"] == d) is None]
    for row, title in missing:
        day = date.fromisoformat(row["date"])
        old = take(title, lambda e, d=day: not (e["uid"] or "").startswith((*OURS, REBUILT))
                   and abs((date.fromisoformat(e["date"]) - d).days) <= MOVE_DAYS)
        if old is not None:
            conn.execute("UPDATE calendar_events SET date = ? WHERE id = ?", (row["date"], old["id"]))
        else:
            conn.execute(INSERT, (row["date"], None, None, 1, title[:200], None, None, "seance", row["sport"],
                                  f"{REBUILT}{row['id']}", db.now_iso()))
    if missing:
        LOG.info("Calendrier : %s séance(s) prévue(s) retrouvée(s) sur des jours sans lecture", len(missing))
    return len(missing)


def apply(conn: sqlite3.Connection, events: list[dict], info: dict) -> dict[str, Any]:
    """Range un calendrier lu : ses événements, l'heure de lecture et ce qu'on sait de lui (nom, Garmin)."""
    if info.get("garmin"):  # un autre agenda publie son passé : rien n'y manque
        _note_gap(conn, date.today())
    summary = store(conn, events, garmin=bool(info.get("garmin")))
    if info.get("garmin"):
        fill_gaps(conn)
    db.set_meta(conn, "calendrier_lu_le", db.now_iso())
    db.set_meta(conn, "calendrier_info", json.dumps(info, ensure_ascii=False))
    conn.commit()
    return {**summary, "appels": 1, "erreurs": []}


def run(conn: sqlite3.Connection, *, since: date | None = None, fit_days: int | None = None, with_fit: bool = True,
        progress=None) -> dict[str, Any]:
    """Source de la synchro : relit le calendrier et met à jour ses événements (un seul appel)."""
    url = load_url()
    if not url:
        raise CalendarError("Aucun lien de calendrier : Réglages → Calendrier.")
    if progress:
        progress("Calendrier : lecture…", None)
    return apply(conn, *parse_feed(fetch(url)))


def forget(conn: sqlite3.Connection) -> None:
    """Retire le calendrier du profil : le lien et les séances prévues (les séances faites restent)."""
    forget_url()
    if ready(conn):
        conn.execute("DELETE FROM calendar_events WHERE " + NOT_COACH)
    for key in ("calendrier_lu_le", "calendrier_info", "calendrier_lie_le", GAPS_KEY, REFUSED):
        db.delete_meta(conn, key)


def refused(conn: sqlite3.Connection) -> dict | None:
    """Depuis quand le lien ne répond plus (publication annulée) ; None si tout va bien."""
    raw = db.get_meta(conn, REFUSED)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def feed_info(conn: sqlite3.Connection) -> dict:
    try:
        info = json.loads(db.get_meta(conn, "calendrier_info") or "{}")
    except ValueError:
        return {}
    return info if isinstance(info, dict) else {}


def source(conn: sqlite3.Connection) -> dict:
    """Mention de la source, à côté du titre des tuiles."""
    name = "Calendrier Garmin" if feed_info(conn).get("garmin") else "Agenda"
    if not feed_info(conn) and (db.get_meta(conn, COROS) is not None or conn.execute(
            "SELECT 1 FROM calendar_events WHERE uid LIKE 'coros:%' LIMIT 1").fetchone()):
        name = "Calendrier COROS"
    return {"cle": "calendrier", "nom": name, "appareils": []}


# --------------------------------------------------------- prévu et fait
COMPATIBLE = {"course": metrics.RUNNING_SPORTS, "trail": metrics.RUNNING_SPORTS, "renfo": ("renfo", "cardio"),
              "cardio": ("cardio", "renfo"), "marche": ("marche", "rando"), "rando": ("rando", "marche")}


def _fits(planned: str | None, done: str | None) -> bool:
    if not planned:
        return True
    return done in COMPATIBLE.get(planned, (planned,))


# ------------------------------------------------------------- liens faits à la main
# Le calendrier Garmin refait l'UID de chaque événement à chaque publication : « 20261207T041424Z-1778321574@172.23.128.1 »
# (heure de la publication, identifiant de la séance ou de la course, serveur). Seul l'identifiant du milieu reste.
GARMIN_UID = re.compile(r"^\d{8}T\d{6}Z-(\d+)@")


def stable_uid(uid: str | None) -> str:
    """L'UID d'un événement débarrassé de ce qui change d'une lecture à l'autre (calendrier Garmin)."""
    found = GARMIN_UID.match(uid or "")
    return f"garmin-uid:{found.group(1)}" if found else (uid or "")


def event_key(row: Any) -> str:
    """Ce qui reconnaît un événement d'une lecture du calendrier à l'autre (avec sa date) : son uid stable, sinon son
    titre."""
    return stable_uid(row["uid"]) or f"titre:{row['title']}"


def _links(conn: sqlite3.Connection, start: date, end: date) -> list[dict]:
    """Les liens faits à la main sur la période, leur clé ramenée à l'uid stable (ceux enregistrés avant la 0.8.7
    gardaient l'UID complet de Garmin, qui change à chaque lecture)."""
    try:
        rows = conn.execute("SELECT * FROM calendar_links WHERE event_date BETWEEN ? AND ?",
                            (start.isoformat(), end.isoformat())).fetchall()
    except sqlite3.OperationalError:  # base pas encore mise à niveau (lecture seule)
        return []
    return [{**dict(r), "event_key": stable_uid(r["event_key"]) if not r["event_key"].startswith("titre:")
             else r["event_key"]} for r in rows]


def link_choices(conn: sqlite3.Connection, activity_id: str) -> dict:
    """Pour « Relier au calendrier » : les événements prévus la veille, le jour et le lendemain de la séance, et
    ceux qu'elle sert déjà."""
    act = conn.execute("SELECT id, date FROM activities WHERE id = ?", (activity_id,)).fetchone()
    if not act:
        raise ValueError("Séance introuvable.")
    day = date.fromisoformat(act["date"])
    items = [p for p in plan(conn, day - timedelta(days=1), day + timedelta(days=1)) if p["type"] != "autre"]
    manual = any(p.get("lien") == "manuel" and p.get("seance_id") == activity_id for p in items) or bool(
        conn.execute("SELECT 1 FROM calendar_links WHERE activity_id = ? LIMIT 1", (activity_id,)).fetchone())
    return {"date": act["date"], "manuel": manual, "evenements": [
        {"id": p["id"], "date": p["date"], "heure": p["heure"], "titre": p["titre"], "type": p["type"],
         "sport_label": p.get("sport_label"), "relie": p.get("seance_id") == activity_id,
         "autre_seance": p.get("seance_nom") if p.get("seance_id") not in (None, activity_id) else None}
        for p in items]}


def set_links(conn: sqlite3.Connection, activity_id: str, event_ids: Iterable[int]) -> list[dict]:
    """Relie à la main la séance faite ``activity_id`` aux événements ``event_ids`` (prévus la veille, le jour ou le
    lendemain), et la détache des autres événements de ces jours que l'appariement automatique lui donnait.
    Renvoie les événements reliés."""
    act = conn.execute("SELECT id, date FROM activities WHERE id = ?", (activity_id,)).fetchone()
    if not act:
        raise ValueError("Séance introuvable.")
    day = date.fromisoformat(act["date"])
    start, end = day - timedelta(days=1), day + timedelta(days=1)
    events = {r["id"]: r for r in conn.execute(
        "SELECT * FROM calendar_events WHERE date BETWEEN ? AND ? AND kind <> 'autre'",
        (start.isoformat(), end.isoformat())).fetchall()}
    wanted = {int(i) for i in event_ids}
    if wanted - set(events):
        raise ValueError("Cet événement n'est pas prévu autour du jour de la séance.")
    conn.execute("DELETE FROM calendar_links WHERE activity_id = ? AND event_date BETWEEN ? AND ?",
                 (activity_id, start.isoformat(), end.isoformat()))
    wanted_keys = {(event_key(events[i]), events[i]["date"]) for i in wanted}
    for raw in conn.execute("SELECT rowid, event_key, event_date FROM calendar_links WHERE lie = 1 AND event_date "
                            "BETWEEN ? AND ?", (start.isoformat(), end.isoformat())).fetchall():
        key = raw["event_key"] if raw["event_key"].startswith("titre:") else stable_uid(raw["event_key"])
        if (key, raw["event_date"]) in wanted_keys:  # un événement ne répond qu'à une séance : celle qu'on relie prend la place
            conn.execute("DELETE FROM calendar_links WHERE rowid = ?", (raw["rowid"],))
    current = {p["id"] for p in plan(conn, start, end) if p.get("seance_id") == activity_id}
    stamp = db.now_iso()
    for event_id, row in events.items():
        if event_id in wanted or event_id in current:   # reliée, ou détachée de ce que l'automatique lui donnait
            conn.execute("INSERT OR REPLACE INTO calendar_links(event_key, event_date, activity_id, lie, modifie_le) "
                         "VALUES (?, ?, ?, ?, ?)", (event_key(row), row["date"], activity_id,
                                                    1 if event_id in wanted else 0, stamp))
    return [{"id": i, "titre": events[i]["title"], "date": events[i]["date"]} for i in sorted(wanted)]


def reset_links(conn: sqlite3.Connection, activity_id: str) -> int:
    """La séance revient à l'appariement automatique."""
    return conn.execute("DELETE FROM calendar_links WHERE activity_id = ?", (activity_id,)).rowcount


def _withdrawable(row: Any, state: str, came_back: bool) -> bool:
    """Une séance de l'Atelier pas faite, que Garmin ne rend pas (pas encore lue, ou calendrier pas relié) : rien d'autre ne
    l'enlèverait d'ici. Quand Garmin la rend, c'est là-bas qu'elle se supprime."""
    return (row["uid"] or "").startswith("atelier:") and state != "fait" and (state == "manque" or not came_back)


def _removable(row: Any, garmin: bool) -> bool:
    """Une séance passée du calendrier Garmin : lui ne la publie plus, Foulée seul la garde, elle ne reviendra pas. Un
    autre agenda la redonnerait à la lecture suivante ; celles du coach, de mon plan et mes parcours se retirent là où ils vivent."""
    return garmin and row["kind"] != "autre" and not (row["uid"] or "").startswith(OURS)


def remove_missed(conn: sqlite3.Connection, event_id: int, today: date | None = None) -> dict:
    """Retire du calendrier une séance manquée (annulée ou déplacée dans Garmin après la dernière lecture), ou une séance de
    l'Atelier que Garmin ne rend pas."""
    row = conn.execute("SELECT * FROM calendar_events WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        raise ValueError("Cette séance n'est plus dans le calendrier.")
    day = date.fromisoformat(row["date"])
    if not any(p["id"] == event_id and p.get("retirable") for p in plan(conn, day, day, today)):
        raise ValueError("Seule une séance manquée de ton calendrier Garmin se retire ici.")
    if (row["uid"] or "").startswith("atelier:"):    # manquée : sa copie rendue par Garmin reviendrait à sa place
        for twin in conn.execute("SELECT id, title FROM calendar_events WHERE date = ? AND " + NOT_COACH, (row["date"],)).fetchall():
            if appariement.same_session(row["title"], row["date"], twin["title"], row["date"]):
                conn.execute("DELETE FROM calendar_events WHERE id = ?", (twin["id"],))
    conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
    return {"date": row["date"], "titre": row["title"]}


def _from_garmin(workout: dict, vma: float | None, running: bool = True) -> esquisse.Sketch | None:
    """Une séance lue chez Garmin, étape par étape."""
    from .garmin import seances as garmin_seances

    blocks, seconds = garmin_seances.blocks_of(workout, vma), garmin_seances.seconds_of(workout)
    minutes = round(seconds / 60) if seconds else esquisse.duration(blocks, vma, running)
    if workout.get("_source") == "intervalles" or workout.get("_source") == "tours" and not (workout.get("_mesuree") and seconds):
        minutes = None                               # relevée après coup : ce qui a été fait n'est pas ce qui était prévu
    return esquisse.Sketch(blocks, minutes=minutes) if blocks else None


def _origin(uid: str | None, garmin: bool) -> str:
    """D'où vient une séance prévue : « coach », « plan » (un plan fait dans Foulée), « parcours », « atelier », « coros », sinon le
    calendrier relié, « garmin » ou « agenda »."""
    return next((prefix[:-1] for prefix in OURS if (uid or "").startswith(prefix)), "garmin" if garmin else "agenda")


def plan(conn: sqlite3.Connection, start: date, end: date, today: date | None = None,
         activities: list | None = None) -> list[dict]:
    """Événements de la période, chacun avec son état : « fait » (une séance du même sport ce jour-là),
    « manque » (jour passé, rien de tel), « aujourdhui », « a_venir ». Les événements « autre » restent neutres."""
    if not ready(conn):
        return []
    today = today or date.today()
    events = conn.execute("SELECT * FROM calendar_events WHERE date BETWEEN ? AND ? ORDER BY date, "
                          "COALESCE(start_local, date), id", (start.isoformat(), end.isoformat())).fetchall()
    if not events:
        return []
    if activities is None:
        activities = conn.execute("SELECT id, date, sport, name, duration_s, moving_s FROM activities WHERE date "
                                  "BETWEEN ? AND ? ORDER BY start_local", (start.isoformat(), end.isoformat())).fetchall()
    try:  # les blocs des séances du coach, tels qu'il les a écrits (meta du relais)
        proposals = {int(p["id"]): p for p in json.loads(db.get_meta(conn, "relais_propositions") or "[]")
                     if isinstance(p, dict) and str(p.get("id", "")).isdigit()}
    except (TypeError, ValueError):
        proposals = {}
    # Une séance du coach, de mon plan ou de l'Atelier, envoyée sur la montre, revient aussi par le calendrier Garmin (« VMA courte ») :
    # c'est la même que « VMA courte (coach) », on ne la montre qu'une fois
    from_garmin = bool(feed_info(conn).get("garmin"))
    origins = {r["id"]: _origin(r["uid"], from_garmin) for r in events}
    ours = [r for r in events if origins[r["id"]] in TO_THE_WATCH]
    twins = {r["id"]: [o["id"] for o in ours if appariement.same_session(o["title"], o["date"], r["title"], r["date"])]
             for r in events if origins[r["id"]] not in TO_THE_WATCH}
    came_back = {i for ids in twins.values() for i in ids}
    events = [r for r in events if not twins.get(r["id"])]
    sketches: dict[int, esquisse.Sketch] = {}
    # Les séances du calendrier Garmin lues chez Garmin (garmin.seances) : leur vrai contenu, et leur vrai sport
    # (une séance de renfo nommée « 5x10 Squat… » n'est pas une course)
    from .garmin import seances as garmin_seances
    vma = (db.get_settings(conn).get("vma_kmh") or None)
    garmin = garmin_seances.stored(conn, [w for r in events if (w := garmin_seances.workout_id(r["uid"]))])
    sport_fix = {}
    known, sent = known_sports(conn), _sent(conn)
    for row in events:
        workout = garmin.get(garmin_seances.workout_id(row["uid"]) or "")
        if workout and (sport := garmin_seances.sport_of(workout)) and sport != row["sport"]:
            sport_fix[row["id"]] = sport
        elif not workout and row["kind"] == "seance" and (sport := known.get(appariement.norm(row["title"]))) \
                and sport != row["sport"]:
            sport_fix[row["id"]] = sport
    events = [{**dict(r), "sport": sport_fix.get(r["id"], r["sport"])} for r in events]
    for row in events:
        if row["kind"] != "seance" or row["sport"] in ("renfo", "souplesse"):
            continue
        running = row["sport"] in (None, *metrics.RUNNING_SPORTS)
        workout = garmin.get(garmin_seances.workout_id(row["uid"]) or "")
        if workout and (sketch := _from_garmin(workout, vma, running)):
            sketches[row["id"]] = sketch
            continue
        uid = row["uid"] or ""
        coach_item = proposals.get(int(uid[6:])) if uid.startswith("coach:") and uid[6:].isdigit() else None
        blocks = coach_item.get("blocs") or [] if coach_item else _sent_blocks(sent, row["title"], row["date"])
        sketches[row["id"]] = esquisse.read(row["title"], row["description"], vma, running) if blocks is None else \
            esquisse.Sketch(blocks, minutes=esquisse.duration(blocks, vma, running))

    def seconds(a: Any) -> float | None:
        keys = a.keys() if hasattr(a, "keys") else ()
        value = (a["moving_s"] if "moving_s" in keys else None) or (a["duration_s"] if "duration_s" in keys else None)
        return float(value) if value else None

    # Les liens faits à la main passent d'abord : la séance reliée sert ses événements (un ou plusieurs) et ne
    # rejoint pas l'appariement automatique ; une paire détachée à la main n'y revient pas
    by_key = {(event_key(r), r["date"]): r for r in events if r["kind"] != "autre"}
    acts_by_id = {a["id"]: a for a in activities}
    manual: dict[int, Any] = {}
    refused: set = set()
    for link in _links(conn, start, end):
        row = by_key.get((link["event_key"], link["event_date"]))
        if row is None:
            continue
        if not link["lie"]:
            refused.add((row["id"], link["activity_id"]))
            continue
        act = acts_by_id.get(link["activity_id"]) or conn.execute(
            "SELECT id, date, sport, name, duration_s, moving_s FROM activities WHERE id = ?",
            (link["activity_id"],)).fetchone()
        if act is not None:
            manual[row["id"]] = act
    taken = {a["id"] for a in manual.values()}
    nothing = esquisse.Sketch([])
    candidates = [{"cle": row["id"], "date": row["date"], "titre": row["title"], "sport": row["sport"],
                   "type": row["kind"], "blocs": sketches.get(row["id"], nothing).blocks}
                  for row in events if row["kind"] != "autre" and row["id"] not in manual]
    done = [{"cle": a["id"], "date": a["date"], "sport": a["sport"], "nom": a["name"], "duree_s": seconds(a), "row": a}
            for a in activities if a["id"] not in taken]
    matched = {key: d["row"] for key, d in appariement.assign(candidates, done, _fits, vma, refused).items()}
    matched.update(manual)
    # une séance faite : la séance suivie, lue dans son activité (étapes du FIT ou intervalles), plutôt que le
    # profil deviné du nom (Garmin ne donne pas le contenu des séances à venir)
    followed = garmin_seances.followed(conn, [a["id"] for a in matched.values()])
    reread: set[int] = set()
    for row in events:
        act = matched.get(row["id"])
        sketch = sketches.get(row["id"], nothing)
        if act is not None and act["id"] in followed and (sketch.guessed or not sketch.blocks) and row["kind"] == "seance" \
                and row["sport"] not in ("renfo", "souplesse") and (found := _from_garmin(followed[act["id"]], vma)):
            sketches[row["id"]] = found
            reread.add(row["id"])
    out = []
    routes, composed = _routes(conn, start, end), _composed(conn, events, today)
    for row in events:
        day = date.fromisoformat(row["date"])
        done = matched.get(row["id"])
        if row["kind"] == "autre":
            state = "passe" if day < today else "aujourdhui" if day == today else "a_venir"
        else:
            state = "fait" if done is not None else "manque" if day < today else \
                "aujourdhui" if day == today else "a_venir"
        out.append({
            "id": row["id"], "date": row["date"], "heure": (row["start_local"] or "")[11:16] or None,
            "fin": row["end_local"], "titre": row["title"], "description": row["description"],
            "lieu": row["location"], "type": row["kind"], "sport": row["sport"],
            "sport_label": metrics.SPORTS.get(row["sport"]) if row["sport"] else None,
            "statut": state, "seance_id": done["id"] if done is not None else None,
            "origine": origins[row["id"]], "coach": (row["uid"] or "").startswith("coach:"),
            "coach_id": int(row["uid"][6:]) if (row["uid"] or "").startswith("coach:") and row["uid"][6:].isdigit() else None,
            "seance_nom": done["name"] if done is not None else None, "journee": bool(row["all_day"]),
            "lien": "manuel" if row["id"] in manual else "auto" if done is not None else None,
        })
        item = out[-1]
        if state == "manque" and _removable(row, from_garmin) or _withdrawable(row, state, row["id"] in came_back):
            item["retirable"] = True
        if row["id"] in composed:
            item["renfo"] = composed[row["id"]]
        if (row["uid"] or "").startswith("parcours:"):
            item["sortie"] = True                    # créée par un parcours : à moi seul (coach.snapshot)
        if row["kind"] == "seance" and (item["origine"] in ("garmin", "coros", "atelier") or item["origine"] == "plan" and (
                from_garmin and row["id"] in came_back or any(
                    appariement.same_session(row["title"], row["date"], x["titre"], x.get("date") or "") for x in sent))):
            item["sur_montre"] = True                # la montre la reçoit à la synchro : rien à envoyer
        if route := routes.get((event_key(row), row["date"])):
            item["parcours"] = route
        sketch = sketches.get(row["id"], nothing)
        item["minutes"], item["distance_m"] = sketch.minutes, sketch.distance_m
        if sketch.blocks:
            item["blocs"] = sketch.blocks
            item["esquisse_approchee"] = sketch.guessed
            if row["id"] in reread:
                item["suivie"] = True                # relue dans la séance faite, et non écrite d'avance (etapes.py)
    return out


def _routes(conn: sqlite3.Connection, start: date, end: date) -> dict[tuple[str, str], dict]:
    """Les parcours prévus sur la période, par séance (celle qu'ils ont créée, ou celle à laquelle ils sont attachés)."""
    try:
        rows = conn.execute("SELECT id, nom, seance, date_prevue FROM parcours WHERE date_prevue BETWEEN ? AND ?",
                            (start.isoformat(), end.isoformat())).fetchall()
    except sqlite3.OperationalError:                 # l'espace d'un autre profil, pas encore mis à niveau
        return {}
    return {(r["seance"] or f"parcours:{r['id']}", r["date_prevue"]): {"id": r["id"], "nom": r["nom"]} for r in rows}


def tally(items: list[dict]) -> dict:
    """Bilan d'une liste d'événements : prévus (séances et courses), faits, manqués, à venir."""
    counted = [i for i in items if i["type"] != "autre"]
    return {"prevues": len(counted), "faites": sum(i["statut"] == "fait" for i in counted),
            "manquees": sum(i["statut"] == "manque" for i in counted),
            "a_venir": sum(i["statut"] in ("a_venir", "aujourdhui") for i in counted),
            "courses": sum(i["type"] == "course" for i in counted)}


def next_race(conn: sqlite3.Connection, today: date | None = None) -> dict | None:
    if not ready(conn):
        return None
    today = today or date.today()
    row = conn.execute("SELECT * FROM calendar_events WHERE kind = 'course' AND date >= ? ORDER BY date, "
                       "COALESCE(start_local, date) LIMIT 1", (today.isoformat(),)).fetchone()
    if not row:
        return None
    return {"date": row["date"], "heure": (row["start_local"] or "")[11:16] or None, "titre": row["title"],
            "lieu": row["location"], "dans_jours": (date.fromisoformat(row["date"]) - today).days}


def status(conn: sqlite3.Connection, *, with_link: bool = False) -> dict[str, Any]:
    """Pour les Réglages, l'en-tête et Claude : relié ou non, dernière lecture, ce qui vient. Jamais le lien :
    au plus (with_link, Réglages seulement) sa version masquée."""
    demo = config.is_demo()
    url = None if demo else load_url()
    today = date.today()
    upcoming = {"n": 0, "c": 0}
    has_events = False
    if ready(conn):
        row = conn.execute("SELECT COUNT(*) AS n, SUM(kind = 'course') AS c FROM calendar_events WHERE date >= ? "
                           "AND kind <> 'autre'", (today.isoformat(),)).fetchone()
        upcoming = {"n": row["n"] or 0, "c": row["c"] or 0}
        has_events = conn.execute("SELECT 1 FROM calendar_events LIMIT 1").fetchone() is not None
        has_coach = conn.execute("SELECT 1 FROM calendar_events WHERE uid LIKE 'coach:%' LIMIT 1").fetchone() is not None
    else:
        has_coach = False
    info = feed_info(conn)
    relay = db.get_meta(conn, "relais_compte") is not None  # mode coach ou élève : la vue est là aussi
    watch = db.get_meta(conn, COROS)  # celui de la montre COROS : rien à relier, il est lu avec elle
    out = {"lie": bool(url) or has_coach or relay or watch is not None or (demo and has_events), "a_lien": bool(url),
           "coros": watch is not None, "coach": has_coach, "relais": relay, "demo": demo,
           "nom": info.get("nom"),
           "garmin": bool(info.get("garmin")), "lu_le": db.get_meta(conn, "calendrier_lu_le") or watch or None,
           "a_venir": upcoming["n"], "courses_a_venir": upcoming["c"], "prochaine_course": next_race(conn, today),
           "refus": refused(conn)}
    if with_link:
        out["masque"] = masked(url) if url else ""
    return out
