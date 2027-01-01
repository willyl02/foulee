"""Ligne de commande : « foulee <commande> ».

    foulee app             l'application (icône près de l'horloge, synchro automatique)
    foulee setup           enregistrer ta clé API Garmin et la tester
    foulee sync            synchroniser (incrémental)
    foulee web             ouvrir l'interface (http://127.0.0.1:8770)
    foulee mcp             serveur pour Claude Desktop (lancé par Claude Desktop lui-même)
    foulee dossier         voir ou changer le dossier des données
    foulee demo            créer la base de démonstration
    foulee status          état général
    foulee diagnostic      tester chaque flux Garmin (rapport sans tes valeurs)
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from logging.handlers import RotatingFileHandler

from . import __version__, config, db, vault


def _setup_logging(command: str, quiet: bool = False, to_console: bool = True) -> None:
    # Un journal par type de processus (web, mcp, sync…) : sous Windows, deux processus
    # ne peuvent pas faire tourner le même fichier journal en même temps.
    handlers: list[logging.Handler] = [
        RotatingFileHandler(config.log_dir() / f"{command}.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    ]
    if to_console and not quiet:
        console = logging.StreamHandler(sys.stderr)
        console.setLevel(logging.WARNING)
        handlers.append(console)
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    logging.getLogger("garmin_personal_api").setLevel(logging.WARNING)


def _say(text: str = "") -> None:
    print(text, flush=True)


def _ask(question: str, default: str = "") -> str:
    try:
        answer = input(f"{question} ").strip()
    except EOFError:
        return default
    return answer or default


def _progress_printer(quiet: bool):
    state = {"last": ""}

    def report(message: str, fraction: float | None = None) -> None:
        if quiet or message == state["last"]:
            return
        state["last"] = message
        pct = f"{round(fraction * 100):3d} %  " if fraction is not None else "       "
        _say(f"  {pct}{message}")

    return report


# ---------------------------------------------------------------- commandes
_STOP_WORDS = ("q", "n", "non", "stop", "quitter")


def _key_instructions(clipboard: bool) -> None:
    from .garmin.client import KEY_PAGE

    if not clipboard:  # serveur ou console sans presse-papiers Windows : on colle la clé
        _say("Colle ici ta clé API Garmin : celle de ton PC, ou une nouvelle créée sur la page")
        _say(f"« API personnelle » de Garmin Connect ({KEY_PAGE}).")
        _say("Colle-la UNE seule fois puis appuie sur Entrée : rien ne s'affiche, c'est normal.\n")
        return
    _say("1. Dans Garmin Connect sur le web, ouvre la page « API personnelle » :")
    _say(f"   {KEY_PAGE}")
    _say("   Créer une clé → accepte les conditions → choisis la durée (1 an conseillé) → Créer.")
    _say("2. Copie la clé avec le bouton « Copier » de Garmin (sinon : clique dans la clé, Ctrl+A puis Ctrl+C).")
    _say("   Garde la fenêtre Garmin ouverte jusqu'à la confirmation : la clé ne s'affiche qu'une fois.")
    _say("3. Reviens ici et appuie simplement sur Entrée : Foulée lit la clé dans le presse-papiers.")
    _say("   Inutile de la coller. Elle ne s'affichera jamais à l'écran.\n")


def _read_key(first: bool, clipboard: bool) -> tuple[str, str] | None:
    """(texte brut, d'où il vient) ; None si la personne veut arrêter."""
    from . import keyinput

    if clipboard:
        prompt = ("Clé copiée ? Appuie sur Entrée : " if first
                  else "Entrée = relire le presse-papiers, q = arrêter : ")
    else:
        prompt = "Colle ta clé puis Entrée : " if first else "Colle ta clé puis Entrée (q = arrêter) : "
    typed = getpass.getpass(prompt)
    keyinput.drain_console_input()
    if typed.strip().lower() in _STOP_WORDS:
        return None
    if typed.strip() or not clipboard:
        return typed, "collée"
    text = keyinput.read_clipboard()
    if text is None:
        _say("Presse-papiers illisible : colle la clé à la place.")
        return getpass.getpass("Colle ta clé puis Entrée : "), "collée"
    return text, "lue dans le presse-papiers"


def _explain_refusal(exc: Exception) -> None:
    if not getattr(exc, "key_rejected", False):
        _say(f"✗ {exc}")
        return
    _say(f"✗ Garmin a refusé cette clé (HTTP {exc.status}).")  # type: ignore[attr-defined]
    if getattr(exc, "detail", ""):
        _say(f"  Réponse de Garmin : « {exc.detail} »")  # type: ignore[attr-defined]
    _say("  À essayer, dans l'ordre :")
    _say("  1. Reclique sur « Copier » dans la fenêtre Garmin, puis réessaie ici.")
    _say("  2. Clique sur « Terminé » chez Garmin (la clé reste dans le presse-papiers),")
    _say("     attends une minute, puis réessaie ici.")
    _say("  3. Vérifie sur la page « API personnelle » que la clé y figure, active.")
    _say("  Si ça bloque encore, transmets ces lignes à Claude (jamais la clé elle-même).\n")


def _enter_key() -> int:
    """Demande la clé, la nettoie, la fait vérifier par Garmin puis la range. 0 si c'est fait."""
    from . import keyinput
    from .garmin.client import GarminError, check_key

    clipboard = keyinput.clipboard_available()
    _key_instructions(clipboard)
    for attempt in range(6):
        got = _read_key(attempt == 0, clipboard)
        if got is None:
            _say("Arrêt : aucune clé enregistrée.")
            return 1
        raw, origin = got
        key, notes = keyinput.normalize_key(raw)
        if not key:
            _say("✗ Rien n'a été collé." if origin == "collée" else
                 "✗ Rien à lire : le presse-papiers est vide ou ne contient pas de texte. "
                 "Copie la clé chez Garmin, puis réessaie.")
            continue
        corrections = f" ({', '.join(notes)})" if notes else ""
        _say(f"Clé {origin} : {keyinput.describe_key(key)}{corrections}.")
        problem = keyinput.key_problem(key)
        if problem:
            _say(f"✗ Ce texte ne peut pas être une clé Garmin : {problem}. Recopie-la chez Garmin, puis réessaie.")
            continue
        if not keyinput.looks_like_garmin_key(key) and _ask(
                "Ce texte ne ressemble pas à une clé Garmin. L'envoyer quand même à Garmin pour vérification ? [o/N]",
                "n").lower() not in ("o", "oui", "y"):
            continue
        _say("Vérification auprès de Garmin…")
        try:
            info = check_key(key)
        except GarminError as exc:
            _explain_refusal(exc)
            continue
        where = vault.set_key(key)
        _say(f"✓ Garmin accepte la clé (jeton valable jusqu'au {info['jeton_expire']}).")
        if info.get("profil_erreur"):
            _say(f"  ! Lecture du profil impossible pour l'instant : {info['profil_erreur']}")
        _say(f"✓ Clé rangée dans : {where}")
        if origin != "collée" and keyinput.clear_clipboard():
            _say("✓ Presse-papiers vidé. Si l'historique du presse-papiers est activé (Win+V),")
            _say("  supprimes-y aussi la clé (icône corbeille ou « … » → Supprimer).")
        if clipboard:
            _say("  Tu peux cliquer sur « Terminé » dans Garmin Connect.")
        return 0
    _say("Trop d'essais pour cette fois : relance « foulee setup » quand tu veux (ou passe par les Réglages de Foulée).")
    return 2


def cmd_setup(args: argparse.Namespace) -> int:
    _say("\n=== Foulée : configuration de ta clé API Garmin ===\n")
    if vault.has_key() and _ask("Une clé est déjà enregistrée. La remplacer ? [o/N]", "n").lower() not in ("o", "oui", "y"):
        _say("Clé conservée.")
    else:
        code = _enter_key()
        if code:
            return code
    with db.session() as conn:
        settings = db.get_settings(conn)
    if args.sans_import:
        return 0
    default_since = (date.today() - timedelta(days=730)).isoformat()
    if settings.get("historique_depuis"):
        _say(f"\nHistorique déjà importé depuis le {settings['historique_depuis']}.")
        if _ask("Lancer une synchro maintenant ? [O/n]", "o").lower() in ("n", "non"):
            return 0
        return cmd_sync(argparse.Namespace(depuis=None, sans_fit=False, fit_jours=None, quiet=False))
    _say("\nPremier import : jusqu'où remonter ? (2 ans par défaut ; plus c'est loin, plus c'est long)")
    since = _ask(f"Date de début AAAA-MM-JJ [{default_since}] :", default_since)
    try:
        date.fromisoformat(since)
    except ValueError:
        _say("Date illisible : j'utilise la valeur par défaut.")
        since = default_since
    return cmd_sync(argparse.Namespace(depuis=since, sans_fit=False, fit_jours=None, quiet=False))


def _profiles_for(name: str | None) -> list[dict]:
    """Profils visés par une commande : tous, ou celui dont on donne le prénom ou l'identifiant."""
    from . import utilisateurs

    entries = utilisateurs.profiles()
    if not name:
        return entries
    wanted = name.strip().casefold()
    found = [e for e in entries if e["id"] == name or utilisateurs.card(e)["prenom"].casefold() == wanted]
    if not found:
        names = ", ".join(utilisateurs.card(e)["prenom"] for e in entries)
        raise SystemExit(f"Profil inconnu : « {name} ». Profils : {names}.")
    return found


def cmd_sync(args: argparse.Namespace) -> int:
    """Synchronise chaque profil qui a une clé (ou celui demandé avec --profil).

    --auto (minuterie du serveur, toutes les 15 minutes) : seulement les sources dont la synchro est due,
    au rythme choisi dans les Réglages de chaque profil (3 heures par défaut)."""
    from . import sync, utilisateurs

    targets = _profiles_for(getattr(args, "profil", None))
    if getattr(args, "auto", False):
        return _sync_due(args, targets)
    if len(targets) == 1:
        with config.using_profile(targets[0]):
            return _sync_profile(args)
    worst = 0
    for entry in targets:
        with config.using_profile(entry):
            name = utilisateurs.card(entry)["prenom"]
            if not config.is_demo() and not sync.can_sync():
                if not args.quiet:
                    _say(f"\n— {name} : ni clé API Garmin, ni Withings, ni Strava, ni calendrier, profil passé.")
                continue
            if not args.quiet:
                _say(f"\n— {name}")
            worst = max(worst, _sync_profile(args))
    return worst


def _sync_due(args: argparse.Namespace, targets: list[dict]) -> int:
    """Synchro automatique : chaque profil, seulement les sources dont le délai est écoulé."""
    from . import db, sync, utilisateurs

    from .strava import cache as strava_cache

    worst = 0
    for entry in targets:
        with config.using_profile(entry):
            strava_cache.purge_file()  # rien de Strava au-delà de 48 heures, même sans synchro due
            if sync.is_running():
                continue  # une synchro est déjà en cours (« Synchroniser », premier import) : rien à ajouter
            with db.session(readonly=True) as conn:
                due = sync.due_sources(conn)
            due = due or sync.watch_check()  # une nouvelle séance chez Garmin : pas besoin d'attendre 3 heures
            if not due:
                continue
            if not args.quiet:
                _say(f"\n— {utilisateurs.card(entry)['prenom']} : {', '.join(sync.LABELS[s] for s in due)}")
            worst = max(worst, _sync_profile(args, sources=due))
    return worst


def _sync_profile(args: argparse.Namespace, sources: list[str] | None = None) -> int:
    from . import sync

    since = date.fromisoformat(args.depuis) if getattr(args, "depuis", None) else None
    started = time.monotonic()
    if not args.quiet:
        _say("Synchro en cours (tu peux laisser tourner)…")
    try:
        result = sync.run(since=since, fit_days=args.fit_jours, with_fit=not args.sans_fit,
                          progress=_progress_printer(args.quiet), sources=sources)
    except sync.SyncBusy as exc:
        _say(str(exc))
        return 3
    except Exception as exc:
        logging.getLogger("foulee").exception("Synchro impossible")
        _say(f"✗ Synchro impossible : {exc}")
        return 2
    if args.quiet:
        return 0 if result.get("statut") in ("ok", "partiel", "demo") else 2
    if result.get("statut") == "demo":
        _say(result["message"])
        return 0
    garmin = result["sources"].get("garmin")
    withings = result["sources"].get("withings")
    if garmin is not None and "erreur" in garmin:
        _say(f"✗ {garmin['erreur']}")
        return 2
    if garmin is None and withings is not None and "erreur" in withings:  # synchro de Withings seul
        _say(f"✗ Withings : {withings['erreur']}")
        return 2
    calendar = result["sources"].get("calendrier")
    if result.get("statut") == "echec" and calendar is not None and set(result["sources"]) == {"calendrier"}:
        _say(f"✗ Calendrier : {calendar['erreur']}")  # (message sans le lien : il est secret)
        return 2
    calls = f" ({garmin.get('appels', 0)} appels à Garmin)" if garmin is not None else ""
    _say(f"\n✓ Synchro {result['statut']} en {round(time.monotonic() - started)} s{calls}")
    if garmin is not None:
        for label, count in garmin.get("flux", {}).items():
            _say(f"   {label:<20} {count} jour(s)")
        _say(f"   séances              {garmin.get('seances_nouvelles', 0)} nouvelle(s), {garmin.get('seances_maj', 0)} mise(s) à jour")
        _say(f"   fichiers FIT         {garmin.get('fit', 0)} téléchargé(s)")
        for error in garmin.get("erreurs", []):
            _say(f"   ! {error}")
    if withings is not None:
        if "erreur" in withings:
            _say(f"   ! Withings : {withings['erreur']}")
        else:
            _say(f"   Withings             {withings.get('mesures', 0)} mesure(s), {withings.get('nuits', 0)} nuit(s)")
            for error in withings.get("erreurs", []):
                _say(f"   ! Withings : {error}")
    if calendar is not None:
        if "erreur" in calendar:
            _say(f"   ! Calendrier : {calendar['erreur']}")
        else:
            _say(f"   calendrier           {calendar.get('a_venir', 0)} séance(s) ou course(s) à venir")
    return 0


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def cmd_web(args: argparse.Namespace) -> int:
    import uvicorn

    from .web import create_app

    if args.demo:
        config.set_demo(True)
        if not config.db_path().exists():
            _say("Création de la base de démonstration…")
            from . import demo

            demo.build()
    url = f"http://127.0.0.1:{args.port}/"
    if _port_in_use(args.port):
        _say(f"L'interface tourne déjà : {url}")
        if not args.sans_navigateur:
            webbrowser.open(url)
        return 0
    # 127.0.0.1 sur le PC ; 0.0.0.0 sur le serveur pour le réseau local (avec mot de passe)
    host = args.hote or os.environ.get("FOULEE_ECOUTE") or "127.0.0.1"
    os.environ["FOULEE_ECOUTE"] = host
    os.environ["FOULEE_PORT"] = str(args.port)
    _say(f"\nFoulée {'(démo) ' if args.demo else ''}→ {url}")
    if host not in ("127.0.0.1", "localhost"):
        from . import access

        for address in access.lan_addresses(args.port):
            _say(f"Réseau local → {address}/ ({'mot de passe demandé' if access.is_enabled() else 'accès à activer dans les Réglages'})")
    _say("Garde cette fenêtre ouverte tant que tu utilises l'interface (Ctrl+C pour arrêter).\n")
    if not args.sans_navigateur:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # proxy_headers=False : derrière Tailscale, l'adresse vue reste celle de la machine (127.0.0.1)
    uvicorn.run(create_app(), host=host, port=args.port, log_level="warning", proxy_headers=False,
                timeout_graceful_shutdown=5)  # un arrêt borné (voir le relais)
    return 0


def cmd_lan(args: argparse.Namespace) -> int:
    from . import access

    if args.desactiver:
        _say("✓ Accès depuis le réseau local désactivé." if access.disable() else "L'accès était déjà désactivé.")
        return 0
    _say(f"Mot de passe qui protégera Foulée sur le réseau local ({access.MIN_LENGTH} caractères au moins).")
    first = getpass.getpass("Mot de passe : ")
    second = getpass.getpass("Encore une fois : ")
    if first != second:
        _say("✗ Les deux saisies diffèrent : rien n'a changé.")
        return 1
    try:
        access.set_password(first)
    except ValueError as exc:
        _say(f"✗ {exc}")
        return 1
    addresses = access.lan_addresses(config.DEFAULT_PORT)
    _say("✓ Accès activé" + (f" : {', '.join(addresses)}" if addresses else ".")
         + " Les appareils déjà connectés devront saisir le nouveau mot de passe.")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    if args.demo:
        config.set_demo(True)
    from .mcp_server import serve

    serve()
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from . import demo

    _say("Génération des données fictives (une vingtaine de secondes)…")
    counts = demo.build()
    _say(f"✓ Base démo prête : {counts['activities']} séances, {counts['daily']} valeurs quotidiennes.")
    _say("  Ouvre-la avec : foulee web --demo")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from . import sync

    _say(f"Foulée {__version__}")
    _say(f"  Dossier de données : {config.root_dir()}")
    _say(f"  Clé API Garmin     : {'enregistrée' if vault.has_key() else 'absente (foulee setup)'}")
    from .strava import client as strava_client

    if strava_client.has_app():
        _say(f"  Strava             : {'connecté (lecture seule, cache de 48 heures)' if strava_client.connected() else 'appli enregistrée, compte non connecté'}")
    from . import calendrier

    if calendrier.linked():  # jamais le lien lui-même : il est secret
        _say("  Calendrier         : relié (lien rangé dans le coffre)")
    token = config.token_cache_file()
    if token.exists():
        try:
            expires = json.loads(token.read_text(encoding="utf-8")).get("expires_at")
            _say(f"  Jeton temporaire   : valable jusqu'au {datetime.fromtimestamp(expires):%d/%m/%Y %H:%M}")
        except (ValueError, OSError, TypeError):
            pass
    if not config.db_path().exists():
        _say("  Base               : pas encore créée")
        return 0
    with db.session() as conn:
        counts = db.table_counts(conn)
        info = sync.last_sync_info(conn)
        first = conn.execute("SELECT MIN(date) AS d FROM daily").fetchone()["d"]
    _say(f"  Base               : {counts['activities']} séances, {counts['daily']} valeurs, {counts['streams']} séances avec courbes")
    _say(f"  Données depuis     : {first or '–'}")
    _say(f"  Dernière synchro   : {info.get('derniere_reussie') or 'jamais'}")
    from . import utilisateurs

    cards = utilisateurs.cards()
    if len(cards) > 1:
        names = ", ".join(f"{c['prenom']}{' (principal)' if c['principal'] else ''}" for c in cards)
        _say(f"  Profils            : {names}  (foulee sync --profil <prénom> pour un seul)")
    return 0


def cmd_diagnostic(args: argparse.Namespace) -> int:
    from .garmin.diagnostic import run as run_diagnostic

    _say("Diagnostic : un appel par flux Garmin, rapport sans tes valeurs…")
    path = run_diagnostic()
    _say(f"\n✓ Rapport écrit : {path}")
    _say("  Il ne contient que des noms de champs et des statuts : tu peux me le transmettre.")
    return 0


def cmd_reparse(args: argparse.Namespace) -> int:
    from .garmin.sync import reparse_all

    with db.session() as conn:
        counts = reparse_all(conn)
    _say(f"✓ Tables reconstruites depuis le brut : {counts}")
    return 0


def cmd_fit(args: argparse.Namespace) -> int:
    from . import analysis
    from .garmin.client import GarminSession
    from .garmin.sync import fetch_fit

    cutoff = (date.today() - timedelta(days=args.jours)).isoformat()
    with db.session() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM activities WHERE has_streams = 0 AND source = 'garmin' AND date >= ? ORDER BY date DESC",
            (cutoff,))]
        if not ids:
            _say("Aucun fichier FIT manquant sur cette période.")
            return 0
        settings = db.get_settings(conn)
        hrp = analysis.hr_profile(conn, settings)
        with GarminSession() as session:
            for index, activity_id in enumerate(ids, 1):
                status = fetch_fit(session, conn, activity_id, settings, hrp)
                conn.commit()
                _say(f"  {index}/{len(ids)}  {activity_id}  {status}")
        analysis.recompute_daily_calc(conn)
    return 0


