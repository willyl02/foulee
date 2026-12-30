"""Le journal de la page d'administration : ce qui se passe dans Foulée, dit simplement (rubrique « Journal » de /admin).

Deux sources : les messages que le code écrit déjà (``logging``, tout ce qui commence par « foulee »), et ce que font les
membres quand ça change quelque chose (enregistrer, envoyer, supprimer). Ni les pages regardées, ni le contenu : qui, quoi,
quand. Un fichier à part, DONNEES/journal.jsonl, et pas la base : un message part souvent au milieu d'une écriture dans
relais.db, et l'attendrait sans fin. Sept jours au plus, les noms relus au moment d'afficher (un compte effacé n'en a plus).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from . import store

FILE = "journal.jsonl"
KEEP = 7 * 86400
MAX_BYTES = 5_000_000          # une panne qui se répète toute la nuit ne remplit pas le disque
CLEAN_EVERY = 3600
KINDS = ("utilisateur", "admin", "connexion", "service", "systeme")
SERVICES = ("garmin", "coros", "withings", "strava", "calendrier")

_LOCK = threading.Lock()
_CLEANED = {"at": 0.0}
# La requête en cours : un dictionnaire partagé, car la réponse se calcule dans un autre fil que l'intergiciel
_REQUEST: contextvars.ContextVar[dict | None] = contextvars.ContextVar("foulee_journal", default=None)

_LOGIN = re.compile(r"^(Connexion|Inscription|Mot de passe|Accord parental|Bascule|Administration :)")
_URL = re.compile(r"\b(\w+://[^/\s?]+)\S*")
_MAIL = re.compile(r"[^\s@<>«»:]+@[^\s@<>«»]+\.\w+")
_SECRET = re.compile(r"(?<![\w-])(?!foulee-)[A-Za-z0-9_\-]{28,}")
_ACCOUNT = re.compile(r"\b([Cc]ompte(?: Garmin| COROS)?(?: de)? )(\d+)\b")

# Ce que font les membres : la première ligne qui convient (None : trop banal, ou demandé par la page toute seule)
ACTIONS: tuple[tuple[str, str, str | None], ...] = (
    ("*", r"/api/(atelier/(apercu|renfo/bilan)|parcours/(troncons|tirer|gpx|allures)|club/fiche|views/seance-du-jour"
          r"|coach/(actualiser|montres|echange)|utilisateurs/choisir|maj)$", None),
    ("*", r"/api/en-ligne/retours/lus$", None),
    ("*", r"/api/(atelier|renfo)/seance/montre$", "envoie une séance sur sa montre"),
    ("*", r"/api/(atelier|renfo)/seance\.fit$", "télécharge le fichier d'une séance"),
    ("*", r"/api/atelier/seances$", "enregistre ses séances de l'Atelier"),
    ("*", r"/api/renfo/proposer$", "propose une séance de renfo"),
    ("*", r"/api/renfo/", "modifie ses séances de renfo"),
    ("*", r"/api/coach/seances/\d+/montre$", "envoie sur sa montre la séance de son coach"),
    ("*", r"/api/plans/.+/envoi$", "envoie une semaine de plan"),
    ("DELETE", r"/api/coach/eleves/", "retire un élève de son groupe"),
    ("POST", r"/api/coach/invitations$", "crée une invitation"),
    ("DELETE", r"/api/coach/invitations/", "supprime une invitation"),
    ("*", r"/api/coach/re?/plans/apercu$", None),
    ("*", r"/api/coach/re?/plans/.+/envoi$", "envoie une semaine de plan"),
    ("POST", r"/api/coach/re?/propositions", "propose une séance"),
    ("DELETE", r"/api/coach/re?/propositions", "retire une séance proposée"),
    ("*", r"/api/coach/re?/propositions", "modifie ou répond à une séance proposée"),
    ("*", r"/api/coach/re?/(plans|modeles)", "modifie un plan ou un modèle de séance"),
    ("POST", r"/api/coach/re?/fils/", "écrit un message"),
    ("*", r"/api/coach/re?/messages/", "épingle ou supprime un message"),
    ("*", r"/api/coach/re?/notifications", "change ses notifications"),
    ("*", r"/api/coach/re?/(partage|demandes)", "règle un partage ou répond à une demande"),
    ("*", r"/api/coach/re?/(eleves|niveaux)", "met à jour ses élèves"),
    ("*", r"/api/coach/mot-de-passe$", "change son mot de passe"),
    ("*", r"/api/(en-ligne/coachs|coach)(/|$)", "met à jour son espace coach ou élève"),
    ("PUT", r"/api/parcours/recherche$|/api/parcours/(lieux|recettes|zones)$", "enregistre un réglage de Parcours"),
    ("POST", r"/api/parcours/recherche$", "cherche un parcours"),
    ("POST", r"/api/parcours/mes/.+/montre$", "envoie un parcours sur sa montre"),
    ("DELETE", r"/api/parcours/mes/[^/]+$", "supprime un parcours"),
    ("POST", r"/api/parcours/(mes|importer)$", "garde un parcours"),
    ("*", r"/api/parcours/", "modifie ses parcours"),
    ("DELETE", r"/api/(en-ligne/garmin|en-ligne/coros|withings|strava|calendrier|en-ligne/claude)$", "délie un service"),
    ("*", r"/api/(en-ligne/garmin|en-ligne/coros|withings|strava)(/|$)|/api/calendrier$|/claude/autoriser$", "relie ou règle un service"),
    ("*", r"/api/calendrier/", "modifie son calendrier"),
    ("*", r"/api/sync$", "lance une synchro"),
    ("*", r"/api/objectifs", "modifie ses objectifs"),
    ("*", r"/api/jour/ressenti/", "complète une séance"),
    ("*", r"/api/views", "modifie son tableau de bord"),
    ("*", r"/api/(settings|reglages/import|en-ligne/(beta|a-completer|mise-en-route|push.*))$", "change ses réglages"),
    ("*", r"/api/(profil|utilisateurs)", "modifie son profil"),
    ("*", r"/api/(club/logo|logos|sites)", "change un logo"),
    ("*", r"/api/en-ligne/retours", "écrit un retour (« Un bug, une idée ? »)"),
    ("*", r"/api/en-ligne/compte/supprimer$", "demande à supprimer son compte"),
    ("*", r"/api/en-ligne/admin/", "agit dans l'administration"),
)
_ACTIONS = tuple((method, re.compile(pattern), text) for method, pattern, text in ACTIONS)


def path() -> Path:
    return store.db_path().parent / FILE


def clean(text: str) -> str:
    """Sans adresse e-mail, sans fin d'adresse web, sans rien qui ressemble à un jeton : la page se lit, et se copie."""
    text = _URL.sub(r"\1/…", str(text))
    text = _MAIL.sub("(adresse e-mail)", text)
    return " ".join(_SECRET.sub("(masqué)", text).split())[:400]


