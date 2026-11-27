"""The map itself: hex grid, land and water, relief, land cover, emirates, communities and districts, wadis and
lakes of the United Arab Emirates.

Also saves interim "_world" (grid + projection + per-cell emirate/community/water/cover) so the other builders can
drop their data onto the same hexes.
"""

from __future__ import annotations

import math
from collections import Counter, deque

from ..core.geo import AE_ALBERS, AE_LAT, AE_LON, Albers, MapProjection, Shape, ShapeIndex
from ..core.hexgrid import SQRT3, HexGrid
from ..core.i18n import official_name
from ..core.store import load_interim, save_interim, write_web

REQUIRES = ["ae_geo_admin", "ae_geo_ne", "ae_geo_etopo", "ae_geo_worldcover", "ae_osm", "ae_osm_land"]
PRODUCES = ["_world", "world.json"]

HEX_RADIUS_KM = 2.5
MARGIN_KM = 0.0  # the map window (core.geo AE_LON / AE_LAT) already holds the neighbours and the Gulf

# Cell owner codes (besides emirate index >= 0)
WATER, FOREIGN = -1, -2

# --- tables (written to world.json so the frontend and the Almanac read one definition) --------------------------

LAND, OCEAN, COAST, LAKE = range(4)
TIDAL_SEA_SHARE = 0.5  # share of ETOPO samples below 0 m that keeps a sea-centred hex as water
COAST_DEPTH_M = -20  # the Gulf is shallow: deeper than this and away from land is "open sea"
LAKE_SHARE = 0.5  # WorldCover water share of a hex's land points that makes it a lake hex
WATER_TABLE = [
    {"id": LAND, "name": "Land", "rule": "At least 4 of the hex's 7 sample points (centre + 6) fall on an emirate "
     "(geoBoundaries) or a neighbouring country (Natural Earth), unless the centre is sea and the ETOPO 2022 mean is "
     "at or below sea level, or at least half its ETOPO samples are."},
    {"id": OCEAN, "name": "Open sea", "color": "#1b4a6b", "rule": "Gulf or Gulf of Oman water deeper than 20 m and "
     "not next to land."},
    {"id": COAST, "name": "Coastal water", "color": "#2f8fb0", "rule": "Sea next to a land hex, or shallower than 20 m "
     "(ETOPO 2022 mean). Creeks and lagoons are coastal water."},
    {"id": LAKE, "name": "Lake", "color": "#3a86b8", "rule": "At least half of the hex's land-cover points are "
     "permanent water (ESA WorldCover 2021) and the water surface is above sea level (ETOPO 2022). A lake hex next "
     "to the sea is a lagoon (coastal water)."},
]
WATER_NOTE = (
    "Emirate outlines (geoBoundaries ADM1, from OpenStreetMap) and Natural Earth 1:10m country outlines do not meet "
    "exactly. A sea hex whose ETOPO 2022 mean is above sea level (and under half of its samples below it) becomes "
    "land when at least 4 of its 6 neighbours are land, or when it touches both emirate and foreign land; it takes "
    "the neighbours' majority owner. Islands and spits narrower than a hex (Palm Jumeirah, Saadiyat, the Gulf "
    "islands) are drawn as outlines over the hexes (world.json spits). The islands of Abu Musa, Greater Tunb and "
    "Lesser Tunb are drawn as hexes of Sharjah and Ras Al Khaimah, as on the official map of the UAE. A sea hex's "
    "elevation is the mean of its ETOPO samples below sea level (its water depth)."
)

FLAT, HILLS, MOUNTAINS, PEAKS = range(4)
LAND_MIN_ALT_M = -30  # ETOPO samples below this inside a land hex are treated as sea floor
HILLS_STD_M, MOUNTAINS_STD_M, MOUNTAINS_MEAN_M, PEAKS_MAX_M = 28.0, 110.0, 750.0, 9999.0  # no snow line in the UAE
RELIEF_TABLE = [
    {"id": FLAT, "name": "Flat", "rule": f"Elevation standard deviation inside the hex under {HILLS_STD_M:g} m."},
    {"id": HILLS, "name": "Dunes and hills", "rule": f"Elevation standard deviation of {HILLS_STD_M:g} m or more "
     "(dune fields, gravel plains, low ridges)."},
    {"id": MOUNTAINS, "name": "Mountains", "rule": f"Elevation standard deviation of {MOUNTAINS_STD_M:g} m or more, "
     f"or mean elevation of {MOUNTAINS_MEAN_M:,.0f} m or more (the Hajar Mountains)."},
    {"id": PEAKS, "name": "Peaks", "rule": "Not used in the UAE: its highest summit, Jebel Jais, is 1,934 m and "
     "carries no permanent snow."},
]
RELIEF_NOTE = (
    "From ETOPO 2022 samples (15 arc-second, about 460 m by 410 m, roughly 80 per hex) at -30 m or higher, so "
    "creeks and sea floor do not count; all samples are used if none qualify. Water hexes are always flat. "
    "A hex whose lower 60% of samples is flat lowland (spread under 15 m, under 300 m) is eased one class."
)