def _make_sure_claude_is_closed() -> None:
    """Claude Desktop réécrit son fichier de configuration : il doit être fermé pendant qu'on le modifie."""
    from . import claude_desktop

    if not claude_desktop.is_running():
        return
    _say("Claude Desktop est ouvert. Il garde ses réglages dans ce fichier et pourrait effacer la modification.")
    _ask("Quitte-le (clic droit sur son icône près de l'horloge → Quitter), puis appuie sur Entrée.")
    for _ in range(10):
        if not claude_desktop.is_running():
            return
        time.sleep(1)
    if _ask("Claude tourne encore. Le fermer de force ? (ferme aussi Claude Code s'il est ouvert) [o/N]",
            "n").lower() in ("o", "oui", "y"):
        claude_desktop.close()
        time.sleep(2)
    else:
        _say("  J'écris quand même. Si Foulée n'apparaît pas après redémarrage, relance cette commande Claude fermé.")


def cmd_claude_config(args: argparse.Namespace) -> int:
    from . import claude_desktop

    if not (args.ecrire or args.retirer):
        _say("Bloc à placer dans « mcpServers » du fichier de configuration de Claude Desktop :\n")
        _say(json.dumps({"mcpServers": {"foulee": claude_desktop.mcp_entry()}}, indent=2, ensure_ascii=False))
        _say("\nFichiers de configuration de Claude Desktop sur ce PC :")
        info = claude_desktop.status()
        for item in info["fichiers"]:
            state = "JSON invalide" if not item["valide"] else (
                "Foulée présent" if item["foulee"] else "sans Foulée")
            _say(f"  {item['chemin']}  ({state})")
        if not info["fichiers"]:
            _say("  aucun pour l'instant")
        _say("\nPour l'y ajouter : foulee claude-config --ecrire")
        return 0
    _make_sure_claude_is_closed()
    report = claude_desktop.write(remove=args.retirer)
    for backup in report["sauvegardes"]:
        _say(f"  Sauvegarde : {backup}")
    for path in report["modifies"]:
        _say(f"✓ Foulée {'retiré de' if args.retirer else 'ajouté à'} : {path}")
    for error in report["erreurs"]:
        _say(f"✗ {error}")
    if not args.retirer:
        _say("  Relance Claude Desktop. Au tout premier démarrage, Foulée peut mettre une vingtaine")
        _say("  de secondes à apparaître (Paramètres → Développeur, ou bouton + → Connecteurs).")
    return 2 if report["erreurs"] else 0


