"""« Parcours » : des tracés fluides. Croiser des boucles entre elles (parcours/croisement.py), compter les virages, ôter les
tours sur soi-même ; et ce que le profil du moteur doit savoir d'une allée ou d'une grand-rue."""
from __future__ import annotations

import math
import random
from pathlib import Path

import pytest

from faux_moteur import FauxMoteur, spot

from foulee.parcours import geo, tracer, voies
from foulee.parcours.croisement import Croisement
from foulee.parcours.moteur import Couts, Moteur, Trace

K = 100 / geo.M_LAT                                  # 100 m vers le nord…
KX = K / math.cos(math.radians(49))                  # … et vers l'est


def at(x: float, y: float) -> tuple[float, float, float]:
    """Le point à x × 100 m à l'est et y × 100 m au nord du départ."""
    return 49.0 + y * K, 3.0 + x * KX, 100.0


def walk(*corners, sol: str = "r") -> Trace:
    """Un tracé de coin en coin, avec un point tous les 100 m comme en donne la carte."""
    points = [at(*corners[0])]
    for (a, b), (c, d) in zip(corners, corners[1:]):
        steps = round(max(abs(c - a), abs(d - b)))
        points += [at(a + (c - a) * k / steps, b + (d - b) * k / steps) for k in range(1, steps + 1)]
    return Trace(points, sol * (len(points) - 1), "A" * (len(points) - 1))


def easy(share: float, twice: float, corners: float) -> float:
    return share + twice + 0.1 * corners


# ------------------------------------------------------------------ les virages
def test_a_corner_counts_and_a_winding_road_does_not():
    square = walk((0, 0), (0, 8), (8, 8), (8, 0), (0, 0))
    assert geo.corners(square.points) == 3 and sum(geo.bends(square.points)) == 3
    bend = [at(10 * math.cos(math.pi * k / 40), 10 * math.sin(math.pi * k / 40)) for k in range(41)]      # un demi-tour de 1 km de rayon
    assert geo.corners(bend) == 0 and sum(geo.bends(bend)) == 0
    # une chicane de 20 m dans le relevé de la carte n'est pas un virage, un escalier de rues si
    jog = [at(0, 0), at(0, 5), at(0.1, 5.05), at(0.1, 10)]
    stairs = walk((0, 0), (0, 2), (2, 2), (2, 4), (4, 4), (4, 6))
    assert geo.corners(jog) == 0 and geo.corners(stairs.points) == 4
    assert stairs.mesures()["virages"] == 4
    assert geo.corners(jog[:1]) == 0 and geo.bends(jog[:2]) == [0, 0]


def test_a_figure_eight_crosses_itself_once():
    eight = walk((0, 0), (0, 5), (5, 5), (5, 0), (0, 0), (0, -5), (-5, -5), (-5, 0), (0, 0), (3, -3))
    assert eight.mesures()["croisements"] == 2                                 # deux fois de retour au départ avant de finir ailleurs
    assert walk((0, 0), (0, 5), (5, 5), (5, 2), (-3, 2)).mesures()["croisements"] == 1
    assert walk((0, 0), (0, 5), (5, 5), (5, 0), (0, 0)).mesures()["croisements"] == 0
    # refaire le même bout de rue n'est pas se recouper : c'est un passage en double, déjà compté
    assert walk((0, 0), (0, 9), (5, 9), (5, 4), (0, 4), (0, 0)).mesures()["croisements"] == 0


def test_a_tour_around_the_block_is_cut_but_not_a_there_and_back():
    # la grand-rue ; au milieu, un tour de pâté de maisons qui revient au même carrefour
    hook = walk((0, 0), (0, 5), (2, 5), (2, 7), (0, 7), (0, 5), (-3, 5))
    clean = hook.sans_crochets(1000)
    assert clean.points == [at(0, y) for y in range(6)] + [at(-1, 5), at(-2, 5), at(-3, 5)]
    assert len(clean.sol) == len(clean.traits) == len(clean.points) - 1
    assert hook.sans_crochets(500).points == hook.points                     # 800 m de tour : gardé si l'on n'ôte que les plus courts
    assert hook.sans_crochets(1000, garder=[at(2, 6)[:2]]).points == hook.points       # il a demandé à y passer
    # un aller-retour accepté n'est pas un tour ; et le tour entier, du départ au départ, c'est la boucle elle-même
    there = walk((0, 0), (0, 4), (0, 0))
    assert there.sans_crochets(1000).points == there.points
    loop = walk((0, 0), (0, 2), (2, 2), (2, 0), (0, 0))
    assert loop.sans_crochets(1000).points == loop.points


def test_a_leg_stops_short_of_its_point():
    leg = walk((0, 0), (0, 10))
    short = leg.sans_la_fin(350)
    assert short.points == leg.points[:7] and len(short.sol) == len(short.traits) == 6
    assert len(leg.sans_la_fin(5000).points) == 2                             # il reste toujours un segment


# ------------------------------------------------------------------ croiser
# deux boucles de 4 km, de part et d'autre d'une même rue : leurs moitiés font le grand tour, 6 km
WEST, EAST = [(0, 0), (-10, 0), (-10, 10), (0, 10), (0, 0)], [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]


def test_two_loops_that_meet_give_others():
    cross = Croisement(boucle=True)
    cross.ajouter(walk(*WEST))
    cross.ajouter(walk(*EAST))
    found = cross.tirer(random.Random(1), 6000, 0.05, 10, easy)
    assert found
    for t in found:
        assert abs(geo.length(t.points) / 6000 - 1) <= 0.05 and t.points[0] == t.points[-1] == at(0, 0)
        assert len(t.sol) == len(t.traits) == len(t.points) - 1
        assert max(geo.metres(a, b) for a, b in zip(t.points, t.points[1:])) < 101        # aucun trou
    keys = [frozenset(t.segments) for t in found]
    assert len(set(keys)) == len(keys)                                        # jamais deux fois la même
    assert cross.tirer(random.Random(1), 12_000, 0.05, 10, easy) == []        # rien de cette longueur


