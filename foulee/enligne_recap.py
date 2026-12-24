"""Le récap du dimanche (Foulée en ligne) : la semaine en cinq lignes, par e-mail, à qui a coché la case. Le texte se
compose dans l'espace du membre ; du sport seulement, ni sommeil ni fréquence cardiaque : une boîte mail n'est pas faite
pour des données de santé. Un lien, en bas de l'e-mail, l'arrête d'un clic."""

from __future__ import annotations

import logging
import secrets
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

from . import analysis, calendrier, db, metrics, objectifs
from .relais import courriel, espaces, hotes, notifs, store

log = logging.getLogger("foulee.enligne")

HOUR = 20               # le dimanche à 20 h ; les heures calmes de chacun, elles, passent avant
CATCH_UP = 12           # un serveur arrêté le dimanche soir se rattrape le lundi, jusqu'à midi
TRIES = 3               # un service d'envoi en panne : trois essais, puis la semaine est passée
TESTS = 5               # « M'envoyer celui de cette semaine » : par jour et par membre
PER_DAY = 200           # Brevo envoie 300 e-mails par jour (offre gratuite) : les codes de connexion passent d'abord
EVERY = 600
HARD = 80               # % de VMA : à partir de là, c'est la séance dure de la semaine
DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre")
FOOTER = "Tu reçois cet e-mail parce que tu as coché « Le récap du dimanche » dans Foulée (Réglages › Club et coach › Notifications)."


# ------------------------------------------------------------------ ce qu'il dit
def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n < 2 else many or one + 's'}"


def _km(meters: float) -> str:
    return f"{meters / 1000:.1f}".replace(".", ",").removesuffix(",0") + " km"


def _day(iso: str) -> str:
    return DAYS[date.fromisoformat(iso).weekday()]


def _title(item: dict) -> str:
    text = " ".join((item["titre"] or "Séance").removesuffix("(coach)").split())
    return f"« {text if len(text) <= 60 else text[:59].rstrip() + '…'} »"


def _hardest(item: dict) -> float:
    return max((b.get("pct_vma") or 0 for b in item.get("blocs") or []), default=0)


def _done_text(rows: list, week: list[dict]) -> str:
    done = sum(i["statut"] == "fait" for i in week)
    if not done:
        return _count(len(rows), "séance") if rows else "pas de séance enregistrée"
    more = len({r["id"] for r in rows} - {i["seance_id"] for i in week})
    return (f"{_count(done, 'séance faite', 'séances faites')} sur {_count(len(week), 'prévue')}"
            f"{f', {more} en plus' if more else ''}")


def _undone_text(rows: list, week: list[dict]) -> str:
    """Rien de fait de ce qui était prévu : le dire une fois, sans insister (les manquées suivent)."""
    missed = sum(i["statut"] == "manque" for i in week)
    if not missed or any(i["statut"] == "fait" for i in week):
        return ""
    if not rows:
        return f", sur {_count(missed, 'prévue')}"
    return ", mais pas celle qui était prévue" if missed == 1 else f", mais aucune des {missed} prévues"


def _next_week(items: list[dict]) -> str:
    race = next((i for i in items if i["type"] == "course"), None)
    key = race or max(items, key=_hardest)
    if not race and _hardest(key) < HARD:   # rien de dur : la plus longue
        key = max(items, key=lambda i: i.get("minutes") or 0)
    what = f"{'ta course ' if race else ''}{_title(key)}"
    if len(items) == 1:
        return f"La semaine prochaine : {what}, {_day(key['date'])}."
    return f"La semaine prochaine : {_count(len(items), 'séance')}, dont {what} {_day(key['date'])}."


def _goal(settings: dict, today: date, ahead: list[dict]) -> str | None:
    goal = settings.get("objectif") or {}
    try:
        left = (date.fromisoformat(str(goal.get("date"))[:10]) - today).days
    except ValueError:
        return None
    if not goal.get("nom") or left <= 0 or any((i.get("objectif") or {}).get("principal") for i in ahead):
        return None                         # passé, ou déjà dit : c'est la course de la semaine prochaine
    return f"« {goal['nom']} » : dans {_count(left, 'jour') if left < 14 else f'{round(left / 7)} semaines'}."