def cmd_app(args: argparse.Namespace) -> int:
    from . import desktop

    if args.quitter:
        stopped = desktop.quit_running()
        _say("Foulée est fermé." if stopped else "Foulée ne répond pas : ferme-le depuis son icône près de l'horloge.")
        return 0 if stopped else 1
    return desktop.main(port=args.port, at_login=args.demarrage, after_update=args.apres_maj,
                        no_browser=args.sans_navigateur, no_tray=args.sans_icone)


def _size(octets: int) -> str:
    for unit in ("o", "Ko", "Mo", "Go"):
        if octets < 1024 or unit == "Go":
            return f"{octets:.0f} {unit}" if unit == "o" else f"{octets:.1f} {unit}".replace(".", ",")
        octets /= 1024
    return ""


def cmd_folder(args: argparse.Namespace) -> int:
    from . import datadir

    if not args.chemin and not args.defaut:
        info = datadir.describe()
        source = {"env": "imposé par FOULEE_DATA", "reglages": "choisi dans les Réglages",
                  "defaut": "dossier par défaut"}[info["source"]]
        _say(f"Dossier des données : {info['chemin']}  ({source}, {_size(info['taille'])})")
        content = info["contenu"]
        if content and not content.get("illisible"):
            _say(f"  {content['seances']} séances, {content['valeurs']} valeurs du {content['debut']} au {content['fin']}")
        if info["onedrive"]:
            _say("  ! Ce dossier est synchronisé par OneDrive : tes données de santé partent dans le cloud.")
        for old in datadir.previous_installs():
            _say(f"  Autres données Foulée sur ce PC : {old['chemin']} ({old['contenu']['seances']} séances)"
                 f" → foulee dossier \"{old['chemin']}\" --importer")
        return 0
    target = str(config.default_data_dir()) if args.defaut else args.chemin
    if args.utiliser:
        mode = "utiliser"
    elif args.importer:
        mode = "importer"
    elif args.defaut and datadir.summary(config.default_data_dir()):
        mode = "utiliser"
    else:
        mode = "deplacer"
    verb = {"deplacer": "Copie des données vers", "utiliser": "Passage sur", "importer": "Import des données de"}[mode]
    _say(f"{verb} {target}…")
    try:
        report = datadir.change(target, mode)
    except datadir.DataDirError as exc:
        _say(f"✗ {exc}")
        return 1
    base = report.get("base") or {}
    if mode == "importer":
        _say(f"✓ Données importées : {base.get('seances', 0)} séances, {base.get('valeurs', 0)} valeurs, "
             f"{report.get('fichiers_fit', 0)} fichiers FIT.")
        return 0
    _say(f"✓ Foulée utilise maintenant {report['nouveau']}"
         + (f" ({base.get('seances', 0)} séances, {base.get('valeurs', 0)} valeurs)." if base else "."))
    if mode == "deplacer":
        _say(f"  L'ancien dossier ({report['ancien']}) n'a pas été effacé : supprime-le toi-même une fois rassuré.")
    for path in report.get("claude", []):
        _say(f"  Claude Desktop mis à jour : {path}")
    if report.get("onedrive"):
        _say("  ! Ce dossier est synchronisé par OneDrive : tes données de santé partiront dans le cloud.")
    return 0


