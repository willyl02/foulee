"""Les alentours, d'après OpenStreetMap (un faux serveur Overpass) : l'eau et les points de vue, les vignes qui ne sont pas de la
forêt, et la part des chemins de sa zone déjà courus."""
from __future__ import annotations

import json
import math
import random
import time

import pytest
import requests
from faux_moteur import CENTRE, SIZE, ZONE, FauxMoteur, spot
from test_enligne import login, server  # noqa: F401 — server : le serveur de test
from test_parcours_api import WANTED, admin, engine, wait  # noqa: F401 — l'administrateur et le faux moteur
from test_parcours_autour import outing

from foulee import db, fitfile
from foulee.parcours import alentours, explorer, fraicheur, geo, page, voies
from foulee.parcours.demande import NEW, Demande
from foulee.parcours.generateur import chercher
from foulee.parcours.moteur import Couts
from foulee.relais import espaces

FAUX = FauxMoteur()
TILES = alentours.carreaux(ZONE)


def node(lat, lon, **tags):
    return {"type": "node", "id": 1, "lat": lat, "lon": lon, "tags": {k.replace("__", ":"): v for k, v in tags.items()}}


def way(points, **tags):
    nodes = [round(p[0] * 1e6) * 10 ** 9 + round(p[1] * 1e6) for p in points]             # le même carrefour a le même numéro
    return {"type": "way", "id": hash(tuple(nodes)), "nodes": nodes, "geometry": [{"lat": a, "lon": b} for a, b, *_ in points], "tags": tags}


def grid():
    """Les voies du faux moteur, comme OpenStreetMap les décrirait : une par rang et par colonne, coupée tous les cinq carrefours."""
    kinds = {"r": "residential", "g": "secondary", "c": "track", "s": "path"}
    out = []
    for line in range(SIZE):
        for first in range(0, SIZE - 1, 5):
            for along in ([(k, line) for k in range(first, first + 6)], [(line, k) for k in range(first, first + 6)]):
                spots = [FAUX.nodes[n] for n in along if n in FAUX.nodes]
                if len(spots) > 1:
                    out.append(way(spots, highway=kinds[FAUX.ground(along[0], along[1])]))
    return [e for e in out if e["tags"]["highway"] != "secondary"]


class Overpass:
    """Le serveur : il ne rend que ce qui touche le rectangle demandé."""

    def __init__(self, elements, down=()):
        self.elements, self.down, self.asked = elements, set(down), []

    def post(self, url, data, headers, timeout):
        box = tuple(float(x) for x in data["data"].split("bbox:")[1].split("]")[0].split(","))
        self.asked.append((url.split("/")[2], box, headers["User-Agent"]))
        if url.split("/")[2] in self.down:
            raise requests.ConnectionError("fermé")
        south, west, north, east = box

        def seen(e):
            spots = [(e["lat"], e["lon"])] if "lat" in e else [(p["lat"], p["lon"]) for m in e.get("members", [e]) for p in m["geometry"]]
            return any(south <= a <= north and west <= b <= east for a, b in spots)
        found = [e for e in self.elements if seen(e)]

        class Answer:
            raise_for_status = staticmethod(lambda: None)
            json = staticmethod(lambda: {"version": 0.6, "elements": found})
        return Answer


@pytest.fixture()
def osm(isolated, monkeypatch):
    monkeypatch.setattr(alentours, "PAUSE_S", 0)
    monkeypatch.setitem(alentours._STATE, "echec", 0.0)
    monkeypatch.setitem(alentours._STATE, "serveur", None)

    def start(elements, down=()):
        fake = Overpass(elements, down)
        monkeypatch.setattr(alentours.requests, "post", fake.post)
        return fake
    yield start
    settle()


def settle(limit=15.0):
    until = time.monotonic() + limit
    while alentours._STATE["travaille"] and time.monotonic() < until:
        time.sleep(0.01)
    assert not alentours._STATE["travaille"]


def loaded(osm, elements, tiles=TILES):
    fake = osm(elements)
    alentours.demander(tiles)
    settle()
    return fake


