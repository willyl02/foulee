"""« foulee relais coros » : vérifier, depuis le serveur, que COROS répond et que Foulée le comprend.

COROS ne publie pas la forme de ses réponses, et en change. Quand une donnée n'arrive pas, ``verifier`` dit laquelle, et montre la
réponse sans rien de personnel : les chiffres deviennent « # », les noms de séances disparaissent. On peut la copier telle quelle.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from datetime import date, timedelta

from . import fitfile
from .coros import OUTILS, client, parse
from .coros.client import CorosError
from .relais import coros, espaces, garmin, store

USAGE = "Usage : foulee relais coros [tester | verifier IDENTIFIANT | relire IDENTIFIANT]"
KEPT = 14          # lignes montrées d'une réponse que Foulée n'a pas comprise


def run(sub: str | None, ident: str | None, say: Callable[[str], None]) -> int:
    if sub is None:
        return _overview(say)
    if sub == "tester":
        return _reach(say)
    if sub not in ("verifier", "relire") or not ident:
        say(USAGE)
        return 1
    with store.session() as conn:
        row = store.find(conn, ident)
        linked = row is not None and coros.link_row(conn, row["id"]) is not None
    if row is None:
        say(f"Compte « {ident} » introuvable (foulee relais comptes).")
        return 1
    if not linked:
        say(f"« {row['identifiant']} » n'a pas relié de montre COROS : dans Foulée, Réglages → Connexions → « Montre COROS ».")
        return 1
    return (_check if sub == "verifier" else _reread)(row["id"], row["identifiant"], say)


def _overview(say) -> int:
    with store.session() as conn:
        rows = conn.execute("SELECT c.identifiant, l.relie_le, l.refus_le FROM coros_liens l JOIN comptes c ON c.id = l.compte_id "
                            "ORDER BY c.identifiant").fetchall()
        level = coros.service.get(conn)[coros.FEATURE]
    opened = {"non": "fermées", "admin": "ouvertes à l'administrateur seul", "testeurs": "ouvertes aux testeurs", "tous": "ouvertes à tous"}[level]
    say(f"Montres COROS : {opened} (Administration → Nouveautés en test).")
    if not rows:
        say("Aucun compte relié pour l'instant.")
    for row in rows:
        say(f"  {row['identifiant']:<24} reliée le {row['relie_le'][:10]}" + (f", accès refusé par COROS le {row['refus_le'][:10]}" if row["refus_le"] else ""))
    say(USAGE)
    return 0


def _reach(say) -> int:
    """Sans aucun compte : le serveur atteint-il COROS, et COROS accepte-t-il Foulée ?"""
    try:
        with store.session() as conn:
            redirect = coros.redirect_uri()
            coros._app(conn, again=True)
    except (CorosError, garmin.GarminError) as exc:
        say(f"✗ {exc}")
        return 1
    say(f"✓ COROS répond ({client.server()}) et a inscrit Foulée.")
    say(f"✓ Après l'accord, il renverra chaque membre sur {redirect}")
    say("Il ne reste qu'à relier un compte : dans Foulée, Réglages → Connexions → « Montre COROS ».")
    return 0


def masked(text: str) -> str:
    """Une réponse de COROS sans rien de personnel : ni chiffre, ni nom de séance, ni lieu."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        line = re.sub(r"\d", "#", line)
        line = re.sub(r"(?i)\b(location|name|title|nickname|email|city|address|serial number|sn)\b(\s*[:=]\s*)[^|]*", r"\1\2…", line)
        line = re.sub(r"^(\s*#+\.\s+).+?(\s+[—–-]\s+#)", r"\1…\2", line)
        out.append(line[:160])
        if len(out) == KEPT:
            out.append("…")
            break
    return "\n".join(out)


