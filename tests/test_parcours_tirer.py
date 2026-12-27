"""Prendre un tracé et le tirer vers une autre route (parcours/tracer.py) : il y passe, il n'en revient pas par où il est allé
s'il peut faire autrement, et le reste du parcours ne bouge pas."""
from __future__ import annotations

from faux_moteur import FauxMoteur, spot
from test_enligne import server  # noqa: F401 — le serveur de test
from test_parcours_api import admin, engine  # noqa: F401 — l'administrateur et le faux moteur

from foulee.parcours import geo, recherches, tracer
from foulee.parcours.moteur import Trace

ENGINE = FauxMoteur()


def along(fake, *corners) -> Trace:
    """Le tracé qui passe par ces carrefours, dans l'ordre : pas le plus court d'un bout à l'autre, comme une vraie proposition."""
    return fake.relier([spot(*c) for c in corners])


def taken(trace: Trace, rank: int) -> dict:
    """Ce que la page envoie quand la main prend le tracé à ce point : ce qui y arrivait, et ce qui en repartait."""
    shown = recherches.montrer(trace)
    side = lambda a, b: {"points": shown["points"][a:b + 1], "sol": shown["sol"][a:b], "traits": shown["traits"][a:b]}  # noqa: E731
    return {"avant": side(0, rank), "apres": side(rank, len(trace.points) - 1)}


def rank_of(trace: Trace, i: int, j: int) -> int:
    return min(range(len(trace.points)), key=lambda k: geo.metres(trace.points[k], spot(i, j)))


def whole(got: dict) -> Trace:
    """Les deux bouts rendus, mis bout à bout : ils se touchent, et chaque segment a son sol et ses traits."""
    one, two = got["avant"], got["apres"]
    assert one["points"][-1] == two["points"][0]
    for leg in (one, two):
        assert len(leg["sol"]) == len(leg["traits"]) == len(leg["points"]) - 1
    return Trace([tuple(p) for p in [*one["points"], *two["points"][1:]]], one["sol"] + two["sol"], one["traits"] + two["traits"])


def places(trace: Trace) -> set:
    return {tuple(p[:2]) for p in trace.points}


# ------------------------------------------------------------------ seulement la portion tirée
def test_only_the_piece_under_the_hand_changes():
    """Refait d'un point à l'autre, le tracé coupait au plus court : tirer un bout de rue déplaçait des kilomètres."""
    old = along(ENGINE, (2, 2), (2, 10), (18, 10), (18, 2))          # un grand U : le plus court serait tout droit, au sud
    hand = rank_of(old, 10, 10)
    new = whole(tracer.pull({**taken(old, hand), "vers": list(spot(10, 11))}, ENGINE))
    assert min(geo.metres(p, spot(10, 11)) for p in new.points) < 80
    kept = {tuple(p[:2]) for p in recherches.montrer(old)["points"] if geo.metres(p, spot(10, 10)) > 700}
    assert len(kept) > 20 and kept <= places(new)
    assert new.mesures()["double"] == 0 and new.points[0][:2] == tuple(recherches.montrer(old)["points"][0][:2])


def test_the_old_route_takes_over_as_soon_as_it_is_met():
    old = along(ENGINE, (2, 4), (18, 4))
    new = whole(tracer.pull({**taken(old, rank_of(old, 10, 4)), "vers": list(spot(10, 5))}, ENGINE))
    before = {tuple(p[:2]) for p in recherches.montrer(old)["points"]}
    assert len(before - places(new)) <= 2 and len(places(new) - before) <= 5     # un détour par la rue d'à côté, rien d'autre


