"""Base du relais : comptes, invitations, sessions (SQLite, ``relais.db`` dans le dossier des données).

- Les mots de passe ne sont jamais gardés, seulement leur empreinte scrypt (lente et gourmande en mémoire,
  pour décourager les essais en masse), avec un sel propre à chaque compte.
- Les jetons de session non plus : seule leur empreinte SHA-256 est en base. Un jeton volé dans une sauvegarde
  de la base ne sert donc à rien.
- Rôles : « coach » (avec ou sans la casquette d'administrateur, qui crée les comptes coach) et « eleve »,
  rattaché à un coach. Un élève rejoint son coach avec un code d'invitation, à usage unique.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS comptes (
    id                  INTEGER PRIMARY KEY,
    identifiant         TEXT NOT NULL UNIQUE,
    nom                 TEXT NOT NULL,
    role                TEXT NOT NULL CHECK (role IN ('coach', 'eleve', 'solo')),
    admin               INTEGER NOT NULL DEFAULT 0,
    coach_id            INTEGER REFERENCES comptes(id) ON DELETE CASCADE,
    mot_de_passe        TEXT NOT NULL,
    actif               INTEGER NOT NULL DEFAULT 1,
    cree_le             TEXT NOT NULL,
    derniere_connexion  TEXT
);

CREATE TABLE IF NOT EXISTS invitations (
    code         TEXT PRIMARY KEY,
    coach_id     INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    cree_le      TEXT NOT NULL,
    expire_le    TEXT NOT NULL,
    utilisee_par INTEGER REFERENCES comptes(id) ON DELETE SET NULL,
    utilisee_le  TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    empreinte  TEXT PRIMARY KEY,
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    appareil   TEXT NOT NULL DEFAULT '',
    cree_le    TEXT NOT NULL,
    vu_le      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_compte ON sessions(compte_id);

-- Ce que chaque élève a accepté de partager, et le dernier extrait reçu (4 semaines, remplacé à chaque envoi)
CREATE TABLE IF NOT EXISTS accords (
    eleve_id    INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    choix       TEXT NOT NULL,
    modifie_le  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS partages (
    eleve_id    INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    contenu     TEXT NOT NULL,
    recu_le     TEXT NOT NULL
);

-- Messages : fil du groupe (« groupe »), conversation coach-élève (« eleve-ID »), fil d'une séance
-- (« seance-ID-CLE »). coach_id = le groupe auquel le fil appartient.
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY,
    coach_id   INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    fil        TEXT NOT NULL,
    auteur_id  INTEGER REFERENCES comptes(id) ON DELETE SET NULL,
    texte      TEXT NOT NULL,
    cree_le    TEXT NOT NULL,
    epingle    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS messages_fil ON messages(coach_id, fil, id);
CREATE TABLE IF NOT EXISTS lus (
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    fil        TEXT NOT NULL,
    dernier_id INTEGER NOT NULL,
    PRIMARY KEY (compte_id, fil)
);

-- Séances proposées par le coach (une ligne par élève), et ses modèles
CREATE TABLE IF NOT EXISTS propositions (
    id          INTEGER PRIMARY KEY,
    coach_id    INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    eleve_id    INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    date        TEXT NOT NULL,
    titre       TEXT NOT NULL,
    sport       TEXT NOT NULL,
    contenu     TEXT NOT NULL,
    cree_le     TEXT NOT NULL,
    modifie_le  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS propositions_eleve ON propositions(eleve_id, date);
-- Plans d'entraînement vers un objectif : faits par le coach pour un élève, ou par le coureur pour lui-même
-- (coach_id : qui l'a fait, comme auteur_id) ; les paramètres, les semaines calculées, celles envoyées
CREATE TABLE IF NOT EXISTS plans (
    id          INTEGER PRIMARY KEY,
    coach_id    INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    eleve_id    INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    titre       TEXT NOT NULL,
    parametres  TEXT NOT NULL,
    plan        TEXT NOT NULL,
    envois      TEXT NOT NULL DEFAULT '{}',
    cree_le     TEXT NOT NULL,
    modifie_le  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS plans_coach ON plans(coach_id, eleve_id);
CREATE TABLE IF NOT EXISTS modeles (
    id        INTEGER PRIMARY KEY,
    coach_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    titre     TEXT NOT NULL,
    sport     TEXT NOT NULL,
    contenu   TEXT NOT NULL,
    cree_le   TEXT NOT NULL
);

-- Groupes de niveau du coach (0.8.2) : chacun avec ses bornes de VMA ; un élève y va selon sa VMA (celle du test
-- du club si le coach l'a notée, sinon celle qu'il partage), ou parce que le coach l'y a placé à la main
CREATE TABLE IF NOT EXISTS niveaux (
    id        INTEGER PRIMARY KEY,
    coach_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    nom       TEXT NOT NULL,
    vma_min   REAL,
    vma_max   REAL,
    couleur   TEXT NOT NULL DEFAULT 'bleu',
    position  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS eleves_suivi (
    eleve_id      INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    vma_test      REAL,
    vma_test_le   TEXT,
    niveau_force  INTEGER REFERENCES niveaux(id) ON DELETE SET NULL,
    modifie_le    TEXT NOT NULL
);

-- Notifications (voir notifs.py) : les réglages de chaque compte (ntfy, e-mail, événements, heures calmes) et le
-- journal des derniers envois
CREATE TABLE IF NOT EXISTS notifications (compte_id INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
  reglages TEXT NOT NULL, modifie_le TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications_envois (id INTEGER PRIMARY KEY, compte_id INTEGER NOT NULL REFERENCES comptes(id)
  ON DELETE CASCADE, canal TEXT NOT NULL, evenement TEXT NOT NULL, statut TEXT NOT NULL, detail TEXT, cree_le TEXT NOT NULL);
-- E-mails retenus par les heures calmes, envoyés à leur fin (notifs.flush_due)
CREATE TABLE IF NOT EXISTS courriels_attente (id INTEGER PRIMARY KEY, compte_id INTEGER NOT NULL REFERENCES comptes(id)
  ON DELETE CASCADE, evenement TEXT NOT NULL, sujet TEXT NOT NULL, texte TEXT NOT NULL, a_envoyer_le TEXT NOT NULL,
  cree_le TEXT NOT NULL);
-- « M'avertir sur ce téléphone » (push.py) : un appareil par navigateur et par compte, muet dès que sa session se ferme ; et les
-- notifications retenues par les heures calmes, dont « groupe » dit la séance ou la conversation
CREATE TABLE IF NOT EXISTS push_abonnements (id INTEGER PRIMARY KEY, compte_id INTEGER NOT NULL REFERENCES comptes(id)
  ON DELETE CASCADE, session TEXT NOT NULL REFERENCES sessions(empreinte) ON DELETE CASCADE, adresse TEXT NOT NULL,
  cle TEXT NOT NULL, secret TEXT NOT NULL, appareil TEXT NOT NULL DEFAULT '', site TEXT NOT NULL, cree_le TEXT NOT NULL,
  vu_le TEXT NOT NULL, UNIQUE (compte_id, adresse));
CREATE TABLE IF NOT EXISTS push_attente (id INTEGER PRIMARY KEY, compte_id INTEGER NOT NULL REFERENCES comptes(id)
  ON DELETE CASCADE, evenement TEXT NOT NULL, contenu TEXT NOT NULL, groupe TEXT, a_envoyer_le TEXT NOT NULL,
  cree_le TEXT NOT NULL);
-- Envoi des séances sur la montre (Training API de Garmin, voir garmin.py) : le lien de chaque élève (jetons
-- chiffrés), les autorisations en cours (15 minutes) et les séances envoyées
CREATE TABLE IF NOT EXISTS garmin_liens (
    compte_id           INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    garmin_user         TEXT NOT NULL,
    jetons              TEXT NOT NULL,            -- chiffré (Fernet), avec la clé du dossier des secrets
    relie_le            TEXT NOT NULL,
    coach_peut_envoyer  INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS garmin_attentes (
    etat            TEXT PRIMARY KEY,
    compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    verificateur    TEXT NOT NULL,
    proposition_id  INTEGER,
    vma_kmh         REAL,
    cree_le         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS garmin_envois (
    proposition_id  INTEGER PRIMARY KEY REFERENCES propositions(id) ON DELETE CASCADE,
    compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    workout_id      INTEGER,
    schedule_id     INTEGER,
    date            TEXT NOT NULL,
    envoye_le       TEXT NOT NULL,
    par             TEXT NOT NULL,
    version         TEXT NOT NULL,                -- « modifie_le » de la séance au moment de l'envoi
    vma_kmh         REAL,
    erreur          TEXT
);
-- Les séances envoyées depuis l'Atelier (ou son propre plan) : de quoi remplacer celle déjà envoyée pour le même
-- jour, au lieu d'en ajouter une seconde. Le contenu n'est pas gardé.
CREATE TABLE IF NOT EXISTS garmin_envois_perso (
    id              INTEGER PRIMARY KEY,
    compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    cle             TEXT,                          -- l'identifiant de la séance gardée dans l'Atelier, s'il y en a un
    titre           TEXT NOT NULL,
    date            TEXT NOT NULL,
    workout_id      INTEGER NOT NULL,
    schedule_id     INTEGER,
    envoye_le       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS garmin_envois_perso_jour ON garmin_envois_perso(compte_id, date);
-- Les parcours envoyés sur la montre : leur numéro chez Garmin, pour les remplacer ou les retirer. Ni leur nom ni leur
-- tracé : ils ne vivent que dans l'espace du membre
CREATE TABLE IF NOT EXISTS garmin_parcours (
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    cle        TEXT NOT NULL,
    course_id  INTEGER NOT NULL,
    envoye_le  TEXT NOT NULL,
    PRIMARY KEY (compte_id, cle)
);
-- Montres COROS (coros.py) : la liaison de chaque membre (jetons chiffrés comme ceux de Garmin), les accords en cours, et ce
-- que Foulée a posé dans leur calendrier. « cours » : la séance telle qu'envoyée, car COROS ne sait que corriger, pas retirer
CREATE TABLE IF NOT EXISTS coros_liens (
    compte_id           INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    jetons              TEXT NOT NULL,
    relie_le            TEXT NOT NULL,
    refus_le            TEXT,                      -- COROS n'accepte plus l'accès : à relier de nouveau
    principale          INTEGER NOT NULL DEFAULT 1, -- à qui a aussi une montre Garmin : ses séances partent ici
    coach_peut_envoyer  INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS coros_attentes (
    etat            TEXT PRIMARY KEY,
    compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    verificateur    TEXT NOT NULL,
    client_id       TEXT NOT NULL,
    proposition_id  INTEGER,
    vma_kmh         REAL,
    cree_le         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS coros_envois (
    id              INTEGER PRIMARY KEY,
    compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    proposition_id  INTEGER UNIQUE REFERENCES propositions(id) ON DELETE CASCADE,  -- vide : envoyée depuis l'Atelier
    cle             TEXT,                          -- l'identifiant de la séance de l'Atelier, s'il y en a un
    titre           TEXT NOT NULL,
    date            TEXT NOT NULL,
    id_in_plan      TEXT NOT NULL,                 -- son numéro dans le calendrier COROS (trop long pour un nombre)
    cours           TEXT NOT NULL,
    envoye_le       TEXT NOT NULL,
    par             TEXT NOT NULL,
    version         TEXT,
    vma_kmh         REAL,
    erreur          TEXT
);
CREATE INDEX IF NOT EXISTS coros_envois_jour ON coros_envois(compte_id, date);
CREATE TABLE IF NOT EXISTS coros_parcours (
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    cle        TEXT NOT NULL,
    envoye_le  TEXT NOT NULL,
    PRIMARY KEY (compte_id, cle)
);
-- Ce que Garmin pousse (Health et Activity API, voir garmin_recus.py), pour les seuls comptes qui l'ont accepté
-- (garmin_liens.donnees) : un résumé par clé, remplacé par sa version plus complète, chiffré comme les jetons
-- Moins de 15 ans (version en ligne) : le compte reste fermé jusqu'à l'accord d'un parent, par un lien envoyé par e-mail
CREATE TABLE IF NOT EXISTS accords_parentaux (
    compte_id   INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    courriel    TEXT NOT NULL,
    empreinte   TEXT NOT NULL UNIQUE,     -- empreinte du jeton du lien (le jeton lui-même n'est jamais gardé)
    cree_le     TEXT NOT NULL,
    accepte_le  TEXT
);
CREATE TABLE IF NOT EXISTS garmin_recus (
    id         INTEGER PRIMARY KEY,
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    type       TEXT NOT NULL,
    cle        TEXT NOT NULL,
    jour       TEXT,
    contenu    TEXT NOT NULL,
    recu_le    TEXT NOT NULL,
    UNIQUE (compte_id, type, cle)
);

-- Le connecteur Claude de Foulée en ligne (claude_en_ligne.py) : les clients inscrits par Claude (OAuth, inscription
-- dynamique), les demandes en attente du « Autoriser » du membre, les codes d'autorisation et les jetons, tous gardés
-- en empreinte. Un « lot » est une connexion de Claude : il traverse le renouvellement des jetons.
CREATE TABLE IF NOT EXISTS claude_clients (
    client_id  TEXT PRIMARY KEY,
    infos      TEXT NOT NULL,
    cree_le    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS claude_demandes (
    empreinte  TEXT PRIMARY KEY,
    client_id  TEXT NOT NULL,
    params     TEXT NOT NULL,
    expire     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS claude_codes (
    empreinte  TEXT PRIMARY KEY,
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    client_id  TEXT NOT NULL,
    params     TEXT NOT NULL,
    expire     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS claude_jetons (
    empreinte  TEXT PRIMARY KEY,
    compte_id  INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    client_id  TEXT NOT NULL,
    genre      TEXT NOT NULL CHECK (genre IN ('acces', 'renouvellement')),
    lot        TEXT NOT NULL,
    scopes     TEXT NOT NULL,
    resource   TEXT,
    expire     REAL NOT NULL,
    depuis     TEXT NOT NULL,
    vu_le      TEXT
);
CREATE INDEX IF NOT EXISTS claude_jetons_compte ON claude_jetons(compte_id);
CREATE INDEX IF NOT EXISTS claude_jetons_lot ON claude_jetons(lot);

-- « Un bug, une idée ? » (Foulée en ligne, enligne_retours.py) : le message d'un membre, le nombre de ses captures (des
-- fichiers, dans « retours/ »), et la réponse de l'administrateur
CREATE TABLE IF NOT EXISTS retours (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,   -- jamais deux fois le même : il nomme les captures
    compte_id   INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    genre       TEXT NOT NULL,         -- bug, idee ou question
    titre       TEXT NOT NULL,
    message     TEXT NOT NULL,
    infos       TEXT NOT NULL DEFAULT '',
    captures    INTEGER NOT NULL DEFAULT 0,
    statut      TEXT NOT NULL DEFAULT 'recu',        -- recu, prevu ou corrige
    reponse     TEXT,
    cree_le     TEXT NOT NULL,
    repondu_le  TEXT,
    lu_le       TEXT                   -- quand le membre a vu la dernière réponse
);

-- L'administration (/admin) demande un code sur un appareil nouveau (enligne_admin_code.py) : les appareils retenus 30
-- jours, l'adresse où partent les codes, et les codes en cours (sans session : de secours, affiché sur le serveur)
CREATE TABLE IF NOT EXISTS admin_appareils (
    id          INTEGER PRIMARY KEY,
    empreinte   TEXT NOT NULL UNIQUE,  -- du jeton posé sur l'appareil
    compte_id   INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    nom         TEXT NOT NULL,
    cree_le     TEXT NOT NULL,
    expire_le   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_adresses (
    compte_id   INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    adresse     TEXT NOT NULL,
    depuis      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_codes (
    id          INTEGER PRIMARY KEY,
    compte_id   INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    session     TEXT,
    code        TEXT NOT NULL,         -- empreinte du code à six chiffres
    essais      INTEGER NOT NULL DEFAULT 0,
    expire_le   TEXT NOT NULL,
    cree_le     TEXT NOT NULL
);

-- « Supprimer mon compte » (departs.py) : fermé aussitôt, effacé sept jours plus tard. Ce qu'il était, pour le lui rendre s'il
-- change d'avis, et l'empreinte du bouton « Le garder »
CREATE TABLE IF NOT EXISTS departs (
    compte_id   INTEGER PRIMARY KEY REFERENCES comptes(id) ON DELETE CASCADE,
    ferme_le    TEXT NOT NULL,
    efface_le   TEXT NOT NULL,
    role        TEXT NOT NULL,
    coach_id    INTEGER,
    coach_nom   TEXT,
    jeton       TEXT,
    expire_le   TEXT
);

-- Inscription en ligne : la demande attend le code à six chiffres envoyé à l'adresse e-mail donnée. Le compte n'existe
-- qu'une fois l'adresse confirmée ; le mot de passe n'y est qu'en empreinte, le jeton du formulaire et le code aussi.
CREATE TABLE IF NOT EXISTS inscriptions_attente (
    empreinte   TEXT PRIMARY KEY,      -- du jeton du formulaire
    donnees     TEXT NOT NULL,         -- code d'inscription, identifiant, nom, mot de passe chiffré, e-mails
    code        TEXT NOT NULL,         -- empreinte du code à six chiffres
    essais      INTEGER NOT NULL DEFAULT 0,
    envois      TEXT NOT NULL,         -- heures des codes envoyés (cinq par heure au plus)
    expire_le   TEXT NOT NULL,
    cree_le     TEXT NOT NULL
);

-- « Mot de passe oublié » (appli en ligne) : un code à six chiffres envoyé à l'adresse confirmée du compte.
CREATE TABLE IF NOT EXISTS mots_de_passe_oublies (
    empreinte   TEXT PRIMARY KEY,      -- du jeton du formulaire
    compte_id   INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    code        TEXT NOT NULL,         -- empreinte du code à six chiffres
    essais      INTEGER NOT NULL DEFAULT 0,
    expire_le   TEXT NOT NULL,
    cree_le     TEXT NOT NULL
);
"""

