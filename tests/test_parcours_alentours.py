"""Les alentours, d'après OpenStreetMap (un faux serveur Overpass) : l'eau et les points de vue, les vignes qui ne sont pas de la
forêt, et la part des chemins de sa zone déjà courus."""
from __future__ import annotations

import random
import time

import pytest
import requests
from faux_moteur import CENTRE, SIZE, ZONE, FauxMoteur, spot
from test_enligne import login, server  # noqa: F401 — server : le serveur de test
from test_parcours_api import WANTED, admin, engine, wait  # noqa: F401 — l'administrateur et le faux moteur
from test_parcours_autour import outing

from foulee import db
from foulee.parcours import alentours, explorer, fraicheur, geo, page, voies
from foulee.parcours.demande import NEW, Demande
from foulee.parcours.generateur import chercher
from foulee.parcours.moteur import Couts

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
    # la carte dit lesquels, bout par bout
    full = explorer.carte(conn, HERE, TILES)
    done = [line for _, yes, line, _ in full["voies"] if yes]
    assert done and all(min(geo.metres(p, q) for q in geo.resample(row.points, 20)) < 90 for line in done for p in line)
    assert all(geo.inside(p, ZONE) for _, _, line, _ in full["voies"] for p in line[1:-1])
    # une voie à cheval sur deux carreaux est dans les deux, et ne compte qu'une fois
    both = sum(len((alentours.lire(t) or {})["voies"]) for t in TILES)
    once = [str(line) for _, line, *_ in alentours.voies(TILES)]
    assert both > len(once) == len(set(once))
    # un secteur à éviter ne compte pas
    less = explorer.bilan(conn, {**HERE, "interdits": [[list(spot(1.5, 1.5)), list(spot(18.5, 1.5)), list(spot(18.5, 10)), list(spot(1.5, 10))]]}, TILES)
    assert less["chemins"]["total_m"] < .6 * empty["chemins"]["total_m"]


def test_the_more_i_run_there_the_more_it_counts(osm, conn):
    """La carte ne disait que « couru » ou « pas couru » : la rue de tous les jours et le chemin d'une seule fois se ressemblaient."""
    loaded(osm, grid())
    often, once = [spot(3, 5), spot(13, 5)], [spot(3, 8), spot(13, 8)]
    for k in range(9):
        outing(conn, f"o{k}", f"2026-0{k % 9 + 1}-01", FAUX.relier(often if k else [*often, *once[::-1]], couts=Couts(route=9)).points)
    assert explorer.update(conn) and explorer.update(conn)              # déjà rangées : elles ne comptent pas une fois de plus
    lines = explorer.carte(conn, HERE, TILES)["voies"]
    near = lambda line, row: all(min(geo.metres(p, q) for q in geo.resample(row, 20)) < 90 for p in line)  # noqa: E731
    assert {times for _, times, line, _ in lines if times and near(line, FAUX.relier(often, couts=Couts(route=9)).points)} == {9}
    assert {times for _, times, line, _ in lines if times and near(line, FAUX.relier(once, couts=Couts(route=9)).points)} == {1}


def test_a_shade_holds_for_a_while():
    """D'un pas à l'autre, le GPS fait varier le compte : une nuance se tient sur 100 m au moins."""
    assert explorer._tints([4, 4, 5, 4, 4, 4, 0, 4, 5, 4], 25) == [(4, 10)]
    assert explorer._tints([1] * 8 + [30] * 8, 25) == [(1, 8), (30, 8)]
    assert explorer._tints([12] * 8 + [2, 2] + [12] * 8, 25) == [(12, 18)]
    assert explorer._tints([0, 0], 25) == [(1, 2)] and sum(n for _, n in explorer._tints([3, 9, 27, 81], 25)) == 4
    assert explorer._tint(1) == 0 and explorer._tint(2) == 2 and explorer._tint(41) == explorer._tint(42)


def test_a_main_road_shows_only_where_i_ran_and_an_alley_only_if_i_took_it(osm, conn):
    """La grand-rue du bourg manquait à la carte, alors qu'on y passe à chaque sortie ; et les ruelles qui y donnent étaient
    marquées courues, parce qu'on était passé devant."""
    street, alley = [spot(4, 8), spot(9, 8)], [spot(6, 8), (spot(6, 8)[0] + 90 / geo.M_LAT, spot(6, 8)[1])]
    loaded(osm, [way(street, highway="secondary"), way([spot(9, 8), spot(16, 8)], highway="tertiary"), way(alley, highway="residential")])
    outing(conn, "a", "2026-12-01", geo.resample([*street, spot(11, 8)], 20))
    explorer.update(conn)
    full = explorer.carte(conn, HERE, TILES)
    assert [(kind, times) for kind, times, *_ in full["voies"]] == [("g", 1), ("g", 1), ("r", 0)]
    assert sum(geo.length(line) for kind, _, line, _ in full["voies"] if kind == "g") == pytest.approx(7 * 300, abs=60)     # et pas plus loin
    assert full["chemins"]["total_m"] == 0 and full["rues"] == {"total_m": pytest.approx(90, abs=2), "courus_m": 0}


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
    monkeypatch.setattr(explorer, "carte", lambda *a: pytest.fail("déjà compté"))
    assert explorer.bilan(conn, HERE, TILES) == first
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
    """Avant, on ne gardait que « déjà venu » : pour compter, les sorties se relisent, une fois."""
    loaded(osm, grid())
    outing(conn, "a", "2020-05-01", FAUX.relier([spot(3, 5), spot(13, 5)]).points)
    explorer.update(conn)
    first = conn.execute("SELECT MIN(jour) FROM parcours_decouvertes").fetchone()[0]
    conn.execute("DROP TABLE parcours_frequence")
    conn.execute("UPDATE meta SET value = '10' WHERE key = 'schema_version'")
    db.init(conn)
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)
    assert explorer.update(conn) and conn.execute("SELECT MIN(fois), MAX(fois), COUNT(*) > 100 FROM parcours_frequence").fetchone()[:] == (1, 1, 1)
    assert conn.execute("SELECT MIN(jour) FROM parcours_decouvertes").fetchone()[0] == first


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
def test_through_the_page(admin, osm):  # noqa: F811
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
    lines = admin.get("/api/parcours/explorer", params={"zone": zone["id"]}).json()["voies"]
    assert {kind for kind, *_ in lines} == {"c", "r"} and {yes for _, yes, *_ in lines} == {0}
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