def cmd_before_uninstall(args: argparse.Namespace) -> int:
    from . import uninstall

    report = uninstall.before_uninstall(erase=args.effacer_donnees)
    for path in report.get("claude", {}).get("modifies", []):
        _say(f"Foulée retiré de Claude Desktop : {path}")
    if args.effacer_donnees:
        _say(f"{len(report['effaces'])} élément(s) effacé(s).")
    return 0


def cmd_forget_key(args: argparse.Namespace) -> int:
    removed = vault.delete_key()
    _say("✓ Clé supprimée de cet ordinateur." if removed else "Aucune clé enregistrée.")
    return 0


def cmd_reset_views(args: argparse.Namespace) -> int:
    from . import views

    with db.session() as conn:
        views.reset_default_views(conn)
    _say("✓ Vues par défaut restaurées (tes vues personnelles sont conservées).")
    return 0


# ------------------------------------------------------------------- relais
def _new_password(label: str = "Mot de passe") -> str | None:
    import getpass

    from .relais import store

    for _ in range(3):
        first = getpass.getpass(f"{label} ({store.MIN_PASSWORD} caractères au moins) : ")
        try:
            store.validate_password(first)
        except store.RelayError as exc:
            _say(str(exc))
            continue
        if getpass.getpass("Le même, pour confirmer : ") == first:
            return first
        _say("Les deux saisies ne sont pas identiques.")
    return None


