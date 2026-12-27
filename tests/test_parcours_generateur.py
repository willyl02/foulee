"""Le générateur de parcours : six boucles, dans la zone, à la bonne distance, vraiment différentes."""
from __future__ import annotations

import random
import statistics
import time

import pytest

from foulee.parcours import geo, moteur
from foulee.parcours.demande import Demande, DemandeImpossible
from foulee.parcours.generateur import chercher, commun
from foulee.parcours.jugement import Proposition, fideles, score, verdict
from foulee.parcours.moteur import MoteurArrete, PasDeChemin
from faux_moteur import CENTRE, ZONE, Bourg, FauxMoteur, spot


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


def loop(km, share, climb, fresh=None, main=0.0, double=0.0, turns=0):
    return Proposition(None, {"distance_m": km * 1000, "chemin": share, "dplus": climb, "grand_axe": main, "double": double,
                              "demi_tours": turns, "inconnu": 0.0}, fresh)


def ranked(found, **wanted):
    demand = Demande(depart=CENTRE, zone=ZONE, distance_m=8500, **wanted)
    score(found, demand)
    return sorted(fideles(found, demand), key=lambda p: p.note)


def test_the_request_comes_before_everything_else():
    """Vu en vrai : « route, 0 % de chemin, plutôt plat » montrait 52, 55 et 51 % de chemin avec 190 à
    232 m de D+, et en dernier la seule boucle qui s'en approchait : elle était moins fraîche, et « trop plate »."""
    found = [loop(8.2, .52, 190, .56), loop(8.6, .55, 209, .59), loop(8.3, .51, 232, .51), loop(8.7, .26, 100, .12)]
    assert [p.mesures["dplus"] for p in ranked(found, part_chemin=0.0, cran_dplus=2)] == [100]
    # tout le reste égal, la fraîcheur départage toujours
    fresh = ranked([loop(8.5, .5, 100, .2), loop(8.5, .5, 100, .9)])
    assert [p.fraicheur for p in fresh] == [.9, .2]


def test_flatter_is_never_worse_when_asked_for_flat():
    slopes = [40, 80, 120, 160, 200, 300]
    for cran in (1, 2):
        assert ranked([loop(8.5, .5, up) for up in slopes], cran_dplus=cran)[0].mesures["dplus"] in (40, 80)[:cran]
    for cran in (4, 5):
        assert ranked([loop(8.5, .5, up) for up in slopes], cran_dplus=cran)[0].mesures["dplus"] >= 200
    flat = [p.mesures["dplus"] for p in ranked([loop(8.5, .5, up) for up in slopes], cran_dplus=2)]
    assert 300 not in flat and 200 not in flat                        # trop loin de « plutôt plat » : pas montrées
    assert len(ranked([loop(8.5, .5, up) for up in slopes], cran_dplus=3)) == 6        # peu importe : toutes


def test_accepted_doubles_are_not_wished_for():
    """Passages en double acceptés, une boucle pouvait faire demi-tour en pleine rue, reculer de quelques dizaines de mètres et
    repartir. Accepter de repasser quelque part, ce n'est pas demander des demi-tours."""
    fewer = ranked([loop(8.5, .0, 60, double=.3, turns=2), loop(8.5, .0, 60, double=.3), loop(8.5, .0, 60, double=.3, turns=1)],
                   part_chemin=0.0, accepter_doubles=True)
    assert [p.mesures["demi_tours"] for p in fewer] == [0, 1, 2]
    for engine, seed in ((FauxMoteur(), 1), (Bourg(), 2)):
        found = chercher(Demande(depart=CENTRE, zone=ZONE, distance_m=8000, part_chemin=0.05, accepter_doubles=True, eviter_grands_axes=False),
                         engine, rng=random.Random(seed)).propositions
        assert len(found) == 6
        for p in found:
            points = p.trace.points
            tips = [back for k in range(1, len(points) - 1) if (back := moteur._way_back(points, k, set()))]
            assert all(t.size >= moteur.SPUR_M and not t.zigzag for t in tips)
            assert abs(p.trace.mesures()["distance_m"] / 8000 - 1) <= .05


def test_main_roads_are_left_out_when_there_is_a_choice():
    found = [loop(8.5, .0, 60, main=.4), loop(8.5, .1, 60, main=.02), loop(8.5, .12, 60, main=.08)]
    assert max(p.mesures["grand_axe"] for p in ranked(found, part_chemin=0.0)) < .1
    assert len(ranked(found, part_chemin=0.1, eviter_grands_axes=False)) == 3
    assert len(ranked([loop(8.5, 0, 60, main=.4)], part_chemin=0.0)) == 1        # la seule : on la montre