def note(kind: str, text: str, *, level: str = "info", account: int | None = None) -> None:
    """Une ligne de plus. Ne lève jamais : le journal ne doit pas empêcher ce qu'il raconte."""
    now = time.time()
    line = json.dumps({"t": round(now, 1), "genre": kind, "niveau": level, "texte": clean(text), "compte": account},
                      ensure_ascii=False)
    try:
        with _LOCK:
            target = path()
            if now - _CLEANED["at"] > CLEAN_EVERY or (target.exists() and target.stat().st_size > MAX_BYTES):
                _CLEANED["at"] = now
                _tidy(target, now)
            with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as out:
                out.write(line + "\n")
    except Exception:  # noqa: BLE001 — disque plein, dossier absent : tant pis pour la ligne
        pass


def _lines(target: Path) -> list[dict]:
    found = []
    with contextlib.suppress(OSError):
        for raw in target.read_text(encoding="utf-8", errors="replace").splitlines():
            with contextlib.suppress(ValueError):          # une ligne coupée par un arrêt brutal
                line = json.loads(raw)
                if isinstance(line, dict) and "t" in line:
                    found.append(line)
    return found


def _tidy(target: Path, now: float) -> None:
    """Oublie ce qui a plus de sept jours ; si c'est encore trop gros, la moitié la plus ancienne (sous le verrou)."""
    if not target.exists():
        return
    kept = [x for x in _lines(target) if now - x["t"] < KEEP]
    if target.stat().st_size > MAX_BYTES:
        kept = kept[len(kept) // 2:]
    temp = target.with_suffix(".tmp")
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        out.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in kept)
    temp.replace(target)


