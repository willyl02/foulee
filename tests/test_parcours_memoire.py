"""Le générateur de parcours : ce que l'espace du membre garde (chemins déjà courus, zones, parcours)."""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

import pytest

from foulee import db, fitfile
from foulee.parcours import fraicheur, geo, mes_parcours, zones
from foulee.parcours.moteur import ParcoursError, Trace

TODAY = date(2026, 12, 24)
HOME = (49.0, 3.0)


def line(start, east_m, north_m=0.0, steps=40):
    import math
    d_lat, d_lon = north_m / geo.M_LAT, east_m / (geo.M_LAT * math.cos(math.radians(start[0])))
    return [(start[0] + d_lat * i / steps, start[1] + d_lon * i / steps) for i in range(steps + 1)]


def run(conn, ident, day, points, sport="course", speed=3.0):
    conn.execute("INSERT INTO activities(id, date, start_local, sport, name, distance_m, duration_s, moving_s, start_lat, "
                 "start_lon, has_streams, source, source_id) VALUES (?,?,?,?,?,?,?,?,?,?,1,'garmin',?)",
                 (ident, day.isoformat(), f"{day} 09:00:00", sport, "Footing", geo.length(points),
                  geo.length(points) / speed, geo.length(points) / speed, points[0][0], points[0][1], ident))
    conn.execute("INSERT INTO streams(activity_id, payload) VALUES (?, ?)", (ident, fitfile.pack_streams(
        {"t": list(range(len(points))), "lat": [p[0] for p in points], "lon": [p[1] for p in points]})))


@pytest.fixture()
def conn(isolated):
    with db.session() as c:
        yield c


def trace(points):
    return Trace([(a, b, 100.0) for a, b in points], "c" * (len(points) - 1))


def test_what_was_run_lately_is_not_fresh(conn):
    known, old, new = line(HOME, 3000), line(HOME, 0, 3000), line((49.01, 3.02), 2000)
    run(conn, "a", TODAY - timedelta(days=1), known)
    run(conn, "b", TODAY - timedelta(days=120), old)
    run(conn, "c", TODAY - timedelta(days=2), new, sport="velo")          # à vélo : ce n'est pas l'avoir couru
    assert fraicheur.update(conn, TODAY) == 2
    carte = fraicheur.Carte(conn, TODAY)
    assert carte.part(trace(known)) == 0
    assert carte.part(trace([(a + 8 / geo.M_LAT, b) for a, b in known])) == 0     # le GPS se trompe de quelques mètres
    assert carte.part(trace(old)) > 0.95 and carte.part(trace(new)) == 1
    half = trace(line(HOME, 6000))
    assert carte.part(half) == pytest.approx(0.5, abs=0.03)


def test_each_run_is_read_once(conn):
    run(conn, "a", TODAY - timedelta(days=1), line(HOME, 3000))
    assert fraicheur.update(conn, TODAY) == 1
    assert fraicheur.update(conn, TODAY) == 0
    run(conn, "vieux", TODAY - timedelta(days=500), line(HOME, 0, 3000))   # plus d'un an : ne sert à rien
    assert fraicheur.update(conn, TODAY) == 0


def test_habitual_zone_holds_the_usual_places(conn):
    usual, once = line(HOME, 3000, 2000), line(HOME, -7000, 0)
    for k in range(3):
        run(conn, f"u{k}", TODAY - timedelta(days=10 + k), usual)
    run(conn, "une-fois", TODAY - timedelta(days=5), once)
    fraicheur.update(conn, TODAY)
    zone = zones.habitual(conn, TODAY)
    assert geo.metres(zone["depart"], HOME) < 300
    assert all(geo.inside(p, zone["contour"]) for p in usual)
    assert not geo.inside(once[-1], zone["contour"])
    assert 3 <= len(zone["contour"]) <= 12 and not geo.self_crossing(zone["contour"])


