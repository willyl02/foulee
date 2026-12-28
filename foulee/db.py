"""Base locale SQLite : schéma, connexion, réglages.

Principe : on garde le *brut* (réponses Garmin telles que reçues, table ``raw``)
et le *normalisé* (tables ``daily``, ``activities``, ``laps``, ``streams``).
Le normalisé peut toujours être reconstruit à partir du brut (``foulee reparse``).
"""

from __future__ import annotations

import copy
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from . import config

SCHEMA_VERSION = 12  # 2 : colonnes « extra » et « hr_zones_garmin » des séances (0.5) ; 3 : exercices de renfo ;
# 4 : exercices relus, seulement pour la musculation et le cardio (0.6.0b4) ; 5 : table des séries (exercise_sets) ;
# 6 : pauses comptées comme des séries (exercise_sets.pauses) ; 7 : tables du générateur de parcours ; 8 à 10 : leurs suites ;
# 11 et 12 : ses passages, puis ses vraies traces, sur la carte d'« Explorer »

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- Réponses brutes des sources, une ligne par (source, flux, clé = date ou id)
CREATE TABLE IF NOT EXISTS raw (
    source     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    key        TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    payload    TEXT NOT NULL,
    PRIMARY KEY (source, kind, key)
);

-- Métriques quotidiennes au format long : une ligne = (jour, métrique, source)
CREATE TABLE IF NOT EXISTS daily (
    date   TEXT NOT NULL,
    metric TEXT NOT NULL,
    value  REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'garmin',
    PRIMARY KEY (date, metric, source)
);
CREATE INDEX IF NOT EXISTS daily_metric_date ON daily(metric, date);

CREATE TABLE IF NOT EXISTS activities (
    id           TEXT PRIMARY KEY,      -- 'garmin:123456789'
    source       TEXT NOT NULL,
    source_id    TEXT NOT NULL,
    start_local  TEXT NOT NULL,         -- 'AAAA-MM-JJ HH:MM:SS' heure locale
    start_utc    TEXT,
    date         TEXT NOT NULL,         -- jour local
    sport        TEXT NOT NULL,         -- famille normalisée (course, trail, velo…)
    type_key     TEXT,                  -- type d'origine (Garmin typeKey)
    name         TEXT,
    description  TEXT,
    duration_s   REAL,
    moving_s     REAL,
    elapsed_s    REAL,
    distance_m   REAL,
    elev_gain_m  REAL,
    elev_loss_m  REAL,
    avg_hr       REAL,
    max_hr       REAL,
    avg_speed    REAL,                  -- m/s
    max_speed    REAL,
    avg_gap_speed REAL,                 -- allure ajustée à la pente (m/s) si fournie
    avg_cadence  REAL,
    avg_power    REAL,
    calories     REAL,
    te_aerobic   REAL,
    te_anaerobic REAL,
    garmin_load  REAL,                  -- charge d'entraînement calculée par Garmin
    vo2max       REAL,
    trimp        REAL,                  -- TRIMP calculé par Foulée (FC)
    load         REAL,                  -- charge retenue pour les calculs forme/fatigue
    hr_zones     TEXT,                  -- JSON : secondes en zones FC 1..5 (selon les zones des réglages)
    pace_zones   TEXT,                  -- JSON : secondes en zones d'allure 1..5
    hr_zones_garmin TEXT,               -- JSON : secondes en zones FC 1..5 comptées par Garmin
    extra        TEXT,                  -- JSON : autres valeurs Garmin (dynamique de course, puissance…)
    start_lat    REAL,
    start_lon    REAL,
    lap_count    INTEGER,
    has_streams  INTEGER NOT NULL DEFAULT 0,
    fit_path     TEXT,
    updated_at   TEXT
);
CREATE INDEX IF NOT EXISTS activities_date ON activities(date);
CREATE INDEX IF NOT EXISTS activities_sport ON activities(sport, date);