class Handler(logging.Handler):
    """Les messages du code, rangés par sujet."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                text += f" ({type(record.exc_info[1]).__name__} : {record.exc_info[1]})"
            asked = _REQUEST.get()
            topic = record.name.rsplit(".", 1)[-1]
            if _LOGIN.match(text):
                kind = "connexion"
            elif topic in SERVICES:
                kind = "service"
            elif asked:
                kind = "admin" if asked["admin"] else "utilisateur"
            else:
                kind = "systeme"
            level = "erreur" if record.levelno >= logging.ERROR else "attention" if record.levelno >= logging.WARNING else "info"
            note(kind, text, level=level, account=asked["compte"] if asked else None)
            if asked:
                asked["dit"] = True
        except Exception:  # noqa: BLE001 — un message mal formé ne casse rien
            pass


def install() -> None:
    """Écoute les messages de Foulée (une seule fois, même si l'appli se crée plusieurs fois)."""
    root = logging.getLogger("foulee")
    if not any(isinstance(h, Handler) for h in root.handlers):
        root.addHandler(Handler(level=logging.INFO))
    if root.getEffectiveLevel() > logging.INFO:
        root.setLevel(logging.INFO)


def who(account_id: int) -> None:
    """Le compte de la requête en cours, une fois reconnu (enligne_compte.account_of)."""
    asked = _REQUEST.get()
    if asked is not None and asked["compte"] is None:
        asked["compte"] = account_id


def action(method: str, where: str) -> str | None:
    for verb, pattern, text in _ACTIONS:
        if verb in ("*", method) and pattern.match(where):
            return text
    return None


async def watch(request, call_next):
    """L'intergiciel : ce que chacun fait, et les pannes. Rien si le code a déjà raconté la même chose, en mieux."""
    where, method = request.url.path, request.method
    asked = {"compte": None, "admin": where.startswith(("/api/en-ligne/admin/", "/admin")), "dit": False}
    mark = _REQUEST.set(asked)
    try:
        response = await call_next(request)
    except Exception as exc:
        note("systeme", f"Erreur sur {method} {where} : {type(exc).__name__}", level="erreur", account=asked["compte"])
        raise
    finally:
        _REQUEST.reset(mark)
    status = response.status_code
    if status >= 500 and status != 503:                    # 503 : la maintenance, voulue
        note("systeme", f"{method} {where} : réponse {status}", level="erreur" if status == 500 else "attention",
             account=asked["compte"])
    elif method in ("POST", "PUT", "PATCH", "DELETE") and asked["compte"] and not asked["dit"] \
            and (text := action(method, where)):
        refused = f" : refusé ({status})" if status >= 400 else ""
        note("admin" if asked["admin"] else "utilisateur", text + refused, account=asked["compte"])
    return response


def read(*, kind: str = "", level: str = "", search: str = "", limit: int = 200) -> dict:
    """{"lignes": [...], "total"} : le plus récent d'abord. ``level`` « alerte » : les pannes et ce qui est à surveiller."""
    now = time.time()
    with _LOCK:
        lines = _lines(path())
    with store.session() as conn:
        names = {row["id"]: row["nom"] for row in conn.execute("SELECT id, nom FROM comptes")}
    wanted, found = search.strip().casefold(), []
    for line in reversed(lines):
        if now - line["t"] >= KEEP or (kind and line["genre"] != kind) or (level == "alerte" and line["niveau"] == "info"):
            continue
        ident = line.get("compte")
        text = _ACCOUNT.sub(lambda m: m[1] + m[2] + (f" ({names[int(m[2])]})" if int(m[2]) in names else ""), line["texte"])
        name = names.get(ident) or (f"compte {ident}" if ident else None)
        if wanted and wanted not in f"{name or ''} {text}".casefold():
            continue
        found.append({"t": line["t"], "genre": line["genre"], "niveau": line["niveau"], "texte": text, "qui": name})
    return {"lignes": found[:max(1, min(limit, 2000))], "total": len(found)}
