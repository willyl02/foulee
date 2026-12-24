"""Le générateur de parcours : ce que Foulée lit dans la réponse du moteur (jamais le vrai : une réponse gardée, sur un
bout de carte inventé)."""
from __future__ import annotations

import json
import math
import urllib.parse

import pytest

from foulee.parcours import geo, moteur, voies
from foulee.parcours.moteur import Couts, Moteur, MoteurArrete, PasDeChemin, Trace, ground


def answer(points, rows) -> str:
    """Une réponse de BRouter : le tracé, et une ligne par bout de chemin aux mêmes caractéristiques."""
    head = ["Longitude", "Latitude", "Elevation", "Distance", "CostPerKm", "ElevCost", "TurnCost", "NodeCost",
            "InitialCost", "WayTags", "NodeTags", "Time", "Energy"]
    messages = [head] + [[str(round(points[i][1] * 1e6)), str(round(points[i][0] * 1e6)), "100", "10", "1000", "0", "0",
                          "0", "0", tags, "", "1", "1"] for i, tags in rows]
    return json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"track-length": "100", "messages": messages},
        "geometry": {"type": "LineString", "coordinates": [[lon, lat, alt] for lat, lon, alt in points]}}]})


LINE = [(49.0, 3.0, 100.0), (49.001, 3.0, 101.0), (49.002, 3.0, 102.0), (49.003, 3.0, 110.0), (49.004, 3.0, 120.0)]


@pytest.mark.parametrize(("tags", "letter"), [
    ("highway=track", "c"), ("highway=path", "s"), ("highway=path surface=compacted", "c"), ("highway=track tracktype=grade5", "s"), ("reversedirection=yes highway=track tracktype=grade1", "r"),
    ("highway=track tracktype=grade1 surface=gravel", "c"), ("highway=track surface=asphalt", "r"),
    ("highway=residential", "r"), ("highway=tertiary", "r"), ("highway=unclassified surface=ground", "c"),
    ("highway=primary", "g"), ("highway=secondary surface=asphalt", "g"), ("highway=service", "i"),
    ("highway=footway", "i"), ("highway=cycleway surface=compacted", "c"), ("", "i")])
def test_ground_of_a_way(tags, letter):
    assert ground(tags) == letter


def test_reads_the_ground_of_each_segment():
    trace = moteur.read_answer(answer(LINE, [(2, "highway=track"), (3, "highway=primary"), (4, "highway=residential")]))
    assert trace.sol == "ccgr"
    assert trace.points[0] == (49.0, 3.0, 100.0)
    m = trace.mesures()
    assert m["distance_m"] == pytest.approx(442, abs=3)
    assert m["chemin"] == pytest.approx(0.5, abs=0.01) and m["route"] == pytest.approx(0.5, abs=0.01)
    assert m["grand_axe"] == pytest.approx(0.25, abs=0.01) and m["inconnu"] == 0


def test_missing_altitude_is_not_a_cliff():
    # BRouter écrit -8192 quand sa carte n'a pas l'altitude
    points = [(a, b, -8192.0) for a, b, _ in LINE]
    trace = moteur.read_answer(answer(points, [(4, "highway=track")]))
    assert trace.points[0][2] is None
    assert trace.mesures()["dplus"] is None


def test_climb_ignores_noise():
    noisy = [100 + (2 if i % 2 else 0) for i in range(60)]
    assert geo.climb(noisy) == (0, 0)
    up, down = geo.climb([100, 110, 108, 125, 100])
    assert up == pytest.approx(25, abs=3) and down == pytest.approx(25, abs=3)


def test_dead_ends_are_cut():
    a, b, c, tip = (49.0, 3.0, 1.0), (49.001, 3.0, 1.0), (49.002, 3.0, 1.0), (49.001, 3.002, 1.0)
    trace = Trace([a, b, tip, b, c], "ccrr")
    clean = trace.sans_culs_de_sac()
    assert clean.points == [a, b, c] and clean.sol == "cr"
    # … sauf celle où le coureur a demandé à passer
    assert trace.sans_culs_de_sac(garder=[(49.0011, 3.0021)]).points == trace.points


def road(*metres: float) -> list[tuple]:
    """Des points le long d'une même rue, à tant de mètres de son début."""
    return [(49.0 + m / geo.M_LAT, 3.0, 100.0) for m in metres]