CREATE TABLE IF NOT EXISTS laps (
    activity_id TEXT NOT NULL,
    idx         INTEGER NOT NULL,
    start_s     REAL,
    duration_s  REAL,
    elapsed_s   REAL,
    distance_m  REAL,
    avg_hr      REAL,
    max_hr      REAL,
    avg_speed   REAL,
    max_speed   REAL,
    avg_cadence REAL,
    avg_power   REAL,
    elev_gain_m REAL,
    elev_loss_m REAL,
    intensity   TEXT,
    PRIMARY KEY (activity_id, idx)
);

-- Renfo : exercices d'une séance tels que Garmin les résume (corrections de Garmin Connect comprises)
CREATE TABLE IF NOT EXISTS exercises (
    activity_id TEXT NOT NULL,
    idx         INTEGER NOT NULL,
    category    TEXT NOT NULL,          -- catégorie d'exercice de Garmin, en minuscules (squat, lunge…)
    name        TEXT,                   -- exercice de Garmin (weighted_back_squats…), NULL si non précisé
    sets        INTEGER NOT NULL,       -- séries
    reps        INTEGER,                -- répétitions, toutes séries comprises
    duration_s  REAL,                   -- temps d'effort, toutes séries comprises
    max_kg      REAL,                   -- charge la plus lourde
    volume_kg   REAL,                   -- tonnage : répétitions × charge
    PRIMARY KEY (activity_id, idx)
);
CREATE INDEX IF NOT EXISTS exercises_name ON exercises(category, name);

-- Renfo : les séries une à une, lues dans le fichier de la montre (renfo_series.py)
CREATE TABLE IF NOT EXISTS exercise_sets (
    activity_id TEXT NOT NULL,
    idx         INTEGER NOT NULL,
    category    TEXT NOT NULL,          -- comme « exercises » ; « texte » : nom écrit dans la séance
    name        TEXT,
    detail      TEXT,                   -- « jambe gauche », « côté droit »…
    reps        INTEGER NOT NULL,       -- 0 : une série au temps
    duration_s  REAL NOT NULL,
    kg          REAL NOT NULL,          -- 0 : poids du corps
    rest_s      REAL NOT NULL,          -- la récup qui suit
    pauses      INTEGER NOT NULL DEFAULT 0,  -- récups qui suivent, que la montre a comptées comme des séries
    PRIMARY KEY (activity_id, idx)
);

-- Courbes d'une séance (FC, vitesse, altitude, GPS…) en JSON compressé
CREATE TABLE IF NOT EXISTS streams (
    activity_id TEXT PRIMARY KEY,
    payload     BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_state (
    source     TEXT NOT NULL,
    stream     TEXT NOT NULL,
    last_date  TEXT,
    updated_at TEXT,
    info       TEXT,
    PRIMARY KEY (source, stream)
);

CREATE TABLE IF NOT EXISTS sync_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT,
    finished_at TEXT,
    source      TEXT,
    status      TEXT,
    summary     TEXT
);

CREATE TABLE IF NOT EXISTS views (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    icon       TEXT,
    position   INTEGER NOT NULL DEFAULT 0,
    spec       TEXT NOT NULL,            -- JSON : liste de tuiles + options
    builtin    INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Calendrier d'entraînement (lien iCal, voir calendrier.py) : séances prévues et courses. Les jours passés
-- restent tels que lus (le calendrier Garmin ne publie que ce qui vient), le reste est remplacé à chaque lecture.
CREATE TABLE IF NOT EXISTS calendar_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,           -- jour local AAAA-MM-JJ
    start_local TEXT,                    -- heure locale de début (vide : journée entière)
    end_local   TEXT,
    all_day     INTEGER NOT NULL DEFAULT 1,
    title       TEXT NOT NULL,
    description TEXT,
    location    TEXT,
    kind        TEXT NOT NULL,           -- seance | course | autre
    sport       TEXT,                    -- famille Foulée (course, renfo, velo…) devinée du titre
    uid         TEXT,
    fetched_at  TEXT
);
CREATE INDEX IF NOT EXISTS calendar_events_date ON calendar_events(date);