URBAN_MIN_PCT = 28
# id, key, name, colour, WorldCover codes, rule. Ids are fixed by docs/DATA_CONTRACTS.md. Ids 1, 2, 5 and 11 stay
# in the table (the contract fixes the ids) but no UAE hex gets them.
COVER = [
    (1, "forest_deciduous", "Broadleaf trees", "#4f7a35", [10], "Not used in the UAE."),
    (2, "forest_evergreen", "Conifer forest", "#2f5a3a", [10], "Not used in the UAE."),
    (3, "forest_mixed", "Trees and date palms", "#4d7f45", [10], "Tree cover (WorldCover 10) is the largest group: "
     "date plantations, ghaf and acacia woodland, planted parks."),
    (4, "scrub", "Desert scrub", "#a99a62", [20], "Shrubland (WorldCover 20) is the largest group."),
    (5, "grassland", "Mountain meadows", "#9fb35a", [30, 100], "Not used in the UAE."),
    (6, "pasture", "Grass and lawns", "#b8b57a", [30], "Grassland (WorldCover 30) is the largest group: irrigated "
     "lawns, parks and golf courses, sparse desert grass."),
    (7, "cropland", "Farmland", "#a9b560", [40], "Cropland (WorldCover 40) is the largest group: irrigated farms "
     "and plantations."),
    (8, "wetland", "Mangroves and tidal flats", "#4f8a6e", [90, 95], "Herbaceous wetland (WorldCover 90) or "
     "mangroves (95) is the largest group."),
    (9, "urban", "Built-up", "#cfc6b2", [50], f"Built-up land (WorldCover 50) is {URBAN_MIN_PCT}% or more of the "
     "hex's land, whatever else is there."),
    (10, "barren", "Sand and rock", "#d6c08e", [60], "Bare or sparse vegetation (60: sand, dunes, gravel, rock) "
     "is the largest group."),
    (11, "ice", "Snow and ice", "#e8eef2", [70], "Not used in the UAE."),
]
COVER_NOTE = (
    "From ESA WorldCover 2021 (read at 1/375 degree, about 300 m by 270 m), sampled on a 300 m lattice inside each "
    "hex (about 90 points). Water and no-data points are ignored; shares are of the remaining land points, rounded "
    "to whole percent, and the built-up threshold is applied to the rounded share. Neighbouring countries get a "
    "cover class for the map art; their shares (pct) stay 0."
)
WC_GROUPS = {"forest": (10,), "scrub": (20,), "grass": (30, 100), "crop": (40,), "wetland": (90, 95),
             "barren": (60,), "ice": (70,)}
GROUP_ID = {"scrub": 4, "crop": 7, "wetland": 8, "barren": 10, "ice": 11}
URBAN_ID = 9
MOUNTAIN_GRASS_M = 900
PCT = {"forest": (10,), "crop": (40,), "pasture": (), "grass": (), "shrub": (20,), "wetland": (90, 95),
       "developed": (50,)}
LATTICE_KM = 0.3

# Wadis (named, long OSM waterways) drawn as river lines.
WADI_MIN_KM = 12.0  # a chain of same-named wadi ways shorter than this is not drawn

# Lakes and spits drawn as outlines over the hexes.
LAKE_MIN_KM2 = 0.5  # in the UAE; lakes abroad need FOREIGN_LAKE_MIN_KM2
FOREIGN_LAKE_MIN_KM2 = 4.0
SPIT_MIN_KM2 = 0.25
SPIT_RES_KM = 0.1

# Islands the UAE counts as its own (official map of the UAE): name, lon, lat, emirate code.
OFFICIAL_ISLANDS = [("Abu Musa", 55.0300, 25.8747, "03"), ("Greater Tunb", 55.3114, 26.2594, "06"),
                    ("Lesser Tunb", 55.1417, 26.2406, "06")]

# OSM admin levels kept as counties: Dubai communities, city districts, Abu Dhabi regions.
COUNTY_LEVELS = {10: "community", 8: "district", 6: "region"}


def classify_relief(mean: float, std: float, emax: float) -> int:
    if std >= MOUNTAINS_STD_M or mean >= MOUNTAINS_MEAN_M:
        return PEAKS if emax >= PEAKS_MAX_M else MOUNTAINS
    if std >= HILLS_STD_M:
        return HILLS
    return FLAT


def is_valley_floor(samples: list) -> bool:
    """True when the lower 60% of a hex's land samples is flat lowland (within 15 m, under 300 m): the hex is mostly
    valley floor even if a scarp at its edge makes the whole hex's spread look hilly."""
    if len(samples) < 10:
        return False
    v = sorted(samples)
    lo = v[: max(3, int(len(v) * 0.6))]
    return lo[-1] < 300 and lo[-1] - lo[0] < 15


def dominant_cover(counts: Counter, land: int, elev: float) -> int:
    """Cover id for a hex from its WorldCover class counts (land = points that are not water or no-data)."""
    if not land:
        return 0
    if round(100 * counts[50] / land) >= URBAN_MIN_PCT:  # same rounding as pct.developed
        return URBAN_ID
    best, best_n = None, 0
    for g, codes in WC_GROUPS.items():  # dict order breaks ties
        n = sum(counts[c] for c in codes)
        if n > best_n:
            best, best_n = g, n
    if best is None:
        return 0  # only built-up land below the urban threshold
    if best == "forest":
        return 3
    if best == "grass":
        return 5 if elev >= MOUNTAIN_GRASS_M else 6
    return GROUP_ID[best]


def land_pct(counts: Counter, land: int, elev: float) -> dict[str, int]:
    """Shares (0..100) of a hex's land points. WorldCover grassland counts as pasture below MOUNTAIN_GRASS_M and as
    grass above it."""
    out = {k: round(100 * sum(counts[c] for c in codes) / land) for k, codes in PCT.items()}
    grass = round(100 * (counts[30] + counts[100]) / land)
    out["grass" if elev >= MOUNTAIN_GRASS_M else "pasture"] = grass
    return out




# --- geometry helpers -------------------------------------------------------------------------------------------


def inscribed_window(albers: Albers, lon=AE_LON, lat=AE_LAT, n: int = 200) -> tuple[float, float, float, float]:
    """(min_x, min_y, max_x, max_y) in Albers km of the largest axis-aligned rectangle inside the lon/lat window
    (its edges sampled `n` times), so every map hex lies where the gridded sources have data."""
    west = [albers(lon[0], lat[0] + (lat[1] - lat[0]) * k / n)[0] for k in range(n + 1)]
    east = [albers(lon[1], lat[0] + (lat[1] - lat[0]) * k / n)[0] for k in range(n + 1)]
    south = [albers(lon[0] + (lon[1] - lon[0]) * k / n, lat[0])[1] for k in range(n + 1)]
    north = [albers(lon[0] + (lon[1] - lon[0]) * k / n, lat[1])[1] for k in range(n + 1)]
    return max(west), max(south), min(east), min(north)


def simplify(points: list[tuple[float, float]], min_km: float) -> list[tuple[float, float]]:
    out = [points[0]]
    for p in points[1:-1]:
        if math.dist(p, out[-1]) >= min_km:
            out.append(p)
    out.append(points[-1])
    return out