# Colonnes ajoutées après coup aux tables existantes : (table, colonne, définition)
COLUMNS = [
    ("garmin_liens", "donnees", "INTEGER NOT NULL DEFAULT 0"),   # accord pour recevoir ses données Garmin
    ("garmin_liens", "autorisations", "TEXT"),                    # ce que le coureur a permis chez Garmin (JSON)
    ("invitations", "role", "TEXT NOT NULL DEFAULT 'eleve'"),     # code élève (d'un coach) ou code coach (de l'admin)
    ("comptes", "a_valider", "INTEGER NOT NULL DEFAULT 0"),        # attend la validation de l'administrateur (service.py)
    ("comptes", "coach_demande", "INTEGER"),                       # le coach qu'il demande à rejoindre (mise en route)
    ("comptes", "coach_demande_le", "TEXT"),
    ("comptes", "coach_relance_le", "TEXT"),                       # sa dernière relance (une par jour au plus)
    ("comptes", "coach_reponse", "TEXT"),                          # la réponse du coach, tant qu'il ne l'a pas lue (JSON)
    ("comptes", "testeur", "INTEGER NOT NULL DEFAULT 0"),          # voit les nouveautés en test (service.py)
    ("plans", "auteur_id", "INTEGER"),                              # qui l'a fait : le coach, ou l'élève lui-même
    ("invitations", "places", "INTEGER"),                           # code général : combien de personnes (vide : une seule)
    ("comptes", "code_general", "TEXT"),                            # le code général qui a ouvert ce compte
    ("eleves_suivi", "prepa_par", "INTEGER"),                       # le coach qui l'a mis « en prépa spécifique »
    ("mots_de_passe_oublies", "demande", "TEXT"),                   # du jeton : une adresse, parfois deux comptes
    ("comptes", "ancien_coach", "INTEGER"),                         # celui d'avant « Passer coach », pour le défaire
    ("comptes", "coach_depuis", "TEXT"),                            # et depuis quand (previous_coach)
    ("garmin_attentes", "retour", "TEXT"),                          # d'où il est parti relier sa montre : on l'y ramène (hotes.place)
    ("coros_attentes", "retour", "TEXT"),
    ("coros_attentes", "historique", "INTEGER NOT NULL DEFAULT 0"),  # relier juste pour ses anciennes séances (coros.PAST)
    ("coros_liens", "historique", "INTEGER NOT NULL DEFAULT 0"),
]