@pytest.fixture()
def conn(isolated):
    with db.session() as c:
        yield c


# ------------------------------------------------------------------ les carreaux
def test_the_tiles_cover_the_zone_from_its_middle():
    south, west, north, east = geo.bounds(ZONE)
    for p in [(south, west), (north, east), CENTRE]:
        assert alentours._tile_of(p) in TILES
    wide = alentours.carreaux([(48.0, 2.0), (48.6, 3.0)])
    assert len(wide) == alentours.MAX_TILES and (965, 49) in wide and (960, 40) not in wide
    assert alentours.carreaux([(-10.0, -100.0), (60.0, 100.0)]) == []            # une zone absurde ne demande rien


def test_read_once_by_one_at_a_time_and_shared(osm):
    fake = loaded(osm, [node(*CENTRE, amenity="drinking_water")])
    assert len(fake.asked) == len(TILES) and {host for host, *_ in fake.asked} == {"overpass.private.coffee"}
    assert all(agent.startswith("Foulee/") and "github.com" in agent for *_, agent in fake.asked)      # on dit qui on est
    assert {tuple(round(x / alentours.TILE) for x in box[:2]) for _, box, _ in fake.asked} == set(TILES)
    alentours.demander(TILES)                                                       # rien à relire
    settle()
    assert len(fake.asked) == len(TILES) and alentours.etat(TILES) == {"faits": len(TILES), "total": len(TILES), "attente": False}
    assert [p["genre"] for p in alentours.points(TILES)] == ["eau"]


def test_the_second_server_then_patience(osm, monkeypatch):
    fake = osm([node(*CENTRE, tourism="viewpoint")], down={"overpass.private.coffee"})
    alentours.demander(TILES[:1])
    settle()
    assert [host for host, *_ in fake.asked] == ["overpass.private.coffee", "ovp.dresel.systems"] and alentours.etat(TILES[:1])["faits"] == 1
    fake = osm([], down={"overpass.private.coffee", "ovp.dresel.systems"})
    alentours.demander(TILES)
    settle()
    assert len(fake.asked) == 2 and alentours.etat(TILES)["attente"] is False        # tout est muet : on s'arrête là…
    alentours.demander(TILES)
    settle()
    assert len(fake.asked) == 2                                                     # … un quart d'heure
    monkeypatch.setitem(alentours._STATE, "echec", time.time() - alentours.AGAIN_S - 1)
    alentours.demander(TILES)
    settle()
    assert len(fake.asked) == 4


def test_a_silent_server_does_not_slow_every_tile(osm):
    """Le premier serveur peut rester muet une minute à chaque question : une fois suffit."""
    fake = osm([], down={"overpass.private.coffee"})
    alentours.demander(TILES)
    settle()
    assert [host for host, *_ in fake.asked] == ["overpass.private.coffee", *["ovp.dresel.systems"] * len(TILES)] and len(TILES) > 1


def test_a_cut_answer_is_not_kept(osm, monkeypatch):
    osm([])

    class Cut:
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"elements": [], "remark": "runtime error: Query timed out"})
    monkeypatch.setattr(alentours.requests, "post", lambda *a, **k: Cut)
    alentours.demander(TILES[:1])
    settle()
    assert alentours.lire(TILES[0]) is None


