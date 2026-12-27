"""La carte et le moteur de la page « Parcours », pour les captures de la notice (captures_parcours.py).

La vraie carte ne s'y prête pas : on y verrait où quelqu'un court, et les tuiles d'OpenStreetMap ne se prennent pas en série.
Ce script part d'un petit extrait d'OpenStreetMap publié avec les essais de GraphHopper (un coin de campagne : des villages,
des bois, une rivière), lui donne un relief de vallée, des noms inventés, et ce que les cartes de brouter.de savent en plus
(forêt, eau, bruit), puis sert, sur la machine seulement :

- BRouter, la version du serveur (scripts/installer-parcours.sh), sur 127.0.0.1:17779 ;
- le fond de carte, dans le style d'OpenStreetMap, sur 127.0.0.1:8799 ; et, à la même adresse, ce qu'un serveur Overpass dirait
  des alentours (fontaines, points de vue, chemins).

    uv run --no-project --with osmium --with pillow --with numpy --with scipy python scripts/notice/carte_demo.py DOSSIER

Il faut Java et unzip. DOSSIER garde ce qui est fabriqué (deux minutes la première fois). Il s'arrête avec Ctrl+C."""

import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import numpy as np
import osmium
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import distance_transform_edt, gaussian_filter

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(sys.argv[1]).resolve()
ENGINE_PORT, TILES_PORT = 17779, 8799
EXTRACT = "https://raw.githubusercontent.com/graphhopper/graphhopper/master/core/files/north-bayreuth.osm.gz"
OSM = WORK / "extrait.osm.gz"

# Des noms qui n'existent pas ici : la notice ne montre le village de personne
NAMES = {"Neudrossenfeld": "Saint-Aubin", "Altdrossenfeld": "Vieux-Moutiers", "Altenplos": "Les Essarts", "Harsdorf": "Montreval",
         "Haselbach": "La Noue", "Brauneck": "Brécourt", "Hettersreuth": "Hautefeuille", "Lettenhof": "Le Clos",
         "Oberlaitsch": "Laval-le-Haut", "Altenreuth": "Vaurenard", "Crottendorf": "Courcelot", "Gemein": "Les Granges",
         "Theta": "Bellevue", "Hochtheta": "La Haute-Borne", "Neuenplos": "Le Petit-Essart", "Pechgraben": "La Tuilerie",
         "Obergräfenthal": "Valcreux", "Untergräfenthal": "Valcreux-le-Bas", "Heisenstein": "La Roche", "Lerchenhof": "L'Alouette",
         "Haselhof": "Les Noisetiers", "Forkenhof": "La Fourche", "Schaitz": "Champfleur", "Eselslohe": "L'Ânerie",
         "Eberhardsreuth": "Les Bruyères", "Hauenreuth": "Le Charme", "Dörflas": "Le Hameau", "Euben": "Les Étangs",
         "Buchhof": "La Hêtraie", "Muckenreuth": "Les Carrières", "Aichen": "Le Chêne", "Dreschenau": "Le Pré-Long",
         "Lichtentanne": "Les Sapins", "Martinsreuth": "Saint-Martin", "Hölle": "Le Trou d'Enfer", "Pferch": "La Bergerie"}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def step(text: str) -> None:
    print(text, flush=True)


def fetch(url: str, target: Path, sha256: str | None = None) -> None:
    if target.exists():
        return
    step(f"Téléchargement : {url}")
    with urllib.request.urlopen(url, timeout=120) as answer:
        data = answer.read()
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        sys.exit(f"{url} n'est pas le fichier attendu : rien n'est fait.")
    target.write_bytes(data)