def lines(conn: sqlite3.Connection, sunday: date, today: date | None = None) -> list[str]:
    """La semaine qui finit ce dimanche (vue d'un autre jour pour un essai : ``today``). Vide s'il n'y a rien à raconter :
    pas d'e-mail pour ne rien dire."""
    today = today or sunday
    monday, settings = sunday - timedelta(days=6), db.get_settings(conn)

    def plan(start: date, rows: list) -> list[dict]:
        end = start + timedelta(days=6)
        found = objectifs.with_goals(conn, settings, calendrier.plan(conn, start, end, today, rows), start, end, today)
        return [i for i in found if i["type"] != "autre"]

    rows = analysis.fetch_activities(conn, monday, sunday)
    week, ahead = plan(monday, rows), plan(sunday + timedelta(days=1), [])
    if not rows and not week and not ahead:
        return []
    running = [r for r in rows if r["sport"] in metrics.RUNNING_SPORTS and r["distance_m"]]
    amount = f"{_km(sum(r['distance_m'] for r in running))} de course" if running \
        else metrics.fmt_duration(sum(r["duration_s"] or 0 for r in rows))
    out = [f"Ta semaine : {_done_text(rows, week)}{f', {amount}' if rows else ''}{_undone_text(rows, week)}."]
    if len(rows) > 1:
        if running:
            best = max(running, key=lambda r: r["distance_m"])
            out.append(f"La plus longue : {_day(best['date'])}, {_km(best['distance_m'])} en {metrics.fmt_duration(best['duration_s'])}.")
        else:
            best = max(rows, key=lambda r: r["duration_s"] or 0)
            out.append(f"La plus longue : {_day(best['date'])}, {metrics.fmt_duration(best['duration_s'])} de "
                       f"{metrics.SPORTS.get(best['sport'], 'sport').lower()}.")
    missed = [f"{_title(i)}, {_day(i['date'])}" for i in week if i["statut"] == "manque"]
    left = []
    if missed:
        rest = f" ; et {_count(len(missed) - 3, 'autre')}" if len(missed) > 3 else ""
        left.append(f"Manquée{'s' if len(missed) > 1 else ''} : {' ; '.join(missed[:3])}{rest}.")
    waiting = next((i for i in week if i["statut"] == "aujourdhui"), None)
    if waiting and today == sunday:
        left.append(f"Pas encore reçue : {_title(waiting)}, prévue dimanche. Si tu l'as faite, synchronise ta montre.")
    if left:
        out.append(" ".join(left))      # une seule ligne : cinq en tout, pas plus
    if ahead:
        out.append(_next_week(ahead))
    elif week:
        out.append("La semaine prochaine : rien de prévu pour l'instant.")
    goal = _goal(settings, today, ahead)
    return out + [goal] if goal else out


def subject(sunday: date) -> str:
    """Sans chiffre : l'objet s'affiche sur l'écran verrouillé du téléphone."""
    monday = sunday - timedelta(days=6)
    start = f"{monday.day}" if monday.month == sunday.month else f"{monday.day} {MONTHS[monday.month - 1]}"
    return f"Ta semaine du {start} au {sunday.day} {MONTHS[sunday.month - 1]}"


# ------------------------------------------------------------------ à qui, et quand
def possible(account_id: int) -> bool:
    """Ses séances sont-elles ici ? Un élève resté sur la version installée les garde sur son ordinateur."""
    return espaces.exists(account_id)


def new_key() -> str:
    return secrets.token_urlsafe(24)


def sunday_due(moment: datetime) -> date | None:
    """Le dimanche à raconter : le soir même, ou le lundi matin pour un serveur arrêté la veille."""
    if moment.weekday() == 6 and moment.hour >= HOUR:
        return moment.date()
    if moment.weekday() == 0 and moment.hour < CATCH_UP:
        return moment.date() - timedelta(days=1)
    return None


def _app(path: str) -> str:
    base = hotes.domain()
    return f"https://app.{base}{path}" if base else path


def _send(account_id: int, address: str, key: str, sunday: date, today: date | None = None) -> bool:
    """Compose et envoie. False : rien à raconter cette semaine."""
    with espaces.using(account_id), db.session(readonly=True) as conn:
        text = lines(conn, sunday, today)
    if not text:
        return False
    courriel.send(address, subject(sunday), "\n\n".join(text), footer=FOOTER, button=("Ouvrir Foulée", _app("/")),
                  stop=("Ne plus le recevoir", _app(f"/recap/arret?c={key}")))
    return True


def _asked(conn: sqlite3.Connection) -> list[int]:
    return [r["id"] for r in conn.execute(
        "SELECT c.id FROM comptes c JOIN notifications n ON n.compte_id = c.id WHERE c.actif = 1 AND "
        "CASE WHEN json_valid(n.reglages) THEN json_extract(n.reglages, '$.recap.actif') ELSE 0 END ORDER BY c.id")]


