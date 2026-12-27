"""La géométrie des parcours : distances, appartenance à une zone, simplification, dénivelé.

Des points (latitude, longitude[, altitude]) en degrés ; à l'échelle d'une sortie, la Terre se traite comme un plan : la
distance est juste à moins de 0,1 % près, et bien plus vite calculée (un parcours en compte des centaines, une recherche
en essaie des centaines)."""
from __future__ import annotations

import math
from bisect import bisect
from collections.abc import Sequence

M_LAT = 111_195.0            # mètres dans un degré de latitude (Terre de 6 371 km de rayon)
CLIMB_STEP = 3.0             # un relief de moins de 3 m est un bruit de la carte d'altitude, pas une côte
SLOPE_STEP, SLOPE_OVER = 50.0, 150.0     # la pente se lit tous les 50 m, sur 150 m : la carte est trop grossière pour moins
CORNER_M, CORNER_DEG = 30.0, 50.0        # un virage : plus de 50° entre le cap des 30 m d'avant et celui des 30 m d'après

Point = Sequence[float]


def metres(a: Point, b: Point) -> float:
    kx = M_LAT * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * M_LAT, (a[1] - b[1]) * kx)


def between(a: Point, b: Point, t: float) -> tuple[float, float]:
    """Le point à la part ``t`` du segment ab."""
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def length(points: Sequence[Point]) -> float:
    return sum(metres(a, b) for a, b in zip(points, points[1:]))


def inside(point: Point, polygon: Sequence[Point]) -> bool:
    """Le point est-il dans le contour ? (nombre impair de bords croisés en partant vers l'est)"""
    lat, lon = point[0], point[1]
    found = False
    for i in range(len(polygon)):
        a, b = polygon[i - 1], polygon[i]
        if (a[0] > lat) != (b[0] > lat) and lon < (b[1] - a[1]) * (lat - a[0]) / (b[0] - a[0]) + a[1]:
            found = not found
    return found


def _side(a: Point, b: Point, c: Point) -> float:
    return (b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1])


def crosses(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Les segments ab et cd se coupent-ils (hors de leurs bouts) ?"""
    return _side(a, b, c) * _side(a, b, d) < 0 and _side(c, d, a) * _side(c, d, b) < 0


def self_crossing(polygon: Sequence[Point]) -> bool:
    n = len(polygon)
    edges = [(polygon[i], polygon[(i + 1) % n]) for i in range(n)]
    return any(crosses(*edges[i], *edges[j]) for i in range(n) for j in range(i + 1, n))


def area_km2(polygon: Sequence[Point]) -> float:
    kx = M_LAT * math.cos(math.radians(polygon[0][0]))
    total = sum(polygon[i - 1][1] * polygon[i][0] - polygon[i][1] * polygon[i - 1][0] for i in range(len(polygon)))
    return abs(total) / 2 * kx * M_LAT / 1e6


def roundness(points: Sequence[Point]) -> float:
    """1 : un rond ; 0 : un aller-retour. (la surface du tour, rapportée à celle d'un rond de même longueur)"""
    around = length(points) / 1000
    return 4 * math.pi * area_km2(points) / around ** 2 if around else 0.0


def bounds(points: Sequence[Point]) -> tuple[float, float, float, float]:
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return min(lats), min(lons), max(lats), max(lons)


def simplify(points: Sequence[Point], tolerance_m: float) -> list[Point]:
    """Moins de points pour la même forme (Douglas-Peucker, sans récursion : un tracé peut en avoir des milliers)."""
    if len(points) < 3:
        return list(points)
    kx = M_LAT * math.cos(math.radians(points[0][0]))
    flat = [(p[1] * kx, p[0] * M_LAT) for p in points]
    keep = {0, len(points) - 1}
    todo = [(0, len(points) - 1)]
    while todo:
        first, last = todo.pop()
        (x1, y1), (x2, y2) = flat[first], flat[last]
        dx, dy = x2 - x1, y2 - y1
        size = dx * dx + dy * dy
        worst, at = tolerance_m, None
        for i in range(first + 1, last):
            x, y = flat[i]
            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / size)) if size else 0.0
            away = math.hypot(x - x1 - t * dx, y - y1 - t * dy)
            if away > worst:
                worst, at = away, i
        if at is not None:
            keep.add(at)
            todo += [(first, at), (at, last)]
    return [points[i] for i in sorted(keep)]


def resample(points: Sequence[Point], step_m: float) -> list[tuple[float, float]]:
    """Un point tous les ``step_m`` mètres le long du tracé (le dernier compris)."""
    if not points:
        return []
    out = [(points[0][0], points[0][1])]
    left = step_m
    for a, b in zip(points, points[1:]):
        size = metres(a, b)
        at = left
        while at < size:
            t = at / size
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            at += step_m
        left = at - size
    out.append((points[-1][0], points[-1][1]))
    return out


def dense(points: Sequence[Point], step_m: float) -> list[tuple[float, float, float | None]]:
    """Le même tracé, sans deux points à plus de ``step_m`` l'un de l'autre (l'altitude suit la pente)."""
    out = [(points[0][0], points[0][1], points[0][2])] if points else []
    for a, b in zip(points, points[1:]):
        parts = max(1, math.ceil(metres(a, b) / step_m))
        for k in range(1, parts + 1):
            t = k / parts
            alt = b[2] if t == 1 or a[2] is None or b[2] is None else round(a[2] + (b[2] - a[2]) * t, 1)
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, alt))
    return out