def test_the_main_street_of_a_village_is_not_a_main_road():
    """« Éviter les grands axes » faisait sortir de la grand-rue pour se faufiler par les rues d'à côté."""
    street, outside = loop(8.5, .0, 60, main=.3), loop(8.5, .0, 60, main=.3)
    street.mesures["axe_dehors"], outside.mesures["axe_dehors"] = .02, .28
    assert ranked([outside, street], part_chemin=0.0) == [street]


def test_no_trail_means_no_trail():
    """Vu en vrai : curseur à 0 %, et des boucles avec 12 à 17 % de sentier. Au milieu du curseur, on n'est pas à dix points près."""
    found = [loop(8.5, .0, 60), loop(8.5, .03, 60), loop(8.5, .08, 60), loop(8.5, .14, 60)]
    assert [p.mesures["chemin"] for p in ranked(found, part_chemin=0.0)] == [.0, .03]
    assert len(ranked([loop(8.5, x, 60) for x in (.4, .45, .5, .58)], part_chemin=0.5)) == 4
    # la zone n'a rien sans chemin : les moins mauvaises, et la phrase le dit
    assert [p.mesures["chemin"] for p in ranked([loop(8.5, x, 60) for x in (.12, .13, .25)], part_chemin=0.0)] == [.12, .13]


def test_near_an_end_of_the_slider_the_share_is_a_limit():
    """« Route » règle le curseur à 10 % : une boucle toute en route y perdait des points, parce qu'il lui manquait du chemin."""
    none, some = loop(8.5, .0, 60), loop(8.5, .1, 60)
    ranked([none, some], part_chemin=0.1)
    assert none.note == some.note == 0
    all_trail, trail = loop(8.5, 1.0, 60), loop(8.5, .8, 60)
    ranked([all_trail, trail], part_chemin=0.8)
    assert all_trail.note == trail.note == 0
    lots, half = loop(8.5, .7, 60), loop(8.5, .5, 60)
    ranked([lots, half], part_chemin=0.5)
    assert lots.note > half.note                      # au milieu, c'est bien une part qu'on demande


def test_an_unknown_ground_is_never_what_was_asked_for():
    """Une allée dont la carte ne dit pas le sol passait pour une rue, et c'était le sentier de la rivière."""
    known, unknown = loop(8.5, .0, 60), loop(8.5, .0, 60)
    unknown.mesures["inconnu"] = .2
    assert ranked([unknown, known], part_chemin=0.0) == [known]
    trail, alley = loop(8.5, .9, 60), loop(8.5, .7, 60)
    alley.mesures["inconnu"] = .2
    assert ranked([alley, trail], part_chemin=0.9)[0] is trail


def test_on_the_road_the_smoother_loop_wins():
    def turning(per_km):
        p = loop(8.0, .0, 60)
        p.mesures["virages"] = per_km * 8
        return p

    straight, zigzag = turning(1), turning(3)
    assert ranked([zigzag, straight], part_chemin=0.0) == [straight, zigzag] and zigzag.note - straight.note > .4
    trail = [turning(3), turning(1)]                     # en trail, les détours font partie du jeu
    for p in trail:
        p.mesures["chemin"] = 1.0
    ranked(trail, part_chemin=1.0)
    assert trail[0].note == trail[1].note


def test_a_little_trail_opens_more_loops():
    """Pris au mot sur « 0 % », il ne reste parfois qu'une boucle : on dit combien de chemin en donnerait d'autres."""
    class Known:
        def __init__(self, p): self.p = p
        def mesures(self): return self.p.mesures

    near = [loop(8.5, x, 60) for x in (.0, .07, .08, .1, .14)]
    demand = Demande(depart=CENTRE, zone=ZONE, distance_m=8500, part_chemin=0.0)
    said = verdict(demand, [Known(p) for p in near], [Known(p) for p in near], near[:1], near[:1])
    assert said["quoi"] == "peu" and said["leviers"] == [{"quoi": "chemin", "valeur": .05}]
    assert said["texte"].endswith("En acceptant 5 % de chemin, il y en a d'autres.")
    # plusieurs façons d'en avoir d'autres : une seule phrase
    ways = [loop(8.5, .0, 60), loop(8.5, .0, 60, main=.4), loop(8.5, .0, 60, double=.3), *near[1:]]
    said = verdict(demand, [Known(p) for p in ways], [Known(p) for p in ways], near[:1], near[:1])
    assert said["texte"].endswith("En acceptant les grands axes, de repasser au même endroit ou 5 % de chemin, il y en a d'autres.")
    # rien sans chemin du tout : dit simplement
    best = [loop(8.5, x, 60) for x in (.06, .07, .08)]
    said = verdict(demand, [Known(p) for p in best], [Known(p) for p in best], best, best)
    assert said["quoi"] == "chemin" and said["texte"] == "Dans cette zone, je ne trouve pas 8,5 km sans chemin. Le moins : 6 %."