def turns(trace: Trace) -> int:
    """Les demi-tours d'un tracé."""
    caps = [geo.bearing(a, b) for a, b in zip(trace.points, trace.points[1:]) if geo.metres(a, b) > 0.5]
    return sum(abs((b - a + 180) % 360 - 180) > 170 for a, b in zip(caps, caps[1:]))


def test_a_zigzag_is_never_wanted():
    """Deux points de passage sur la même rue, le second un peu derrière le premier : la boucle avance, recule de quelques
    dizaines de mètres, puis repart. Même quand on accepte de repasser au même endroit, personne ne demande ça."""
    trace = Trace(road(0, 400, 404, 400, 342, 400, 700, 1500), "rrrrrrr", "BBBBBBB")
    clean = trace.sans_culs_de_sac(courts=500)
    assert turns(clean) == 0 and geo.length(clean.points) == pytest.approx(1500, abs=1)
    assert len(clean.sol) == len(clean.traits) == len(clean.points) - 1
    # les deux points tombent entre deux carrefours : aucun point du tracé ne se répète
    between = Trace(road(0, 210, 160, 400, 1500), "rrcr").sans_culs_de_sac(courts=500)
    assert turns(between) == 0 and geo.length(between.points) == pytest.approx(1500, abs=1) and len(between.sol) == len(between.points) - 1
    # un kilomètre refait trois fois n'est pas plus voulu
    assert geo.length(Trace(road(0, 1000, 2000, 1000, 2000, 3000), "rrrrr").sans_culs_de_sac(courts=500).points) == pytest.approx(3000, abs=1)


def test_a_real_there_and_back_stays_when_it_is_accepted():
    there = Trace(road(0, 1000, 2000, 1000, 0), "rrrr")
    assert there.sans_culs_de_sac(courts=500).points == there.points
    # … mais pas un crochet de 100 m au bout d'une rue, ni les points en double
    side = [(49.0 + 500 / geo.M_LAT, 3.0 + 100 / (geo.M_LAT * math.cos(math.radians(49))), 100.0)]
    hook = Trace(road(0, 0, 500) + side + road(500, 1000, 2000, 1000, 0), "r" * 8, "B" * 8)
    clean = hook.sans_culs_de_sac(courts=500)
    assert clean.points == road(0, 500, 1000, 2000, 1000, 0) and clean.traits == "B" * 5
    # sauf s'il mène à une fontaine où l'on a demandé à passer
    assert side[0] in hook.sans_culs_de_sac(garder=[side[0][:2]], courts=500).points


def test_a_crossing_left_behind_is_not_counted():
    """Le tracé raccourci ne va plus jusqu'au carrefour qui finissait ce bout de rue."""
    cross = voies.LETTERS[voies.CARREFOUR]
    clean = Trace(road(0, 400, 340, 900), "rrr", cross + "A" + "A").sans_culs_de_sac(courts=500)
    assert clean.mesures()["carrefours"] == 0


def test_the_way_out_of_home_does_not_count_twice():
    # une impasse au départ se refait forcément : elle ne compte pas comme un passage en double, jusqu'à 1 km
    home = [(49.0 + i * 0.001, 3.0, 1.0) for i in range(5)]                     # 445 m
    ring = [(49.004, 3.01, 1.0), (49.012, 3.01, 1.0), (49.012, 3.0, 1.0)]
    points = home + ring + home[::-1]
    trace = Trace(points, "c" * (len(points) - 1))
    assert trace.mesures()["double"] == pytest.approx(0, abs=1e-6)
    far = [(49.0 + i * 0.001, 3.0, 1.0) for i in range(20)]                     # 2,1 km : le deuxième compte
    points = far + [(49.019, 3.01, 1.0), (49.03, 3.01, 1.0), (49.03, 3.0, 1.0)] + far[::-1]
    assert Trace(points, "c" * (len(points) - 1)).mesures()["double"] > 0.1


def test_zone_membership():
    square = [(49.0, 3.0), (49.0, 3.1), (49.1, 3.1), (49.1, 3.0)]
    assert geo.inside((49.05, 3.05), square) and not geo.inside((49.05, 3.2), square)
    notch = [(49.0, 3.0), (49.0, 3.1), (49.05, 3.05), (49.1, 3.1), (49.1, 3.0)]
    assert not geo.inside((49.05, 3.08), notch)


