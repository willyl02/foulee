"""Délier une montre ne perd rien : ce qui est arrivé reste, et la suite reprend quand on la relie. Effacer se demande à part, tout de
suite ou plus tard, et n'emporte que ce qui vient de cette montre."""

import json

import pytest
from fake_coros import night
from test_enligne import browser, server  # noqa: F401 — server : le serveur de test
from test_relais_coros import TODAY, group  # noqa: F401 — group : Simon, coach ; Lucas, son élève
from test_relais_garmin_recus import USER, daily, fit_announce, no_wait, run_summary, serve_fit  # noqa: F401

from foulee import config, db, sync, vault
from foulee.parcours import mes_parcours
from foulee.relais import espaces, garmin_recus, store

GARMIN, CONSENT = "/api/en-ligne/garmin", "/api/en-ligne/garmin/donnees"
DAY = "2026-11-28"


class Member:
    """Lucas, sa Garmin reliée : une séance et une journée dans son espace."""

    def __init__(self, group, monkeypatch):  # noqa: F811
        self.group, self.app, self.id, self.garmin = group, group.lucas, group.id, group.garmin
        self.relay = browser(group.app, "relais.foulee.test")
        serve_fit(monkeypatch)
        group.link_garmin()
        self.wear()

    def push(self, kind, key, *records):
        assert self.relay.post(f"/garmin/push/{kind}", json={key: list(records)}).status_code == 200

    def wear(self, steps=11873):
        self.push("activities", "activities", run_summary())
        self.push("activity-files", "activityFiles", fit_announce())
        self.push("dailies", "dailies", daily(steps))

    def space(self, change=None):
        """Ce qu'il a : ses séances, ses pas du jour, ses fichiers de montre. ``change`` : prépare d'abord son espace."""
        with espaces.using(self.id), db.session() as conn:
            if change:
                change(conn)
                conn.commit()
            steps = conn.execute("SELECT value FROM daily WHERE date = ? AND metric = 'steps'", (DAY,)).fetchone()
            return {"seances": [r["id"] for r in conn.execute("SELECT id FROM activities ORDER BY id")],
                    "pas": steps["value"] if steps else None, "fichiers": sorted(p.name for p in config.fit_dir().glob("*.fit"))}

    def told(self):
        return self.app.get("/api/en-ligne/moi").json()["garmin"]

    def pill(self):
        return next(c for c in self.app.get("/api/bootstrap").json()["connexions"] if c["cle"] == "garmin")


HERE = {"seances": ["garmin:5001"], "pas": 11873, "fichiers": ["5001.fit"]}
NOTHING = {"seances": [], "pas": None, "fichiers": []}


@pytest.fixture
def lucas(group, monkeypatch):  # noqa: F811
    member = Member(group, monkeypatch)
    assert member.space() == HERE
    return member


def test_unlinking_keeps_everything(lucas):
    assert lucas.told()["reste"] == {"seances": 1, "depuis": DAY, "jours": 1}
    after = lucas.app.delete(GARMIN).json()
    assert after["relie"] is False and lucas.garmin.registered is False      # l'accord est bien rendu à Garmin
    assert after["reste"] == {"seances": 1, "depuis": DAY, "jours": 1} and lucas.space() == HERE
    pill = lucas.pill()
    assert pill["etat"] == "ko" and "toujours là" in pill["texte"] and "n'arrivent plus" in pill["texte"]
    # Garmin aurait encore quelque chose à dire : plus personne ne l'écoute
    lucas.push("dailies", "dailies", daily(15000))
    assert lucas.space() == HERE
    # reliée de nouveau, tout continue : rien en double, et la suite arrive
    lucas.group.link_garmin()
    lucas.wear(12500)
    assert lucas.space() == {**HERE, "pas": 12500}