def _relay_garmin(args: argparse.Namespace) -> int:
    """« foulee relais garmin » : enregistre l'appli Garmin du club (Training API) sur la machine du relais.
    Le Client Secret se tape ici, sans s'afficher ; il ne repart jamais du relais."""
    import getpass

    from .relais import garmin

    current = garmin.app_settings()
    if args.identifiant in ("recus", "donnees", "verifier", "rejouer", "planning"):
        return _relay_garmin_data(args)
    if args.identifiant == "retirer":
        from . import vault

        vault.delete_secret("relais-garmin-appli")
        _say("Appli Garmin retirée : l'envoi vers les montres est coupé (les élèves restent reliés).")
        return 0
    if args.identifiant == "tester":
        if not current:
            _say("Aucune appli Garmin enregistrée : lance « foulee relais garmin ».")
            return 1
        try:
            result = garmin.check_app()
        except garmin.GarminError as exc:
            _say(str(exc))
            return 1
        _say(f"Client ID {result['client_id']}, Client Secret de {result['secret']} caractères.")
        for attempt in result["essais"]:
            _say(f"  {'✓' if attempt['ok'] else '·'} {attempt['adresse']}, identifiants en {attempt['identifiants']} : "
                 f"HTTP {attempt['http']} {attempt['motif']}".rstrip())
        if result["ok"]:
            _say("✓ Garmin reconnaît l'appli : Client ID et Client Secret sont bons.")
            _say(f"  Vérifie aussi chez Garmin l'« OAuth redirect URL » : {result['retour']}")
            return 0
        _say("✗ Garmin ne reconnaît pas ce Client ID avec ce Client Secret. Recopie-les depuis le portail "
             "(Apps → Foulée) : « foulee relais garmin », puis « oui » pour remplacer. Un secret régénéré chez "
             "Garmin remplace l'ancien : c'est le dernier affiché qu'il faut.")
        return 1
    if current:
        _say(f"Appli Garmin enregistrée : Client ID {current['client_id']}")
        _say(f"Adresse de retour à déclarer chez Garmin : {garmin.redirect_uri(current)}")
        if _ask("La remplacer ? (oui/non)", "non").lower() != "oui":
            return 0
    _say("Les valeurs de ton appli « Foulée » sur le portail développeur de Garmin (Apps → Foulée → Credential).")
    client_id = ""
    while not client_id:
        client_id = _ask("Client ID :").strip()
    secret = ""
    for _ in range(3):
        secret = getpass.getpass("Client Secret (ne s'affiche pas ; colle-le avec un clic droit ou Ctrl+Maj+V, "
                                 "puis Entrée) : ").strip()
        if secret == client_id:
            _say("C'est le Client ID : il faut le Client Secret, juste en dessous chez Garmin.")
        elif secret:
            _say(f"Client Secret reçu ({len(secret)} caractères).")
            break
        else:
            _say("Rien reçu : dans un terminal, Ctrl+V ne colle pas. Clic droit → Coller, ou Ctrl+Maj+V.")
        secret = ""
    if not secret:
        return 1
    address = _ask("Adresse publique du relais (ex. https://relais.mon-club.com) :",
                   current["adresse"] if current else "")
    try:
        saved = garmin.save_app(client_id, secret, address)
    except garmin.GarminError as exc:
        _say(str(exc))
        return 1
    _say("Appli Garmin enregistrée (fichier lisible par le relais seul).")
    _say(f"Vérifie chez Garmin que l'« OAuth redirect URL » est exactement : {saved['retour']}")
    _say("Pas besoin de relancer le relais : les élèves peuvent envoyer leurs séances sur leur montre.")
    return 0


def _relay_garmin_data(args: argparse.Namespace) -> int:
    """« garmin recus » : ce que Garmin a poussé, compté par coureur et par type (jamais le contenu).
    « garmin donnees IDENTIFIANT » : l'accord « Recevoir mes données Garmin » d'un coureur (pour les essais : c'est
    à lui de le donner, et il peut le retirer)."""
    from .relais import garmin, garmin_recus, store

    with store.session() as conn:
        if args.identifiant == "recus":
            last = garmin_recus.last_push(conn)
            if last is None:
                _say("Garmin n'a encore rien envoyé au relais (cases « enabled » cochées sur son portail ?).")
            else:
                kept, dropped = last.get("ranges", 0), last.get("jetes", 0)
                _say(f"Dernier envoi de Garmin : {last['le']} ({', '.join(last.get('types') or []) or 'vide'}) — "
                     f"{kept} gardé(s), {dropped} jeté(s) faute d'accord ou de compte relié.")
            rows = garmin_recus.summary(conn)
            if not rows:
                _say("Aucun compte relié à Garmin.")
                return 0
            for row in rows:
                state = "accord donné" if row["donnees"] else "pas d'accord : rien n'est gardé"
                what = f"{row['n']} {row['type']} (dernier {row['dernier']})" if row["type"] else "rien reçu"
                _say(f"  {row['identifiant']} — {state} — {what}")
            return 0
        ident = (args.valeur or "").strip().lower()
        account = conn.execute("SELECT * FROM comptes WHERE identifiant = ?", (ident,)).fetchone() if ident else None
        if account is None:
            _say("Usage : foulee relais garmin donnees IDENTIFIANT (un compte relié à Garmin)")
            return 1
        row = garmin.link_row(conn, account["id"])
        if row is None:
            _say(f"« {ident} » n'est pas relié à Garmin : il doit d'abord relier sa montre depuis Foulée.")
            return 1
        if args.identifiant == "rejouer":
            if not row["donnees"]:
                _say(f"« {ident} » n'a pas donné son accord : rien à rejouer.")
                return 1
            conn.commit()  # la file se relit dans sa propre session : rien ne doit rester verrouillé ici
            count = garmin_recus.replay(account["id"])
            _say(f"✓ {count} résumé(s) de la file rangé(s) dans l'espace de « {ident} ».")
            return 0
        if args.identifiant == "planning":
            today = store.local_now().date()
            try:
                items = garmin.planned(conn, account["id"], (today - timedelta(days=1)).isoformat(),
                                       (today + timedelta(days=14)).isoformat())
            except (garmin.GarminError, garmin.NeedLink) as exc:
                _say(f"Planning illisible : {exc}")
                return 1
            _say(f"Montre de « {ident} » reliée le {row['relie_le']}. Envoyé par Foulée et planifié chez Garmin, d'hier "
                 f"à dans 14 jours : {len(items) or 'rien'}.")
            for x in items:
                _say(f"  {x['date']}  {x['titre'] or 'séance illisible (HTTP ' + str(x['http']) + ')'}  {x['sport'] or ''}".rstrip())
            return 0
        if args.identifiant == "verifier":
            try:
                granted = garmin.check_permissions(conn, account["id"])
            except (garmin.GarminError, garmin.NeedLink) as exc:
                _say(f"Autorisations illisibles : {exc}")
                return 1
            _say(f"« {ident} » a permis à Foulée chez Garmin : {', '.join(granted) or 'rien'}.")
            missing = [p for p in garmin.DATA_PERMISSIONS if p not in granted]
            if missing:
                _say(f"Il manque {', '.join(missing)} : Garmin n'enverra pas ces données. Délie la montre dans Foulée "
                     "puis relie-la (« Envoyer sur ma montre ») en laissant tout coché sur la page de Garmin ; "
                     "l'accord « donnees » est alors à redonner.")
                return 1
            _say("✓ Santé et activités autorisées : Garmin enverra ses données à chaque synchro.")
            return 0
        _say(f"« {ident} » : accord {'donné' if row['donnees'] else 'pas donné'} pour recevoir ses données Garmin.")
        _say("Ne le change qu'à la demande du coureur. Retirer l'accord arrête la réception ; ce qui est déjà arrivé reste dans "
             "son espace, et lui seul l'efface, dans ses Réglages.")
        answer = _ask("Recevoir ses données Garmin ? (oui/non)", "oui" if row["donnees"] else "non").lower()
        if answer not in ("oui", "non"):
            _say("Réponds par oui ou par non.")
            return 1
        garmin.set_data_consent(conn, account["id"], answer == "oui")
    _say("✓ Accord donné : ses prochaines synchros arriveront sur le relais." if answer == "oui"
         else "✓ Accord retiré : plus rien n'arrive pour lui. Ce qu'il a déjà dans Foulée y reste.")
    return 0