def test_no_trace_no_zone_but_the_usual_start(conn):
    assert zones.habitual(conn, TODAY) is None
    conn.execute("INSERT INTO activities(id, date, start_local, sport, name, start_lat, start_lon, source, source_id) "
                 "VALUES ('x', ?, ?, 'course', 'Footing', 49.0, 3.0, 'garmin', 'x')", (TODAY.isoformat(), f"{TODAY} 09:00:00"))
    zone = zones.habitual(conn, TODAY)
    assert zone["contour"] is None and geo.metres(zone["depart"], HOME) < 200


SQUARE = [[49.0, 3.0], [49.0, 3.1], [49.05, 3.1], [49.05, 3.0]]


def test_zones_are_kept_and_checked(conn):
    zone = zones.save(conn, {"nom": "  Maison ", "contour": SQUARE, "depart": [49.02, 3.05]})
    assert zone["nom"] == "Maison" and zones.liste(conn) == [zone]
    again = zones.save(conn, {**zone, "nom": "Chez moi", "interdits": [[[49.01, 3.01], [49.01, 3.02], [49.02, 3.02]]]})
    assert again["id"] == zone["id"] and len(zones.liste(conn)) == 1 and len(again["interdits"]) == 1
    zones.delete(conn, zone["id"])
    assert zones.liste(conn) == []


@pytest.mark.parametrize("wrong", [
    {"contour": SQUARE[:2]}, {"contour": [SQUARE[0], SQUARE[2], SQUARE[1], SQUARE[3]]},     # deux coins ; il se croise
    {"contour": [[49.0, 3.0], [49.0, 4.2], [49.9, 4.2]]},                                   # 90 km de large
    {"contour": [[49.0, 3.0], [49.0, 3.001], [49.001, 3.001]]},                             # un pâté de maisons
    {"contour": [["a", 3.0], [49.0, 3.1], [49.05, 3.1]]}, {"contour": [[491, 3.0], [49.0, 3.1], [49.05, 3.1]]},
    {"contour": SQUARE, "depart": [48.0, 3.0]}, {"contour": None}])
def test_a_badly_drawn_zone_is_refused_and_explained(conn, wrong):
    with pytest.raises(ParcoursError) as caught:
        zones.save(conn, {"nom": "Z", **wrong})
    assert len(str(caught.value)) > 20


def test_avoided_places(conn):
    place = zones.avoid(conn, 49.01, 3.02)
    assert [(e["lat"], e["lon"]) for e in zones.avoided(conn)] == [(49.01, 3.02)]
    zones.avoid(conn, 49.01, 3.02)                                                           # deux fois : une seule
    assert len(zones.avoided(conn)) == 1
    zones.allow(conn, place["id"])
    assert zones.avoided(conn) == []


POINTS = [[49.0, 3.0, 100.0], [49.01, 3.0, 120.0], [49.01, 3.01, 110.0], [49.0, 3.0, 100.0]]


def test_keeping_a_route(conn):
    kept = mes_parcours.save(conn, {"nom": "Tour du bois <3", "points": POINTS, "sol": "cri", "favori": True, "note": "Boue"})
    # la distance et le D+ se recalculent ici : ceux qu'envoie la page ne sont pas crus sur parole
    assert kept["mesures"]["distance_m"] == pytest.approx(geo.length(POINTS)) and kept["mesures"]["dplus"] == 20
    assert "points" not in mes_parcours.liste(conn)[0] and len(mes_parcours.liste(conn)[0]["forme"]) == 4 and mes_parcours.get(conn, kept["id"])["points"] == POINTS
    renamed = mes_parcours.save(conn, {"id": kept["id"], "nom": " Le\u00a0bois\n", "favori": False})      # la montre l'affichera
    assert renamed["nom"] == "Le bois" and renamed["note"] == "Boue" and not renamed["favori"] and renamed["points"] == POINTS
    mes_parcours.delete(conn, kept["id"])
    with pytest.raises(ParcoursError):
        mes_parcours.get(conn, kept["id"])