def test_what_is_kept_of_an_answer():
    tile = alentours._tile_of(CENTRE)
    lat, lon = (tile[0] + .5) * alentours.TILE, (tile[1] + .5) * alentours.TILE
    square = [(lat, lon), (lat + .001, lon), (lat + .001, lon + .001), (lat, lon + .001), (lat, lon)]
    found = alentours.ranger([
        node(lat, lon, amenity="drinking_water"), node(lat, lon, amenity="fountain", drinking_water="yes", name="  La   Source "),
        node(lat, lon, amenity="toilets"), node(lat, lon, amenity="toilets", access="customers"), node(lat, lon, tourism="viewpoint", name="Table"),
        way(square, landuse="cemetery"), way(square, amenity="toilets"), way(square, highway="track"), way(square, highway="motorway"),
        node(lat + 1, lon, amenity="drinking_water"),                              # dans un autre carreau
        way(square, landuse="orchard"),
        {"type": "relation", "tags": {"landuse": "vineyard"}, "members": [
            {"type": "way", "role": "outer", "geometry": [{"lat": a, "lon": b} for a, b in square[:3]]},
            {"type": "way", "role": "outer", "geometry": [{"lat": a, "lon": b} for a, b in square[2:][::-1]]},
            {"type": "way", "role": "inner", "geometry": [{"lat": a, "lon": b} for a, b in square]}]},
        {"type": "node", "id": 9}, {"type": "way", "id": 9, "tags": {"highway": "path"}}], tile)
    assert [(p["genre"], p.get("nom")) for p in found["points"]] == [("eau", None), ("eau", "La Source"), ("wc", None), ("vue", "Table"),
                                                                    ("cimetiere", None), ("wc", None)]
    assert found["points"][4]["lat"] == pytest.approx(lat + .0004, abs=2e-4)
    assert [kind for kind, *_ in found["voies"]] == ["c"] and len(found["vignes"]) == 2 and all(len(r) >= 4 for r in found["vignes"])


# ------------------------------------------------------------------ les vignes ne sont pas des bois
def test_vines_are_not_woods(osm):
    """La moitié est de la « forêt » du faux moteur est en fait plantée de vigne."""
    vines = way([spot(15.6, .5), spot(20.5, .5), spot(20.5, 9.6), spot(15.6, 9.6), spot(15.6, .5)], landuse="vineyard")
    loaded(osm, [vines])
    cells = alentours.vignes(TILES)
    assert fraicheur.cell(*spot(18, 5)) in cells and fraicheur.cell(*spot(14, 5)) not in cells
    row = FAUX.relier([spot(13, 5), spot(18, 5)])
    honest = alentours.sans_vignes(row, cells)
    assert row.mesures()["bois"] > .9 and .35 < honest.mesures()["bois"] < .65 and honest.points == row.points
    assert all(voies.FLAGS[a] & ~voies.BOIS == voies.FLAGS[b] & ~voies.BOIS for a, b in zip(row.traits, honest.traits))
    ask = {"depart": spot(15, 8), "zone": ZONE, "distance_m": 7000.0, "ambiance": ("foret",)}
    found = chercher(Demande(**ask, vignes=cells), FAUX, rng=random.Random(2)).propositions
    fooled = chercher(Demande(**ask), FAUX, rng=random.Random(2)).propositions
    real = lambda ps: sum(alentours.sans_vignes(p.trace, cells).mesures()["bois"] for p in ps) / len(ps)  # noqa: E731
    assert found and real(found) > real(fooled)


def test_the_request_knows_the_vines_only_when_it_matters(osm, conn):
    loaded(osm, [way([spot(15, 1), spot(20, 1), spot(20, 9), spot(15, 9), spot(15, 1)], landuse="vineyard")])
    raw = {"zone": {"contour": [list(p) for p in ZONE]}, "depart": list(CENTRE), "distance_m": 8000}
    assert page.demande(conn, raw).vignes == frozenset() and len(page.demande(conn, {**raw, "ambiance": ["foret"]}).vignes) > 1000


# ------------------------------------------------------------------ Explorer
HERE = {"contour": [list(p) for p in ZONE], "interdits": []}


def test_what_is_only_crossed_is_not_run():
    runs = explorer._runs
    assert runs([False] * 20 + [True] * 2 + [False] * 20, 25) == [(False, 42)]           # croisé
    assert runs([True] * 10 + [False] + [True] * 10, 25) == [(True, 21)]                 # un trou du GPS
    assert runs([True] * 10 + [False] * 10, 25) == [(True, 10), (False, 10)]
    assert runs([True] * 3, 25) == [(True, 3)] and runs([False] * 3, 25) == [(False, 3)]
    # une ruelle devant laquelle on passe : ses premiers mètres sont dans la même case que la rue
    assert runs([True, False, False], 25) == [(False, 3)] and runs([True, False], 25) == [(False, 2)]
    assert runs([True] * 12 + [False], 25) == [(True, 13)]                               # tourné juste avant le bout : couru