def test_question_sent_to_the_engine(monkeypatch):
    seen = {}

    def fake(url, timeout):
        seen["url"] = url
        return answer(LINE, [(4, "highway=track")])

    monkeypatch.setattr(moteur, "fetch", fake)
    wall = [(49.0, 3.0), (49.0, 3.1), (49.1, 3.1)]
    Moteur("http://127.0.0.1:1").relier([(49.0, 3.0), (49.004, 3.0)], mur=wall, interdits=[wall], evites=[(49.05, 3.05)],
                                        couts=Couts(route=2.5))
    url = seen["url"]
    assert "lonlats=3.000000,49.000000|3.000000,49.004000" in url and "profile=foulee" in url
    # le contour de la zone, refermé : un mur ; le secteur interdit : une surface ; le chemin évité : un petit rond
    assert "polylines=3.000000,49.000000,3.100000,49.000000,3.100000,49.100000,3.000000,49.000000" in url
    assert "polygons=" in url and "nogos=3.050000,49.050000,15" in url and "profile:route_x=2.50" in url


def test_engine_down_and_no_way(monkeypatch):
    def down(url, timeout):
        raise OSError("refusé")

    monkeypatch.setattr(moteur, "fetch", down)
    with pytest.raises(MoteurArrete):
        Moteur("http://127.0.0.1:1").relier([(49.0, 3.0), (49.01, 3.0)])
    for text, why in (("from-position not mapped in existing datafile", "depart"),
                      ("to-position not mapped in existing datafile", "arrivee"),
                      ("target island detected for section 0", "chemin"),
                      ("no track found at pass=0", "chemin"), ("datafile E0_N45.rd5 not found", "carte")):
        monkeypatch.setattr(moteur, "fetch", lambda url, timeout, text=text: text)
        with pytest.raises(PasDeChemin) as caught:
            Moteur("http://127.0.0.1:1").relier([(49.0, 3.0), (49.01, 3.0)])
        assert caught.value.raison == why


def test_a_point_far_from_any_way(monkeypatch):
    # le moteur accroche un point perdu à des kilomètres, sans prévenir : Foulée le voit et le dit
    monkeypatch.setattr(moteur, "fetch", lambda url, timeout: answer(LINE, [(4, "highway=track")]))
    engine = Moteur("http://127.0.0.1:1")
    for points, why in (([(48.99, 3.0), (49.004, 3.0)], "depart"), ([(49.0, 3.0), (49.02, 3.0)], "arrivee")):
        with pytest.raises(PasDeChemin) as caught:
            engine.relier(points)
        assert caught.value.raison == why


def test_the_same_question_is_asked_once(monkeypatch):
    calls = []
    monkeypatch.setattr(moteur, "fetch", lambda url, timeout: calls.append(url) or answer(LINE, [(4, "highway=track")]))
    engine = Moteur("http://127.0.0.1:1")
    for _ in range(3):
        engine.relier([(49.0, 3.0), (49.004, 3.0)])
    assert len(calls) == 1


def test_swapped_costs_are_two_different_questions():
    """BRouter 1.7.10 reconnaît un réglage à la somme de ses noms et de ses valeurs (RoutingContext.getKeyValueChecksum) :
    « route 1, chemin 20 » et « route 20, chemin 1 » s'y confondent, et il ressert le réglage d'avant."""
    def java_hash(text: str) -> int:
        value = 0
        for letter in text:
            value = (31 * value + ord(letter)) & 0xFFFFFFFF
        return value - (1 << 32) if value >> 31 else value

    def seen_by_brouter(costs: Couts) -> int:
        query = urllib.parse.urlsplit(Moteur("http://moteur")._question(LINE[:2], None, (), (), costs)).query
        given = dict(part.removeprefix("profile:").split("=", 1) for part in query.split("&") if part.startswith("profile:"))
        return sum(java_hash(k) + java_hash(v) for k, v in given.items())

    assert "profile:uphillcost=60" in Moteur("http://moteur")._question(LINE[:2], None, (), (), Couts(montee=60))
    values = (1.0, 1.1, 2.0, 2.71, 6.0, 20.0)
    combos = [Couts(route=r, chemin=c, grand=g) for r in values for c in values for g in (1.5, 6.0)]
    assert len({seen_by_brouter(c) for c in combos}) == len(combos)