def test_erasing_takes_only_what_the_watch_brought(lucas):
    def mine(conn):
        db.set_setting(conn, "vma_kmh", 15.5)
        db.set_setting(conn, "objectif", {"nom": "Semi", "date": "2027-03-14"})
        db.put_daily(conn, DAY, {"wi_weight_kg": 71.0}, source="withings")
        conn.execute("INSERT INTO ressentis(activity_id, rpe, note, modifie_le) VALUES ('garmin:5001', 4, 'facile', '2026-11-28')")
        mes_parcours.save(conn, {"nom": "Le tour du bois", "sol": "ccc", "points": [[47.0, 1.0], [47.01, 1.0], [47.01, 1.01], [47.0, 1.0]]})
        (config.fit_dir() / "5002.fit").write_bytes(b"un fichier qui attendait encore sa s\xc3\xa9ance")
        vault.set_key("GCDC_cle-inventee")

    lucas.space(mine)
    with store.session() as conn:                                            # ce que son coach voit de lui
        conn.execute("INSERT INTO partages(eleve_id, contenu, recu_le) VALUES (?, '{\"seances\": [], \"jours\": []}', ?)", (lucas.id, store.now()))
    after = lucas.app.delete(f"{GARMIN}?effacer=1").json()
    assert after["relie"] is False and after["reste"] is None and lucas.space() == NOTHING
    with espaces.using(lucas.id), db.session() as conn:
        for table in ("activities", "daily", "raw", "sync_state"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE source = 'garmin'").fetchone()[0] == 0, table
        assert conn.execute("SELECT COUNT(*) FROM ressentis").fetchone()[0] == 0
        # le reste est à lui, pas à la montre
        settings = db.get_settings(conn)
        assert settings["vma_kmh"] == 15.5 and settings["objectif"]["nom"] == "Semi"
        assert conn.execute("SELECT value FROM daily WHERE metric = 'wi_weight_kg'").fetchone()["value"] == 71.0
        assert [p["nom"] for p in mes_parcours.liste(conn)] == ["Le tour du bois"]
        assert not vault.has_key()                                           # sinon la synchro suivante ferait tout revenir
    with store.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM partages WHERE eleve_id = ?", (lucas.id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM garmin_recus WHERE compte_id = ?", (lucas.id,)).fetchone()[0] == 0