def test_the_share_of_my_zone_already_run(osm, conn):
    loaded(osm, grid())
    empty = explorer.bilan(conn, HERE, TILES)
    assert empty["chemins"]["courus_m"] == empty["rues"]["courus_m"] == 0
    # onze rangs et onze colonnes de chemins de 5,1 km dans la zone, à peu près ; le grand axe n'est pas une voie à courir
    assert empty["chemins"]["total_m"] == pytest.approx(23 * 5100, rel=.08) and empty["rues"]["total_m"] == pytest.approx(11 * 5100, rel=.12)
    row = FAUX.relier([spot(3, 5), spot(13, 5)], couts=Couts(route=9))
    outing(conn, "vieille", "2019-05-01", row.points)                                    # des années après, elle compte toujours
    assert explorer.update(conn) and explorer.update(conn)
    after = explorer.bilan(conn, HERE, TILES)
    assert after["chemins"]["courus_m"] == pytest.approx(geo.length(row.points), rel=.08)
    assert after["rues"]["courus_m"] == 0 and after["chemins"]["total_m"] == pytest.approx(empty["chemins"]["total_m"], rel=.01)
    # lesquels, bout par bout
    lines, _ = explorer._voies(conn, HERE, TILES)
    done = [line for _, yes, line, _ in lines if yes]
    assert done and all(min(geo.metres(p, q) for q in geo.resample(row.points, 20)) < 90 for line in done for p in line)
    assert all(geo.inside(p, ZONE) for _, _, line, _ in lines for p in line[1:-1])
    # la carte ne montre que les autres : là où il est passé, c'est sa trace qu'on voit
    assert explorer.carte(conn, HERE, TILES)["voies"] == [line for _, yes, line, _ in lines if not yes]
    # une voie à cheval sur deux carreaux est dans les deux, et ne compte qu'une fois
    both = sum(len((alentours.lire(t) or {})["voies"]) for t in TILES)
    once = [str(line) for _, line, *_ in alentours.voies(TILES)]
    assert both > len(once) == len(set(once))
    # un secteur à éviter ne compte pas
    less = explorer.bilan(conn, {**HERE, "interdits": [[list(spot(1.5, 1.5)), list(spot(18.5, 1.5)), list(spot(18.5, 10)), list(spot(1.5, 10))]]}, TILES)
    assert less["chemins"]["total_m"] < .6 * empty["chemins"]["total_m"]


def drawn(trace):
    """Ce que la page dessine d'une sortie : ses bouts, remis en latitudes et longitudes."""
    out = []
    for part in trace:
        flat = part[:2]
        for step in part[2:]:
            flat.append(flat[-2] + step)
        out.append([(a / 1e5, b / 1e5) for a, b in zip(flat[::2], flat[1::2])])
    return out


def off(line, truth):
    """De combien ``line`` s'écarte de ``truth``, au pire, en mètres."""
    marks = geo.resample(truth, 1)
    return max(min(geo.metres(p, q) for q in marks) for p in geo.resample(line, 10))


