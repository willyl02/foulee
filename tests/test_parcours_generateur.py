"""Le générateur de parcours : six boucles, dans la zone, à la bonne distance, vraiment différentes."""
from __future__ import annotations

import random
import statistics
import time

import pytest

from foulee.parcours import geo
from foulee.parcours.generateur import Demande, DemandeImpossible, chercher, commun
from foulee.parcours.moteur import MoteurArrete, PasDeChemin
from faux_moteur import CENTRE, ZONE, FauxMoteur, spot


def ask(engine=None, seed=1, deja=(), frais=None, **wanted):
    demand = Demande(**{"depart": CENTRE, "zone": ZONE, "distance_m": 10_000, **wanted})
    return chercher(demand, engine or FauxMoteur(), rng=random.Random(seed), deja=deja, frais=frais)


@pytest.fixture(scope="module")
def usual():
    return ask()


def test_six_loops_in_the_zone_at_the_right_distance_and_different(usual):
    res = usual
    assert len(res.propositions) == 6 and res.constat is None
    for p in res.propositions:
        assert abs(p.mesures["distance_m"] / 10_000 - 1) <= 0.05
        assert all(geo.inside(x, ZONE) for x in p.trace.points)
        assert p.trace.points[0] == p.trace.points[-1]
        assert geo.metres(p.trace.points[0], CENTRE) < 250
        assert p.mesures["double"] <= 0.15 and p.mesures["grand_axe"] < 0.1
    pairs = [(a, b) for i, a in enumerate(res.propositions) for b in res.propositions[:i]]
    assert max(commun(a.trace, b.trace, [CENTRE]) for a, b in pairs) < 0.5


def test_again_never_shows_the_same(usual):
    first = usual
    second = ask(seed=2, deja=[p.trace for p in first.propositions])
    assert second.propositions
    for p in second.propositions:
        assert all(commun(p.trace, old.trace, [CENTRE]) < 0.7 for old in first.propositions)


def test_a_hollow_zone_stays_a_wall():
    # une zone en U : le raccourci entre ses deux bras est dehors
    hollow = [spot(1.5, 1.5), spot(18.5, 1.5), spot(18.5, 18.5), spot(13.5, 18.5), spot(13.5, 7.5), spot(6.5, 7.5),
              spot(6.5, 18.5), spot(1.5, 18.5)]
    res = ask(zone=hollow, depart=spot(10, 4), distance_m=8000)
    assert res.propositions
    assert all(geo.inside(x, hollow) for p in res.propositions for x in p.trace.points)


def test_share_of_trails_follows_the_request():
    low, high = ask(part_chemin=0.1), ask(part_chemin=0.8)
    share = lambda res: statistics.mean(p.mesures["chemin"] for p in res.propositions)  # noqa: E731
    assert share(high) - share(low) > 0.3


def test_climb_follows_the_request():
    flat, hilly = ask(cran_dplus=1), ask(cran_dplus=5)
    up = lambda res: statistics.mean(p.mesures["dplus"] for p in res.propositions)  # noqa: E731
    assert up(hilly) > up(flat) * 1.3


def test_fresh_paths_first(usual):
    class Frais:  # l'ouest a déjà été couru
        def part(self, trace):
            return sum(p[1] > CENTRE[1] for p in trace.points) / len(trace.points)

    fresh = ask(frais=Frais())
    east = lambda res: statistics.mean(Frais().part(p.trace) for p in res.propositions)  # noqa: E731
    assert east(fresh) > east(usual)
    assert all(p.fraicheur is not None for p in fresh.propositions)


def test_avoided_way_and_forbidden_area():
    avoid = [spot(10, 11.5)]
    area = [spot(12.2, 8.2), spot(14.8, 8.2), spot(14.8, 11.8), spot(12.2, 11.8)]
    res = ask(evites=avoid, interdits=[area])
    assert res.propositions
    for p in res.propositions:
        assert not any(geo.inside(x, area) for x in p.trace.points)
        assert min(geo.metres(x, avoid[0]) for x in geo.resample(p.trace.points, 10)) > 14