def _relay_email(args: argparse.Namespace) -> int:
    """« foulee relais email » : le service d'envoi d'e-mails du relais (SMTP, Brevo par défaut). La clé SMTP se
    tape ici, sans s'afficher ; elle ne repart jamais du relais et n'est jamais affichée, que sa longueur."""
    import getpass

    from .relais import courriel

    current = courriel.public()

    def ask(question: str, default: str = "") -> str:
        return _ask(question.replace(" :", f" [{default}] :") if default else question, default)

    if args.identifiant == "retirer":
        courriel.remove()
        _say("Service d'envoi retiré : le relais n'envoie plus d'e-mails (les notifications ntfy continuent).")
        return 0
    if args.identifiant == "tester":
        if not current:
            _say("Aucun service d'envoi : lance « sudo foulee relais email ».")
            return 1
        to = args.valeur or _ask("Adresse où envoyer l'essai :").strip()
        try:
            courriel.send(to, "Foulée : e-mail d'essai du relais",
                          "Le relais du club sait envoyer des e-mails : les élèves et les coachs peuvent les activer "
                          "dans Foulée, Réglages › Club et coach › Notifications.",
                          footer="E-mail d'essai envoyé par l'administrateur du relais Foulée.")
        except courriel.MailError as exc:
            _say(f"✗ {exc}")
            return 1
        _say(f"✓ E-mail d'essai envoyé à {to} : regarde ta boîte (et les indésirables, la première fois).")
        return 0
    if args.identifiant:
        _say("Usage : foulee relais email [tester ADRESSE | retirer]")
        return 1
    if current:
        _say(f"Service d'envoi : {current['hote']}:{current['port']}, identifiant {current['identifiant']}, "
             f"clé de {current['cle']} caractères, expéditeur « {current['nom']} » <{current['expediteur']}>.")
        if _ask("Le remplacer ? (oui/non)", "non").lower() != "oui":
            return 0
    _say("Les réglages SMTP de ton service d'envoi (chez Brevo : Paramètres → SMTP & API → onglet SMTP).")
    host = ask("Serveur SMTP :", current["hote"] if current else courriel.DEFAULT_HOST).strip()
    port = ask("Port (587 conseillé) :", str(current["port"]) if current else str(courriel.DEFAULT_PORT)).strip()
    login = ""
    while not login:
        login = ask("Identifiant SMTP (chez Brevo, une adresse en …@smtp-brevo.com) :",
                     current["identifiant"] if current else "").strip()
    password = ""
    for _ in range(3):
        password = getpass.getpass("Clé SMTP (ne s'affiche pas ; colle-la avec un clic droit ou Ctrl+Maj+V, puis "
                                   "Entrée) : ").strip()
        if password.startswith("xkeysib-"):
            _say("C'est une clé d'API (xkeysib-…) : il faut une clé SMTP (xsmtpsib-…), dans l'onglet SMTP.")
            password = ""
        elif password:
            _say(f"Clé SMTP reçue ({len(password)} caractères).")
            break
        else:
            _say("Rien reçu : dans un terminal, Ctrl+V ne colle pas. Clic droit → Coller, ou Ctrl+Maj+V.")
    if not password:
        return 1
    sender = ask("Adresse d'expédition (sur le domaine authentifié, ex. notifications@foulee-coach.com) :",
                  current["expediteur"] if current else "").strip()
    name = ask("Nom d'expéditeur :", current["nom"] if current else courriel.DEFAULT_NAME).strip()
    try:
        saved = courriel.save(host, port, login, password, sender, name)
    except courriel.MailError as exc:
        _say(str(exc))
        return 1
    _say(f"✓ Service d'envoi enregistré ({saved['hote']}:{saved['port']}, fichier lisible par le relais seul).")
    _say("Essaie-le : sudo foulee relais email tester TON-ADRESSE. Pas besoin de relancer le relais.")
    return 0