def _steps(calls: client.CorosSession) -> Iterator[tuple[str, Callable[[], tuple[bool, str, str]]]]:
    """Chaque lecture : son nom, et de quoi la faire → (comprise ?, ce qu'on y a lu, la réponse)."""
    today = date.today()

    def day(back: int) -> str:
        return (today - timedelta(days=back)).strftime("%Y%m%d")

    found: list[dict] = []

    def sessions() -> tuple[bool, str, str]:
        text = calls.call("querySportRecords", startDate=day(29), endDate=day(0), sportTypeCodes=[65535], minDistanceKm=0, maxDistanceKm=10000,
                          minDurationMinutes=0, maxDurationMinutes=100000, maxAveragePace="", locationKeyword="", limit=100).text
        found.extend(parse.records(text))
        rows = [parse.activity_row(r) for r in found]
        good = sum(bool(r and r["duration_s"]) for r in rows)
        return good == len(rows) and (bool(rows) or bool(re.search(r"\bno\b|\(0 ", text, re.I))), f"{good} lue(s) sur {len(rows)}, en 30 jours", text

    def file() -> tuple[bool, str, str]:
        if not found:
            return True, "aucune séance à essayer", ""
        reply = calls.call("downloadActivityFitFiles", labelId=found[0]["id"], sportType=int(found[0].get("sport") or 0))
        fit = fitfile.extract_fit(reply.files[0][1]) if reply.files else None
        if not fit:
            return False, "pas de fichier .fit dans la réponse", reply.text
        decoded = fitfile.decode(fit)
        curves = ", ".join(k for k in decoded["streams"] if k != "t")
        return True, f"lu : {len(decoded['streams']['t'])} points ({curves}), {len(decoded['laps'])} tour(s)", ""

    def days_of(tool: str, kind: str, read, **arguments) -> Callable[[], tuple[bool, str, str]]:
        def ask() -> tuple[bool, str, str]:
            text = calls.call(tool, **arguments).text
            got, strange = read(text), parse.unknown(kind, text)
            more = f" ; libellés inconnus : {', '.join(strange[:12])}" if strange else ""
            return bool(got), f"{len(got)} jour(s) lu(s){more}", text
        return ask

    def lab(section: str, read) -> Callable[[], tuple[bool, str, str]]:
        def ask() -> tuple[bool, str, str]:
            text = calls.call("queryEvoLab", section=section).text
            got = read(text)
            return bool(got), f"lu : {', '.join(got) or 'rien'}", text
        return ask

    def planned() -> tuple[bool, str, str]:
        text = calls.call("queryTrainingSchedule", startDate=day(0), endDate=(today + timedelta(days=90)).strftime("%Y%m%d")).text
        items = parse.schedule(text)
        said = len(re.findall(r"idInPlan", text))
        return len(items) == said, f"{len(items)} séance(s) prévue(s) lue(s) sur {said}", text

    def watch() -> tuple[bool, str, str]:
        text = calls.call("queryDevices").text
        return bool(parse.device(text)), parse.device(text) or "modèle non reconnu", text

    yield "Montre", watch
    yield "Séances", sessions
    yield "Fichier d'une séance", file
    yield "Nuits", days_of("querySleepOverview", "sommeil", parse.nights, startDate=day(13), endDate=day(0))
    yield "VFC", days_of("querySleepHrv", "vfc", parse.hrv, startDate=day(6), endDate=day(0), days=7)
    yield "Journées", days_of("queryDailyHealthData", "journee", parse.days, days=7)
    yield "Forme", lab("overview", parse.fitness)
    yield "Récupération", lab("recovery", parse.recovery)
    yield "Calendrier", planned


def _check(account_id: int, ident: str, say) -> int:
    say(f"COROS, compte « {ident} » :")
    calls, wrong = coros.session(account_id), 0
    try:
        offered = {str(t.get("name")) for t in calls.tools()}
    except CorosError as exc:
        say(f"✗ {exc}")
        return 1
    missing = [name for name in OUTILS if name not in offered]
    say(f"✓ Accès accepté ; {len(offered)} outils proposés, tous ceux dont Foulée se sert sont là." if not missing
        else f"✗ {len(missing)} outil(s) introuvable(s), renommé(s) sans doute : " + ", ".join(f"{m} ({OUTILS[m]})" for m in missing))
    if missing:
        say("  Proposés : " + ", ".join(sorted(offered)))
    for label, ask in _steps(calls):
        try:
            good, told, text = ask()
        except CorosError as exc:
            good, told, text = False, f"{exc}" + (f" [{exc.detail}]" if exc.detail and exc.detail not in str(exc) else ""), ""
        except Exception as exc:  # noqa: BLE001 — un fichier illisible : le dire, et finir le tour
            good, told, text = False, f"illisible ({type(exc).__name__})", ""
        say(f"{'✓' if good else '!'} {label} : {told}")
        if not good:
            wrong += 1
            if text:
                say("    " + masked(text).replace("\n", "\n    "))
    say("Tout est lu." if not wrong and not missing else "Copie ces lignes à Claude : elles ne contiennent ni tes chiffres, ni le nom de tes séances. "
        "Une ligne « ! » peut aussi vouloir dire que cette montre n'a encore rien de ce genre.")
    return 0


def _reread(account_id: int, ident: str, say) -> int:
    """Après une mise à jour qui corrige une lecture : les réponses déjà reçues sont relues, sans rien redemander à COROS."""
    from . import db
    from .coros import sync

    if not espaces.exists(account_id):
        say(f"« {ident} » n'a pas encore d'espace : rien à relire.")
        return 1
    with espaces.using(account_id), db.session() as conn:
        counts = sync.reread(conn)
    names = {"sommeil": "nuit(s)", "vfc": "VFC", "journee": "journée(s)", "forme": "bilan(s) de forme", "recuperation": "récupération(s)"}
    say("Relu : " + ", ".join(f"{count} {names[kind]}" for kind, count in counts.items()) + ".")
    return 0