def test_the_map_draws_my_outings_as_they_were(osm, conn):
    """La carte coloriait les rues d'un plan : de près, des bouts reliés à rien, et des virages coupés."""
    loaded(osm, grid())
    curve = [(49.03 + .004 * math.sin(k / 9), 3.02 + k * .0002) for k in range(60)]
    outing(conn, "virages", "2026-11-01", curve)
    # au milieu, le GPS a sauté de 400 m : on ne relie pas les deux bouts tout droit
    outing(conn, "perdu", "2026-11-02", [spot(3, 8), spot(5, 8)])
    streams = fitfile.unpack_streams(conn.execute("SELECT payload FROM streams WHERE activity_id = 'perdu'").fetchone()[0])
    hole = [k for k, lon in enumerate(streams["lon"]) if spot(3, 8)[1] + .0014 < lon < spot(5, 8)[1] - .0014]
    for k in hole:
        streams["lat"][k] = streams["lon"][k] = None
    conn.execute("UPDATE streams SET payload = ? WHERE activity_id = 'perdu'", (fitfile.pack_streams(streams),))
    outing(conn, "tapis", "2026-11-03", [spot(3, 8), spot(5, 8)])
    conn.execute("UPDATE streams SET payload = ? WHERE activity_id = 'tapis'", (fitfile.pack_streams({"t": [0, 1], "lat": [None, None], "lon": [None, None]}),))
    outing(conn, "velo", "2026-11-04", [spot(3, 8), spot(15, 8)], sport="velo")
    assert explorer.update(conn)
    found = explorer.carte(conn, HERE, TILES)
    assert len(found["traces"]) == 2 and found["plus"] == 1                            # ni le tapis, ni le vélo
    (whole,), halves = map(drawn, found["traces"])
    assert off(whole, curve) < 2 and off(curve, whole) < 2 and len(whole) < 60         # la même, en bien moins de points
    assert len(halves) == 2 and sum(map(geo.length, halves)) == pytest.approx(200, abs=15)
    # tout droit pendant 1,5 km, deux points suffisent à la dessiner : ce n'est pas un trou du GPS pour autant
    outing(conn, "droit", "2026-11-05", [spot(3, 12), spot(8, 12)])
    assert explorer.update(conn) and [len(part) for part in explorer.carte(conn, HERE, TILES)["traces"][-1]] == [4]
    assert all(conn.execute("SELECT 1 FROM parcours_decouvertes WHERE cellule = ?", (c,)).fetchone() for c in fraicheur.cells_of([spot(k, 12) for k in range(3, 9)]))
    # une montre en mode économie ne note un point que tous les 150 m : ce ne sont pas des trous non plus
    outing(conn, "ultra", "2026-11-06", [spot(3, 14), spot(8, 14)])
    sparse = fitfile.pack_streams({k: v[::50] for k, v in fitfile.unpack_streams(conn.execute("SELECT payload FROM streams WHERE activity_id = 'ultra'").fetchone()[0]).items()})
    conn.execute("UPDATE streams SET payload = ? WHERE activity_id = 'ultra'", (sparse,))
    assert explorer.update(conn) and len(explorer.carte(conn, HERE, TILES)["traces"][-1]) == 1
    # et elle ne pèse rien : quelques octets par point
    assert len(json.dumps(found["traces"], separators=(",", ":"))) < 700


def test_the_street_next_door_is_not_mine(osm, conn):
    """Les rues parallèles, et les bouts de rue qui donnent sur la mienne : la carte les disait courus dès que j'étais passé à côté."""
    aside = lambda metres, k: (spot(k, 8)[0] + metres / geo.M_LAT, spot(k, 8)[1])  # noqa: E731
    streets = {"la mienne, à 8 m près": [aside(8, 4), aside(8, 9)], **{f"parallèle à {m} m": [aside(m, 4), aside(m, 9)] for m in (22, 28, 34, -22, -30)},
               **{f"bout de rue de {m} m": [aside(0, 4 + m / 20), aside(m, 4 + m / 20)] for m in (20, 24, 30, 40, 60)},
               "la fourche": [spot(8, 8), (aside(260, 9)[0], spot(9, 8)[1])]}
    loaded(osm, [way(line, highway="residential") for line in streets.values()])
    for k in range(5):
        outing(conn, f"o{k}", f"2026-1{k % 3}-0{k + 1}", [spot(4, 8), spot(9, 8)][::1 if k % 2 else -1])      # dans un sens ou dans l'autre
    assert explorer.update(conn)
    lines, totals = explorer._voies(conn, HERE, TILES)
    names = {tuple(round(x, 5) for x in line[0]): name for name, line in streets.items()}
    assert {names.get(tuple(line[0])) for _, _, line, _ in lines} == set(streets)
    assert [names[tuple(line[0])] for _, yes, line, _ in lines if yes] == ["la mienne, à 8 m près"]
    assert totals["rues"]["courus_m"] == pytest.approx(5 * 300, rel=.03)