def douglas_peucker(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker simplification of an open polyline (iterative)."""
    if len(pts) < 3:
        return list(pts)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy)
        best, best_d = -1, tol
        for k in range(a + 1, b):
            px, py = pts[k]
            d = abs(dy * (px - ax) - dx * (py - ay)) / L if L else math.hypot(px - ax, py - ay)
            if d > best_d:
                best, best_d = k, d
        if best >= 0:
            keep[best] = True
            stack += [(a, best), (best, b)]
    return [p for p, k in zip(pts, keep) if k]


def chaikin_closed(ring: list[tuple[float, float]], rounds: int = 2) -> list[tuple[float, float]]:
    """Corner-cutting smoothing of a closed ring (no repeated end point)."""
    for _ in range(rounds):
        out = []
        n = len(ring)
        for k in range(n):
            (x0, y0), (x1, y1) = ring[k], ring[(k + 1) % n]
            out += [(0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1), (0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1)]
        ring = out
    return ring


def ring_area(ring: list[tuple[float, float]]) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))


def trace_rings(pixels: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """Outlines of a set of raster pixels (row, col) as closed rings of pixel-corner vertices (row, col), outer
    rings and holes alike, with the pixels on the left of each directed edge. Diagonal touches split rings."""
    nxt: dict[tuple[int, int], list[tuple[int, int]]] = {}

    def edge(a, b):
        nxt.setdefault(a, []).append(b)

    for r, c in pixels:
        if (r - 1, c) not in pixels:
            edge((r, c + 1), (r, c))  # top edge, running west
        if (r + 1, c) not in pixels:
            edge((r + 1, c), (r + 1, c + 1))  # bottom edge, running east
        if (r, c - 1) not in pixels:
            edge((r, c), (r + 1, c))  # left edge, running south
        if (r, c + 1) not in pixels:
            edge((r + 1, c + 1), (r, c + 1))  # right edge, running north
    rings = []
    while nxt:
        start = next(iter(nxt))
        ring = [start]
        prev, cur = None, start
        while True:
            outs = nxt.get(cur)
            if not outs:
                break
            if len(outs) > 1 and prev is not None:
                # Saddle vertex: turn so that the pixel stays on the left (take the sharpest left turn).
                din = (cur[0] - prev[0], cur[1] - prev[1])
                outs.sort(key=lambda o: _turn(din, (o[0] - cur[0], o[1] - cur[1])))
            nb = outs.pop(0)
            if not outs:
                del nxt[cur]
            prev, cur = cur, nb
            if cur == start:
                break
            ring.append(cur)
        if len(ring) >= 4:
            rings.append(ring)
    return rings


def _turn(din, dout) -> int:
    """0 for a left turn, 1 straight, 2 right (in row/col space with rows down, as seen on screen)."""
    cross = din[1] * dout[0] - din[0] * dout[1]
    return 0 if cross < 0 else 1 if cross == 0 else 2


def components(pixels: set[tuple[int, int]]) -> list[set[tuple[int, int]]]:
    """4-connected components of a pixel set."""
    seen: set = set()
    out = []
    for p in pixels:
        if p in seen:
            continue
        comp = {p}
        seen.add(p)
        q = deque([p])
        while q:
            r, c = q.popleft()
            for nb in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if nb in pixels and nb not in seen:
                    seen.add(nb)
                    comp.add(nb)
                    q.append(nb)
        out.append(comp)
    return out


def rasterise_in_cells(shapes: list[Shape], cells: set[int], grid: HexGrid, res: float) -> set[tuple[int, int]]:
    """Pixels (row, col) of a `res`-km raster whose centre lies inside any of `shapes` (union; each shape even-odd)
    and inside one of `cells`. Scanline fill: only the rows and columns of those cells are visited."""
    if not cells:
        return set()
    R = grid.radius
    boxes = {}
    for i in cells:
        cx, cy = grid.center(*grid.col_row(i))
        boxes[i] = (int((cx - R) / res), int((cx + R) / res) + 1, int((cy - R) / res), int((cy + R) / res) + 1)
    rows_needed = {r for b in boxes.values() for r in range(b[2], b[3] + 1)}
    y_lo, y_hi = min(rows_needed) * res, (max(rows_needed) + 1) * res
    x_lo = min(b[0] for b in boxes.values()) * res
    x_hi = (max(b[1] for b in boxes.values()) + 1) * res
    # Crossings per row per shape (so overlapping shapes add up instead of cancelling).
    cross: dict[int, dict[int, list[float]]] = {}
    for k, sh in enumerate(shapes):
        x0, y0, x1, y1 = sh.bbox
        if x1 < x_lo or x0 > x_hi or y1 < y_lo or y0 > y_hi:
            continue
        for ring in sh.rings:
            for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
                if ay == by:
                    continue
                lo, hi = (ay, by) if ay < by else (by, ay)
                for r in range(max(int(lo / res - 0.5) + 1, 0), int(hi / res - 0.5) + 1):
                    if r not in rows_needed:
                        continue
                    y = (r + 0.5) * res
                    if lo <= y < hi:
                        cross.setdefault(r, {}).setdefault(k, []).append(ax + (y - ay) * (bx - ax) / (by - ay))
    spans: dict[int, list[tuple[float, float]]] = {}
    for r, per in cross.items():
        sp = []
        for xs in per.values():
            xs.sort()
            sp += [(xs[j], xs[j + 1]) for j in range(0, len(xs) - 1, 2)]
        spans[r] = sorted(sp)
    out = set()
    for i, (c0, c1, r0, r1) in boxes.items():
        for r in range(r0, r1 + 1):
            sp = spans.get(r)
            if not sp:
                continue
            y = (r + 0.5) * res
            for a, b in sp:
                if b < c0 * res or a > (c1 + 1) * res:
                    continue
                for c in range(max(c0, int(a / res - 0.5) + 1), min(c1, int(b / res - 0.5)) + 1):
                    if grid.cell_at((c + 0.5) * res, y) == i:
                        out.add((r, c))
    return out


def clip_segment(p, q, w, h):
    """Liang-Barsky: the part of segment p->q inside [0,w]x[0,h], or None."""
    (x0, y0), (x1, y1) = p, q
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for pk, qk in ((-dx, x0), (dx, w - x0), (-dy, y0), (dy, h - y0)):
        if pk == 0:
            if qk < 0:
                return None
            continue
        t = qk / pk
        if pk < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    return (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)


def clip_polyline(pts, w, h) -> list[list[tuple[float, float]]]:
    """Split a polyline into the pieces that lie inside the map rectangle."""
    pieces, cur = [], []
    for p, q in zip(pts, pts[1:]):
        seg = clip_segment(p, q, w, h)
        if seg is None:
            if len(cur) >= 2:
                pieces.append(cur)
            cur = []
            continue
        a, b = seg
        if cur and math.dist(cur[-1], a) < 1e-9:
            cur.append(b)
        else:
            if len(cur) >= 2:
                pieces.append(cur)
            cur = [a, b]
        if b != q:  # left the map inside this segment
            pieces.append(cur)
            cur = []
    if len(cur) >= 2:
        pieces.append(cur)
    return pieces


def hex_lattice(radius: float, step: float) -> list[tuple[float, float]]:
    """Offsets of a square lattice (spacing `step`) that fall inside a pointy-top hex."""
    half_w = SQRT3 / 2 * radius
    n = int(radius // step) + 1
    out = []
    for iy in range(-n, n + 1):
        for ix in range(-n, n + 1):
            x, y = (ix + 0.5) * step, (iy + 0.5) * step
            if abs(x) <= half_w and abs(y) <= radius - abs(x) / SQRT3:
                out.append((x, y))
    return out


def majority(values: list, centre) -> object:
    """Most common value; ties go to `centre` if it is among the tied, else to the first seen."""
    counts = Counter(values)
    top = max(counts.values())
    tied = [v for v in counts if counts[v] == top]
    return centre if centre in tied else tied[0]


def river_chains(reaches: list[dict]) -> list[list[dict]]:
    """Group HydroRIVERS reaches into main-stem chains: at each confluence the upstream reach with the largest
    catchment continues the river, the others end there as tributaries. Each chain runs source -> mouth."""
    by_id = {r["id"]: r for r in reaches}
    ups: dict[int, list[dict]] = {}
    for r in reaches:
        if r["next"] in by_id:
            ups.setdefault(r["next"], []).append(r)
    main_up = {rid: max(lst, key=lambda u: (u["upland_km2"], -u["id"]))["id"] for rid, lst in ups.items()}
    chains = []
    for r in reaches:
        if main_up.get(r["next"]) == r["id"] and r["next"] in by_id:
            continue  # not a head: it continues into its downstream reach's chain from above
        # r is the lowest reach of a chain (an outlet, or a tributary's last reach): walk upstream along main_up.
        chain = [r]
        while chain[-1]["id"] in main_up:
            chain.append(by_id[main_up[chain[-1]["id"]]])
        chain.reverse()
        # A tributary ends where it meets its downstream reach (that reach's first point).
        nxt = by_id.get(r["next"])
        chains.append(chain + ([{"line": nxt["line"][:1], "join": True}] if nxt else []))
    return chains


def river_rank(dis_m3s: float | None) -> int:
    """1 (largest) .. 9 from long-term mean discharge at the mouth: Vistula ~1,000 m3/s is 1, a 5 m3/s river 7."""
    if not dis_m3s or dis_m3s <= 0:
        return 9
    return max(1, min(9, round(9 - 2.6 * math.log10(dis_m3s))))



MASK_RES_KM = 0.1  # the land mask used to classify hexes
COAST_TOL_KM = 0.02  # the coast drawn over the hexes keeps features of about 50 m
CLIP_PAD_KM = 6.0


def rasterise_land(rings_by_poly: list[list[list[tuple[float, float]]]], width: float, height: float, res: float) -> list[bytearray]:
    """Union of polygons (each even-odd, in map km) as rows of a bytearray mask: 1 = land."""
    ny, nx = int(height / res) + 2, int(width / res) + 2
    rows = [bytearray(nx) for _ in range(ny)]
    for rings in rings_by_poly:
        cross: dict[int, list[float]] = {}
        for ring in rings:
            for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
                if ay == by:
                    continue
                lo, hi = (ay, by) if ay < by else (by, ay)
                for r in range(max(int(lo / res - 0.5) + 1, 0), min(int(hi / res - 0.5) + 1, ny - 1) + 1):
                    y = (r + 0.5) * res
                    if lo <= y < hi:
                        cross.setdefault(r, []).append(ax + (y - ay) * (bx - ax) / (by - ay))
        for r, xs in cross.items():
            xs.sort()
            row = rows[r]
            for j in range(0, len(xs) - 1, 2):
                a = max(int(xs[j] / res - 0.5) + 1, 0)
                b = min(int(xs[j + 1] / res - 0.5) + 1, nx)
                if b > a:
                    row[a:b] = b"\x01" * (b - a)
    return rows


def clip_ring_rect(ring: list[tuple[float, float]], x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    """Sutherland-Hodgman clip of a ring to a rectangle."""
    def clip(pts, inside, inter):
        out = []
        for k, p in enumerate(pts):
            q = pts[k - 1]
            if inside(p):
                if not inside(q):
                    out.append(inter(q, p))
                out.append(p)
            elif inside(q):
                out.append(inter(q, p))
        return out

    def ix(xv):
        return lambda q, p: (xv, q[1] + (p[1] - q[1]) * (xv - q[0]) / (p[0] - q[0]))

    def iy(yv):
        return lambda q, p: (q[0] + (p[0] - q[0]) * (yv - q[1]) / (p[1] - q[1]), yv)

    pts = list(ring)
    for inside, inter in (((lambda p: p[0] >= x0), ix(x0)), ((lambda p: p[0] <= x1), ix(x1)),
                          ((lambda p: p[1] >= y0), iy(y0)), ((lambda p: p[1] <= y1), iy(y1))):
        if not pts:
            break
        pts = clip(pts, inside, inter)
    return pts


# --- build --------------------------------------------------------------------------------------------------------


def wadi_lines(osm_wadis: list[dict]) -> list[tuple[str | None, list[tuple[float, float]]]]:
    """Chain the OSM wadi and river ways that share a name end to end: (name, [(lon, lat)...])."""
    by_name: dict[str, list[list[tuple[float, float]]]] = {}
    for w in osm_wadis:
        if w["waterway"] == "canal" or not w.get("name"):
            continue
        by_name.setdefault(w["name"], []).append([tuple(p) for p in w["pts"]])
    out = []
    for name, ways in by_name.items():
        # join fragments that touch at an end point (within 150 m)
        chains = [list(w) for w in ways]
        merged = True
        while merged:
            merged = False
            for i in range(len(chains)):
                for j in range(len(chains)):
                    if i == j:
                        continue
                    a, b = chains[i], chains[j]
                    if math.dist(a[-1], b[0]) < 0.0015:
                        chains[i] = a + b[1:]
                    elif math.dist(a[-1], b[-1]) < 0.0015:
                        chains[i] = a + b[::-1][1:]
                    else:
                        continue
                    chains.pop(j)
                    merged = True
                    break
                if merged:
                    break
        out += [(name, c) for c in chains]
    return out


def build() -> None:
    adm = load_interim("ae_geo_admin")
    ne = load_interim("ae_geo_ne")
    etopo = load_interim("ae_geo_etopo")
    wc = load_interim("ae_geo_worldcover")
    osm = load_interim("ae_osm")

    emirates = adm["emirates"]
    state_codes = [e["code"] for e in emirates]

    # --- projection and grid ----------------------------------------------------------------------------------------
    albers = Albers(**AE_ALBERS)
    x0, y0, x1, y1 = inscribed_window(albers, AE_LON, AE_LAT)
    proj = MapProjection(x0, y1, MARGIN_KM)
    width, height = x1 - x0 + 2 * MARGIN_KM, y1 - y0 + 2 * MARGIN_KM
    grid = HexGrid.covering(width, height, HEX_RADIUS_KM)
    print(f"    grid {grid.cols}x{grid.rows} = {grid.size} hexes of {HEX_RADIUS_KM:g} km; map {width:.0f} x {height:.0f} km")

    def to_map(lon, lat):
        return proj(lon, lat)

    def shape(rings):
        return Shape([[to_map(lon, lat) for lon, lat in r] for r in rings])

    land_polys = load_interim("ae_osm_land")
    land_map = [[[to_map(lon, lat) for lon, lat in ring] for ring in poly] for poly in land_polys["polygons"]]
    mask = rasterise_land(land_map, width, height, MASK_RES_KM)
    print(f"    land mask {len(mask[0])} x {len(mask)} px of {MASK_RES_KM * 1000:g} m from {len(land_map)} OpenStreetMap land polygons")

    def is_land(x, y) -> bool:
        r, c = int(y / MASK_RES_KM), int(x / MASK_RES_KM)
        return 0 <= r < len(mask) and 0 <= c < len(mask[0]) and mask[r][c] == 1

    em_shapes = [shape(e["rings"]) for e in emirates]
    em_idx = ShapeIndex(em_shapes, cell_km=40)
    foreign_shapes = [shape(c["rings"]) for c in ne["countries"]]
    foreign_idx = ShapeIndex(foreign_shapes, cell_km=40)

    # --- counties: communities (level 10), districts (level 8), Abu Dhabi regions (level 6) ---------------------------
    cand = []
    for a in osm["admin"]:
        if a["level"] not in COUNTY_LEVELS or not (a.get("name") or a.get("name_ar")):
            continue
        k = em_idx.locate(*to_map(a["lon"], a["lat"]))
        if k < 0:
            continue
        cand.append((k, -a["level"], (a.get("name") or a["name_ar"]).lower(), a))
    cand.sort(key=lambda t: t[:3])
    counties_out, county_shapes = [], {10: [], 8: [], 6: []}
    seq: Counter = Counter()
    for k, _, _, a in cand:
        seq[k] += 1
        geoid = f"AE{emirates[k]['code']}{seq[k]:03d}"
        counties_out.append({"geoid": geoid, "name": official_name(a.get("name") or a["name_ar"]), "name_ar": a.get("name_ar"),
                             "emirate": emirates[k]["abbr"], "level": a["level"], "type": COUNTY_LEVELS[a["level"]],
                             "km2": a["km2"], "lon": a["lon"], "lat": a["lat"], "osm": f"relation/{a['id']}"})
        county_shapes[a["level"]].append((len(counties_out) - 1, shape(a["rings"] + a["holes"])))
    county_idx = {lv: ShapeIndex([s for _, s in lst], cell_km=10) for lv, lst in county_shapes.items() if lst}
    county_of_shape = {lv: [i for i, _ in lst] for lv, lst in county_shapes.items()}
    county_state = [state_codes.index(c["geoid"][2:4]) for c in counties_out]
    print(f"    {len(counties_out)} counties: " + ", ".join(f"{sum(c['level'] == lv for c in counties_out)} level {lv}" for lv in (10, 8, 6)))

    def locate_county(x, y) -> int:
        for lv in (10, 8, 6):
            if lv in county_idx:
                k = county_idx[lv].locate(x, y)
                if k >= 0:
                    return county_of_shape[lv][k]
        return -1

    # --- elevation statistics per hex -----------------------------------------------------------------------------
    stats_all = [[0, 0.0, 0.0] for _ in range(grid.size)]
    stats_land = [[0, 0.0, 0.0] for _ in range(grid.size)]
    samples_land = [[] for _ in range(grid.size)]
    below_sea = [0] * grid.size
    below_sum = [0.0] * grid.size
    n_al, c_al = albers.n, albers.c
    lon_c = [math.radians(etopo["lon0"] + k * etopo["step"]) for k in range(etopo["cols"])]
    sin_t = [math.sin(n_al * (lo - albers.lon0)) for lo in lon_c]
    cos_t = [math.cos(n_al * (lo - albers.lon0)) for lo in lon_c]
    for r, row in enumerate(etopo["rows"]):
        lat = etopo["lat_top"] - r * etopo["step"]
        rho = 6371.0088 * math.sqrt(c_al - 2 * n_al * math.sin(math.radians(lat))) / n_al
        for c, alt in enumerate(row):
            if alt is None:
                continue
            i = grid.cell_at(rho * sin_t[c] - x0 + MARGIN_KM, y1 - (albers.rho0 - rho * cos_t[c]) + MARGIN_KM)
            if i < 0:
                continue
            if alt < 0:
                below_sea[i] += 1
                below_sum[i] += alt
            st = stats_all[i]
            st[0] += 1
            st[1] += alt
            st[2] += alt * alt
            if alt >= LAND_MIN_ALT_M:
                st = stats_land[i]
                st[0] += 1
                st[1] += alt
                st[2] += alt * alt
                samples_land[i].append(alt)

    def sea_share(i):
        return below_sea[i] / stats_all[i][0] if stats_all[i][0] else 0.0

    def mean_std(st):
        n, s1, s2 = st
        if not n:
            return None, None
        m = s1 / n
        return m, math.sqrt(max(0.0, s2 / n - m * m))

    # --- land-cover lattice per hex (WorldCover) ------------------------------------------------------------------
    wc_rows, wc_legend = wc["rows"], wc["legend"]
    wc_lon0, wc_top, wc_step, wc_cols, wc_n = wc["lon0"], wc["lat_top"], wc["step"], wc["cols"], len(wc["rows"])
    lattice = hex_lattice(HEX_RADIUS_KM, LATTICE_KM)
    wc_counts: list[Counter] = [Counter() for _ in range(grid.size)]
    for i in range(grid.size):
        cx, cy = grid.center(*grid.col_row(i))
        cnt = wc_counts[i]
        for ox, oy in lattice:
            lon, lat = proj.inverse(cx + ox, cy + oy)
            r, c = int((wc_top - lat) / wc_step), int((lon - wc_lon0) / wc_step)
            if 0 <= r < wc_n and 0 <= c < wc_cols:
                cnt[wc_rows[r][c]] += 1
    wc_counts = [Counter({wc_legend[ch]: n for ch, n in cnt.items()}) for cnt in wc_counts]

    def water_share(i):
        cnt = wc_counts[i]
        tot = sum(cnt.values())
        return cnt[80] / tot if tot else 0.0

    land_share = []  # share of a hex's lattice points that are land (not sea, no-data or water)
    for cnt in wc_counts:
        tot = sum(cnt.values())
        land_share.append(round(sum(n for code, n in cnt.items() if code not in (0, 80)) / tot, 3) if tot else 0.0)

    # --- ownership: majority of 7 sample points --------------------------------------------------------------------
    offsets = [(0.0, 0.0)] + [
        (0.6 * HEX_RADIUS_KM * math.cos(math.radians(60 * k - 30)), 0.6 * HEX_RADIUS_KM * math.sin(math.radians(60 * k - 30)))
        for k in range(6)
    ]
    owner = [WATER] * grid.size
    water = [OCEAN] * grid.size
    for i in range(grid.size):
        cx, cy = grid.center(*grid.col_row(i))
        kinds = []
        for dx, dy in offsets:
            x, y = cx + dx, cy + dy
            if not is_land(x, y):
                kinds.append(WATER)  # the OpenStreetMap coast decides land and sea; admin outlines are clipped to it
                continue
            e = em_idx.locate(x, y)
            kinds.append(e if e >= 0 else FOREIGN)
        land = [k for k in kinds if k != WATER]
        m_land, _ = mean_std(stats_land[i])
        if len(land) * 2 > len(kinds):
            if water_share(i) >= LAKE_SHARE and m_land is not None and m_land > 0.5:
                water[i] = LAKE
                continue
            ours = [k for k in land if k >= 0]
            n_foreign = len(land) - len(ours)
            if len(ours) > n_foreign or (len(ours) == n_foreign and kinds[0] != FOREIGN):
                owner[i] = majority(ours, kinds[0])
            else:
                owner[i] = FOREIGN
            water[i] = LAND
        else:
            water[i] = OCEAN

    # Lake hexes next to the sea are lagoons and creeks: coastal water.
    lagoon_cells = [i for i in range(grid.size)
                    if water[i] == LAKE and any(water[j] == OCEAN for j in grid.neighbours(i))]
    for i in lagoon_cells:
        water[i] = OCEAN
    print(f"    {len(lagoon_cells)} lake hexes next to the sea turned into coastal water (lagoons)")

    # The islands the UAE counts as its own (official map of the UAE).
    forced = []
    for name, lon, lat, code in OFFICIAL_ISLANDS:
        i = grid.cell_at(*to_map(lon, lat))
        if i >= 0 and owner[i] != state_codes.index(code):
            owner[i], water[i] = state_codes.index(code), LAND
            forced.append(name)
    print(f"    official-map islands drawn as land: {', '.join(forced) or 'none'}")

    # --- community of each land hex ---------------------------------------------------------------------------------
    county = [-1] * grid.size
    county_samples: list[list[int]] = [[] for _ in range(grid.size)]
    for i in range(grid.size):
        if owner[i] < 0:
            continue
        cx, cy = grid.center(*grid.col_row(i))
        smp = [locate_county(cx + dx, cy + dy) for dx, dy in offsets]
        county_samples[i] = smp
        valid = [k for k in smp if k >= 0]
        same = [k for k in valid if county_state[k] == owner[i]]
        pool = same or valid
        if pool:
            county[i] = smp[0] if smp[0] in pool else Counter(pool).most_common(1)[0][0]
    sampled = {k for smp in county_samples for k in smp if k >= 0}
    unsampled = [{"code": c["geoid"], "name": c["name"], "reason": f"smaller than the sample spacing ({c['km2']:.1f} km2)"}
                 for k, c in enumerate(counties_out) if k not in sampled]
    print(f"    {len(unsampled)} of {len(counties_out)} counties own no sample point; "
          f"{len(counties_out) - len({c for c in county if c >= 0})} are the county of no hex")

    # --- elevation, water depth classes and relief ---------------------------------------------------------------
    elev = [0] * grid.size
    relief = [FLAT] * grid.size
    elev_max = [0] * grid.size
    valley_floor = no_elev = 0
    for i in range(grid.size):
        if water[i] == LAND:
            m, sd = mean_std(stats_land[i])
            if m is None:
                m, sd = mean_std(stats_all[i])
                m = None if m is None else max(m, 0.0)
            if m is None:
                no_elev += 1
                continue
            elev[i] = round(m)
            emax = max(samples_land[i]) if samples_land[i] else m
            relief[i] = classify_relief(m, sd or 0.0, emax)
            if relief[i] == HILLS and is_valley_floor(samples_land[i]):
                relief[i] = FLAT
                valley_floor += 1
            elev_max[i] = max(0, round(emax))
        else:
            m, _ = mean_std(stats_all[i])
            if m is None:
                no_elev += 1
                elev[i] = -50
            elif water[i] != LAKE and below_sea[i]:
                elev[i] = round(below_sum[i] / below_sea[i])
            else:
                elev[i] = min(round(m), 0)
            if water[i] == OCEAN:
                near_land = any(water[j] == LAND for j in grid.neighbours(i))
                water[i] = COAST if near_land or elev[i] > COAST_DEPTH_M else OCEAN
    print(f"    {no_elev} hexes without elevation samples; {valley_floor} valley-floor hexes eased to flat")

    # --- land cover ----------------------------------------------------------------------------------------------
    cover = [0] * grid.size
    pct = {k: [0] * grid.size for k in PCT}
    no_cover = 0
    for i in range(grid.size):
        if water[i] != LAND:
            continue
        counts = wc_counts[i]
        land_n = sum(n for code, n in counts.items() if code not in (0, 80))
        cover[i] = dominant_cover(counts, land_n, elev[i])
        if not land_n:
            no_cover += 1
            continue
        if owner[i] >= 0:
            for k, v in land_pct(counts, land_n, elev[i]).items():
                pct[k][i] = v
    print(f"    {len(lattice)} land-cover points per hex; {no_cover} land hexes without land-cover points")

    # --- wadis (named OSM waterways) ---------------------------------------------------------------------------------
    rivers = []
    for name, pts_ll in wadi_lines(osm["wadis"]):
        pts = [to_map(lon, lat) for lon, lat in pts_ll]
        km = sum(math.dist(u, v) for u, v in zip(pts, pts[1:]))
        if km < WADI_MIN_KM:
            continue
        for piece in clip_polyline(pts, width, height):
            pk = sum(math.dist(u, v) for u, v in zip(piece, piece[1:]))
            if pk < 4.0:
                continue
            line = douglas_peucker(piece, 0.2)
            if len(line) >= 2:
                rivers.append({"name": name, "rank": 6 if km < 40 else 5 if km < 90 else 4, "length_km": round(km, 1),
                               "upland_km2": None, "dis0_m3s": None, "dis_m3s": None,
                               "pts": [round(v, 1) for p in line for v in p]})
    rivers.sort(key=lambda r: r["rank"])
    print(f"    {len(rivers)} wadi lines ({len({r['name'] for r in rivers})} named)")

    # --- lakes and spits (outlines from WorldCover pixels) ---------------------------------------------------------
    def px_to_map(r, c):
        return to_map(wc_lon0 + c * wc_step, wc_top - r * wc_step)

    px_km2 = (wc_step * 111.2) * (wc_step * 111.2 * math.cos(math.radians(24.5)))

    def outline(comp, min_km2):
        out = []
        for ring in trace_rings(comp):
            pts = [px_to_map(r, c) for r, c in ring]
            pts = chaikin_closed(douglas_peucker(pts + pts[:1], 0.05)[:-1], 2)
            pts = douglas_peucker(pts + pts[:1], 0.09)[:-1]
            if len(pts) >= 3 and abs(ring_area(pts)) >= min_km2 * 0.25:
                out.append([round(v, 1) for p in pts for v in p])
        return out

    water_px = {(r, c) for r, row in enumerate(wc_rows) for c, ch in enumerate(row) if ch == "w"}
    lakes = []
    for comp in components(water_px):
        if len(comp) * px_km2 < LAKE_MIN_KM2:
            continue
        touches_sea = any(
            not (0 <= rr < wc_n and 0 <= cc < wc_cols) or wc_rows[rr][cc] == "."
            for r, c in comp for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1))
        )
        if touches_sea:
            continue
        step = max(1, len(comp) // 200)
        probe = sorted(comp)[::step]
        in_sea = sum(1 for r, c in probe if water[grid.cell_at(*px_to_map(r + 0.5, c + 0.5))] in (OCEAN, COAST))
        if in_sea > 0.3 * len(probe):
            continue
        area = len(comp) * px_km2
        rs = [r for r, _ in comp]
        cs = [c for _, c in comp]
        span_km = math.dist(px_to_map(min(rs), min(cs)), px_to_map(max(rs) + 1, max(cs) + 1))
        if area / (span_km * span_km) < 0.012 and area < 25:
            continue
        r0, c0 = sorted(comp)[len(comp) // 2]
        cx, cy = px_to_map(r0 + 0.5, c0 + 0.5)
        if area < FOREIGN_LAKE_MIN_KM2 and em_idx.locate(cx, cy) < 0:
            continue
        rings = outline(comp, LAKE_MIN_KM2)
        if rings:
            lakes.append({"name": None, "area_km2": round(area, 1), "rings": rings})
    lakes.sort(key=lambda l: -l["area_km2"])
    print(f"    {len(lakes)} lakes of {LAKE_MIN_KM2:g} km2 or more; largest: " + ", ".join(f"{l['area_km2']}" for l in lakes[:8]))

    # The coast as vector: every OpenStreetMap land polygon clipped to the map and simplified to about 20 m. The page
    # draws it over the hexes, so a palm frond or a reclaimed port stays recognisable at close zoom.
    coast = []
    n_pts = 0

    def on_chunk_edge(a, b) -> bool:
        """An edge the shapefile's tiling made (a straight run along a whole-degree line): not coast."""
        for k in (0, 1):
            if abs(a[k] - b[k]) < 1e-9 and abs(a[k] - round(a[k])) < 0.001:
                return True
        return False

    for poly, poly_ll in zip(land_map, land_polys["polygons"]):
        rings, lines = [], []
        for ring, ring_ll in zip(poly, poly_ll):
            pts = clip_ring_rect(ring, -CLIP_PAD_KM, -CLIP_PAD_KM, width + CLIP_PAD_KM, height + CLIP_PAD_KM)
            if len(pts) >= 4:
                pts = douglas_peucker(pts + pts[:1], COAST_TOL_KM)[:-1]
                if len(pts) >= 3 and abs(ring_area(pts)) > 0.0005:
                    rings.append([round(v, 2) for p in pts for v in p])
                    n_pts += len(pts)
            # the coast line: runs of edges that are not tiling edges, clipped to the map
            run = []
            closed = list(zip(ring, ring[1:], ring_ll, ring_ll[1:]))
            for a, b, la, lb in closed:
                if on_chunk_edge(la, lb):
                    if len(run) >= 2:
                        lines.append(run)
                    run = []
                    continue
                if not run:
                    run = [a]
                run.append(b)
            if len(run) >= 2:
                lines.append(run)
        out_lines = []
        for ln in lines:
            for piece in clip_polyline(ln, width, height):
                piece = douglas_peucker(piece, COAST_TOL_KM)
                if len(piece) >= 2:
                    out_lines.append([round(v, 2) for p in piece for v in p])
        if rings:
            coast.append({"rings": rings, "lines": out_lines})
    print(f"    coast: {len(coast)} land polygons, {n_pts} vertices")
    # Sea inside land hexes: water pixels (200 m) of the land mask in the coastal land hexes, traced to outlines. The page
    # paints them in water colour over those hexes. (The union comes from the mask: the split land polygons overlap.)
    patch_px: set[tuple[int, int]] = set()
    coastal_land = [i for i in range(grid.size) if water[i] == LAND and any(water[j] != LAND for j in grid.neighbours(i))]
    PS = 2
    for i in coastal_land:
        cx, cy = grid.center(*grid.col_row(i))
        r0, r1 = int((cy - grid.radius) / MASK_RES_KM), int((cy + grid.radius) / MASK_RES_KM) + 1
        c0, c1 = int((cx - grid.radius) / MASK_RES_KM), int((cx + grid.radius) / MASK_RES_KM) + 1
        for r in range(max(r0, 0) // PS * PS, min(r1, len(mask) - 1) + 1, PS):
            row = mask[r]
            for c in range(max(c0, 0) // PS * PS, min(c1, len(row) - 1) + 1, PS):
                if row[c] == 0 and grid.cell_at((c + 0.5) * MASK_RES_KM, (r + 0.5) * MASK_RES_KM) == i:
                    patch_px.add((r // PS, c // PS))
    seapatch = []
    res = MASK_RES_KM * PS
    for comp in components(patch_px):
        for ring in trace_rings(comp):
            pts = [(c * res, r * res) for r, c in ring]
            pts = chaikin_closed(douglas_peucker(pts + pts[:1], 0.03)[:-1], 2)
            pts = douglas_peucker(pts + pts[:1], 0.03)[:-1]
            if len(pts) >= 3:
                seapatch.append([round(v, 2) for p in pts for v in p])
    print(f"    sea inside {len(coastal_land)} coastal land hexes: {len(seapatch)} outlines")
    spits: list = []

    # --- output ---------------------------------------------------------------------------------------------------
    cover_table = [{"id": 0, "key": "none", "name": "None", "rule": "Water, or no WorldCover land points."}] + [
        {"id": cid, "key": key, "name": name, "color": color, "worldcover": codes, "rule": rule}
        for cid, key, name, color, codes, rule in COVER
    ]
    tables = {
        "water": WATER_TABLE,
        "relief": RELIEF_TABLE,
        "cover": cover_table,
        "notes": {"water": WATER_NOTE, "relief": RELIEF_NOTE, "cover": COVER_NOTE},
    }
    states_out = [{"fips": e["code"], "abbr": e["abbr"], "name": e["name"], "name_ar": e["name_ar"]} for e in emirates]
    counties_world = [{"geoid": c["geoid"], "name": c["name"], "name_ar": c["name_ar"], "state": c["emirate"], "type": c["type"]}
                      for c in counties_out]
    projection = {**proj.to_dict(), **AE_ALBERS}
    write_web(
        "world.json",
        {
            "version": 2,
            "grid": grid.to_dict(),
            "width": round(width, 1),
            "height": round(height, 1),
            "margin": MARGIN_KM,
            "projection": projection,
            "owner": owner,
            "county": county,
            "elev": elev,
            "elev_max": elev_max,
            "water": water,
            "relief": relief,
            "cover": cover,
            "pct": pct,
            "tables": tables,
            "states": states_out,
            "counties": counties_world,
            "rivers": rivers,
            "lakes": lakes,
            "spits": spits,
            "coast": coast,
            "seapatch": seapatch,
        },
    )
    save_interim(
        "_world",
        {
            "grid": grid.to_dict(),
            "projection": projection,
            "owner": owner,
            "county": county,
            "county_samples": county_samples,
            "states": state_codes,
            "counties": [c["geoid"] for c in counties_out],
            "county_info": counties_out,
            "emirates_info": [{"abbr": e["abbr"], "name": e["name"]} for e in emirates],
            "water": water,
            "cover": cover,
            "pct": pct,
            "elev": elev,
            "land_share": land_share,
            "county_shapes": [{"geoid": counties_out[k]["geoid"], "level": lv, "rings": [[[round(x, 2), round(y, 2)] for x, y in r] for r in sh.rings]}
                              for lv, lst in county_shapes.items() for k, sh in lst],
            "notes": [f"official-map islands drawn as land: {', '.join(forced)}"] if forced else [],
            "counties_without_samples": unsampled,
        },
    )


def check(web_dir) -> list[tuple[str, str]]:
    """Data-quality lines for world.json (pipeline check)."""
    import json

    path = web_dir / "world.json"
    if not path.exists():
        return [("NOTE", "world.json not built")]
    w = json.loads(path.read_text())
    out = []
    owner, county = w.get("owner") or [], w.get("county") or []
    land = sum(1 for o in owner if o >= 0)
    out.append(("PASS" if land else "NOTE", f"{land} UAE land hexes of {len(owner)}"))
    cs = w.get("counties") or []
    with_hex = len({c for c in county if c >= 0})
    out.append(("NOTE", f"{with_hex} of {len(cs)} communities and districts are the county of at least one hex"))
    st = w.get("states") or []
    no_cells = [s.get("name") for k, s in enumerate(st) if not any(o == k for o in owner)]
    out.append(("NOTE" if no_cells else "PASS", f"{len(st)} emirates" + (f"; without hexes: {no_cells}" if no_cells else ", all own hexes")))
    for key in ("lakes", "spits"):
        items = w.get(key)
        if items is None:
            out.append(("NOTE", f"world.json has no {key}"))
            continue
        bad = [k for k, it in enumerate(items) if not isinstance(it, dict) or not isinstance(it.get("rings"), list)
               or not all(isinstance(r, list) and len(r) >= 6 and len(r) % 2 == 0 for r in it["rings"])]
        out.append(("FAIL" if bad else "PASS", f"{len(items)} {key}" + (f", {len(bad)} malformed" if bad else "")))
    named = sorted({r["name"] for r in w.get("rivers") or [] if r.get("name")})
    out.append(("NOTE", f"{len(w.get('rivers') or [])} wadi lines, {len(named)} named"))
    return out