SCHEMA_VERSION = 1
UNDO_DAYS = 7               # « Passer coach » se défait sans rien perdre pendant une semaine
INVITATION_DAYS = 7         # par défaut : l'administrateur règle la durée des codes (service.py)
SESSION_DAYS = 180          # une session non utilisée pendant 6 mois expire
MIN_PASSWORD = 10
IDENT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O ni 1/I : se dicte sans erreur
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


class RelayError(ValueError):
    """Refus expliqué en français (montré tel quel à l'utilisateur)."""


class IdentTaken(RelayError):
    """L'identifiant demandé existe déjà : l'inscription en propose un autre."""


def _zone():
    """L'heure du club (Paris par défaut, FOULEE_RELAIS_TZ sinon) : un serveur loué tourne souvent en UTC, et les
    élèves lisent l'heure de leurs messages comme sur leur montre."""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(os.environ.get("FOULEE_RELAIS_TZ") or "Europe/Paris")
    except Exception:  # base des fuseaux absente : l'heure du serveur
        return None


def local_now() -> datetime:
    zone = _zone()
    return datetime.now(zone).replace(tzinfo=None) if zone else datetime.now()


def now() -> str:
    return local_now().replace(microsecond=0).isoformat(sep=" ")


def db_path() -> Path:
    base = Path(os.environ.get("FOULEE_DATA") or Path.home() / ".local" / "share" / "foulee")
    base.mkdir(parents=True, exist_ok=True)
    return base / "relais.db"


_AFTER_COMMIT: dict[int, list] = {}


def after_commit(conn: sqlite3.Connection, job) -> None:
    """À lancer une fois la transaction enregistrée (une notification ne part pas pour une séance annulée par
    une erreur) ; jamais si elle échoue."""
    _AFTER_COMMIT.setdefault(id(conn), []).append(job)


_SOLO_READY: set[str] = set()


def _allow_solo(conn: sqlite3.Connection) -> None:
    """0.8.3b16 : les comptes « solo » (sans coach). Un relais d'avant a la contrainte du rôle à deux valeurs :
    on refait la table des comptes (une seule fois, à l'identique, les clés étrangères en pause le temps de la copie)."""
    path = str(db_path())
    if path in _SOLO_READY:
        return
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'comptes'").fetchone()
    if row and "'solo'" not in row["sql"]:
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            new_sql = row["sql"].replace("CREATE TABLE comptes", "CREATE TABLE comptes_solo", 1).replace(
                "CHECK (role IN ('coach', 'eleve'))", "CHECK (role IN ('coach', 'eleve', 'solo'))")
            if "'solo'" not in new_sql:
                raise RuntimeError("Relais : table des comptes inattendue, impossible d'y ajouter les comptes sans coach.")
            conn.executescript(f"""BEGIN;
                {new_sql};
                INSERT INTO comptes_solo SELECT * FROM comptes;
                DROP TABLE comptes;
                ALTER TABLE comptes_solo RENAME TO comptes;
                COMMIT;""")
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Relais : clés étrangères abîmées après l'ajout des comptes sans coach.")
    _SOLO_READY.add(path)


_COLUMNS_READY: set[str] = set()


def _find_club_accounts(conn: sqlite3.Connection) -> None:
    """Une fois : les comptes ouverts avec le code général avant que chacun retienne le sien. Ce sont ceux créés depuis,
    sans qu'un code à usage unique porte leur nom."""
    row = conn.execute("SELECT code, cree_le FROM invitations WHERE places IS NOT NULL").fetchone()
    if row:
        conn.execute("UPDATE comptes SET code_general = ? WHERE role IN ('solo', 'eleve') AND cree_le >= ? AND id NOT IN "
                     "(SELECT utilisee_par FROM invitations WHERE utilisee_par IS NOT NULL)", (row["code"], row["cree_le"]))


def _add_columns(conn: sqlite3.Connection) -> None:
    """Les colonnes venues après la création de la base (« CREATE TABLE IF NOT EXISTS » ne les ajoute pas)."""
    path = str(db_path())
    if path in _COLUMNS_READY:
        return
    for table, column, definition in COLUMNS:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            if column == "code_general":
                _find_club_accounts(conn)
    _COLUMNS_READY.add(path)


_OPEN = threading.local()


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    """Une transaction sur la base du relais : elle la prend dès le début (deux demandes d'affilée ne se marchent pas dessus),
    l'enregistre à la fin, ou oublie tout si une erreur la traverse. Ouverte dans une autre du même fil, c'est la même : sinon
    la seconde attendait dix secondes que la première la laisse passer, puis échouait."""
    path = str(db_path())
    held = getattr(_OPEN, "held", None)              # (la connexion, sa base)
    if held and held[1] == path:
        yield held[0]
        return
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        conn.executescript(SCHEMA)
        _allow_solo(conn)
        _add_columns(conn)
        conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
        _OPEN.held = (conn, path)
        try:
            yield conn
        finally:
            _OPEN.held = held
        conn.commit()
        jobs = _AFTER_COMMIT.pop(id(conn), [])
    finally:
        _AFTER_COMMIT.pop(id(conn), None)
        conn.close()
    for job in jobs:
        job()


# ------------------------------------------------------------ mots de passe
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        computed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                                  dklen=32, maxmem=64 * 1024 * 1024)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(computed.hex(), digest)


_DUMMY = None


def burn_time() -> None:
    """Identifiant inconnu : on calcule quand même une empreinte, pour ne pas révéler qu'il n'existe pas."""
    global _DUMMY
    _DUMMY = _DUMMY or hash_password("rien-du-tout-123")
    check_password("rien-du-tout-123x", _DUMMY)


def validate_password(password: str | None) -> str:
    password = password or ""
    if len(password) < MIN_PASSWORD:
        raise RelayError(f"Mot de passe trop court : {MIN_PASSWORD} caractères au moins.")
    if len(password) > 200:
        raise RelayError("Mot de passe trop long (200 caractères au plus).")
    return password


def clean_ident(ident: str | None) -> str:
    value = (ident or "").strip().lower()
    if not IDENT_RE.match(value):
        raise RelayError("Identifiant : 3 à 32 caractères, lettres minuscules sans accent, chiffres, point, tiret "
                         "ou soulignement (par exemple « marie.dupont »).")
    return value


def ident_from_name(name: str | None) -> str:
    """« Marie Dupont » → « marie.dupont », l'identifiant proposé à l'inscription (la page fait pareil pendant qu'on
    tape son nom, enligne_pages.PROPOSE). Vide si le nom n'en donne pas un valable."""
    text = unicodedata.normalize("NFD", (name or "").lower().replace("œ", "oe").replace("æ", "ae"))
    text = re.sub(r"['’]", "", "".join(c for c in text if not unicodedata.combining(c)))
    ident = re.sub(r"[^a-z0-9-]+", ".", text).strip(".-")[:28].rstrip(".-")  # la place d'un numéro
    return ident if IDENT_RE.match(ident) else ""


def free_ident(conn: sqlite3.Connection, name: str | None) -> str:
    """Le même, libre : « marie.dupont2 » si « marie.dupont » est pris, ou demandé par une inscription en cours."""
    base = ident_from_name(name)
    for n in range(1, 100) if base else ():
        ident = base if n == 1 else f"{base}{n}"
        if find(conn, ident) is None and conn.execute(
                "SELECT 1 FROM inscriptions_attente WHERE json_extract(donnees, '$.identifiant') = ? AND expire_le > ?",
                (ident, now())).fetchone() is None:
            return ident
    return ""


def clean_name(name: str | None) -> str:
    value = " ".join((name or "").split())
    if not 1 <= len(value) <= 60:
        raise RelayError("Nom affiché : 1 à 60 caractères (par exemple « Marie D. »).")
    return value


# ------------------------------------------------------------------- comptes
def account_dict(row: sqlite3.Row, conn: sqlite3.Connection | None = None) -> dict:
    data = {"id": row["id"], "identifiant": row["identifiant"], "nom": row["nom"], "role": row["role"],
            "admin": bool(row["admin"]), "actif": bool(row["actif"]), "cree_le": row["cree_le"],
            "derniere_connexion": row["derniere_connexion"]}
    keys = row.keys()
    if "a_valider" in keys and row["a_valider"]:
        data["a_valider"] = True
    data["testeur"] = bool(row["testeur"]) if "testeur" in keys else False
    if conn is not None and row["role"] in ("eleve", "coach") and row["coach_id"]:
        coach = conn.execute("SELECT nom, identifiant FROM comptes WHERE id = ?", (row["coach_id"],)).fetchone()
        data["coach"] = {"nom": coach["nom"], "identifiant": coach["identifiant"]} if coach else None
    if is_double(row):
        data["double"] = True
    return data