def test_erased_means_gone_from_the_file_too(lucas, monkeypatch):
    """Une ligne supprimée reste lisible dans le fichier d'une base SQLite tant que rien ne passe dessus. Certains systèmes la
    remplissent de zéros d'eux-mêmes, pas tous : Foulée ne compte pas là-dessus."""
    real = db.connect

    def plain(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.execute("PRAGMA secure_delete = OFF")
        return conn

    def note(conn):
        conn.execute("INSERT INTO ressentis(activity_id, rpe, note, modifie_le) VALUES ('garmin:5001', 4, 'un-mot-bien-a-moi', '2026-11-28')")

    monkeypatch.setattr(db, "connect", plain)
    lucas.space(note)
    lucas.app.delete(f"{GARMIN}?effacer=1")
    left = b"".join(path.read_bytes() for path in espaces.folder(lucas.id).rglob("*") if path.is_file())
    assert b"un-mot-bien-a-moi" not in left


def test_erasing_can_wait(lucas):
    """Il a délié sa montre, et décide plus tard d'effacer ce qu'elle a laissé."""
    lucas.app.delete(GARMIN)
    assert lucas.space() == HERE
    calls = len(lucas.garmin.calls)
    after = lucas.app.delete(f"{GARMIN}?effacer=1").json()
    assert after["reste"] is None and lucas.space() == NOTHING and len(lucas.garmin.calls) == calls


def test_withdrawing_consent_keeps_what_is_here(lucas):
    after = lucas.app.put(CONSENT, json={"accepte": False}).json()
    assert after["relie"] and after["donnees"] is False and after["reste"]["seances"] == 1
    lucas.push("dailies", "dailies", daily(15000))                            # jeté à l'arrivée
    assert lucas.space() == HERE
    assert lucas.app.put(CONSENT, json={"accepte": True}).json()["donnees"] is True
    after = lucas.app.put(CONSENT, json={"accepte": False, "effacer": True}).json()
    assert after["relie"] and after["donnees"] is False and after["reste"] is None and lucas.space() == NOTHING
    # « effacer » ne vaut qu'en retirant son accord : donné par erreur avec lui, il n'emporte rien
    lucas.app.put(CONSENT, json={"accepte": True, "effacer": True})
    lucas.wear()
    lucas.app.put(CONSENT, json={"accepte": True, "effacer": True})
    assert lucas.space() == HERE


def test_garmin_says_the_access_is_over(lucas):
    """Il a retiré Foulée dans Garmin Connect : la liaison tombe, ses séances restent."""
    lucas.garmin.registered = False
    lucas.push("deregistrations", "deregistrations", {"userId": USER})
    assert lucas.told()["relie"] is False and lucas.space() == HERE


def test_a_late_notice_does_not_cut_a_new_link(lucas):
    """Délier fait partir un avis de chez Garmin. S'il arrive après qu'il a relié sa montre, il parle de l'ancienne liaison."""
    lucas.app.delete(GARMIN)
    lucas.group.link_garmin()
    lucas.garmin.registered = True
    lucas.push("deregistrations", "deregistrations", {"userId": USER})
    assert lucas.told()["relie"] is True and lucas.space() == HERE


def test_when_garmin_does_not_answer_its_notice_is_believed(lucas, monkeypatch):
    from foulee.relais import garmin

    def down(*args, **kwargs):
        raise garmin.GarminError("Garmin ne répond pas.", 502)

    monkeypatch.setattr(garmin, "_call", down)
    lucas.push("deregistrations", "deregistrations", {"userId": USER})
    assert lucas.told()["relie"] is False and lucas.space() == HERE


def test_the_api_key_stays_unless_he_says_so(lucas):
    """Sa clé API lit aussi chez Garmin : délier la montre ne l'arrête pas, et la question le dit."""
    lucas.space(lambda conn: vault.set_key("GCDC_cle-inventee"))
    assert lucas.told()["cle"] is True
    assert lucas.app.delete(GARMIN).json()["cle"] is True
    lucas.group.link_garmin()
    assert lucas.app.delete(f"{GARMIN}?cle=1").json()["cle"] is False and lucas.space() == HERE


def test_a_closed_account_finds_what_garmin_sent_before_the_end(lucas):
    """Compte fermé, sept jours pour changer d'avis : ce qui attendait dans la file n'est pas perdu parce que Garmin dit « c'est fini »."""
    from foulee.relais import departs

    with store.session() as conn:
        departs.close(conn, conn.execute("SELECT * FROM comptes WHERE id = ?", (lucas.id,)).fetchone())
    lucas.push("dailies", "dailies", daily(15000))
    lucas.garmin.registered = False
    lucas.push("deregistrations", "deregistrations", {"userId": USER})
    garmin_recus.replay(lucas.id)
    assert lucas.space()["pas"] == 15000


def test_coros_says_what_it_left_and_erases_it_later(group):  # noqa: F811
    group.coros.nights[TODAY.isoformat()] = night()
    group.link()
    with espaces.using(group.id):
        sync.run(sources=["coros"])
    left = group.lucas.delete("/api/en-ligne/coros").json()
    assert left["relie"] is False and left["reste"] == {"seances": 0, "depuis": None, "jours": 1}
    assert group.lucas.get("/api/en-ligne/coros").json()["reste"]["jours"] == 1
    assert group.lucas.delete("/api/en-ligne/coros?effacer=1").json()["reste"] is None


def test_nothing_to_say_when_nothing_came(group):  # noqa: F811
    me = group.lucas.get("/api/en-ligne/moi").json()
    assert me["garmin"]["reste"] is None and me["garmin"]["cle"] is False
    assert "pas encore reliée" in next(c for c in group.lucas.get("/api/bootstrap").json()["connexions"] if c["cle"] == "garmin")["texte"]
    assert json.dumps(me)                                                     # et personne n'a encore d'espace à ouvrir