def send_due(now: datetime | None = None) -> int:
    """Les récaps dont l'heure est venue, une fois par semaine et par membre ; le nombre d'envois tentés."""
    moment = now or store.local_now()
    sunday = sunday_due(moment)
    if sunday is None or not courriel.ready():
        return 0
    week, today = sunday.isoformat(), moment.date().isoformat()
    jobs = []
    with store.session() as conn:
        accounts = {a: notifs.settings(conn, a) for a in _asked(conn)}
    left = PER_DAY - sum(str(s["recap"].get("envoye_le") or "").startswith(today) for s in accounts.values())
    for account_id, saved in accounts.items():
        mine = saved["recap"]
        if mine.get("semaine") != week and saved["email"]["verifiee_le"] and possible(account_id) \
                and not notifs.quiet_until(saved["calme"], moment):
            jobs.append((account_id, saved["email"]["adresse"], mine["cle"]))
    if len(jobs) > left:
        log.warning("Récap du dimanche : %s e-mails, %s aujourd'hui au plus ; la suite demain matin", len(jobs), max(0, left))
    tried = 0
    for account_id, address, key in jobs[:max(0, left)]:
        tried += 1
        try:
            sent = _send(account_id, address, key, sunday)
        except courriel.MailError as exc:
            log.warning("Récap du dimanche impossible pour le compte %s : %s", account_id, exc)
            notifs.note(account_id, "recap", str(exc))
            _done(account_id, week, None)
        except Exception:                            # un espace en défaut ne prive pas les autres du leur
            log.exception("Récap du dimanche impossible pour le compte %s", account_id)
            _done(account_id, week, None)
        else:
            if sent:
                notifs.note(account_id, "recap")
            _done(account_id, week, moment.isoformat(sep=" ", timespec="seconds") if sent else "")
    return tried


def _done(account_id: int, week: str, sent_at: str | None) -> None:
    """Cette semaine est faite ; après un échec (« None »), au bout de TRIES essais seulement."""
    with store.session() as conn:
        saved = notifs.settings(conn, account_id)
        mine = saved["recap"]
        mine["essais"] = 0 if sent_at is not None else mine.get("essais", 0) + 1
        if sent_at is not None or mine["essais"] >= TRIES:
            mine.update({"semaine": week, "essais": 0})
        if sent_at:
            mine["envoye_le"] = sent_at
        notifs.write(conn, account_id, saved)


def send_now(conn: sqlite3.Connection, account_id: int) -> None:
    """« Envoyer un essai » : la semaine en cours, telle qu'elle est à cette heure."""
    saved = notifs.settings(conn, account_id)
    if not (saved["email"]["adresse"] and saved["email"]["verifiee_le"]):
        raise store.RelayError("Confirme d'abord ton adresse e-mail.")
    if not courriel.ready():
        raise store.RelayError("Le relais du club n'envoie pas encore d'e-mails.")
    if not possible(account_id):
        raise store.RelayError("Le récap se prépare dans Foulée en ligne : ouvre-la d'abord une fois.")
    since = (store.local_now() - timedelta(days=1)).replace(microsecond=0).isoformat(sep=" ")
    if conn.execute("SELECT COUNT(*) FROM notifications_envois WHERE compte_id = ? AND evenement = 'recap' AND cree_le > ?",
                    (account_id, since)).fetchone()[0] >= TESTS:
        raise store.RelayError("Ça fait déjà cinq aujourd'hui : regarde ta boîte mail, ou les indésirables.")
    if not saved["recap"]["cle"]:
        saved["recap"]["cle"] = new_key()
        notifs.write(conn, account_id, saved)
    conn.commit()  # rien ne reste verrouillé pendant que le service d'envoi répond
    today = store.local_now().date()
    try:
        sent = _send(account_id, saved["email"]["adresse"], saved["recap"]["cle"],
                     today + timedelta(days=6 - today.weekday()), today)
    except courriel.MailError as exc:
        notifs.note(account_id, "recap", str(exc))
        raise store.RelayError(f"E-mail non envoyé : {exc}") from None
    if not sent:
        raise store.RelayError("Rien à raconter cette semaine : ni séance faite, ni séance prévue.")
    notifs.note(account_id, "recap")


def stop(key: str) -> bool:
    """Le lien de l'e-mail : le récap s'arrête. La clé ne sert qu'à ça, et ne dit rien du compte."""
    with store.session() as conn:
        row = conn.execute("SELECT compte_id FROM notifications WHERE CASE WHEN json_valid(reglages) THEN "
                           "json_extract(reglages, '$.recap.cle') END = ?", (key,)).fetchone() if key else None
        if row is None:
            return False
        saved = notifs.settings(conn, row["compte_id"])
        saved["recap"]["actif"] = False
        notifs.write(conn, row["compte_id"], saved)
    return True


def start_ticker() -> None:
    def loop() -> None:
        while True:
            time.sleep(EVERY)
            try:
                send_due()
            except Exception:                        # le serveur continue quoi qu'il arrive
                log.exception("Tour du récap du dimanche")

    threading.Thread(target=loop, name="recap", daemon=True).start()