def cmd_relais(args: argparse.Namespace) -> int:
    """Le relais du club : le lancer, et gérer ses comptes coach (sur la machine du relais)."""
    from .relais import store

    action = args.action
    if action == "serveur":
        import uvicorn

        from .relais import notifs
        from .relais.app import create_relay_app

        _say(f"Relais Foulée {__version__} → http://{args.hote}:{args.port}/ (Ctrl+C pour arrêter)")
        notifs.start_ticker()  # les e-mails retenus par les heures calmes
        # proxy_headers=False : le tunnel Cloudflare arrive par la machine elle-même ; l'adresse du visiteur
        # est lue dans CF-Connecting-IP, seulement pour ces connexions-là
        from .enligne import create_online_app, start_server
        from .relais.hotes import Dispatch
        from .vitrine import create_site_app

        # relais.<domaine> : le relais ; app.<domaine> : Foulée en ligne ; <domaine> : le site public (hotes.py)
        dispatch = Dispatch(create_relay_app(), create_online_app, create_site_app)
        start_server(dispatch.app_for("app"), args.hote, args.port, dispatch.relay)  # synchro automatique, appels au relais en local
        # à l'arrêt (mise à jour), 5 s pour finir les requêtes en cours, pas plus : sans cette borne, uvicorn attend
        # chaque connexion encore ouverte, et le redémarrage traîne jusqu'à ce que systemd tue le processus
        uvicorn.run(dispatch, host=args.hote, port=args.port, log_level="warning", proxy_headers=False,
                    timeout_graceful_shutdown=5)
        return 0
    if action == "garmin":
        return _relay_garmin(args)
    if action == "email":
        return _relay_email(args)
    if action == "coros":
        from . import cli_coros

        return cli_coros.run(args.identifiant, args.valeur, _say)
    if action == "drive":
        from . import cli_drive

        return cli_drive.run(args.identifiant, _say, _ask)
    with store.session() as conn:
        if action == "comptes":
            rows = store.accounts(conn)
            if not rows:
                _say("Aucun compte. Crée le tien : foulee relais admin")
            for row in rows:
                role = "coach" + (" (admin)" if row["admin"] else "") + (
                    f", élève de {(row.get('coach') or {}).get('nom', '?')}" if row.get("double") else "") \
                    if row["role"] == "coach" \
                    else "sans coach (montre)" if row["role"] == "solo" \
                    else f"élève de {(row.get('coach') or {}).get('nom', '?')}"
                state = "" if row["actif"] else "  [désactivé]"
                seen = row["derniere_connexion"] or "jamais connecté"
                _say(f"  {row['identifiant']:<24} {row['nom']:<24} {role:<28} {seen}{state}")
            return 0
        if action == "groupes":
            coaches = [r for r in store.accounts(conn) if r["role"] == "coach"]
            if not coaches:
                _say("Aucun coach. Crée le tien : foulee relais admin")
            for c in coaches:
                kids = store.students(conn, c["id"])
                _say(f"{c['nom']} ({c['identifiant']}){' · admin' if c['admin'] else ''}"
                     f"{'' if c['actif'] else ' [désactivé]'} : {len(kids)} élève{'s' if len(kids) > 1 else ''}")
                for k in kids:
                    watch = conn.execute("SELECT 1 FROM garmin_liens WHERE compte_id = ?", (k["id"],)).fetchone()
                    notif = conn.execute("SELECT reglages FROM notifications WHERE compte_id = ?", (k["id"],)).fetchone()
                    phone = bool(notif and (json.loads(notif["reglages"]).get("ntfy") or {}).get("actif"))
                    tags = ", ".join(t for t in ("montre reliée" if watch else "", "notifications" if phone else "",
                                                 "désactivé" if not k["actif"] else "") if t)
                    _say(f"    {k['nom']:<24} {k['identifiant']:<20} {k['derniere_connexion'] or 'jamais connecté'}"
                         f"{f'  ({tags})' if tags else ''}")
            return 0
        if action in ("admin", "coach"):
            if action == "admin" and store.has_admin(conn) and not args.force:
                _say("Un administrateur existe déjà (foulee relais comptes). Pour un coach : foulee relais coach")
                return 1
            ident = args.identifiant or _ask("Identifiant (ex. william.l) :")
            name = args.nom or _ask("Nom affiché (ex. William L.) :")
            password = _new_password()
            if not password:
                return 1
            try:
                account = store.create_account(conn, ident=ident, name=name, password=password, role="coach",
                                               admin=action == "admin")
            except store.RelayError as exc:
                _say(str(exc))
                return 1
            _say(f"Compte {'administrateur et ' if action == 'admin' else ''}coach « {account['identifiant']} » créé.")
            _say("Dans Foulée : Réglages → Coach et élèves → « J'ai un compte », avec l'adresse du relais.")
            return 0
        if action == "code-admin":
            from . import enligne_admin_code

            admins = conn.execute("SELECT * FROM comptes WHERE admin = 1 AND actif = 1 ORDER BY id").fetchall()
            wanted = (args.identifiant or "").strip().lower()
            row = next((r for r in admins if r["identifiant"] == wanted), None) if wanted else admins[0] if len(admins) == 1 else None
            if row is None:
                _say("Il faut l'identifiant d'un administrateur : " + (", ".join(r["identifiant"] for r in admins) or "aucun pour l'instant") + ".")
                return 1
            pin = enligne_admin_code.rescue(conn, row["id"])
            _say(f"Code de secours pour « {row['identifiant']} » : {pin[:3]} {pin[3:]}")
            _say(f"Tape-le sur la page d'administration. Il vaut {enligne_admin_code.MINUTES} minutes et ne sert qu'une fois.")
            return 0
        row = store.find(conn, args.identifiant or "")
        if row is None:
            _say(f"Compte « {args.identifiant} » introuvable (foulee relais comptes).")
            return 1
        if action == "basculer-eleve":
            target = store.find(conn, args.valeur or "")
            if target is None:
                _say(f"Compte « {args.valeur} » introuvable (foulee relais comptes).")
                return 1
            coach_row = conn.execute("SELECT nom FROM comptes WHERE id = ?", (row["coach_id"],)).fetchone()
            _say(f"« {row['identifiant']} », élève de {coach_row['nom'] if coach_row else '?'}, passe sur "
                 f"« {target['identifiant']} » : partage, séances proposées, plans et conversations suivent. "
                 f"« {row['identifiant']} » devient un compte sans coach (rien n'y est effacé).")
            if _ask("On bascule ? (oui/non)", "non").lower() != "oui":
                _say("Rien n'a changé.")
                return 1
            try:
                moved = store.transfer_student(conn, row, target)
            except store.RelayError as exc:
                _say(str(exc))
                return 1
            _say("C'est fait : " + ", ".join(f"{k} {v}" for k, v in moved.items()) + ".")
            _say(f"Dans Foulée, sur « {target['identifiant']} » : Réglages → Coach et élèves, « Mon coach » est là.")
            return 0
        if action == "mot-de-passe":
            password = _new_password("Nouveau mot de passe")
            if not password:
                return 1
            store.set_password(conn, row["id"], password)
            _say("Mot de passe changé ; les sessions ouvertes de ce compte sont fermées.")
        elif action in ("desactiver", "reactiver"):
            store.set_active(conn, row["id"], action == "reactiver")
            _say(f"Compte « {row['identifiant']} » {'réactivé' if action == 'reactiver' else 'désactivé'}.")
        elif action == "supprimer":
            extra = " (ses élèves gardent leur compte, sans coach)" if row["role"] == "coach" else ""
            if _ask(f"Supprimer « {row['identifiant']} »{extra}, définitivement ? (oui/non)", "non").lower() != "oui":
                _say("Rien n'a été supprimé.")
                return 1
            store.delete_account(conn, row["id"])
            _say("Compte supprimé.")
    return 0


