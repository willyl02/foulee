import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests

# À l'heure du club, comme le serveur (scripts/configurer-serveur.sh) : les machines de GitHub sont en UTC, encore la
# veille entre minuit et 1 h ou 2 h à Paris.
os.environ["TZ"] = "Europe/Paris"
if hasattr(time, "tzset"):  # absent de Windows
    time.tzset()

sys.path.insert(0, str(Path(__file__).parent))

from foulee import sync as _sync  # noqa: E402

# Aucun test ne sort sur Internet. Posé une fois pour toute la suite, et pas par test : une synchro lancée en fond peut
# finir après le sien, quand les faux services et leurs adresses ne sont déjà plus en place.
_real_send = requests.adapters.HTTPAdapter.send


def _local_only(self, request, **kwargs):
    host = urlsplit(request.url).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise requests.ConnectionError(f"Appel à {host} refusé pendant les tests")
    return _real_send(self, request, **kwargs)


requests.adapters.HTTPAdapter.send = _local_only

REAL_NEW_ACTIVITIES = _sync.new_garmin_activities  # la vraie veille, pour test_veille_vo2_periodes


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Chaque test travaille dans ses propres dossiers, sans clé ni base réelles."""
    monkeypatch.setenv("FOULEE_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("FOULEE_SECRETS", str(tmp_path / "secrets"))
    monkeypatch.setenv("FOULEE_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("FOULEE_COFFRE", "fichier")  # jamais le vrai Gestionnaire d'identification Windows
    monkeypatch.setenv("FOULEE_TEST", "1")  # jamais le vrai registre Windows (démarrage avec la session)
    # Jamais la vraie configuration de Claude Desktop, ni les vrais dossiers de l'utilisateur
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    for name in ("FOULEE_ECOUTE", "FOULEE_MAJ", "FOULEE_HOTES", "FOULEE_DEPOT", "GITHUB_TOKEN", "FOULEE_GITHUB_TOKEN",
                 "FOULEE_PORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FOULEE_DEMO", "0")
    monkeypatch.delenv("GARMIN_PERSONAL_API_KEY", raising=False)
    no_proxy = ",".join(filter(None, [os.environ.get("NO_PROXY", ""), "127.0.0.1", "localhost"]))
    monkeypatch.setenv("NO_PROXY", no_proxy)
    monkeypatch.setenv("no_proxy", no_proxy)
    # Profils : rien ne passe d'un test à l'autre (profil de Claude Desktop, contrôle d'accès)
    from foulee import config

    monkeypatch.setattr(config, "_process_profile", None)
    monkeypatch.setattr(config, "_access_check", None)
    # Alerte « nouvelle version » : aucun résultat ne passe d'un test à l'autre
    from foulee import updates

    updates.WATCH.forget()
    # Veille des nouvelles séances : jamais d'appel à Garmin pendant les tests (test_veille la rebranche)
    from foulee import sync

    monkeypatch.setattr(sync, "new_garmin_activities", lambda conn, today=None: [])
    # Envoi des séances sur la montre : jamais le vrai Garmin (test_relais_garmin branche un faux Garmin)
    from foulee.relais import garmin as relay_garmin

    def no_garmin(*args, **kwargs):
        raise AssertionError("Appel au vrai Garmin pendant les tests")

    monkeypatch.setattr(relay_garmin, "transport", no_garmin)
    # Les montres COROS : jamais le vrai serveur (test_coros et test_relais_coros branchent un faux)
    from foulee.coros import client as coros_client
    from foulee.relais import coros as relay_coros

    def no_coros(*args, **kwargs):
        raise AssertionError("Appel au vrai COROS pendant les tests")

    monkeypatch.setattr(coros_client, "transport", no_coros)
    monkeypatch.setattr(relay_coros, "on_linked", None)
    # La copie des sauvegardes : jamais le vrai Google (test_drive branche un faux)
    from foulee.relais import drive

    def no_google(*args, **kwargs):
        raise AssertionError("Appel au vrai Google pendant les tests")

    monkeypatch.setattr(drive, "transport", no_google)
    # Les parcours : jamais le vrai moteur de chemins, ni la recherche d'adresse de l'IGN
    from foulee.parcours import adresse, moteur

    def no_service(*args, **kwargs):
        raise AssertionError("Appel à un vrai service de parcours pendant les tests")

    monkeypatch.delenv("FOULEE_PARCOURS", raising=False)
    monkeypatch.setattr(moteur, "fetch", no_service)
    monkeypatch.setattr(adresse, "ask", no_service)
    # La politesse envers le vrai Garmin (0,4 s entre deux appels) ne sert à rien face au faux Garmin des tests
    from foulee.garmin import client as garmin_client

    monkeypatch.setattr(garmin_client.GarminSession, "_throttle", lambda self: None)
    # Pareil pour Withings : pas de pause entre deux appels au faux Withings
    from foulee.withings import client as withings_client

    original_init = withings_client.WithingsSession.__init__
    monkeypatch.setattr(withings_client.WithingsSession, "__init__",
                        lambda self, *, pause=0.3: original_init(self, pause=0))
    # Réglages du service en ligne (page /admin) : relus d'une base à l'autre, rien ne reste en mémoire
    from foulee.relais import service

    service.forget_cache()
    from foulee import enligne_accueil

    monkeypatch.setattr(enligne_accueil, "SYNC", True)  # la réponse d'un coach se règle sur-le-champ, pas dans un fil
    monkeypatch.setattr(sync, "disabled_sources", None)
    monkeypatch.setattr(sync, "interval_floor", None)
    yield tmp_path
    updates.WATCH.forget()
    service.forget_cache()


def version_installee(monkeypatch, version: str) -> None:
    """Fait croire à l'interface qu'elle tourne en ``version`` (chaque partie de l'API lit son numéro)."""
    from foulee.api import machine, tableau

    for part in (machine, tableau):
        monkeypatch.setattr(part, "__version__", version)