def java(*args: str, cwd: Path) -> list[str]:
    """Java sans les options de l'environnement (un proxy, des certificats) : tout se passe sur la machine."""
    env = {k: v for k, v in os.environ.items() if k not in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS")}
    subprocess.run(["java", "-Xmx700M", "-DavoidMapPolling=true", "-Ddeletetmpfiles=true", "-DskipEncodingCheck=true",
                    "-cp", str(WORK / "brouter.jar"), *args],
                   cwd=cwd, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------------------------ le moteur
def relief(folder: Path) -> None:
    """Un relief de vallée, au format des relevés de la NASA (hgt) : bas près de la rivière et des villages, haut dans les bois."""
    size, south, west = 1201, 49, 11            # deux dalles d'un degré, à 3 secondes d'arc
    high = np.ones((2 * size - 1, size), bool)

    class Low(osmium.SimpleHandler):
        def way(self, w):
            t = w.tags
            if t.get("highway") in ("primary", "secondary", "residential", "motorway") or t.get("waterway") == "river":
                places = [(n.lat, n.lon) for n in w.nodes if n.location.valid()]
                for a, b in zip(places, places[1:]):
                    count = max(2, int(math.hypot((a[0] - b[0]) * 1200, (a[1] - b[1]) * 1200) * 2) + 1)
                    for k in range(count + 1):
                        i = round((a[0] + (b[0] - a[0]) * k / count - south) * 1200)
                        j = round((a[1] + (b[1] - a[1]) * k / count - west) * 1200)
                        if 0 <= i < 2 * size - 1 and 0 <= j < size:
                            high[i, j] = False

    Low().apply_file(str(OSM), locations=True)
    away = np.clip((distance_transform_edt(high, sampling=(92.6, 59.6)) - 150) / 1100, 0, 1)
    heights = gaussian_filter(64 + 95 * (away * away * (3 - 2 * away)), 2.0)
    folder.mkdir(exist_ok=True)
    for k in range(2):
        part = heights[k * (size - 1):k * (size - 1) + size][::-1]
        np.round(part).astype(">i2").tofile(folder / f"N{south + k}E0{west}.hgt")


def enrich(target: Path) -> None:
    """La carte du moteur, avec ce qui manque à cet extrait : la forêt, l'eau et le bruit autour des voies, les grands axes à
    traverser (les balises que brouter.de calcule), l'éclairage des villages, et l'état des chemins (au hasard, mais toujours
    le même)."""
    south, west, north, east = 49.90, 11.35, 50.15, 11.70
    high, wide = int((north - south) * 11132), int((east - west) * 7155)          # une case de 10 m
    at = lambda lon, lat: ((lon - west) / (east - west) * wide, (north - lat) / (north - south) * high)  # noqa: E731
    masks = {name: Image.new("1", (wide, high)) for name in ("forest", "river", "noise")}
    pens = {name: ImageDraw.Draw(mask) for name, mask in masks.items()}

    class Areas(osmium.SimpleHandler):
        def way(self, w):
            t, points = w.tags, [at(n.lon, n.lat) for n in w.nodes if n.location.valid()]
            if len(points) < 2:
                return
            if t.get("landuse") == "forest" or t.get("natural") == "wood":
                pens["forest"].polygon(points, fill=1)
            elif t.get("natural") == "water":
                pens["river"].polygon(points, fill=1)
            elif t.get("waterway") == "river":
                pens["river"].line(points, fill=1, width=3)
            elif t.get("highway") in ("motorway", "primary", "secondary"):
                pens["noise"].line(points, fill=1, width=3)

    Areas().apply_file(str(OSM), locations=True)
    near = {name: distance_transform_edt(~np.array(mask)) * 10 for name, mask in masks.items()}     # en mètres
    reach = {"forest": 5, "river": 60, "noise": 90}

    def share(name, points):
        rows = [near[name][min(high - 1, max(0, int(y))), min(wide - 1, max(0, int(x)))] for x, y in points]
        return sum(d <= reach[name] for d in rows) / len(rows)

    tags, busy, small = {}, set(), set()

    class Ways(osmium.SimpleHandler):
        def way(self, w):
            t = w.tags
            if "highway" not in t:
                return
            if "bridge" not in t and "tunnel" not in t:
                (busy if t["highway"] in ("primary", "secondary") else small).update(n.ref for n in w.nodes)
            points = [at(n.lon, n.lat) for n in w.nodes if n.location.valid()]
            fine = [(a[0] + (b[0] - a[0]) * k / 5, a[1] + (b[1] - a[1]) * k / 5) for a, b in zip(points, points[1:]) for k in range(5)]
            if not fine:
                return
            extra = {f"estimated_{name}_class": str(1 + round(5 * part)) for name in reach if (part := share(name, fine)) >= 0.1}
            if t["highway"] in ("residential", "living_street") and "lit" not in t:
                extra["lit"] = "yes"
            if t["highway"] == "track" and "tracktype" not in t and "surface" not in t:
                extra["tracktype"] = ("grade2", "grade2", "grade3", "grade4")[w.id % 4]
            tags[w.id] = extra

    Ways().apply_file(str(OSM), locations=True)
    crossed = busy & small
    with osmium.SimpleWriter(str(target)) as out:
        for item in osmium.FileProcessor(str(OSM)):
            if item.is_way() and tags.get(item.id):
                item = item.replace(tags={**dict(item.tags), **tags[item.id]})
            elif item.is_node() and item.id in crossed:
                item = item.replace(tags={**dict(item.tags), "estimated_crossing_class": "3"})
            out.add(item)


def build() -> None:
    """Les cartes de BRouter, fabriquées comme pour le monde entier (misc/scripts/mapcreation), sur ce petit bout."""
    if list((WORK / "segments").glob("*.rd5")):
        return
    step("Fabrication de la carte du moteur (une minute)…")
    relief(WORK / "hgt")
    tmp = WORK / "tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    for name in ("nodetiles", "waytiles", "waytiles55", "nodes55", "unodes55", "restrictions", "restrictions55", "segments"):
        (tmp / name).mkdir(parents=True)
    (WORK / "bef").mkdir(exist_ok=True)
    pbf = WORK / "extrait.osm.pbf"
    if not pbf.exists():
        enrich(pbf)
    java("btools.mapcreator.OsmFastCutter", "../lookups.dat", "nodetiles", "waytiles", "nodes55", "waytiles55", "bordernids.dat",
         "relations.dat", "restrictions.dat", "../all.brf", "../trekking.brf", "../softaccess.brf", "../extrait.osm.pbf", cwd=tmp)
    for tile in ("srtm_39_02", "srtm_39_03"):        # le relief, au format de BRouter (des dalles de cinq degrés)
        java("btools.mapcreator.ElevationRasterTileConverter", tile, "../hgt", "../bef", "3", cwd=tmp)
    java("btools.mapcreator.PosUnifier", "nodes55", "unodes55", "bordernids.dat", "bordernodes.dat", "../bef", "../bef", cwd=tmp)
    java("btools.mapcreator.WayLinker", "unodes55", "waytiles55", "bordernodes.dat", "restrictions.dat", "../lookups.dat", "../all.brf",
         "segments", "rd5", cwd=tmp)
    shutil.rmtree(WORK / "segments", ignore_errors=True)
    shutil.move(tmp / "segments", WORK / "segments")
    shutil.rmtree(tmp)


def prepare() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    fetch(EXTRACT, OSM)
    installer = (ROOT / "scripts/installer-parcours.sh").read_text(encoding="utf-8")
    version = re.search(r"^VERSION=(\S+)", installer, re.M)[1]
    archive = WORK / "brouter.zip"
    fetch(f"https://github.com/abrensch/brouter/releases/download/v{version}/brouter-{version}.zip", archive,
          re.search(r"^SHA256=\"?(\w+)", installer, re.M)[1])
    if not (WORK / "brouter.jar").exists():
        subprocess.run(["unzip", "-qoj", str(archive), "*-all.jar", "*/lookups.dat", "*/trekking.brf", "-d", str(WORK)], check=True)
        next(WORK.glob("brouter-*-all.jar")).rename(WORK / "brouter.jar")
    for name in ("all.brf", "softaccess.brf"):       # réservés à la fabrication des cartes : absents de l'archive
        fetch(f"https://raw.githubusercontent.com/abrensch/brouter/v{version}/misc/profiles2/{name}", WORK / name)
    build()
    (WORK / "profils").mkdir(exist_ok=True)
    shutil.copy(WORK / "lookups.dat", WORK / "profils")
    shutil.copy(ROOT / "foulee/parcours/foulee.brf", WORK / "profils")


# ------------------------------------------------------------------ le fond de carte
AREAS = {"farmland": "#eef0d5", "farm": "#eef0d5", "meadow": "#cdebb0", "grass": "#cdebb0", "scrub": "#c8d7ab", "forest": "#add19e",
         "wood": "#add19e", "residential": "#e0dfdf", "farmyard": "#f0dcc0", "industrial": "#ebdbe8", "commercial": "#f2dad9",
         "allotments": "#c9e1bf", "pitch": "#aae0cb", "water": "#aad3df", "basin": "#aad3df", "building": "#d9d0c9"}
ORDER = list(AREAS)
ROADS = {  # (rang, largeur, couleur, bord)
    "service": (1, 3, "#ffffff", "#c4c0b9"), "residential": (2, 5, "#ffffff", "#bbb7b0"), "living_street": (2, 5, "#ededed", "#bbb7b0"),
    "unclassified": (3, 5, "#ffffff", "#bbb7b0"), "tertiary": (4, 6.5, "#ffffff", "#9d9a94"),
    "secondary": (5, 7, "#f7fabf", "#8c9430"), "secondary_link": (5, 5, "#f7fabf", "#8c9430"),
    "primary": (6, 7.5, "#fcd6a4", "#a8752a"), "primary_link": (6, 5, "#fcd6a4", "#a8752a"),
    "motorway_link": (7, 5, "#e892a2", "#c24e6e"), "motorway": (8, 9, "#e892a2", "#c24e6e")}
TRACES = {"track": ("#a37a2a", 1.6, (9, 5)), "path": ("#e07a6c", 1.5, (4, 4)), "footway": ("#e07a6c", 1.5, (3, 3)),
          "cycleway": ("#5a6fe0", 1.4, (5, 4)), "steps": ("#e07a6c", 2.4, (2, 2))}


class Content(osmium.SimpleHandler):
    def __init__(self) -> None:
        super().__init__()
        self.areas, self.lines, self.places = [], [], []

    def node(self, n):
        name = NAMES.get(n.tags.get("name", ""))
        if n.tags.get("place") in ("village", "hamlet") and name:
            self.places.append((n.tags["place"] == "village", name, n.location.lon, n.location.lat))

    def way(self, w):
        t = w.tags
        points = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
        if len(points) < 2:
            return
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        box = min(xs), min(ys), max(xs), max(ys)
        kind = "building" if "building" in t else t.get("landuse") or t.get("natural") or t.get("leisure")
        if t.get("natural") == "water":
            kind = "water"
        if kind in AREAS and points[0] == points[-1]:
            self.areas.append((kind, points, box))
        line = t.get("highway") or ("rail" if t.get("railway") == "rail" else t.get("waterway"))
        if line in ROADS or line in TRACES or line in ("rail", "river", "stream"):
            self.lines.append((line, points, box, t.get("ref", "")))


def dashed(draw, points, fill, width, pattern):
    on, off = pattern
    left, drawing = on, True
    for a, b in zip(points, points[1:]):
        size, at = math.hypot(b[0] - a[0], b[1] - a[1]), 0.0
        while at < size:
            go = min(left, size - at)
            p, q = at / size, (at + go) / size
            if drawing:
                draw.line([(a[0] + (b[0] - a[0]) * p, a[1] + (b[1] - a[1]) * p),
                           (a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q)], fill=fill, width=width)
            at, left = at + go, left - go
            if left <= 0:
                drawing = not drawing
                left = on if drawing else off


class Tiles:
    """Des carreaux de 256 points, dessinés quatre fois plus grands puis réduits : nets même sur un écran fin."""
    SIDE, FINE = 512, 2

    def __init__(self) -> None:
        self.content = Content()
        self.content.apply_file(str(OSM), locations=True)
        self.content.areas.sort(key=lambda a: ORDER.index(a[0]))
        self.content.lines.sort(key=lambda line: ROADS.get(line[0], (0,))[0])
        self.names: dict[int, list] = {}

    @lru_cache(maxsize=4000)  # noqa: B019 (une seule carte, tant que le script tourne)
    def draw(self, z: int, x: int, y: int) -> bytes:
        n, side = 2 ** z, self.SIDE * self.FINE
        world = side * n

        def at(p):
            return ((p[0] + 180) / 360 * world - x * side,
                    (1 - math.asinh(math.tan(math.radians(p[1]))) / math.pi) / 2 * world - y * side)

        lat = lambda row: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * row / n))))  # noqa: E731
        west, east, north, south = x / n * 360 - 180, (x + 1) / n * 360 - 180, lat(y), lat(y + 1)
        margin = (east - west) * 0.15
        seen = lambda box: box[0] < east + margin and box[2] > west - margin and box[1] < north + margin and box[3] > south - margin  # noqa: E731
        image = Image.new("RGB", (side, side), "#f2efe9")
        draw = ImageDraw.Draw(image)
        px = side / 256 * (0.55 if z <= 12 else 0.75 if z == 13 else 1 if z == 14 else 1.35 if z == 15 else 1.8)
        for kind, points, box in self.content.areas:
            if seen(box) and not (kind == "building" and z < 14):
                draw.polygon([at(p) for p in points], fill=AREAS[kind], outline="#c4b8ac" if kind == "building" else None)
        lines = [(kind, [at(p) for p in points], ref) for kind, points, box, ref in self.content.lines if seen(box)]
        for kind, points, _ in lines:
            if kind in ("river", "stream"):
                draw.line(points, fill="#aad3df", width=round(px * (5 if kind == "river" else 1.4)), joint="curve")
            elif kind in TRACES and z >= 13:
                color, width, pattern = TRACES[kind]
                draw.line(points, fill="#f6f3ec", width=round(px * (width + 1.2)), joint="curve")
                dashed(draw, points, color, max(1, round(px * width)), [v * px * 0.8 for v in pattern])
            elif kind == "rail":
                draw.line(points, fill="#8d8d8d", width=round(px * 2.6))
                dashed(draw, points, "#ffffff", round(px * 1.3), (px * 6, px * 6))
        for edge in (True, False):
            for kind, points, _ in lines:
                if kind in ROADS and (z >= 13 or ROADS[kind][0] >= 3):
                    _, width, color, border = ROADS[kind]
                    size = max(1, round(px * width * (0.8 if z < 15 else 1) + (px * 1.3 if edge else 0)))
                    draw.line(points, fill=border if edge else color, width=size, joint="curve")
                    for p in (points[0], points[-1]):      # des bouts ronds : les tronçons se raccordent
                        draw.ellipse([p[0] - size / 2, p[1] - size / 2, p[0] + size / 2, p[1] + size / 2], fill=border if edge else color)
        self._labels(draw, at, side, px, z)
        out = io.BytesIO()
        image.resize((self.SIDE, self.SIDE), Image.LANCZOS).save(out, "PNG")
        return out.getvalue()

    def _names(self, z: int) -> list:
        """Les noms à écrire à ce zoom : les villages d'abord, et jamais deux noms l'un sur l'autre."""
        if z not in self.names:
            kept, boxes, scale = [], [], 256 * 2 ** z
            for village, name, lon, lat in sorted(self.content.places, key=lambda p: not p[0]):
                if z < 12 or (z < 14 and not village):
                    continue
                size = (12.5 if village else 10) + (1.5 if z >= 15 else 0)
                x = (lon + 180) / 360 * scale
                y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * scale
                w, h = len(name) * size * 0.32, size * 0.75
                if all(abs(x - a) > w + c or abs(y - b) > h + d for a, b, c, d in boxes):
                    boxes.append((x, y, w, h))
                    kept.append((village, name, lon, lat, size))
            self.names[z] = kept
        return self.names[z]

    def _labels(self, draw, at, side: int, px: float, z: int) -> None:
        for village, name, lon, lat, base in self._names(z):
            size = round(side / 256 * base)
            cx, cy = at((lon, lat))
            if -side * 0.6 < cx < side * 1.6 and -size * 2 < cy < side + size * 2:
                draw.text((cx, cy), name, font=ImageFont.truetype(FONT, size), fill="#3c3c3c" if village else "#6a6a6a", anchor="mm",
                          stroke_width=round(side / 256 * 1.8), stroke_fill="#ffffffd0")