def is_double(row) -> bool:
    """Un coach qui a lui-même un coach (la double casquette) : « Mes élèves » et « Mon coach » sur un seul compte. Un
    compte coach n'a de coach_id que dans ce cas."""
    return row["role"] == "coach" and bool(row["coach_id"])


def as_student(row) -> dict:
    """Le même compte, vu côté élève le temps d'une requête (« casquette »)."""
    return {**dict(row), "role": "eleve", "casquette": True}


def join_as_student(conn: sqlite3.Connection, account_id: int, code: str) -> dict:
    """Un coach rejoint aussi le groupe d'un autre coach, avec un code d'invitation élève de celui-ci."""
    if conn.execute("SELECT coach_id FROM comptes WHERE id = ?", (account_id,)).fetchone()["coach_id"]:
        raise RelayError("Tu as déjà un coach : quitte son groupe d'abord.")
    row = _invitation(conn, code)
    if row["role"] != "eleve":
        raise RelayError("Il faut un code d'invitation élève, donné par le coach que tu veux rejoindre.")
    if row["coach_id"] == account_id:
        raise RelayError("Ce code est le tien : demande-le au coach que tu veux rejoindre.")
    cancel_coach_request(conn, account_id)      # ce qu'il demandait à un autre ne tient plus
    conn.execute("UPDATE comptes SET coach_id = ? WHERE id = ? AND role = 'coach'", (row["coach_id"], account_id))
    conn.execute("UPDATE invitations SET utilisee_par = ?, utilisee_le = ? WHERE code = ?", (account_id, now(), row["code"]))
    return account_dict(conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone(), conn)


def transfer_student(conn: sqlite3.Connection, old: sqlite3.Row, new: sqlite3.Row) -> dict:
    """Bascule faite à la main sur le serveur : l'élève « old » passe sur le compte administrateur « new », qui prend la
    double casquette. Tout ce que son coach voit suit (partage, accord, suivi et groupe de niveau, séances proposées,
    plans, conversations et leur lecture) : pour le coach, c'est le même élève. L'ancien compte devient un compte sans
    coach, rien n'y est effacé (son espace, sa montre)."""
    if old["role"] != "eleve" or not old["coach_id"]:
        raise RelayError(f"« {old['identifiant']} » n'est l'élève d'aucun coach.")
    if new["role"] != "coach" or not new["admin"]:
        raise RelayError(f"« {new['identifiant']} » doit être le compte coach administrateur du relais.")
    if new["coach_id"]:
        raise RelayError(f"« {new['identifiant']} » est déjà l'élève d'un coach.")
    if old["coach_id"] == new["id"]:
        raise RelayError("Un coach ne devient pas l'élève de lui-même.")
    o, n = old["id"], new["id"]
    moved: dict[str, int] = {}
    for table in ("partages", "accords", "eleves_suivi"):
        conn.execute(f"DELETE FROM {table} WHERE eleve_id = ?", (n,))  # un reste d'un essai : celui de l'élève prime
        moved[table] = conn.execute(f"UPDATE {table} SET eleve_id = ? WHERE eleve_id = ?", (n, o)).rowcount
    moved["propositions"] = conn.execute("UPDATE propositions SET eleve_id = ? WHERE eleve_id = ?", (n, o)).rowcount
    moved["plans"] = conn.execute("UPDATE plans SET eleve_id = ? WHERE eleve_id = ?", (n, o)).rowcount
    conn.execute("UPDATE plans SET coach_id = ? WHERE coach_id = ?", (n, o))     # ceux qu'il s'était faits
    conn.execute("UPDATE plans SET auteur_id = ? WHERE auteur_id = ?", (n, o))
    # les fils « eleve-<id> » et « seance-<id>-<séance> » changent de nom, pour le coach aussi (ses repères de lecture)
    renames = [(f"eleve-{n}", f"eleve-{o}")] + [
        (f"seance-{n}-" + fil[len(f"seance-{o}-"):], fil) for (fil,) in conn.execute(
            "SELECT DISTINCT fil FROM messages WHERE fil LIKE ? UNION SELECT DISTINCT fil FROM lus WHERE fil LIKE ?",
            (f"seance-{o}-%", f"seance-{o}-%")).fetchall()]
    moved["messages"] = 0
    for to, frm in renames:
        moved["messages"] += conn.execute("UPDATE messages SET fil = ? WHERE fil = ?", (to, frm)).rowcount
        conn.execute("UPDATE OR IGNORE lus SET fil = ? WHERE fil = ?", (to, frm))
        conn.execute("DELETE FROM lus WHERE fil = ?", (frm,))
    conn.execute("UPDATE messages SET auteur_id = ? WHERE auteur_id = ?", (n, o))
    conn.execute("UPDATE OR IGNORE lus SET compte_id = ? WHERE compte_id = ?", (n, o))
    conn.execute("DELETE FROM lus WHERE compte_id = ?", (o,))
    conn.execute("UPDATE comptes SET coach_id = ? WHERE id = ?", (old["coach_id"], n))
    conn.execute("UPDATE comptes SET role = 'solo', coach_id = NULL WHERE id = ?", (o,))
    return moved


def _forget_sharing(conn: sqlite3.Connection, student_id: int) -> None:
    """Ce qui valait pour ce coach-là, et pour lui seul : l'accord de l'élève, l'extrait partagé, les notes du coach et
    leurs conversations."""
    for table in ("partages", "accords", "eleves_suivi"):
        conn.execute(f"DELETE FROM {table} WHERE eleve_id = ?", (student_id,))
    conn.execute("DELETE FROM messages WHERE fil = ? OR fil LIKE ?", (f"eleve-{student_id}", f"seance-{student_id}-%"))


def _forget_work(conn: sqlite3.Connection, student_id: int) -> None:
    """Les séances et les plans faits par son coach ; pas ceux qu'il s'est faits lui-même."""
    for table in ("propositions", "plans"):
        conn.execute(f"DELETE FROM {table} WHERE eleve_id = ? AND coach_id != eleve_id", (student_id,))


def leave_coach(conn: sqlite3.Connection, account_id: int, *, removed: bool = False, gone: bool = False) -> None:
    """Il n'a plus de coach, son compte reste : un élève devient un compte sans coach (son espace, sa montre, ses
    propres plans ne bougent pas), un coach qui avait un coach reste coach. Ce qu'il partageait, les séances et
    les plans de son ancien coach et leurs conversations sont effacés. ``removed`` : c'est le coach qui le retire (``gone`` :
    il a quitté Foulée) ; son accueil le lui dit."""
    row = conn.execute("SELECT c.role, c.coach_id, k.nom AS coach FROM comptes c LEFT JOIN comptes k ON k.id = c.coach_id "
                       "WHERE c.id = ? AND c.role != 'solo'", (account_id,)).fetchone()
    if row is None or not row["coach_id"]:
        return
    _forget_sharing(conn, account_id)
    _forget_work(conn, account_id)
    answer = json.dumps({"accepte": False, "retire": True, **({"parti": True} if gone else {}), "nom": row["coach"], "le": now()},
                        ensure_ascii=False) if removed else None
    conn.execute("UPDATE comptes SET role = CASE role WHEN 'eleve' THEN 'solo' ELSE role END, coach_id = NULL, "
                 "coach_demande = NULL, coach_demande_le = NULL, coach_relance_le = NULL, coach_reponse = ? WHERE id = ?",
                 (answer, account_id))


def change_coach(conn: sqlite3.Connection, student_id: int, old: sqlite3.Row, new: sqlite3.Row) -> None:
    """Un élève passe d'un coach à l'autre. Ses séances et ses plans suivent. Pas les conversations, qui sont privées, ni
    l'accord : c'est quelqu'un d'autre qui verra ses données, il le redonne."""
    _forget_sharing(conn, student_id)
    conn.execute("UPDATE propositions SET coach_id = ? WHERE eleve_id = ? AND coach_id = ?", (new["id"], student_id, old["id"]))
    conn.execute("UPDATE plans SET coach_id = ?, auteur_id = CASE auteur_id WHEN ? THEN ? ELSE auteur_id END "
                 "WHERE eleve_id = ? AND coach_id = ?", (new["id"], old["id"], new["id"], student_id, old["id"]))
    answer = {"accepte": True, "nom": new["nom"], "reprend": old["nom"], "le": now()}
    conn.execute("UPDATE comptes SET coach_id = ?, coach_reponse = ? WHERE id = ?",
                 (new["id"], json.dumps(answer, ensure_ascii=False), student_id))


def promote(conn: sqlite3.Connection, account_id: int) -> None:
    """« Passer coach » : il quitte son groupe, mais rien n'est effacé, et son coach est noté. Un clic de travers se
    défait : « Repasser élève » chez ce coach remet tout comme avant."""
    conn.execute("UPDATE comptes SET role = 'coach', ancien_coach = coach_id, coach_depuis = ?, coach_id = NULL, "
                 "coach_demande = NULL, coach_demande_le = NULL, coach_relance_le = NULL, coach_reponse = NULL "
                 "WHERE id = ? AND role != 'coach'", (now(), account_id))


def previous_coach(row: sqlite3.Row) -> int | None:
    """Son coach d'avant « Passer coach », tant que ça se défait. Passé une semaine, ce n'est plus une erreur : l'accord
    qu'il avait donné à ce coach ne revient pas tout seul."""
    recent = (local_now() - timedelta(days=UNDO_DAYS)).replace(microsecond=0).isoformat(sep=" ")
    return row["ancien_coach"] if row["ancien_coach"] and (row["coach_depuis"] or "") > recent else None