def test_the_more_i_run_there_the_more_it_counts(osm, conn):
    loaded(osm, grid())
    often, once = FAUX.relier([spot(3, 5), spot(13, 5)], couts=Couts(route=9)).points, FAUX.relier([spot(3, 8), spot(13, 8)], couts=Couts(route=9)).points
    for k in range(9):
        outing(conn, f"o{k}", f"2026-0{k + 1}-01", often)
    outing(conn, "une", "2026-10-01", [*once, *once[::-1]])                             # l'aller et le retour, c'est une sortie
    assert explorer.update(conn) and explorer.update(conn)              # déjà gardées : elles ne comptent pas une fois de plus
    seen = dict(conn.execute("SELECT cellule, fois FROM parcours_decouvertes").fetchall())
    times = lambda line: {seen[c] for c in fraicheur.cells_of(line) if c in seen}  # noqa: E731 — au bord d'une case, à un mètre près
    assert times(often) == {9} and times(once) == {1}
    found = explorer.carte(conn, HERE, TILES)
    assert found["plus"] == 9 and len(found["traces"]) == 10


def test_a_main_road_counts_only_where_i_ran_and_an_alley_only_if_i_took_it(osm, conn):
    """La grand-rue du bourg manquait à la carte, alors qu'on y passe à chaque sortie ; et les ruelles qui y donnent étaient
    marquées courues, parce qu'on était passé devant."""
    street, alley = [spot(4, 8), spot(9, 8)], [spot(6, 8), (spot(6, 8)[0] + 90 / geo.M_LAT, spot(6, 8)[1])]
    loaded(osm, [way(street, highway="secondary"), way([spot(9, 8), spot(16, 8)], highway="tertiary"), way(alley, highway="residential")])
    outing(conn, "a", "2026-12-01", geo.resample([*street, spot(11, 8)], 20))
    explorer.update(conn)
    lines, totals = explorer._voies(conn, HERE, TILES)
    assert [(kind, yes) for kind, yes, *_ in lines] == [("g", True), ("g", True), ("r", False)]
    assert sum(geo.length(line) for kind, _, line, _ in lines if kind == "g") == pytest.approx(7 * 300, abs=60)     # et pas plus loin
    assert totals["chemins"]["total_m"] == 0 and totals["rues"] == {"total_m": pytest.approx(90, abs=2), "courus_m": 0}


def test_the_map_already_read_serves_until_it_is_read_again(osm, monkeypatch):
    """Ce qu'on garde a changé de forme : plutôt que de vider la carte une minute, l'ancienne lecture sert encore."""
    monkeypatch.setattr(alentours, "VERSION", 1)
    loaded(osm, [way([spot(5, 8), spot(9, 8)], highway="track")])
    monkeypatch.setattr(alentours, "VERSION", 2)
    assert alentours.etat(TILES)["faits"] == len(TILES) and len(alentours.voies(TILES)) == 1
    osm([], down={"overpass.private.coffee", "ovp.dresel.systems"})                 # personne ne répond : elle reste
    alentours.demander(TILES)
    settle()
    assert len(alentours.voies(TILES)) == 1
    monkeypatch.setitem(alentours._STATE, "echec", 0.0)
    loaded(osm, [way([spot(5, 8), spot(9, 8)], highway="track"), way([spot(9, 8), spot(12, 8)], highway="tertiary")])
    assert {kind for kind, *_ in alentours.voies(TILES)} == {"c", "g"}
    assert sorted(p.name.split(".")[1] for p in alentours.dossier().iterdir()) == ["v2"] * len(TILES)


def test_the_totals_are_not_counted_twice(osm, conn, monkeypatch):
    loaded(osm, grid())
    first = explorer.bilan(conn, HERE, TILES)
    monkeypatch.setattr(explorer, "_voies", lambda *a: pytest.fail("déjà compté"))
    assert explorer.bilan(conn, HERE, TILES) == first and len(explorer.carte(conn, HERE, TILES)["voies"]) > 100     # la carte s'ouvre sans rien recompter
    outing(conn, "neuve", "2026-12-01", FAUX.relier([spot(3, 5), spot(13, 5)]).points)
    explorer.update(conn)
    with pytest.raises(pytest.fail.Exception):
        explorer.bilan(conn, HERE, TILES)