def test_pulled_onto_another_road_the_route_follows_it():
    """Il y allait et en revenait par le même bout. Il continue, sauf si rien d'autre ne passe : alors il fait demi-tour."""
    old = along(ENGINE, (4, 4), (12, 4))
    assert whole(tracer.pull({**taken(old, rank_of(old, 8, 4)), "vers": list(spot(8, 7))}, ENGINE)).mesures()["double"] == 0

    class DeadEnd(FauxMoteur):                       # du rang 4 ne part qu'une ruelle, sans issue
        def _free(self, a, b, *walls):
            return (a[1] == b[1] == 4 or a[0] == b[0] == 8) and super()._free(a, b, *walls)

    alley = DeadEnd()
    old = along(alley, (4, 4), (12, 4))
    got = tracer.pull({**taken(old, rank_of(old, 8, 4)), "vers": list(spot(8, 7))}, alley)
    there, back = (leg["points"] for leg in (got["avant"], got["apres"]))
    assert there[-4:] == back[:4][::-1] and geo.metres(there[-1], spot(8, 7)) < 80


def test_a_wider_look_when_nothing_crosses_nearby():
    """Un seul passage, loin de la main : à 400 m d'elle il n'y a qu'un aller-retour, plus loin le tracé trouve à tourner."""
    class Ladder(FauxMoteur):                        # deux longues rues, reliées en trois endroits
        def _free(self, a, b, *walls):
            return (a[1] == b[1] in (4, 6) or a[0] == b[0] in (3, 10, 17)) and super()._free(a, b, *walls)

    ladder = Ladder()
    old = along(ladder, (1, 4), (19, 4))
    new = whole(tracer.pull({**taken(old, rank_of(old, 9, 4)), "vers": list(spot(9, 6))}, ladder))
    assert new.mesures()["double"] == 0 and min(geo.metres(p, spot(9, 6)) for p in new.points) < 80
    assert tuple(recherches.montrer(old)["points"][-1][:2]) == new.points[-1][:2]


def test_the_end_of_an_open_route_moves_too():
    old = along(ENGINE, (2, 4), (14, 4))
    shown = recherches.montrer(old)
    leg = {"points": shown["points"], "sol": shown["sol"], "traits": shown["traits"]}
    got = tracer.pull({"avant": leg, "vers": list(spot(14, 6))}, ENGINE)
    assert got["apres"] is None and geo.metres(got["avant"]["points"][-1], spot(14, 6)) < 80
    assert [p[:2] for p in got["avant"]["points"][:8]] == [p[:2] for p in shown["points"][:8]]
    got = tracer.pull({"apres": leg, "vers": list(spot(2, 6))}, ENGINE)
    assert got["avant"] is None and geo.metres(got["apres"]["points"][0], spot(2, 6)) < 80
    assert [p[:2] for p in got["apres"]["points"][-8:]] == [p[:2] for p in shown["points"][-8:]]


def test_an_old_route_without_its_traits_can_be_pulled():
    """Un parcours gardé d'avant ne dit pas ses traits : on ne les invente pas pour une moitié."""
    old = along(ENGINE, (2, 4), (18, 4))
    legs = taken(old, rank_of(old, 10, 4))
    for leg in legs.values():
        leg["traits"] = ""
    got = tracer.pull({**legs, "vers": list(spot(10, 5))}, ENGINE)
    assert got["avant"]["traits"] == got["apres"]["traits"] == "" and len(got["avant"]["sol"]) == len(got["avant"]["points"]) - 1


# ------------------------------------------------------------------ les petits bouts
K, KX = 100 / geo.M_LAT, 100 / (geo.M_LAT * 0.65606)


def at(x: float, y: float) -> tuple:
    """x et y en centaines de mètres."""
    return 49 + y * K, 3 + x * KX, 100.0


def road(*corners) -> Trace:
    return Trace([at(*c) for c in corners], "r" * (len(corners) - 1), "B" * (len(corners) - 1))


def test_a_small_hook_is_a_slip_of_the_hand():
    """Lâché un peu après le carrefour, le tracé allait jusque-là et en revenait."""
    short = tracer._unhook([road((.5, 5), (0, 5), (0, 0)), road((.5, 5), (0, 5), (0, 9))])
    assert [t.points for t in short] == [[at(0, 5), at(0, 0)], [at(0, 5), at(0, 9)]] and [t.sol + t.traits for t in short] == ["rB", "rB"]
    meant = [road((2, 5), (0, 5), (0, 0)), road((2, 5), (0, 5), (0, 9))]                # 200 m : il y va exprès
    assert tracer._unhook(meant) == meant
    apart = [road((0, 5), (0, 0)), road((0, 5), (0, 9))]
    assert [t.points for t in tracer._unhook(apart)] == [t.points for t in apart]