# ---------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="foulee", description="Foulée — ton hub local de données sport et santé.")
    parser.add_argument("--version", action="version", version=f"Foulée {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="commande")

    p = sub.add_parser("app", help="l'application : icône près de l'horloge, interface et synchro automatique")
    p.add_argument("--port", type=int, default=config.DEFAULT_PORT, help="port de l'interface (8770 par défaut)")
    p.add_argument("--demarrage", action="store_true", help="lancement à l'ouverture de session : sans navigateur")
    p.add_argument("--apres-maj", action="store_true", help="relance après une mise à jour : sans navigateur")
    p.add_argument("--sans-navigateur", action="store_true", help="ne pas ouvrir l'interface")
    p.add_argument("--sans-icone", action="store_true", help="pas d'icône près de l'horloge")
    p.add_argument("--quitter", action="store_true", help="fermer l'application qui tourne")
    p.set_defaults(func=cmd_app)

    p = sub.add_parser("setup", help="enregistrer ta clé API Garmin, la tester et lancer le premier import")
    p.add_argument("--sans-import", action="store_true", help="ne pas proposer l'import")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("sync", help="synchroniser tes données Garmin")
    p.add_argument("--depuis", help="date de début AAAA-MM-JJ (par défaut : reprise là où on s'était arrêté)")
    p.add_argument("--sans-fit", action="store_true", help="ne pas télécharger les fichiers FIT")
    p.add_argument("--fit-jours", type=int, help="télécharger les FIT des N derniers jours")
    p.add_argument("--quiet", action="store_true", help="aucun affichage (tâche planifiée)")
    p.add_argument("--profil", help="un seul profil (prénom ou identifiant) ; par défaut : tous ceux qui ont une clé")
    p.add_argument("--auto", action="store_true",
                   help="seulement les sources dont la synchro est due (rythme choisi dans les Réglages)")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("web", help="ouvrir l'interface dans le navigateur")
    p.add_argument("--demo", action="store_true", help="utiliser les données de démonstration")
    p.add_argument("--port", type=int, default=config.DEFAULT_PORT)
    p.add_argument("--sans-navigateur", action="store_true", help="ne pas ouvrir le navigateur")
    p.add_argument("--hote", help="adresse d'écoute : 127.0.0.1 par défaut, 0.0.0.0 pour le réseau local (serveur)")
    p.set_defaults(func=cmd_web)

    p = sub.add_parser("acces-reseau", help="choisir le mot de passe de l'accès par le réseau local (serveur)")
    p.add_argument("--desactiver", action="store_true", help="couper l'accès par le réseau local")
    p.set_defaults(func=cmd_lan)

    p = sub.add_parser("mcp", help="serveur MCP pour Claude Desktop")
    p.add_argument("--demo", action="store_true")
    p.set_defaults(func=cmd_mcp)

    p = sub.add_parser("demo", help="(re)créer la base de démonstration")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("status", help="état de Foulée")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("diagnostic", help="tester chaque flux Garmin et écrire un rapport anonyme")
    p.set_defaults(func=cmd_diagnostic)

    p = sub.add_parser("reparse", help="reconstruire les tables depuis les réponses brutes")
    p.set_defaults(func=cmd_reparse)

    p = sub.add_parser("fit", help="télécharger les fichiers FIT manquants")
    p.add_argument("--jours", type=int, default=365, help="sur les N derniers jours (défaut 365)")
    p.set_defaults(func=cmd_fit)

    p = sub.add_parser("claude-config", help="afficher ou écrire la configuration de Claude Desktop")
    action = p.add_mutually_exclusive_group()
    action.add_argument("--ecrire", action="store_true", help="ajouter Foulée à Claude Desktop (avec sauvegarde)")
    action.add_argument("--retirer", action="store_true", help="retirer Foulée de Claude Desktop (avec sauvegarde)")
    p.set_defaults(func=cmd_claude_config)

    p = sub.add_parser("dossier", help="voir ou changer le dossier des données")
    p.add_argument("chemin", nargs="?", help="nouveau dossier (chemin complet)")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--utiliser", action="store_true", help="utiliser les données déjà présentes dans ce dossier")
    how.add_argument("--importer", action="store_true", help="copier ici les données de ce dossier")
    how.add_argument("--defaut", action="store_true", help="revenir au dossier par défaut")
    p.set_defaults(func=cmd_folder)

    p = sub.add_parser("avant-desinstallation", help="ménage lancé par le désinstalleur de Windows")
    p.add_argument("--effacer-donnees", action="store_true",
                   help="effacer aussi la base, les fichiers FIT, la configuration et les secrets")
    p.set_defaults(func=cmd_before_uninstall)

    p = sub.add_parser("forget-key", help="supprimer la clé API enregistrée sur cet ordinateur")
    p.set_defaults(func=cmd_forget_key)

    p = sub.add_parser("relais", help="le relais du club (coach et élèves) : le lancer, gérer ses comptes")
    p.add_argument("action", choices=["serveur", "admin", "coach", "comptes", "groupes", "mot-de-passe", "desactiver",
                                      "reactiver", "supprimer", "code-admin", "garmin", "coros", "email", "drive", "basculer-eleve"],
                   help="serveur : lancer le relais ; admin / coach : créer un compte coach ; comptes : la liste ; "
                        "groupes : chaque coach et ses élèves ; "
                        "mot-de-passe, desactiver, reactiver, supprimer : sur un compte (identifiant) ; "
                        "code-admin : un code de secours pour entrer dans la page d'administration, si l'e-mail n'arrive pas ; "
                        "garmin : enregistrer l'appli Garmin du club (envoi des séances sur les montres ; "
                        "« garmin tester » pour la vérifier, « garmin retirer » pour la retirer ; « garmin recus » : "
                        "les données reçues de Garmin ; « garmin donnees IDENTIFIANT » : l'accord d'un coureur ; « garmin verifier "
                        "IDENTIFIANT » : ce qu'il a permis chez Garmin ; « garmin planning IDENTIFIANT » : les séances que "
                        "Garmin a planifiées pour lui ; « garmin rejouer IDENTIFIANT » : ranger à nouveau "
                        "dans son espace ce que la file garde) ; "
                        "coros : les montres COROS (« coros tester » : le serveur joint-il COROS ? ; « coros verifier "
                        "IDENTIFIANT » : ce que COROS répond pour ce compte, et ce que Foulée en comprend, chiffres masqués ; "
                        "« coros relire IDENTIFIANT » : relire les réponses déjà reçues) ; "
                        "email : le service d'envoi d'e-mails (« email tester ADRESSE », « email retirer ») ; "
                        "drive : l'accès au Google Drive où part la copie chiffrée de chaque nuit (« drive verifier » : la "
                        "dernière s'ouvre-t-elle ? ; « drive restaurer » : en reprendre une partie, ou tout) ; "
                        "basculer-eleve ANCIEN ADMIN : l'élève ANCIEN passe sur le compte administrateur ADMIN "
                        "(double casquette), sans que son coach voie de différence")
    p.add_argument("identifiant", nargs="?", help="identifiant du compte visé")
    p.add_argument("valeur", nargs="?", help="email tester : l'adresse où envoyer l'essai ; garmin donnees : "
                                             "l'identifiant du coureur ; basculer-eleve : le compte administrateur")
    p.add_argument("--nom", help="nom affiché du nouveau compte")
    p.add_argument("--port", type=int, default=config.DEFAULT_PORT, help="port du relais (8770 par défaut)")
    p.add_argument("--hote", default="127.0.0.1", help="adresse d'écoute (127.0.0.1 : derrière le tunnel)")
    p.add_argument("--force", action="store_true", help="admin : créer un administrateur de plus")
    p.set_defaults(func=cmd_relais)

    p = sub.add_parser("reset-views", help="restaurer les vues par défaut")
    p.set_defaults(func=cmd_reset_views)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    if args.cmd == "avant-desinstallation":
        logging.basicConfig(level=logging.WARNING)  # aucun journal dans un dossier qu'on va peut-être effacer
    else:
        _setup_logging(args.cmd, quiet=getattr(args, "quiet", False), to_console=args.cmd not in ("mcp", "app"))
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        _say("\nInterrompu.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