# De quoi s'arrêter, dans les villages inventés : (le village, ce que c'est, son nom)
STOPS = [("Saint-Aubin", {"amenity": "drinking_water"}, "Fontaine de la place"), ("Vieux-Moutiers", {"landuse": "cemetery"}, ""),
         ("Les Essarts", {"amenity": "drinking_water"}, ""), ("Les Essarts", {"amenity": "toilets"}, ""),
         ("Les Bruyères", {"tourism": "viewpoint"}, "Table d'orientation"), ("Laval-le-Haut", {"tourism": "viewpoint"}, "Belvédère"),
         ("Le Pré-Long", {"amenity": "drinking_water"}, "Source du Pré-Long"), ("Le Chêne", {"tourism": "viewpoint"}, ""),
         ("La Tuilerie", {"landuse": "cemetery"}, ""), ("Le Trou d'Enfer", {"tourism": "viewpoint"}, "Le Saut")]


def around(content: Content, south: float, west: float, north: float, east: float) -> list[dict]:
    """Ce que rendrait un serveur Overpass (foulee/parcours/alentours.py) pour ce rectangle."""
    runnable = {"track", "path", "footway", "cycleway", "residential", "living_street", "unclassified"}
    busy = {"tertiary", "secondary", "primary", "service"}
    out = [{"type": "way", "id": k, "tags": {"highway": kind}, "nodes": [round(lat * 1e7) * 10 ** 10 + round(lon * 1e7) for lon, lat in points], "geometry": [{"lat": lat, "lon": lon} for lon, lat in points]}
           for k, (kind, points, box, _) in enumerate(content.lines)
           if kind in runnable | busy and box[0] <= east and box[2] >= west and box[1] <= north and box[3] >= south]
    where = {name: (lat, lon) for _, name, lon, lat in content.places}
    for k, (village, tags, name) in enumerate(STOPS):
        lat, lon = where[village]
        # au bord de la voie la plus proche, pas au milieu d'un champ
        lat, lon = min(((p[1], p[0]) for kind, points, *_ in content.lines if kind in runnable for p in points),
                       key=lambda p: abs(math.hypot(p[0] - lat, (p[1] - lon) * 0.64) - 0.0012 * (k % 3)))
        if south <= lat < north and west <= lon < east:
            out.append({"type": "node", "id": 10 ** 9 + k, "lat": lat, "lon": lon, "tags": {**tags, **({"name": name} if name else {})}})
    return out