def circle(center: Point, radius_m: float, corners: int = 36) -> list[tuple[float, float]]:
    """Un cercle, en ligne brisée tracée juste dehors : aucun point du cercle n'en sort."""
    reach = radius_m / math.cos(math.pi / corners) / M_LAT
    kx = math.cos(math.radians(center[0]))
    return [(center[0] + reach * math.cos(2 * math.pi * k / corners), center[1] + reach * math.sin(2 * math.pi * k / corners) / kx)
            for k in range(corners)]


def bearing(a: Point, b: Point) -> float:
    """Le cap de a vers b, en degrés : 0 nord, 90 est…"""
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360


def corners(points: Sequence[Point]) -> int:
    """Combien de fois le tracé change de direction : un coin de rue compte, une route qui serpente non."""
    step = CORNER_M / 3
    marks = resample(points, step)
    if len(marks) < 8:
        return 0
    kx = math.cos(math.radians(marks[0][0]))
    limit = math.cos(math.radians(CORNER_DEG))
    found, turning = 0, False
    for a, b, c in zip(marks, marks[3:], marks[6:]):
        ux, uy, vx, vy = (b[1] - a[1]) * kx, b[0] - a[0], (c[1] - b[1]) * kx, c[0] - b[0]
        sharp = ux * vx + uy * vy < limit * math.hypot(ux, uy) * math.hypot(vx, vy)
        found += sharp and not turning               # tant que ça tourne, c'est le même virage
        turning = sharp
    return found


def bends(points: Sequence[Point]) -> list[int]:
    """À chaque point, 1 si le tracé y tourne franchement (CORNER_DEG) : moins fin que ``corners``, mais il s'additionne."""
    if len(points) < 3:
        return [0] * len(points)
    kx = math.cos(math.radians(points[0][0]))
    limit = math.cos(math.radians(CORNER_DEG))
    out = [0]
    for a, b, c in zip(points, points[1:], points[2:]):
        ux, uy, vx, vy = (b[1] - a[1]) * kx, b[0] - a[0], (c[1] - b[1]) * kx, c[0] - b[0]
        out.append(int(ux * vx + uy * vy < limit * math.hypot(ux, uy) * math.hypot(vx, vy)))
    return [*out, 0]


def heights(points: Sequence[Point], step_m: float = SLOPE_STEP) -> list[float]:
    """L'altitude tous les ``step_m`` mètres le long du tracé, départ compris ; vide : la carte ne l'a pas."""
    levels = filled([p[2] if len(p) > 2 else None for p in points])
    if levels is None:
        return []
    out, run, goal = [levels[0]], 0.0, step_m
    for i in range(1, len(points)):
        size = metres(points[i - 1], points[i])
        while size and goal <= run + size:
            out.append(levels[i - 1] + (levels[i] - levels[i - 1]) * (goal - run) / size)
            goal += step_m
        run += size
    return out


def slopes(points: Sequence[Point]) -> list[float]:
    """La pente (%) à chaque pas de 50 m : du premier au dernier, sur les 150 m qui l'entourent."""
    levels = heights(points)
    reach = round(SLOPE_OVER / SLOPE_STEP)
    if len(levels) <= reach:
        return []
    found = [(levels[i + reach] - levels[i]) / SLOPE_OVER * 100 for i in range(len(levels) - reach)]
    return [found[max(0, min(len(found) - 1, i - reach // 2))] for i in range(len(levels) - 1)]


def filled(altitudes: Sequence[float | None]) -> list[float] | None:
    """Les altitudes, les trous comblés entre leurs voisines (un bout tracé tout droit n'en a pas) ; None : aucune."""
    known = [i for i, z in enumerate(altitudes) if z is not None]
    if not known:
        return None
    out = list(altitudes)
    for i in range(len(out)):
        if out[i] is None:
            at = bisect(known, i)
            before, after = known[at - 1] if at else None, known[at] if at < len(known) else None
            if before is None or after is None:
                out[i] = altitudes[after if before is None else before]
            else:
                out[i] = altitudes[before] + (altitudes[after] - altitudes[before]) * (i - before) / (after - before)
    return out


def climb(altitudes: Sequence[float]) -> tuple[float, float]:
    """(D+, D-) en mètres : la pente ne change de sens qu'après 3 m, sinon le bruit de la carte ferait des côtes."""
    if not altitudes:
        return 0, 0
    total = {1: 0.0, -1: 0.0}
    turn = top = altitudes[0]           # le dernier retournement, et le point le plus avancé depuis
    trend = 0
    for z in altitudes[1:]:
        if not trend:
            if abs(z - turn) >= CLIMB_STEP:
                trend, top = (1 if z > turn else -1), z
        elif (z - top) * trend > 0:
            top = z
        elif (top - z) * trend >= CLIMB_STEP:
            total[trend] += abs(top - turn)
            turn, top, trend = top, z, -trend
    if trend:
        total[trend] += abs(top - turn)
    return total[1], total[-1]