def demote(conn: sqlite3.Connection, account_id: int, *, coach_id: int | None, heir_id: int | None) -> dict:
    """« Repasser élève » : un compte coach redevient celui d'un coureur, suivi par ``coach_id`` ou sans coach. Ses élèves
    passent chez ``heir_id``, ou n'ont plus de coach. Ses séances, ses plans et ses parcours à lui ne bougent pas."""
    row = conn.execute("SELECT * FROM comptes WHERE id = ? AND role = 'coach'", (account_id,)).fetchone()
    if row is None:
        raise RelayError("Ce compte n'est pas celui d'un coach.")
    if row["admin"]:
        raise RelayError("Le compte de l'administrateur reste un compte coach.")

    def open_coach(wanted: int | None) -> sqlite3.Row | None:
        if wanted is None:
            return None
        found = conn.execute("SELECT id, nom FROM comptes WHERE id = ? AND id != ? AND role = 'coach' AND actif = 1",
                             (wanted, account_id)).fetchone()
        if found is None:
            raise RelayError("Choisis un coach de la liste.")
        return found

    coach, heir = open_coach(coach_id), open_coach(heir_id)
    group = [r["id"] for r in conn.execute("SELECT id FROM comptes WHERE coach_id = ? AND role != 'solo'", (account_id,))]
    followed = []
    for student in group:
        # un coach qui a un coach peut être l'un d'eux : il ne devient pas son propre élève
        if heir is None or heir["id"] == student:
            leave_coach(conn, student, removed=True)
        else:
            change_coach(conn, student, row, heir)
            followed.append(student)
    for asking in coach_requests(conn, account_id):
        answer_coach_request(conn, account_id, asking["id"], False)
    conn.execute("DELETE FROM messages WHERE coach_id = ?", (account_id,))  # le fil de son groupe
    conn.execute("DELETE FROM invitations WHERE coach_id = ? AND utilisee_par IS NULL", (account_id,))
    if coach is None or coach["id"] != previous_coach(row):  # chez son coach d'avant : rien ne s'est passé
        _forget_sharing(conn, account_id)
        _forget_work(conn, account_id)
    answer = {"accepte": coach is not None, "repasse": True, "nom": coach["nom"] if coach else None, "le": now()}
    conn.execute("UPDATE comptes SET role = ?, coach_id = ?, ancien_coach = NULL, coach_depuis = NULL, coach_reponse = ? "
                 "WHERE id = ?", ("eleve" if coach else "solo", coach_id, json.dumps(answer, ensure_ascii=False), account_id))
    return {"nom": row["nom"], "coach": dict(coach) if coach else None, "repreneur": dict(heir) if heir else None,
            "repris": followed, "libres": [s for s in group if s not in followed]}


def create_account(conn: sqlite3.Connection, *, ident: str, name: str, password: str | None, role: str,
                   admin: bool = False, coach_id: int | None = None, hashed: str | None = None) -> dict:
    """`hashed` : le mot de passe déjà vérifié et chiffré (inscription dont l'e-mail vient d'être confirmé)."""
    ident, name = clean_ident(ident), clean_name(name)
    stored = hashed if hashed and hashed.startswith("scrypt$") else hash_password(validate_password(password))
    if role not in ("coach", "eleve", "solo"):
        raise RelayError("Rôle inconnu.")
    if conn.execute("SELECT 1 FROM comptes WHERE identifiant = ?", (ident,)).fetchone():
        raise IdentTaken(f"L'identifiant « {ident} » est déjà pris : choisis-en un autre.")
    cur = conn.execute(
        "INSERT INTO comptes(identifiant, nom, role, admin, coach_id, mot_de_passe, cree_le) VALUES (?,?,?,?,?,?,?)",
        (ident, name, role, int(admin), coach_id, stored, now()))
    return account_dict(conn.execute("SELECT * FROM comptes WHERE id = ?", (cur.lastrowid,)).fetchone(), conn)


def set_tester(conn: sqlite3.Connection, account_id: int, on: bool) -> None:
    """Testeur : voit les nouveautés que l'administrateur réserve aux testeurs (relais/service.py)."""
    conn.execute("UPDATE comptes SET testeur = ? WHERE id = ?", (int(bool(on)), account_id))