class Handler(BaseHTTPRequestHandler):
    tiles: Tiles

    def do_POST(self):  # noqa: N802
        query = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())["data"][0]
        box = [float(x) for x in re.search(r"bbox:([^\]]+)", query)[1].split(",")]
        body = json.dumps({"elements": around(self.tiles.content, *box)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        z, x, y = (int(v) for v in re.fullmatch(r"/(\d+)/(\d+)/(\d+)(?:\.png)?", self.path.partition("?")[0]).groups())
        body = self.tiles.draw(z, x, y)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    prepare()
    step("Lecture de la carte…")
    Handler.tiles = Tiles()
    environment = {k: v for k, v in os.environ.items() if k not in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS")}
    engine = subprocess.Popen(["java", "-Xmx384M", "-DmaxRunningTime=20", "-cp", "brouter.jar", "btools.server.RouteServer", "segments",
                               "profils", "aucun", str(ENGINE_PORT), "2", "127.0.0.1"], cwd=WORK, env=environment,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    step(f"prêt : moteur http://127.0.0.1:{ENGINE_PORT}, fond de carte http://127.0.0.1:{TILES_PORT}")
    try:
        ThreadingHTTPServer(("127.0.0.1", TILES_PORT), Handler).serve_forever()
    finally:
        engine.terminate()