-- Séance faite reliée à la main à un événement du calendrier (lie = 1), ou détachée d'un événement que l'appariement
-- automatique lui donnait (lie = 0). L'événement se reconnaît à son uid (ou son titre) et sa date : les lignes de
-- calendar_events sont remplacées à chaque lecture du calendrier, leur id change.
CREATE TABLE IF NOT EXISTS calendar_links (
    event_key   TEXT NOT NULL,
    event_date  TEXT NOT NULL,
    activity_id TEXT NOT NULL,
    lie         INTEGER NOT NULL,
    modifie_le  TEXT NOT NULL,
    PRIMARY KEY (event_key, event_date, activity_id)
);

-- Ressenti après une séance (« Ma séance du jour ») : note de 1 à 10, un mot, et quand il est parti au coach
CREATE TABLE IF NOT EXISTS ressentis (
    activity_id TEXT PRIMARY KEY,
    rpe         INTEGER,
    note        TEXT,
    modifie_le  TEXT NOT NULL,
    envoye_le   TEXT
);

-- Le générateur de parcours (dossier parcours/). Rien de tout ça ne part au coach ni au relais.
CREATE TABLE IF NOT EXISTS parcours_zones (
    id         TEXT PRIMARY KEY,
    nom        TEXT NOT NULL,
    contour    TEXT NOT NULL,             -- JSON : [[latitude, longitude], …]
    depart     TEXT,                      -- JSON : [latitude, longitude], le départ habituel de cette zone
    interdits  TEXT NOT NULL DEFAULT '[]',-- JSON : les secteurs à éviter, un contour chacun
    cree_le    TEXT NOT NULL,
    modifie_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parcours (
    id          TEXT PRIMARY KEY,
    nom         TEXT NOT NULL,
    note        TEXT,
    favori      INTEGER NOT NULL DEFAULT 0,
    points      TEXT NOT NULL,            -- JSON : [[latitude, longitude, altitude], …]
    sol         TEXT NOT NULL,            -- une lettre par segment (parcours/voies.py)
    traits      TEXT,                     -- un caractère par segment : éclairé, boueux… (voies.py) ; vide avant la version 8
    mesures     TEXT NOT NULL,            -- JSON : distance, D+, parts de chemin et de route
    infos       TEXT,                     -- JSON : d'où il vient (GPX, sortie), la course dont c'est le parcours, ses blocs
    date_prevue TEXT,                     -- jour prévu, AAAA-MM-JJ
    seance      TEXT,                     -- la séance du calendrier à laquelle il est attaché (calendrier.event_key)
    envoi       TEXT,                     -- JSON : son envoi sur la montre
    cree_le     TEXT NOT NULL,
    modifie_le  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parcours_evites (
    id      TEXT PRIMARY KEY,
    lat     REAL NOT NULL,
    lon     REAL NOT NULL,
    cree_le TEXT NOT NULL
);
-- Où le coureur est passé, par cases de 30 m, un an en arrière ; et les séances déjà rangées dedans
CREATE TABLE IF NOT EXISTS parcours_cases (
    cellule INTEGER NOT NULL,
    jour    TEXT NOT NULL,
    PRIMARY KEY (cellule, jour)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS parcours_cases_vues (
    activity_id TEXT PRIMARY KEY
);
-- « Explorer » (parcours/explorer.py), sans limite de temps : la trace de chaque sortie ; combien sont passées par chaque case
-- de 30 m ; et où, dans quel sens, pour reconnaître les chemins et les rues qu'elles ont pris
CREATE TABLE IF NOT EXISTS parcours_traces (
    activity_id TEXT PRIMARY KEY,
    contenu     TEXT NOT NULL             -- JSON : ses bouts d'un seul tenant ; vide : une sortie sans GPS
);
CREATE TABLE IF NOT EXISTS parcours_decouvertes (
    cellule INTEGER PRIMARY KEY,
    jour    TEXT NOT NULL,                -- la première fois
    fois    INTEGER NOT NULL DEFAULT 1
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS parcours_sens (
    cellule INTEGER PRIMARY KEY           -- la case de 10 m et le cap, ensemble
);
-- L'allure selon la pente, sortie par sortie (parcours/allure.py)
CREATE TABLE IF NOT EXISTS parcours_pentes (
    activity_id TEXT PRIMARY KEY,
    jour        TEXT NOT NULL,
    contenu     TEXT NOT NULL             -- JSON : {pente : [nombre de mesures, facteur de temps au kilomètre]}
);
-- Chaque fois qu'un parcours gardé a été couru (parcours/passages.py) ; contenu NULL : cette sortie n'y est pas passée
CREATE TABLE IF NOT EXISTS parcours_passages (
    parcours_id TEXT NOT NULL,
    activity_id TEXT NOT NULL,
    contenu     TEXT,
    PRIMARY KEY (parcours_id, activity_id)
);
-- Les départs qui ont un nom, et les réglages gardés sous un nom
CREATE TABLE IF NOT EXISTS parcours_lieux (
    id      TEXT PRIMARY KEY,
    nom     TEXT NOT NULL,
    lat     REAL NOT NULL,
    lon     REAL NOT NULL,
    cree_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parcours_recettes (
    id       TEXT PRIMARY KEY,
    nom      TEXT NOT NULL,
    reglages TEXT NOT NULL,               -- JSON : les réglages de la page (parcours/page.py, KEPT)
    cree_le  TEXT NOT NULL
);
-- Les parcours préparés la veille pour une séance
CREATE TABLE IF NOT EXISTS parcours_prets (
    jour    TEXT NOT NULL,
    seance  TEXT NOT NULL,                -- sa clé (calendrier.event_key)
    contenu TEXT NOT NULL,                -- JSON : les propositions, comme une recherche les rend
    cree_le TEXT NOT NULL,
    PRIMARY KEY (jour, seance)
);
"""

# Réglages par défaut. Tous modifiables depuis la page « Réglages » ou par Claude.
DEFAULT_SETTINGS: dict[str, Any] = {
    "vma_kmh": None,           # None = jamais donnée : des % à la place des allures, plutôt qu'une allure inventée
    "fc_max": None,            # None = valeur de tes zones Garmin, sinon FC max observée
    "fc_repos": None,          # None = médiane de ta FC de repos sur 30 jours
    "sexe": "H",               # coefficient du TRIMP de Banister (H = 1,92 ; F = 1,67)
    # pas d'objectif tant qu'on n'en a pas saisi (avant la 0.8.2 : le semi de Paris du développeur, qu'on
    # voyait à la première installation ; un objectif enregistré, lui, reste)
    "objectif": {"nom": "", "date": "", "distance_km": None, "temps_cible": ""},
    "objectifs_secondaires": [],  # les autres objectifs (voir objectifs.py) ; l'objectif principal reste ci-dessus
    "postes": {                # ancien réglage (0.1 à 0.4), relu si « horaires » est vide
        "actif": False,        # personne n'est en 2x8 avant de l'avoir dit
        "impaires": "matin",   # semaines ISO impaires
        "paires": "soir",      # semaines ISO paires
        "jours_ouvres": True,  # comparer uniquement du lundi au vendredi
        "semaines_exclues": [],  # ex. ["2026-W32", "2026-W33"] (congés)
    },
    "horaires": None,          # horaires de travail (voir schedule.py) ; vide = reprise de « postes »
    "zones_fc": None,          # méthode des zones FC (voir zones.py) ; vide = zones Garmin
    "zones_allure": None,      # méthode des zones d'allure ; vide = % de VMA ci-dessous
    "zones_allure_pct_vma": [70, 80, 88, 95],
    "couleurs_zones": None,    # couleurs des zones FC et d'allure (voir zones.py) ; vide = celles de Garmin
    "apparence": None,         # styles des thèmes clair et sombre (voir reglages.clean_appearance) ; vide = ceux de Foulée
    "renfo": None,             # Réglages → Renfo (voir renfo.SETTINGS_DEFAULT) ; vide = les valeurs par défaut
    "fractions_seuil_pct_vma": 85,
    "fit_auto_jours": 180,     # télécharge automatiquement les FIT des N derniers jours
    "historique_depuis": None,  # date du premier import
    "carte_fond": "osm",       # osm | ign | aucun
    "parcours_prets": True,    # trois parcours préparés la veille de chaque séance (parcours/prets.py)
    "canal_maj": "stable",     # stable | beta : quelles versions proposer aux mises à jour
    "charge_source": "garmin",  # garmin (charge Garmin si dispo) | trimp
    "profil": {"prenom": "", "logo": "foulee"},  # en-tête de l'interface (logo au choix ou photo)
    "vameval": None,           # dernier test VAMEVAL saisi (« 12:40 »), pour la page d'accueil
    "club": None,              # club FFA du profil : numéro, coordonnées, licence (voir club.py)
    "partenaire": None,        # application partenaire dans la colonne de gauche (voir partenaire.py)
    # autres sites web, sous l'application partenaire (voir partenaire.py) ; par défaut, celui du club (l'ACCT)
    "sites_externes": [{"id": "s1", "nom": "ACCT", "adresse": "https://ac-chateau-thierry.com/", "actif": True}],
    # synchro automatique : délai par source, en minutes (de 30 min à 12 h, voir sync.py)
    "synchro_auto": {"garmin": 180, "withings": 180, "strava": 180, "calendrier": 180},
}

ZONE_NAMES_PACE = ["Récup / EF", "Endurance active", "Seuil / semi", "Allure 10 km", "VMA"]
SETTINGS_SKIPPED_ON_EXPORT = {"historique_depuis"}  # propre à chaque installation


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def connect(path: Path | None = None, *, readonly: bool = False) -> sqlite3.Connection:
    config.check_access()  # Claude Desktop : seulement les profils qui l'autorisent
    path = path or config.db_path()
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15, check_same_thread=False)
    else:
        conn = sqlite3.connect(path, timeout=15, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
    )
    _mask_key_ids(conn)
    _migrate(conn)
    conn.commit()
    from . import views  # import local pour éviter un cycle
    from . import __version__

    views.ensure_default_views(conn)
    if get_meta(conn, "init_version") != __version__:
        set_meta(conn, "init_version", __version__)
        conn.commit()


def _needs_init(path: Path) -> bool:
    """La base a-t-elle été mise à niveau par cette version de Foulée ? Une base ouverte seulement en lecture
    (un profil qu'on regarde sans le synchroniser) garderait sinon l'ancienne version : vues d'avant, noms
    d'avant (« Cap semi de Paris » restée sur un profil créé avant la 0.8.1)."""
    from . import __version__

    try:
        probe = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            row = probe.execute("SELECT value FROM meta WHERE key = 'init_version'").fetchone()
            # en ligne, le schéma change sans que le numéro de version bouge
            if _schema_version(probe) < SCHEMA_VERSION:
                return True
        finally:
            probe.close()
    except sqlite3.Error:
        return True
    return not row or row[0] != __version__


def _schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    return int(row[0]) if row else 1


def _migrate(conn: sqlite3.Connection) -> None:
    """Met à niveau une base créée par une version plus ancienne (une seule fois, sous verrou :
    l'interface et Claude Desktop peuvent ouvrir la base en même temps)."""
    if _schema_version(conn) >= SCHEMA_VERSION:
        return
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        version = _schema_version(conn)
        if version < 2:
            _migrate_v2(conn)
        if version < 4:
            _migrate_renfo(conn)  # 3 et 4 : la même relecture, une seule fois
        if version == 5:  # la table existe sans sa dernière colonne : les fichiers se relisent (renfo_series.backfill)
            if "pauses" not in {r["name"] for r in conn.execute("PRAGMA table_info(exercise_sets)")}:
                conn.execute("ALTER TABLE exercise_sets ADD COLUMN pauses INTEGER NOT NULL DEFAULT 0")
            conn.execute("DELETE FROM exercise_sets")
        if version < 8:
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(parcours)")}
            for name in ("traits", "infos"):
                if name not in columns:
                    conn.execute(f"ALTER TABLE parcours ADD COLUMN {name} TEXT")
        if version < 12:  # ses vraies traces, et plus seulement des cases : « Explorer » relit ses sorties à la prochaine visite
            if "fois" not in {r["name"] for r in conn.execute("PRAGMA table_info(parcours_decouvertes)")}:
                conn.execute("ALTER TABLE parcours_decouvertes ADD COLUMN fois INTEGER NOT NULL DEFAULT 1")
            conn.execute("DELETE FROM parcours_decouvertes")
            for name in ("parcours_decouvertes_vues", "parcours_frequence"):
                conn.execute(f"DROP TABLE IF EXISTS {name}")
        conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _migrate_renfo(conn: sqlite3.Connection) -> None:
    """0.6 : exercices de renfo, relus dans les résumés de séance gardés (aucun appel à Garmin). Relu une
    seconde fois en 0.6.0b4 : la 0.6.0b3 gardait aussi les séries « devinées » en yoga, Pilates ou mobilité."""
    from . import renfo
    from .garmin import parse

    for row in conn.execute("SELECT payload FROM raw WHERE source = 'garmin' AND kind = 'activity' "
                            "AND payload LIKE '%summarizedExerciseSets%'").fetchall():
        item = json.loads(row["payload"])
        parsed = parse.parse_activity(item)
        if parsed:
            conn.execute("UPDATE activities SET extra = ? WHERE id = ?", (parsed["extra"], parsed["id"]))
            renfo.store_exercises(conn, parsed["id"], item)


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """0.5 : nouvelles valeurs Garmin (SpO2, dynamique de course…), relues dans les réponses brutes gardées."""
    from .garmin import parse

    columns = {r["name"] for r in conn.execute("PRAGMA table_info(activities)")}
    for name in ("hr_zones_garmin", "extra"):
        if name not in columns:
            conn.execute(f"ALTER TABLE activities ADD COLUMN {name} TEXT")
    for row in conn.execute("SELECT payload FROM raw WHERE source = 'garmin' AND kind = 'activity'").fetchall():
        parsed = parse.parse_activity(json.loads(row["payload"]))
        if parsed:
            conn.execute("UPDATE activities SET hr_zones_garmin = ?, extra = ? WHERE id = ?",
                         (parsed["hr_zones_garmin"], parsed["extra"], parsed["id"]))
    parsers = {"daily": parse.parse_daily_summary, "sleep": parse.parse_sleep, "weight": parse.parse_weight}
    for kind, parser in parsers.items():
        for row in conn.execute("SELECT key, payload FROM raw WHERE source = 'garmin' AND kind = ?", (kind,)).fetchall():
            day, values = parser(json.loads(row["payload"]))
            put_daily(conn, str(day or row["key"])[:10], values)
    for row in conn.execute("SELECT key, payload FROM raw WHERE source = 'garmin' AND kind = 'fitness_age'").fetchall():
        put_daily(conn, row["key"], parse.parse_fitness_age(json.loads(row["payload"])))


def _mask_key_ids(conn: sqlite3.Connection) -> None:
    """Une seule fois (0.4.1) : Garmin recopiait l'identifiant de la clé dans ses messages d'erreur,
    gardés tels quels dans le journal des synchros."""
    if conn.execute("SELECT 1 FROM meta WHERE key = 'journal_masque'").fetchone():
        return
    from .garmin.client import KEY_ID

    for row in conn.execute("SELECT id, summary FROM sync_log WHERE summary LIKE '%API Key with ID%'").fetchall():
        conn.execute("UPDATE sync_log SET summary = ? WHERE id = ?",
                     (KEY_ID.sub("[identifiant masqué]", row["summary"]), row["id"]))
    conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('journal_masque', '1')")


@contextmanager
def session(*, readonly: bool = False, strava: bool = False) -> Iterator[sqlite3.Connection]:
    """Ouvre la base (et la crée si besoin), puis la referme proprement.

    strava=True (interface seulement, en lecture) : les séances du cache Strava du profil s'ajoutent à celles
    de la base pour cette connexion (voir strava/cache.py). Jamais pour Claude Desktop : règles de Strava."""
    path = config.db_path()
    if readonly and (not path.exists() or _needs_init(path)):
        with session():  # une fois : création, ou mise à niveau par cette version
            pass
    conn = connect(path, readonly=readonly)
    try:
        if not readonly:
            init(conn)
        elif strava:
            from .strava import cache  # import tardif : le cache importe la configuration

            cache.attach(conn)
        yield conn
        if not readonly:
            conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------- meta
def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def delete_meta(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM meta WHERE key = ?", (key,))


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


# ----------------------------------------------------------------- settings
def get_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    result = copy.deepcopy(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        try:
            value = json.loads(row["value"])
        except json.JSONDecodeError:
            continue
        if isinstance(result.get(row["key"]), dict) and isinstance(value, dict):
            result[row["key"]].update(value)
        else:
            result[row["key"]] = value
    from . import schedule  # import local : schedule ne dépend de rien

    result["horaires"] = schedule.effective(result)
    return result


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


# ---------------------------------------------------------------------- raw
def put_raw(conn: sqlite3.Connection, source: str, kind: str, key: str, payload: Any) -> None:
    conn.execute(
        "INSERT INTO raw(source, kind, key, fetched_at, payload) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(source, kind, key) DO UPDATE SET fetched_at = excluded.fetched_at, payload = excluded.payload",
        (source, kind, key, now_iso(), json.dumps(payload, ensure_ascii=False)),
    )


def get_raw(conn: sqlite3.Connection, source: str, kind: str, key: str) -> Any | None:
    row = conn.execute(
        "SELECT payload FROM raw WHERE source = ? AND kind = ? AND key = ?", (source, kind, key)
    ).fetchone()
    return json.loads(row["payload"]) if row else None


# -------------------------------------------------------------------- daily
def put_daily(
    conn: sqlite3.Connection, date: str, values: dict[str, float | None], source: str = "garmin"
) -> int:
    count = 0
    for metric, value in values.items():
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number != number:  # NaN
            continue
        conn.execute(
            "INSERT INTO daily(date, metric, value, source) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(date, metric, source) DO UPDATE SET value = excluded.value",
            (date, metric, number, source),
        )
        count += 1
    return count


def delete_daily(conn: sqlite3.Connection, date: str, metrics: list[str], source: str = "garmin") -> None:
    if not metrics:
        return
    marks = ",".join("?" for _ in metrics)
    conn.execute(
        f"DELETE FROM daily WHERE date = ? AND source = ? AND metric IN ({marks})", (date, source, *metrics)
    )


# --------------------------------------------------------------- sync state
def get_sync_state(conn: sqlite3.Connection, source: str, stream: str) -> str | None:
    row = conn.execute(
        "SELECT last_date FROM sync_state WHERE source = ? AND stream = ?", (source, stream)
    ).fetchone()
    return row["last_date"] if row else None


def delete_sync_state(conn: sqlite3.Connection, source: str, stream: str) -> None:
    """Ce flux se relira depuis le début."""
    conn.execute("DELETE FROM sync_state WHERE source = ? AND stream = ?", (source, stream))


def set_sync_state(conn: sqlite3.Connection, source: str, stream: str, last_date: str, info: str = "") -> None:
    conn.execute(
        "INSERT INTO sync_state(source, stream, last_date, updated_at, info) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(source, stream) DO UPDATE SET last_date = excluded.last_date, "
        "updated_at = excluded.updated_at, info = excluded.info",
        (source, stream, last_date, now_iso(), info),
    )


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {}
    for table in ("activities", "daily", "laps", "streams", "raw", "views"):
        counts[table] = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
    return counts