def test_a_dead_end_is_not_worth_a_loop(osm, conn):
    row = [spot(5, 8), spot(9, 8)]
    loaded(osm, [way(row, highway="track"), way([spot(9, 8), spot(9, 12)], highway="track"), way([spot(5, 8), spot(5, 12)], highway="track"),
                 way([spot(5, 12), spot(9, 12)], highway="path"), way([spot(9, 12), spot(12, 14)], highway="path")])
    ends = {line[0][0]: tuple(closed) for _, line, *closed in alentours.voies(TILES)}
    assert ends[round(spot(9, 12)[0], 5)] == (False, True) and sum(any(x) for x in ends.values()) == 1
    pieces = explorer.Carte(conn, HERE, TILES).a_decouvrir()
    assert pieces and all(max(p[0], q[0]) < spot(0, 12.1)[0] for p, q in pieces)
    assert explorer.bilan(conn, HERE, TILES)["chemins"]["total_m"] == pytest.approx(4 * 1200 + 1080, rel=.03)     # elle compte quand même


def test_an_older_space_reads_its_outings_again(osm, conn):
    """Avant, on ne gardait que des cases : pour dessiner les vraies traces, les sorties se relisent, une fois."""
    loaded(osm, grid())
    outing(conn, "a", "2020-05-01", FAUX.relier([spot(3, 5), spot(13, 5)]).points)
    explorer.update(conn)
    before = explorer.carte(conn, HERE, TILES)
    for name in ("parcours_traces", "parcours_sens", "parcours_decouvertes"):
        conn.execute(f"DROP TABLE {name}")
    conn.execute("CREATE TABLE parcours_decouvertes (cellule INTEGER PRIMARY KEY, jour TEXT NOT NULL) WITHOUT ROWID")
    conn.execute("INSERT INTO parcours_decouvertes VALUES (12, '2020-05-01')")          # une case d'avant, d'une règle plus large
    conn.execute("CREATE TABLE parcours_decouvertes_vues (activity_id TEXT PRIMARY KEY)")
    conn.execute("INSERT INTO parcours_decouvertes_vues VALUES ('a')")
    conn.execute("CREATE TABLE parcours_frequence (cellule INTEGER PRIMARY KEY, fois INTEGER NOT NULL) WITHOUT ROWID")
    conn.execute("UPDATE meta SET value = '11' WHERE key = 'schema_version'")
    db.init(conn)
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert not conn.execute("SELECT name FROM sqlite_master WHERE name IN ('parcours_frequence', 'parcours_decouvertes_vues')").fetchall()
    assert explorer.update(conn) and explorer.carte(conn, HERE, TILES) == before
    assert conn.execute("SELECT COUNT(*) FROM parcours_decouvertes WHERE cellule = 12").fetchone()[0] == 0


def test_the_outings_of_long_ago_have_no_trace_yet(osm, conn):
    """Garmin ne donne d'office que les fichiers des derniers mois : la carte dit combien de sorties y manquent."""
    outing(conn, "neuve", "2026-12-01", [spot(3, 5), spot(13, 5)])
    old = "INSERT INTO activities(id, source, source_id, date, start_local, sport, start_lat, start_lon, has_streams) VALUES (?, ?, ?, '2025-01-04', '2025-01-04 09:00:00', ?, ?, 3, ?)"
    conn.executemany(old, [("a", "garmin", "a", "course", 49, 0), ("b", "garmin", "b", "trail", 49, 0), ("tapis", "garmin", "c", "course", None, 0),
                           ("velo", "garmin", "d", "velo", 49, 0), ("sans fichier", "garmin", "e", "course", 49, -1), ("strava", "strava", "f", "course", 49, 0)])
    assert explorer.sans_trace(conn) == 2