class Hasty(FauxMoteur):
    """Comme le vrai : d'un point posé au milieu d'un bout de rue, il saute parfois au carrefour d'après, 20 m plus loin."""
    def relier(self, points, **more) -> Trace:
        t = super().relier(points, **more)
        near = lambda a, b: (*geo.between(a, b, 20 / geo.metres(a, b)), a[2])  # noqa: E731
        return Trace([near(*t.points[:2]), *t.points[1:-1], near(*t.points[:-3:-1])], t.sol, t.traits)


def test_the_route_stays_in_one_piece():
    """Le bout de rue que le moteur saute laissait un trou d'une vingtaine de mètres, et un sol « inconnu »."""
    old = along(ENGINE, (2, 4), (18, 4))
    new = whole(tracer.pull({**taken(old, rank_of(old, 10, 4)), "vers": list(spot(10, 7))}, Hasty()))
    shown = recherches.montrer(old)["points"]
    assert new.points[0][:2] == tuple(shown[0][:2]) and new.points[-1][:2] == tuple(shown[-1][:2]) and "i" not in new.sol
    one, two = tracer.legs([{"de": list(spot(4, 4)), "vers": list(spot(10, 4))}, {"de": list(spot(10, 4)), "vers": list(spot(10, 10))}], Hasty())
    assert one["points"][-1][:2] == two["points"][0][:2] and len(two["sol"]) == len(two["points"]) - 1 == len(two["traits"])


def test_a_long_gap_is_no_street():
    """Une vingtaine de mètres, c'est la rue qui continue ; cent, c'est un raccord à travers champs : son sol est inconnu."""
    street = road((0, 0), (0, 3))
    near, far, there = (tracer._tied(street, at(*p)) for p in ((0, 3.2), (0, 4), (0, 3.005)))
    assert (near.sol, near.traits) == ("rr", "BB") and near.points[-1] == at(0, 3.2)
    assert (far.sol, far.traits) == ("ri", "BA") and len(there.points) == 2 and there.points[-1] == at(0, 3.005)


def test_the_hand_never_waits(monkeypatch):
    """Moteur lent, impasse : la page redemande sans cesse, et chaque réponse essayait jusqu'à six tracés."""
    class DeadEnd(FauxMoteur):
        def _free(self, a, b, *walls):
            return (a[1] == b[1] == 4 or a[0] == b[0] == 8) and super()._free(a, b, *walls)

    alley = DeadEnd()
    old = along(alley, (1, 4), (19, 4))
    ask = {**taken(old, rank_of(old, 8, 4)), "vers": list(spot(8, 6))}
    alley.appels = 0
    patient = tracer.pull(ask, alley)
    calls = alley.appels
    monkeypatch.setattr(tracer, "PATIENCE_S", -1)
    alley.appels = 0
    assert tracer.pull(ask, alley) == patient and alley.appels == 2 < calls <= 12


# ------------------------------------------------------------------ par l'interface
def test_pulling_from_the_page(admin, engine):  # noqa: F811
    old = along(engine, (4, 4), (12, 4))
    legs = taken(old, rank_of(old, 8, 4))
    pull = lambda **more: admin.post("/api/parcours/tirer", json={**legs, "vers": list(spot(8, 5)), **more})  # noqa: E731
    assert whole(pull().json()).mesures()["distance_m"] > old.mesures()["distance_m"]
    # la main au milieu de nulle part : la page le dit, et garde le tracé d'avant
    assert "trop loin" in pull(vers=list(spot(-8, 4))).json()["erreur"]
    for wrong in ({"vers": None}, {"vers": [48.8]}, {"avant": {"points": [[49, 3]], "sol": ""}}, {"avant": None, "apres": None}, {"vers": [10.0, 3.0]}):
        assert pull(**wrong).status_code == 400
    engine.arrete = True
    assert pull().status_code == 503