def test_road_only_and_trail_only():
    roads = ask(part_chemin=0.0)
    assert roads.propositions and roads.propositions[0].mesures["chemin"] <= .1
    assert max(p.mesures["chemin"] for p in roads.propositions) <= .2
    trails = ask(part_chemin=1.0)
    assert trails.propositions[0].mesures["chemin"] >= .8
    assert max(p.mesures["grand_axe"] for p in trails.propositions) <= .1


def test_says_what_stands_in_the_way():
    """Sans petite route qui fasse le tour, « 0 % de chemin » bute sur « éviter les grands axes » : le dire, et le proposer."""
    res = ask(engine=Bourg(), part_chemin=0.0, distance_m=7200)
    assert res.constat["quoi"] == "chemin" and res.constat["valeur"] > .2
    assert res.constat["leviers"][0] == {"quoi": "grands_axes", "valeur": 0.0}
    assert "En acceptant les grands axes : 0 %" in res.constat["texte"]
    assert all(p.mesures["grand_axe"] <= .1 for p in res.propositions)
    main = ask(engine=Bourg(), part_chemin=0.0, distance_m=7200, eviter_grands_axes=False)
    assert main.propositions[0].mesures["chemin"] <= .05


def test_few_loops_say_how_to_get_more():
    """Un seul tour possible sur route, et un autre par le grand axe : on montre le premier, et on parle du second."""
    near = [loop(8.5, .02, 60), loop(8.5, .0, 60, main=.4)]

    class Known:  # une boucle dont on ne regarde que les mesures
        def __init__(self, p): self.p = p
        def mesures(self): return self.p.mesures

    demand = Demande(depart=CENTRE, zone=ZONE, distance_m=8500, part_chemin=0.0)
    traces = [Known(p) for p in near]
    said = verdict(demand, traces, traces, near[:1], near[:1])
    assert said["quoi"] == "peu" and said["leviers"] == [{"quoi": "grands_axes"}]
    assert said["texte"] == ("Je ne trouve qu'une boucle qui tient ta demande dans cette zone. En acceptant les grands axes, "
                             "il y en a d'autres.")
    assert verdict(demand, traces, traces, near[:1], near[:1], again=True) is None      # « Encore » : c'est normal
    alone = verdict(demand, traces[:1], traces[:1], near[:1], near[:1])
    assert alone["leviers"] == [] and "Agrandis-la" in alone["texte"]


def test_only_double_passages_the_message_says_so_and_never_more_kilometres():
    """« Pas 10 km de plus » se lisait « 10 km en plus » : la première fois, c'est la demande elle-même qui n'aboutit pas."""
    demand = Demande(depart=CENTRE, zone=ZONE, distance_m=10_000)
    traces = [object()]                              # des boucles de la bonne longueur, mais toutes repassent trop
    first = verdict(demand, traces, traces, [], [])
    assert first["quoi"] == "doubles" and first["texte"].startswith("Je ne trouve pas 10 km sans repasser au même endroit")
    again = verdict(demand, traces, traces, [], [], again=True)
    assert again["texte"].startswith("Je ne trouve pas d'autre boucle de 10 km sans repasser au même endroit")


def test_stops_as_soon_as_six_good_loops_are_there():
    easy, hard = FauxMoteur(), Bourg()
    assert len(ask(engine=easy).propositions) == 6
    ask(engine=hard, part_chemin=0.0, distance_m=7200)
    assert easy.appels * 2 < hard.appels


def test_the_engine_is_asked_for_what_the_runner_wants():
    def costs(**wanted):
        engine = FauxMoteur()
        ask(engine=engine, **wanted)
        return engine.couts

    middle = lambda values: statistics.median(values)  # noqa: E731
    roads, trails = costs(part_chemin=0.0), costs(part_chemin=1.0)
    assert middle(c.chemin for c in roads) >= 10 and middle(c.route for c in trails) >= 10
    # sur route, on tourne le moins possible, et un bourg se traverse par sa grand-rue
    assert middle(c.virage for c in roads) > 4 * middle(c.virage for c in trails) > 0
    assert all(c.route <= c.bourg <= 2 * c.route < c.grand for c in roads)
    # un grand axe reste toujours pire qu'une petite route
    assert all(c.grand >= 5 * c.route for c in trails)
    assert all(c.montee > 0 for c in costs(cran_dplus=1)) and all(c.montee == 0 for c in costs(cran_dplus=3))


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
    chercher(demand, FauxMoteur(), rng=random.Random(1), suivi=lambda *x: seen.append(x))
    parts, tried, kept = zip(*seen)
    assert list(parts) == sorted(parts) and parts[-1] == 1
    assert list(tried[:-1]) == sorted(tried[:-1]) and tried[0] > 0 and kept[-1] == 6      # ce que le panneau d'attente annonce
    began = time.monotonic()
    chercher(demand, FauxMoteur(), rng=random.Random(1), limite_s=0.3)
    assert time.monotonic() - began < 2