@pytest.mark.parametrize("wrong", [{"nom": ""}, {"points": POINTS[:1]}, {"sol": "cr"}, {"sol": "crx"},
                                   {"points": [[91, 0, 0], [92, 0, 0], [93, 0, 0], [94, 0, 0]]}, {"points": "non"}])
def test_an_unreadable_route_is_refused(conn, wrong):
    with pytest.raises(ParcoursError):
        mes_parcours.save(conn, {"nom": "X", "points": POINTS, "sol": "cri", **wrong})


def test_gpx_reads_back():
    from xml.etree import ElementTree

    text = mes_parcours.gpx(Trace([tuple(p) for p in POINTS], "cri"), "Tour <du> bois & plaine")
    root = ElementTree.fromstring(text)
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    points = root.findall(".//g:trkpt", ns)
    assert [(float(p.get("lat")), float(p.get("lon")), float(p.find("g:ele", ns).text)) for p in points] == [tuple(p) for p in POINTS]
    assert root.find(".//g:trk/g:name", ns).text == "Tour <du> bois & plaine"
    assert mes_parcours.file_name("Tour <du> bois/é", "gpx") == "Tour du bois é.gpx"


def test_an_older_space_is_upgraded_alone(isolated):
    from foulee import config

    with db.session():
        pass
    raw = sqlite3.connect(config.db_path())
    for table in ("parcours_zones", "parcours", "parcours_evites", "parcours_cases", "parcours_cases_vues"):
        raw.execute(f"DROP TABLE {table}")
    raw.execute("UPDATE meta SET value = '6' WHERE key = 'schema_version'")
    raw.commit()
    raw.close()
    with db.session(readonly=True) as c:                       # la page s'ouvre en lecture seule la première fois
        assert mes_parcours.liste(c) == [] and zones.liste(c) == []


def test_zone_drawing_is_simple_even_after_many_runs(conn):
    import random
    rng = random.Random(3)
    for k in range(30):
        run(conn, f"r{k}", TODAY - timedelta(days=k + 1),
            line(HOME, rng.uniform(-4000, 4000), rng.uniform(-4000, 4000)))
    fraicheur.update(conn, TODAY)
    zone = zones.habitual(conn, TODAY)
    assert zone["contour"] and len(zone["contour"]) <= 12 and geo.inside(HOME, zone["contour"])
    assert re.fullmatch(r"[^\d]+", zone["nom"])


def test_a_base_of_before_gets_the_new_columns(tmp_path):
    """Un parcours gardé avant la version 8 n'a ni traits ni infos : il s'ouvre, et les nouveaux les ont."""
    old = sqlite3.connect(tmp_path / "vieille.db")
    old.row_factory = sqlite3.Row
    db.init(old)
    old.execute("DROP TABLE parcours")
    old.execute("CREATE TABLE parcours (id TEXT PRIMARY KEY, nom TEXT NOT NULL, note TEXT, favori INTEGER NOT NULL DEFAULT 0, points TEXT "
                "NOT NULL, sol TEXT NOT NULL, mesures TEXT NOT NULL, date_prevue TEXT, seance TEXT, envoi TEXT, cree_le TEXT NOT NULL, "
                "modifie_le TEXT NOT NULL)")
    old.execute("INSERT INTO parcours VALUES ('p1', 'Avant', '', 0, '[[49.0, 3.0, 100], [49.01, 3.0, 110]]', 'c', '{\"distance_m\": 1112}', "
                "NULL, NULL, NULL, '2026-12-20', '2026-12-20')")
    old.execute("UPDATE meta SET value = '7' WHERE key = 'schema_version'")
    db.init(old)
    item = mes_parcours.get(old, "p1")
    assert item["traits"] == "" and item["infos"] == {} and item["nom"] == "Avant"
    assert mes_parcours.save(old, {"id": "p1", "note": "toujours là"})["note"] == "toujours là"
    old.close()