def find(conn: sqlite3.Connection, ident: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM comptes WHERE identifiant = ?", ((ident or "").strip().lower(),)).fetchone()


def by_address(conn: sqlite3.Connection, address: str) -> list[sqlite3.Row]:
    """Les comptes dont cette adresse e-mail est confirmée : un parent et son enfant ont souvent la même. Une adresse
    jamais confirmée ne compte pas, n'importe qui aurait pu la taper."""
    return conn.execute(
        "SELECT c.* FROM comptes c JOIN notifications n ON n.compte_id = c.id WHERE CASE WHEN json_valid(n.reglages) "
        "THEN lower(json_extract(n.reglages, '$.email.adresse')) = ? "
        "AND json_extract(n.reglages, '$.email.verifiee_le') IS NOT NULL ELSE 0 END ORDER BY c.id",
        ((address or "").strip().lower(),)).fetchall()


def candidates(conn: sqlite3.Connection, typed: str) -> list[sqlite3.Row]:
    """Les comptes que désigne ce qu'on tape pour se connecter : un identifiant, ou une adresse e-mail confirmée."""
    if "@" in (typed or ""):
        return by_address(conn, typed)
    row = find(conn, typed)
    return [row] if row is not None else []


def opened_by(rows: list[sqlite3.Row], password: str) -> list[sqlite3.Row]:
    """Ceux de ces comptes qu'ouvre ce mot de passe. Aucun compte : le même temps de calcul, pour ne pas le dire."""
    if not rows:
        burn_time()
    return [row for row in rows if check_password(password or "", row["mot_de_passe"])]


def set_password(conn: sqlite3.Connection, account_id: int, password: str, *,
                 keep: str | tuple[str, ...] | None = None) -> None:
    """Nouveau mot de passe ; toutes les sessions du compte sont fermées (sauf celle qui fait le changement ; en
    ligne, aussi celle de l'espace du compte, qui le relie au relais). Pour un administrateur, chaque appareil redemandera
    un code : l'ancien mot de passe était peut-être connu."""
    conn.execute("UPDATE comptes SET mot_de_passe = ? WHERE id = ?", (hash_password(validate_password(password)),
                                                                       account_id))
    kept = [keep] if isinstance(keep, str) else [k for k in (keep or ()) if k]
    marks = ",".join("?" * len(kept)) or "''"
    conn.execute(f"DELETE FROM sessions WHERE compte_id = ? AND empreinte NOT IN ({marks})", (account_id, *kept))
    for table in ("admin_appareils", "admin_codes"):
        conn.execute(f"DELETE FROM {table} WHERE compte_id = ?", (account_id,))


def set_active(conn: sqlite3.Connection, account_id: int, active: bool) -> None:
    conn.execute("UPDATE comptes SET actif = ? WHERE id = ?", (int(active), account_id))
    if not active:
        conn.execute("DELETE FROM sessions WHERE compte_id = ?", (account_id,))


def delete_account(conn: sqlite3.Connection, account_id: int) -> None:
    """Efface le compte et tout ce qui s'y rattache (sessions, invitations, ce qu'il a partagé, ses conversations),
    délié d'abord de Garmin, chez Garmin aussi. Les élèves d'un coach gardent leur compte : ils n'ont plus de coach."""
    from .. import enligne_retours
    from . import coros, espaces, garmin

    # avant l'effacement : sinon la cascade de coach_id emporterait les comptes du groupe
    for student in conn.execute("SELECT id FROM comptes WHERE coach_id = ?", (account_id,)).fetchall():
        leave_coach(conn, student["id"], removed=True, gone=True)
    conn.execute("UPDATE comptes SET ancien_coach = NULL WHERE ancien_coach = ?", (account_id,))
    garmin.unlink(conn, account_id)
    coros.unlink(conn, account_id)
    espaces.erase(account_id)  # sa base Foulée sur le serveur, s'il en avait une
    enligne_retours.erase(account_id)  # les captures jointes à ses messages
    conn.execute("DELETE FROM messages WHERE fil = ? OR fil LIKE ?", (f"eleve-{account_id}", f"seance-{account_id}-%"))
    conn.execute("DELETE FROM comptes WHERE id = ?", (account_id,))


def accounts(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM comptes ORDER BY role, identifiant").fetchall()
    return [account_dict(row, conn) for row in rows]


def students(conn: sqlite3.Connection, coach_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM comptes WHERE role != 'solo' AND coach_id = ? ORDER BY nom COLLATE NOCASE",
                        (coach_id,)).fetchall()
    return [account_dict(row) for row in rows]


def has_admin(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM comptes WHERE admin = 1 AND actif = 1").fetchone() is not None


# ------------------------------------------------------------------ sessions
def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(conn: sqlite3.Connection, account_id: int, device: str | None) -> str:
    token = secrets.token_urlsafe(32)
    stamp = now()
    conn.execute("INSERT INTO sessions(empreinte, compte_id, appareil, cree_le, vu_le) VALUES (?,?,?,?,?)",
                 (_fingerprint(token), account_id, (device or "")[:80], stamp, stamp))
    conn.execute("UPDATE comptes SET derniere_connexion = ? WHERE id = ?", (stamp, account_id))
    return token


def session_account(conn: sqlite3.Connection, token: str | None) -> tuple[sqlite3.Row, str] | None:
    """(compte, empreinte) du jeton, s'il est valable ; met à jour « vu le »."""
    if not token:
        return None
    fingerprint = _fingerprint(token)
    row = conn.execute("""SELECT c.*, s.vu_le AS session_vu FROM sessions s JOIN comptes c ON c.id = s.compte_id
                          WHERE s.empreinte = ?""", (fingerprint,)).fetchone()
    if row is None:
        return None
    limit = (local_now() - timedelta(days=SESSION_DAYS)).isoformat(sep=" ")
    if not row["actif"] or row["session_vu"] < limit:
        conn.execute("DELETE FROM sessions WHERE empreinte = ?", (fingerprint,))
        return None
    stamp = now()
    if row["session_vu"][:13] != stamp[:13]:  # au plus une écriture par heure et par session
        conn.execute("UPDATE sessions SET vu_le = ? WHERE empreinte = ?", (stamp, fingerprint))
        conn.execute("UPDATE comptes SET derniere_connexion = ? WHERE id = ?", (stamp, row["id"]))
    return row, fingerprint


def close_session(conn: sqlite3.Connection, fingerprint: str) -> None:
    conn.execute("DELETE FROM sessions WHERE empreinte = ?", (fingerprint,))


# --------------------------------------------------------------- invitations
def new_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def clean_code(code: str | None) -> str:
    value = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return f"{value[:4]}-{value[4:]}" if len(value) == 8 else ""


CLUB_PLACES = (2, 300)       # le code général : bornes du nombre de places
CLUB_DAYS = 180              # et de sa durée


def create_club_code(conn: sqlite3.Connection, admin_id: int, places: int, until: date) -> dict:
    """Le code général du club : un seul code pour plusieurs personnes, qui choisissent leur coach à la première
    connexion (il les accepte ou non). Un seul à la fois : le nouveau remplace l'ancien."""
    if not CLUB_PLACES[0] <= places <= CLUB_PLACES[1]:
        raise RelayError(f"Nombre de places : entre {CLUB_PLACES[0]} et {CLUB_PLACES[1]}.")
    today = local_now().date()
    if not today <= until <= today + timedelta(days=CLUB_DAYS):
        raise RelayError(f"Date de fin : d'aujourd'hui à {CLUB_DAYS} jours.")
    conn.execute("DELETE FROM invitations WHERE places IS NOT NULL")
    code, expiry = new_code(), f"{until.isoformat()} 23:59:59"
    conn.execute("INSERT INTO invitations(code, coach_id, cree_le, expire_le, role, places) VALUES (?,?,?,?,'solo',?)",
                 (code, admin_id, now(), expiry, places))
    return club_code(conn)


def club_code(conn: sqlite3.Connection) -> dict | None:
    """Le code général en cours, même plein ou terminé (l'administrateur voit alors pourquoi il ne marche plus)."""
    row = conn.execute("SELECT code, cree_le, expire_le, places FROM invitations "
                       "WHERE places IS NOT NULL ORDER BY cree_le DESC LIMIT 1").fetchone()
    if row is None:
        return None
    used = _places_used(conn, row["code"])
    return {**dict(row), "utilisations": used, "ouvert": row["expire_le"] >= now() and used < row["places"]}


def _places_used(conn: sqlite3.Connection, code: str) -> int:
    """Les places prises sont les comptes qui existent : en supprimer un rend sa place."""
    return conn.execute("SELECT COUNT(*) FROM comptes WHERE code_general = ?", (code,)).fetchone()[0]


def _use(conn: sqlite3.Connection, row: sqlite3.Row, account_id: int) -> None:
    """Le code a servi : une place de moins pour le code général, terminé pour les autres."""
    if row["places"] is None:
        conn.execute("UPDATE invitations SET utilisee_par = ?, utilisee_le = ? WHERE code = ?",
                     (account_id, now(), row["code"]))
    else:
        conn.execute("UPDATE comptes SET code_general = ? WHERE id = ?", (row["code"], account_id))


def create_invitation(conn: sqlite3.Connection, coach_id: int, role: str = "eleve") -> dict:
    """Un code à usage unique. Code élève : l'élève rejoint le groupe de ``coach_id``. Code coach (créé par
    l'administrateur, ``coach_id`` = lui) : le compte créé est un compte coach. Code « solo » (de l'administrateur) :
    un coureur sans coach, qui choisira le sien à la première connexion."""
    if role not in ("eleve", "coach", "solo"):
        raise RelayError("Sorte de code inconnue.")
    conn.execute("DELETE FROM invitations WHERE utilisee_par IS NULL AND places IS NULL AND expire_le < ?", (now(),))
    pending = conn.execute("SELECT COUNT(*) FROM invitations WHERE coach_id = ? AND utilisee_par IS NULL AND places IS NULL",
                           (coach_id,)).fetchone()[0]
    if pending >= 30:
        raise RelayError("Déjà 30 codes en attente : annule ceux qui ne servent plus.")
    from . import service

    code = new_code()
    days = service.get(conn)["codes_jours"]  # réglée par l'administrateur (7 jours par défaut)
    expiry = (local_now() + timedelta(days=days)).replace(microsecond=0).isoformat(sep=" ")
    conn.execute("INSERT INTO invitations(code, coach_id, cree_le, expire_le, role) VALUES (?,?,?,?,?)",
                 (code, coach_id, now(), expiry, role))
    return {"code": code, "cree_le": now(), "expire_le": expiry, "role": role}


def invitations(conn: sqlite3.Connection, coach_id: int) -> list[dict]:
    rows = conn.execute("""SELECT code, cree_le, expire_le FROM invitations
                           WHERE coach_id = ? AND role = 'eleve' AND utilisee_par IS NULL AND expire_le >= ?
                           ORDER BY cree_le DESC""",
                        (coach_id, now())).fetchall()
    return [dict(row) for row in rows]


def cancel_invitation(conn: sqlite3.Connection, coach_id: int, code: str) -> bool:
    cur = conn.execute("DELETE FROM invitations WHERE code = ? AND coach_id = ? AND role = 'eleve' AND utilisee_par IS NULL",
                       (clean_code(code), coach_id))
    return cur.rowcount > 0


# ------------------------------------------------------------ comptes sans coach (« solo »)
# Pour envoyer les séances de son Atelier sur sa montre (l'appli Garmin du relais), sans coach ni groupe : le compte
# ne voit rien d'autre sur le relais et ne partage rien. Ouvert à tous, sauf si l'administrateur le ferme
# (FOULEE_RELAIS_SOLO=0), avec un plafond (FOULEE_RELAIS_SOLO_MAX, 500 par défaut).
def solo_open() -> bool:
    return os.environ.get("FOULEE_RELAIS_SOLO", "1").strip() not in ("0", "non", "false", "")


def solo_max() -> int:
    try:
        return max(0, int(os.environ.get("FOULEE_RELAIS_SOLO_MAX", "500")))
    except ValueError:
        return 500


def register_solo(conn: sqlite3.Connection, *, ident: str, name: str, password: str) -> dict:
    """Crée un compte sans coach (pour envoyer ses séances sur sa montre)."""
    if not solo_open():
        raise RelayError("Ce relais n'ouvre pas de compte sans coach : demande un code d'invitation à un coach.")
    if conn.execute("SELECT COUNT(*) AS n FROM comptes WHERE role = 'solo'").fetchone()["n"] >= solo_max():
        raise RelayError("Ce relais a atteint son nombre de comptes sans coach : réessaie plus tard, ou demande un "
                         "code d'invitation à un coach.")
    return create_account(conn, ident=ident, name=name, password=password, role="solo")


def _invitation(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    row = conn.execute("""SELECT i.*, c.actif FROM invitations i JOIN comptes c ON c.id = i.coach_id
                          WHERE i.code = ?""", (clean_code(code),)).fetchone()
    if row is None or row["utilisee_par"] is not None or row["expire_le"] < now() or not row["actif"]:
        raise RelayError("Code d'invitation inconnu, déjà utilisé ou expiré : demande un nouveau code à ton coach.")
    if row["places"] is not None and _places_used(conn, row["code"]) >= row["places"]:
        raise RelayError("Toutes les places de ce code d'invitation sont prises : demande un nouveau code au club.")
    return row


def invitation_kind(conn: sqlite3.Connection, code: str) -> dict:
    """Ce qu'ouvre un code valable : {"role", "coach"} (pour la page d'inscription en ligne)."""
    row = _invitation(conn, code)
    coach = conn.execute("SELECT nom FROM comptes WHERE id = ?", (row["coach_id"],)).fetchone()
    return {"role": row["role"], "coach": coach["nom"] if coach and row["role"] == "eleve" else None,
            "general": row["places"] is not None}


def attach(conn: sqlite3.Connection, account_id: int, code: str) -> dict:
    """Un compte sans coach rejoint un coach avec son code d'invitation : il devient élève (même identifiant, même
    mot de passe, sa montre reste reliée)."""
    row = _invitation(conn, code)
    if row["role"] != "eleve":
        raise RelayError("Ce code crée un compte : il ne sert pas à rejoindre le groupe d'un coach.")
    # ce qu'il demandait à un autre coach ne tient plus : ni la demande, ni ce qu'il comptait partager avec lui
    cancel_coach_request(conn, account_id)
    conn.execute("UPDATE comptes SET role = 'eleve', coach_id = ? WHERE id = ? AND role = 'solo'",
                 (row["coach_id"], account_id))
    _use(conn, row, account_id)
    return account_dict(conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone(), conn)


def join(conn: sqlite3.Connection, *, code: str, ident: str, name: str, password: str | None,
         hashed: str | None = None) -> dict:
    """Crée le compte élève avec un code d'invitation valable (à usage unique)."""
    row = _invitation(conn, code)
    if row["role"] == "coach":
        account = create_account(conn, ident=ident, name=name, password=password, role="coach", hashed=hashed)
    elif row["role"] == "solo":  # code du club, sans coach : il choisira son coach à la première connexion
        account = create_account(conn, ident=ident, name=name, password=password, role="solo", hashed=hashed)
    else:
        account = create_account(conn, ident=ident, name=name, password=password, role="eleve",
                                 coach_id=row["coach_id"], hashed=hashed)
    _use(conn, row, account["id"])
    from . import service

    if service.get(conn)["validation"]:  # l'administrateur valide chaque nouveau compte
        conn.execute("UPDATE comptes SET actif = 0, a_valider = 1 WHERE id = ?", (account["id"],))
        account = {**account, "actif": False, "a_valider": True}
    return account


# ---------------------------------------------------------------- demandes pour rejoindre un coach
def coaches(conn: sqlite3.Connection) -> list[dict]:
    """Les coachs qu'un coureur peut choisir : comptes coach ouverts, sans les administrateurs du relais."""
    rows = conn.execute("SELECT id, nom FROM comptes WHERE role = 'coach' AND actif = 1 AND admin = 0 "
                        "ORDER BY nom COLLATE NOCASE")
    return [{"id": r["id"], "nom": r["nom"]} for r in rows]


def coach_choice(conn: sqlite3.Connection, account_id: int) -> dict:
    """Pour la mise en route et les réglages : son coach s'il en a un, sa demande en attente, sinon la liste des coachs. Un coach
    peut en avoir un aussi : n'importe lequel, sauf lui."""
    row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
    if row is None:
        raise RelayError("Compte introuvable.")
    mine = conn.execute("SELECT id, nom FROM comptes WHERE id = ?", (row["coach_id"],)).fetchone() \
        if row["role"] != "solo" and row["coach_id"] else None
    asked = conn.execute("SELECT id, nom FROM comptes WHERE id = ? AND role = 'coach' AND actif = 1",
                         (row["coach_demande"],)).fetchone() if row["coach_demande"] and not mine else None
    try:
        answer = json.loads(row["coach_reponse"]) if row["coach_reponse"] else None
    except ValueError:
        answer = None
    return {"role": row["role"], "mon_coach": dict(mine) if mine else None,
            "demande": {**dict(asked), "le": row["coach_demande_le"], "relancable": _can_remind(row)} if asked else None,
            "reponse": answer,
            "coachs": [] if mine else [c for c in coaches(conn) if c["id"] != account_id]}


def _can_remind(row: sqlite3.Row) -> bool:
    """Relancer son coach : une fois par jour, et pas le jour de la demande."""
    last = max(filter(None, (row["coach_demande_le"], row["coach_relance_le"])), default=None)
    return bool(last) and last < (local_now() - timedelta(days=1)).replace(microsecond=0).isoformat(sep=" ")


def remind_coach(conn: sqlite3.Connection, account_id: int) -> dict:
    """Le coureur relance le coach qui n'a pas encore répondu. Renvoie ce coach."""
    row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
    choice = coach_choice(conn, account_id)
    if not choice["demande"]:
        raise RelayError("Tu n'as pas de demande en attente.")
    if not _can_remind(row):
        raise RelayError("Une relance par jour, pas plus : laisse-lui le temps de répondre.")
    conn.execute("UPDATE comptes SET coach_relance_le = ? WHERE id = ?", (now(), account_id))
    return choice["demande"]


def seen_answer(conn: sqlite3.Connection, account_id: int) -> None:
    """Il a lu la réponse de son coach : elle quitte son accueil."""
    conn.execute("UPDATE comptes SET coach_reponse = NULL WHERE id = ?", (account_id,))


def ask_coach(conn: sqlite3.Connection, account_id: int, coach_id: int) -> dict:
    """Demande à rejoindre le groupe d'un coach ; il l'accepte (ou non) dans « Mes élèves »."""
    choice = coach_choice(conn, account_id)
    if choice["mon_coach"]:
        raise RelayError("Tu as déjà un coach.")
    target = next((c for c in choice["coachs"] if c["id"] == coach_id), None)
    if target is None:
        raise RelayError("Ce coach n'est pas dans la liste.")
    conn.execute("UPDATE comptes SET coach_demande = ?, coach_demande_le = ?, coach_relance_le = NULL, "
                 "coach_reponse = NULL WHERE id = ?", (coach_id, now(), account_id))
    return target


def cancel_coach_request(conn: sqlite3.Connection, account_id: int) -> None:
    """La demande s'arrête, avec ce qu'il avait choisi de partager : l'accord valait pour ce coach-là."""
    conn.execute("DELETE FROM accords WHERE eleve_id = (SELECT id FROM comptes WHERE id = ? AND role != 'eleve' "
                 "AND coach_id IS NULL)", (account_id,))
    conn.execute("UPDATE comptes SET coach_demande = NULL, coach_demande_le = NULL, coach_relance_le = NULL, "
                 "coach_reponse = NULL WHERE id = ?", (account_id,))


def coach_requests(conn: sqlite3.Connection, coach_id: int) -> list[dict]:
    """Les coureurs qui demandent à rejoindre ce coach (« Mes élèves »)."""
    rows = conn.execute("SELECT id, nom, identifiant, coach_demande_le FROM comptes WHERE coach_demande = ? AND actif = 1 "
                        "AND role != 'eleve' AND coach_id IS NULL ORDER BY coach_demande_le", (coach_id,))
    return [{"id": r["id"], "nom": r["nom"], "identifiant": r["identifiant"], "le": r["coach_demande_le"]} for r in rows]


def answer_coach_request(conn: sqlite3.Connection, coach_id: int, student_id: int, accept: bool) -> dict:
    """Le coach accepte (le coureur devient son élève ; un coach reste coach, et le devient aussi) ou refuse la demande."""
    # sans coach : un coureur qui en a rejoint un autre entre-temps ne se prend plus
    row = conn.execute("SELECT * FROM comptes WHERE id = ? AND coach_demande = ? AND role != 'eleve' AND coach_id IS NULL",
                       (student_id, coach_id)).fetchone()
    if row is None:
        raise RelayError("Cette demande n'existe plus.")
    if accept:
        conn.execute("UPDATE comptes SET role = CASE role WHEN 'coach' THEN 'coach' ELSE 'eleve' END, coach_id = ?, "
                     "coach_demande = NULL, coach_demande_le = NULL, coach_relance_le = NULL WHERE id = ?", (coach_id, student_id))
    else:
        cancel_coach_request(conn, student_id)
    coach = conn.execute("SELECT nom FROM comptes WHERE id = ?", (coach_id,)).fetchone()["nom"]
    conn.execute("UPDATE comptes SET coach_reponse = ? WHERE id = ?",
                 (json.dumps({"accepte": accept, "nom": coach, "le": now()}, ensure_ascii=False), student_id))
    return {"id": student_id, "nom": row["nom"], "accepte": accept}


def waiting_validation(conn: sqlite3.Connection, account_id: int) -> bool:
    row = conn.execute("SELECT a_valider FROM comptes WHERE id = ?", (account_id,)).fetchone()
    return bool(row and row["a_valider"])


def validate(conn: sqlite3.Connection, account_id: int) -> bool:
    """L'administrateur valide le compte ; il s'ouvre, sauf s'il attend encore l'accord d'un parent. Renvoie True s'il
    est ouvert."""
    conn.execute("UPDATE comptes SET a_valider = 0 WHERE id = ?", (account_id,))
    if parent_pending(conn, account_id):
        return False
    conn.execute("UPDATE comptes SET actif = 1 WHERE id = ?", (account_id,))
    return True


# ------------------------------------------------- accord parental (moins de 15 ans)
def ask_parent(conn: sqlite3.Connection, account_id: int, address: str) -> str:
    """Le compte reste fermé jusqu'à l'accord du parent ; renvoie le jeton du lien (gardé en empreinte seulement)."""
    token = secrets.token_urlsafe(32)
    conn.execute("UPDATE comptes SET actif = 0 WHERE id = ?", (account_id,))
    conn.execute("INSERT INTO accords_parentaux(compte_id, courriel, empreinte, cree_le) VALUES (?,?,?,?) "
                 "ON CONFLICT(compte_id) DO UPDATE SET courriel = excluded.courriel, empreinte = excluded.empreinte, "
                 "cree_le = excluded.cree_le, accepte_le = NULL", (account_id, address, _fingerprint(token), now()))
    return token


def parent_request(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    """La demande d'accord derrière un lien (None : lien inconnu)."""
    if not token:
        return None
    return conn.execute("""SELECT p.*, c.nom, c.identifiant FROM accords_parentaux p JOIN comptes c ON c.id = p.compte_id
                           WHERE p.empreinte = ?""", (_fingerprint(token),)).fetchone()


def parent_accept(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    row = parent_request(conn, token)
    if row is None:
        return None
    if row["accepte_le"] is None:
        conn.execute("UPDATE accords_parentaux SET accepte_le = ? WHERE compte_id = ?", (now(), row["compte_id"]))
        # ouvert, sauf si l'administrateur doit encore le valider
        conn.execute("UPDATE comptes SET actif = 1 WHERE id = ? AND a_valider = 0", (row["compte_id"],))
    return parent_request(conn, token)


def parent_pending(conn: sqlite3.Connection, account_id: int) -> bool:
    row = conn.execute("SELECT accepte_le FROM accords_parentaux WHERE compte_id = ?", (account_id,)).fetchone()
    return row is not None and row["accepte_le"] is None


# ------------------------------------------------- inscription en ligne : l'e-mail confirmé par un code
SIGNUP_MINUTES = 30
SIGNUP_TRIES = 5
SIGNUP_CODES_PER_HOUR = 5
CLUB_SIGNUPS_PER_HOUR = 60  # le code général : inscriptions commencées par heure, toutes adresses confondues


def _signup_digest(token: str, pin: str) -> str:
    return hashlib.sha256(f"foulee-inscription:{token}:{pin}".encode()).hexdigest()


def _new_pin() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


def _signup_expiry() -> str:
    return (local_now() + timedelta(minutes=SIGNUP_MINUTES)).replace(microsecond=0).isoformat(sep=" ")


def signup_hold(conn: sqlite3.Connection, *, code: str, ident: str, name: str, password: str, email: str,
                parent: str | None = None) -> tuple[str, str]:
    """Vérifie tout ce que l'inscription demandera (code, identifiant libre, nom, mot de passe) et garde la demande en
    attendant que l'adresse soit confirmée. Renvoie (jeton du formulaire, code à six chiffres à envoyer par e-mail).
    Le code d'inscription n'est pas consommé : il ne l'est qu'à la création du compte (signup_confirm)."""
    row = _invitation(conn, code)
    ident, name, password = clean_ident(ident), clean_name(name), validate_password(password)
    if conn.execute("SELECT 1 FROM comptes WHERE identifiant = ?", (ident,)).fetchone():
        raise IdentTaken(f"L'identifiant « {ident} » est déjà pris : choisis-en un autre.")
    conn.execute("DELETE FROM inscriptions_attente WHERE expire_le < ?", (now(),))
    hour_ago = (local_now() - timedelta(hours=1)).replace(microsecond=0).isoformat(sep=" ")
    same = conn.execute("SELECT COUNT(*) FROM inscriptions_attente WHERE json_extract(donnees, '$.code') = ? "
                        "AND cree_le > ?", (clean_code(code), hour_ago)).fetchone()[0]
    general = row["places"] is not None
    if general:  # tout un club peut s'inscrire le même soir ; c'est par adresse que les e-mails se comptent
        address = conn.execute("SELECT COUNT(*) FROM inscriptions_attente WHERE json_extract(donnees, '$.email') = ? "
                               "AND cree_le > ?", (email, hour_ago)).fetchone()[0]
        if address >= SIGNUP_CODES_PER_HOUR:
            raise RelayError("Trop d'inscriptions en cours avec cette adresse : réessaie dans une heure.")
    if same >= (CLUB_SIGNUPS_PER_HOUR if general else SIGNUP_CODES_PER_HOUR):  # un code ne sert pas à bombarder
        raise RelayError("Trop d'inscriptions en cours avec ce code : réessaie dans une heure.")
    token, pin = secrets.token_urlsafe(24), _new_pin()
    data = {"code": clean_code(code), "identifiant": ident, "nom": name, "mot_de_passe": hash_password(password),
            "email": email, "parent": parent}
    conn.execute("INSERT INTO inscriptions_attente(empreinte, donnees, code, essais, envois, expire_le, cree_le) "
                 "VALUES (?,?,?,0,?,?,?)", (_fingerprint(token), json.dumps(data), _signup_digest(token, pin),
                                            json.dumps([now()]), _signup_expiry(), now()))
    return token, pin


def _signup_row(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM inscriptions_attente WHERE empreinte = ?",
                       (_fingerprint(token or ""),)).fetchone() if token else None
    if row is None or row["expire_le"] < now():
        raise RelayError("Cette inscription a expiré (30 minutes) : recommence-la, ce n'est pas long.")
    return row


def signup_pending(conn: sqlite3.Connection, token: str | None) -> dict | None:
    """L'adresse et le code d'inscription d'une demande en attente (None : inconnue ou expirée)."""
    try:
        data = json.loads(_signup_row(conn, token)["donnees"])
    except RelayError:
        return None
    return {"email": data["email"], "code": data["code"]}


def signup_resend(conn: sqlite3.Connection, token: str | None) -> tuple[str, str]:
    """Un nouveau code (l'ancien ne vaut plus) : renvoie (adresse, code). Cinq codes par heure au plus."""
    row = _signup_row(conn, token)
    moment = local_now()
    recent = []
    for stamp in json.loads(row["envois"] or "[]"):
        try:
            if datetime.fromisoformat(stamp) > moment - timedelta(hours=1):
                recent.append(stamp)
        except (TypeError, ValueError):
            pass
    if len(recent) >= SIGNUP_CODES_PER_HOUR:
        raise RelayError("Trop de codes demandés : réessaie dans une heure.")
    pin = _new_pin()
    conn.execute("UPDATE inscriptions_attente SET code = ?, essais = 0, envois = ?, expire_le = ? WHERE empreinte = ?",
                 (_signup_digest(token, pin), json.dumps(recent + [now()]), _signup_expiry(), row["empreinte"]))
    return json.loads(row["donnees"])["email"], pin


def signup_confirm(conn: sqlite3.Connection, token: str | None, pin: str | None) -> tuple[dict, dict]:
    """Le code reçu par e-mail : le compte est créé (comme join), la demande effacée. Renvoie (compte, demande :
    email, parent). Un code faux compte un essai (enregistré avant le refus) ; cinq essais au plus par code."""
    row = _signup_row(conn, token)
    if row["essais"] >= SIGNUP_TRIES:
        raise RelayError("Trop d'essais : demande un nouveau code.")
    typed = re.sub(r"\D", "", pin or "")
    if not hmac.compare_digest(_signup_digest(token, typed), row["code"]):
        conn.execute("UPDATE inscriptions_attente SET essais = essais + 1 WHERE empreinte = ?", (row["empreinte"],))
        conn.commit()
        left = SIGNUP_TRIES - row["essais"] - 1
        raise RelayError(f"Code incorrect ({left} essai{'s' if left > 1 else ''} restant{'s' if left > 1 else ''})."
                         if left else "Code incorrect. Demande un nouveau code.")
    data = json.loads(row["donnees"])
    account = join(conn, code=data["code"], ident=data["identifiant"], name=data["nom"], password=None,
                   hashed=data["mot_de_passe"])
    conn.execute("DELETE FROM inscriptions_attente WHERE empreinte = ?", (row["empreinte"],))
    return account, {"email": data["email"], "parent": data.get("parent")}


# ------------------------------------------------- « mot de passe oublié » : un code à l'adresse confirmée
RESET_MINUTES = 30
RESET_TRIES = 5
RESET_CODES_PER_HOUR = 5


def _reset_digest(token: str, pin: str) -> str:
    return hashlib.sha256(f"foulee-mot-de-passe:{token}:{pin}".encode()).hexdigest()


def reset_request(conn: sqlite3.Connection, account_ids: list[int]) -> tuple[str, dict[int, str]]:
    """Renvoie (jeton du formulaire, {compte : code à envoyer}). Un code par compte : une adresse peut en avoir
    plusieurs. Sans code : compte inconnu, fermé, ou trop de codes demandés dans l'heure ; la page répond pareil (on ne
    dit pas si un identifiant ou une adresse existe)."""
    token = secrets.token_urlsafe(24)
    conn.execute("DELETE FROM mots_de_passe_oublies WHERE expire_le < ?", (now(),))
    hour_ago = (local_now() - timedelta(hours=1)).replace(microsecond=0).isoformat(sep=" ")
    expiry = (local_now() + timedelta(minutes=RESET_MINUTES)).replace(microsecond=0).isoformat(sep=" ")
    pins: dict[int, str] = {}
    for account_id in account_ids:
        recent = conn.execute("SELECT COUNT(*) FROM mots_de_passe_oublies WHERE compte_id = ? AND cree_le > ?",
                              (account_id, hour_ago)).fetchone()[0]
        if recent >= RESET_CODES_PER_HOUR:
            continue
        while (pin := _new_pin()) in pins.values():     # c'est le code qui dit de quel compte il s'agit
            pass
        pins[account_id] = pin
        conn.execute("INSERT INTO mots_de_passe_oublies(empreinte, demande, compte_id, code, essais, expire_le, cree_le) "
                     "VALUES (?,?,?,?,0,?,?)", (_fingerprint(f"{token}:{account_id}"), _fingerprint(token), account_id,
                                                _reset_digest(token, pin), expiry, now()))
    return token, pins


def reset_confirm(conn: sqlite3.Connection, token: str | None, pin: str | None, password: str) -> sqlite3.Row:
    """Le code reçu et le nouveau mot de passe : le mot de passe change, toutes les sessions du compte se ferment.
    Un code faux compte un essai (enregistré avant le refus) ; cinq essais au plus."""
    validate_password(password)
    rows = conn.execute("SELECT * FROM mots_de_passe_oublies WHERE demande = ? AND expire_le >= ?",
                        (_fingerprint(token), now())).fetchall() if token else []
    if not rows:
        raise RelayError("Code incorrect ou expiré : demande un nouveau code.")
    tries = max(row["essais"] for row in rows)
    if tries >= RESET_TRIES:
        raise RelayError("Trop d'essais : demande un nouveau code.")
    typed = _reset_digest(token, re.sub(r"\D", "", pin or ""))
    row = next((r for r in rows if hmac.compare_digest(typed, r["code"])), None)
    if row is None:
        conn.execute("UPDATE mots_de_passe_oublies SET essais = essais + 1 WHERE demande = ?", (_fingerprint(token),))
        conn.commit()
        left = RESET_TRIES - tries - 1
        raise RelayError(f"Code incorrect ({left} essai{'s' if left > 1 else ''} restant{'s' if left > 1 else ''})."
                         if left else "Code incorrect. Demande un nouveau code.")
    account = conn.execute("SELECT * FROM comptes WHERE id = ?", (row["compte_id"],)).fetchone()
    leaving = account and conn.execute("SELECT 1 FROM departs WHERE compte_id = ?", (account["id"],)).fetchone()
    if account is None or not (account["actif"] or leaving):     # supprimé il y a peu : il peut encore le garder
        raise RelayError("Ce compte est fermé : vois avec l'administrateur de Foulée.")
    set_password(conn, account["id"], password)
    conn.execute("DELETE FROM mots_de_passe_oublies WHERE compte_id = ?", (account["id"],))
    return account