def test_a_loop_that_discovers(osm, conn):
    loaded(osm, grid())
    ask = {"depart": spot(10, 10), "zone": ZONE, "distance_m": 9000.0}
    for k, p in enumerate(chercher(Demande(**ask), FAUX, rng=random.Random(1)).propositions):
        outing(conn, f"o{k}", f"2020-0{k + 1}-01", p.trace.points)
    explorer.update(conn)
    known = explorer.Carte(conn, HERE, TILES)
    share = lambda ps: sum(known.part(p.trace) for p in ps) / len(ps)  # noqa: E731
    found = chercher(Demande(**ask, nouveaute=NEW, decouvrir=True), FAUX, rng=random.Random(5), frais=known)
    usual = chercher(Demande(**ask), FAUX, rng=random.Random(5), frais=fraicheur.Carte(conn))
    assert len(found.propositions) >= 3 and share(found.propositions) > share(usual.propositions) + .25
    assert found.constat is None                      # rien à redire sur la part de chemin : on n'en demandait pas
    assert all(p.fraicheur == pytest.approx(known.part(p.trace)) for p in found.propositions)


# ------------------------------------------------------------------ par la page
def test_through_the_page(admin, osm, monkeypatch):  # noqa: F811
    zone = admin.put("/api/parcours/zones", json={"nom": "Chez moi", "contour": WANTED["zone"]["contour"], "depart": list(CENTRE)}).json()
    assert admin.get("/api/parcours/alentours", params={"zone": "absente"}).status_code == 404
    osm([*grid(), node(*spot(9, 9), amenity="drinking_water", name="Fontaine"), node(*spot(40, 40), tourism="viewpoint")])
    state = admin.get("/api/parcours/alentours", params={"zone": zone["id"]}).json()
    until = time.monotonic() + 15
    while state["attente"] and time.monotonic() < until:
        time.sleep(.02)
        state = admin.get("/api/parcours/alentours", params={"zone": zone["id"]}).json()
    assert state["faits"] == state["total"] and [p["nom"] for p in state["points"]] == ["Fontaine"]
    assert state["bilan"]["chemins"]["total_m"] > 90_000 and state["bilan"]["chemins"]["courus_m"] == 0
    found = admin.get("/api/parcours/explorer", params={"zone": zone["id"]}).json()
    assert len(found["voies"]) > 100 and found["traces"] == [] and found["plus"] == found["sans_trace"] == 0 and found["reprise"] is None
    # une sortie d'il y a deux ans, sans sa trace : avec une clé Garmin, elle peut se redemander
    with espaces.using(1), db.session() as c:
        c.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, start_lat, start_lon) VALUES "
                  "('garmin:7', 'garmin', '7', '2025-01-04', '2025-01-04 09:00:00', 'course', 49, 3)")
    for key, days, told in ((False, 180, None), (True, 180, "possible"), (True, 3660, "en_route")):
        monkeypatch.setattr("foulee.sync.key_ready", lambda conn, key=key: key)
        assert admin.put("/api/settings", json={"fit_auto_jours": days}).status_code == 200
        found = admin.get("/api/parcours/explorer", params={"zone": zone["id"]}).json()
        assert (found["sans_trace"], found["reprise"]) == (1, told)
    assert admin.post("/api/parcours/recherche", json={**WANTED, "explorer": True}).status_code == 200
    found = wait(admin)["propositions"]
    assert found and all(p["jamais"] and p["fraicheur"] == 1 for p in found)


def test_without_the_service_the_page_lives(admin, osm):  # noqa: F811
    zone = admin.put("/api/parcours/zones", json={"nom": "Chez moi", "contour": WANTED["zone"]["contour"], "depart": list(CENTRE)}).json()
    osm([], down={"overpass.private.coffee", "ovp.dresel.systems"})
    admin.get("/api/parcours/alentours", params={"zone": zone["id"]})
    settle()
    state = admin.get("/api/parcours/alentours", params={"zone": zone["id"]}).json()
    assert state == {"faits": 0, "total": len(TILES), "attente": False, "points": [], "bilan": None}
    assert admin.get("/api/parcours").status_code == 200
    assert admin.post("/api/parcours/recherche", json={**WANTED, "explorer": True}).status_code == 200       # au hasard, faute de mieux
    assert wait(admin)["propositions"]