def test_through_a_place_and_towards_the_north():
    place = spot(14, 6)
    res = ask(passages=[place])
    assert res.propositions
    assert all(min(geo.metres(x, place) for x in p.trace.points) < 250 for p in res.propositions)
    north = ask(direction=0, distance_m=7000)
    mean = statistics.mean(x[0] for p in north.propositions for x in p.trace.points)
    assert mean > CENTRE[0]


def test_from_a_to_b():
    a, b = spot(4, 4), spot(15, 15)
    res = ask(depart=a, arrivee=b, distance_m=9000)
    assert res.propositions
    for p in res.propositions:
        assert geo.metres(p.trace.points[0], a) < 250 and geo.metres(p.trace.points[-1], b) < 250
        assert abs(p.mesures["distance_m"] / 9000 - 1) <= 0.05
    short = ask(depart=a, arrivee=b, distance_m=3000)      # plus court que le plus court chemin
    assert short.constat["quoi"] == "distance" and short.constat["valeur"] > 5000


@pytest.mark.parametrize("wanted", [{"depart": spot(0.2, 0.2)}, {"arrivee": spot(20, 20)}, {"passages": [spot(20, 20)]},
                                    {"distance_m": 200}, {"distance_m": 200_000}, {"zone": ZONE[:2]},
                                    {"evites": [CENTRE]}, {"interdits": [ZONE]}])
def test_impossible_requests_are_explained(wanted):
    with pytest.raises(DemandeImpossible) as caught:
        ask(**wanted)
    assert len(str(caught.value)) > 20


def test_zone_too_small_says_the_longest_and_quickly():
    small = [spot(8.5, 8.5), spot(12.5, 8.5), spot(12.5, 12.5), spot(8.5, 12.5)]
    began = time.monotonic()
    res = ask(zone=small, distance_m=25_000)
    assert time.monotonic() - began < 5
    assert not res.propositions and res.constat["quoi"] == "distance"
    assert 1500 < res.constat["valeur"] < 12_000 and "25 km" in res.constat["texte"]


def test_no_trail_around_says_the_best():
    res = ask(engine=FauxMoteur(chemins=False), part_chemin=0.8)
    assert res.propositions
    assert res.constat["quoi"] == "chemin" and res.constat["valeur"] == 0 and "80" in res.constat["texte"]


def test_engine_down_and_start_far_from_a_way():
    with pytest.raises(MoteurArrete):
        ask(engine=FauxMoteur(arrete=True))
    wide = [spot(-9, -9), spot(30, -9), spot(30, 30), spot(-9, 30)]
    with pytest.raises(PasDeChemin) as caught:
        ask(zone=wide, depart=spot(-5, -5))
    assert caught.value.raison == "depart"


def test_a_zone_almost_all_forbidden_does_not_hang():
    """Il ne reste qu'un mouchoir de poche autour du départ : le dire, au lieu d'y chercher des points sans fin."""
    low, high = 9.9, 10.1
    walls = [[spot(1, 1), spot(19, 1), spot(19, low), spot(1, low)], [spot(1, high), spot(19, high), spot(19, 19), spot(1, 19)],
             [spot(1, low), spot(low, low), spot(low, high), spot(1, high)], [spot(high, low), spot(19, low), spot(19, high), spot(high, high)]]
    began = time.monotonic()
    demand = Demande(depart=CENTRE, zone=ZONE, distance_m=10_000, interdits=walls)
    res = chercher(demand, FauxMoteur(), rng=random.Random(1), limite_s=1)
    assert time.monotonic() - began < 5
    assert res.propositions == [] and "agrandis" in res.constat["texte"]


def test_progress_and_time_limit():
    seen = []
    demand = Demande(depart=CENTRE, zone=ZONE, distance_m=10_000)
    chercher(demand, FauxMoteur(), rng=random.Random(1), suivi=seen.append)
    assert seen == sorted(seen) and seen[-1] == 1
    began = time.monotonic()
    chercher(demand, FauxMoteur(), rng=random.Random(1), limite_s=0.3)
    assert time.monotonic() - began < 2