def test_a_crossing_never_turns_back_nor_runs_twice():
    a, b = walk((0, 0), (0, 10), (8, 10), (8, 0), (0, 0)), walk((0, 0), (8, 0), (8, 10), (0, 10), (0, 0), sol="c")
    cross = Croisement(boucle=True)
    for t in (a, b):
        cross.ajouter(t)
    assert cross.tirer(random.Random(3), 3600, 0.5, 20, easy) == []           # la même boucle, dans un sens et dans l'autre
    cross.ajouter(walk((0, 0), (0, 10), (-6, 10), (-6, 0), (0, 0)))
    for t in cross.tirer(random.Random(3), 3600, 0.5, 20, easy):
        assert t.mesures()["demi_tours"] == 0


def test_the_best_crossings_come_first():
    """Le grand tour existe par la route et par un chemin : la note demandée choisit."""
    cross = Croisement(boucle=True)
    for t in (walk(*WEST), walk(*EAST), walk((0, 0), (11, 0), (11, 10), (0, 10), (0, 0), sol="c")):
        cross.ajouter(t)
    for wish in (0.0, 1.0):
        found = cross.tirer(random.Random(2), 6100, 0.05, 30, lambda share, twice, corners, wish=wish: abs(share - wish))
        shares = [t.mesures()["chemin"] for t in found]
        assert len(set(shares)) > 1 and shares == sorted(shares, key=lambda x, wish=wish: abs(x - wish))
        cross.seen.clear()                                                    # la même question, posée autrement


def test_from_a_to_b_a_piece_only_runs_one_way():
    a, b = walk((0, 0), (0, 10), (10, 10)), walk((0, 0), (10, 0), (10, 5), (0, 5), (-5, 5), (-5, 10), (0, 10), (10, 10))
    cross = Croisement(boucle=False)
    cross.ajouter(a)
    cross.ajouter(b)
    for t in cross.tirer(random.Random(1), 3000, 0.9, 20, easy):
        assert t.points[0] == at(0, 0) and t.points[-1] == at(10, 10)


def test_with_a_time_asked_for_the_length_is_the_effort():
    """En mode « Temps », une boucle vallonnée « mesure » plus que ses kilomètres : ses morceaux aussi."""
    cross = Croisement(boucle=True)
    cross.ajouter(walk(*WEST), 4800)
    cross.ajouter(walk(*EAST), 4800)
    assert cross.tirer(random.Random(1), 7200, 0.02, 10, easy) and not cross.tirer(random.Random(1), 6000, 0.02, 10, easy)


# ------------------------------------------------------------------ à la main
def test_pulled_onto_another_road_the_route_follows_it():
    """Tiré vers une autre route, le tracé y allait et en revenait par le même bout. Il continue, sauf si rien d'autre ne passe."""
    def shared(engine):
        up, down = tracer.legs([{"de": list(spot(6, 4)), "vers": list(spot(6, 8))}, {"de": list(spot(6, 8)), "vers": list(spot(6, 4))}], engine)
        sides = [{frozenset((tuple(a[:2]), tuple(b[:2]))) for a, b in zip(x["points"], x["points"][1:])} for x in (up, down)]
        return len(sides[0] & sides[1]), len(sides[0])

    assert shared(FauxMoteur())[0] == 0

    class OneWay(FauxMoteur):  # une seule rue, au milieu des champs
        def _free(self, a, b, *walls):
            return a[0] == b[0] == 6 and super()._free(a, b, *walls)

    twice, size = shared(OneWay())
    assert twice == size > 3


# ------------------------------------------------------------------ ce que le moteur sait des allées et des bourgs
@pytest.mark.parametrize(("tags", "letter"), [
    ("highway=footway", "i"), ("highway=footway lit=no", "i"), ("highway=footway lit=yes", "r"), ("highway=footway footway=sidewalk", "r"),
    ("highway=footway footway=crossing", "r"), ("highway=footway surface=ground", "c"), ("highway=footway lit=yes surface=gravel", "c"),
    ("highway=cycleway", "r"), ("highway=pedestrian", "r"), ("highway=steps", "i")])
def test_an_alley_is_not_a_street(tags, letter):
    assert voies.ground(tags) == letter


def test_the_main_road_outside_villages_is_told_apart():
    lit, dark = voies.LETTERS[voies.ECLAIRE], voies.LETTERS[0]
    trace = Trace([at(0, y) for y in range(5)], "gggr", lit + lit + dark + dark)
    m = trace.mesures()
    assert m["grand_axe"] == pytest.approx(.75, abs=.01) and m["axe_dehors"] == pytest.approx(.25, abs=.01)
    assert "axe_dehors" not in Trace(trace.points, trace.sol).mesures()       # sans ses traits, on n'en sait rien


def test_the_engine_is_told_the_price_of_a_corner():
    asked = Moteur("http://moteur")._question([at(0, 0), at(0, 5)], None, (), (), Couts(bourg=1.6, virage=100))
    assert "profile:bourg_x=1.60" in asked and "profile:virage_x=100" in asked
    profile = (Path(voies.__file__).parent / "foulee.brf").read_text(encoding="utf-8")
    assert "assign turncost virage_x" in profile
    # les mêmes règles que voies.ground et que « axe_dehors »
    assert "assign doute      and highway=footway and surface= not eclaire" in profile and "else if doute then max route_x chemin_x" in profile
    assert "assign bourg      and grand eclaire" in profile and "if bourg then bourg_x" in profile
