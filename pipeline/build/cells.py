"""Gridded data on the hexes: population 2015-2025, built-up surface, night lights, climate, main roads, protected
land and distance to the sea. Saves interim "_cells" for the town, lens and layer builders.

Every array has one value per hex (index row * cols + col) and `null` where the hex has no data. Sea hexes and
foreign land hexes are `null` in every array (the lenses only paint UAE land).
"""

from __future__ import annotations

import math
from collections import deque

from ..core.geo import AE_ALBERS, Albers, MapProjection, Shape, ShapeIndex
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, save_interim

REQUIRES = ["_world", "ae_pop_worldpop", "ae_ghsl_built", "ae_ntl", "ae_climate", "ae_osm"]
PRODUCES = ["_cells"]

LAND, FOREIGN = 0, -2
LAND_ARES = 3 * math.sqrt(3) / 2 * 2.5 * 2.5  # km2 of a full hex of radius 2.5 km
LATTICE_KM = 0.5
CLIMATE_MAX_KM = 60.0  # a hex takes the nearest sample point (0.5 degrees apart) if it is within this distance


def county_at_level(idx, level: int, x: float, y: float) -> int | None:
    j = idx[level][0].locate(x, y)
    return idx[level][1][j] if j >= 0 else None


def hex_area(grid: HexGrid) -> float:
    return 3 * math.sqrt(3) / 2 * grid.radius ** 2


class Locator:
    """lon/lat -> hex index for the UAE map projection."""

    def __init__(self, world: dict):
        g = world["grid"]
        self.grid = HexGrid(g["radius"], g["cols"], g["rows"])
        p = world["projection"]
        self.proj = MapProjection(p["min_x"], p["max_y"], p["margin"])

    def xy(self, lon, lat):
        return self.proj(lon, lat)

    def cell(self, lon, lat) -> int:
        return self.grid.cell_at(*self.proj(lon, lat))


def raster_to_hex(loc: Locator, g: dict, years=None, cap: int | None = None):
    """Sum a lon/lat raster (lon0, lat_top, dx, dy, rows) into hexes: {year -> [sum per hex]} or one list."""
    n = loc.grid.size
    cell_of: list[list[int]] = []
    for r in range(g["rows_n"]):
        lat = g["lat_top"] - (r + 0.5) * g["dy"]
        cell_of.append([loc.cell(g["lon0"] + (c + 0.5) * g["dx"], lat) for c in range(g["cols"])])
    return cell_of


def sums(cell_of, rows, n) -> list[float]:
    out = [0.0] * n
    for crow, vrow in zip(cell_of, rows):
        for i, v in zip(crow, vrow):
            if v and i >= 0:
                out[i] += v
    return out


def means(cell_of, rows, n) -> list[float | None]:
    tot, cnt = [0.0] * n, [0] * n
    for crow, vrow in zip(cell_of, rows):
        for i, v in zip(crow, vrow):
            if i >= 0 and v is not None:
                tot[i] += v
                cnt[i] += 1
    return [tot[i] / cnt[i] if cnt[i] else None for i in range(n)]


def build() -> None:
    world = load_interim("_world")
    loc = Locator(world)
    grid = loc.grid
    n = grid.size
    owner, water, land_share = world["owner"], world["water"], world["land_share"]
    uae = [o >= 0 for o in owner]
    area_land = [round(hex_area(grid) * land_share[i], 3) if uae[i] else None for i in range(n)]

    # --- population (WorldPop 1 km, 2015-2025) -----------------------------------------------------------------
    wp = load_interim("ae_pop_worldpop")
    k1 = wp["km1"]
    cell_of = raster_to_hex(loc, {"lon0": k1["lon0"], "lat_top": k1["lat_top"], "dx": k1["dx"], "dy": k1["dy"],
                                  "rows_n": k1["rows_n"], "cols": k1["cols"]})
    pop = {}
    for y in k1["years"]:
        s = sums(cell_of, k1["grids"][str(y)], n)
        pop[str(y)] = [round(s[i], 1) if uae[i] else None for i in range(n)]
    print(f"    population 2025 on UAE hexes: {sum(v for v in pop['2025'] if v):,.0f} (WorldPop 1 km)")

    # --- built-up surface (GHSL, m2 per hex) -------------------------------------------------------------------
    gh = load_interim("ae_ghsl_built")
    built = {}
    for y, cells in gh["epochs"].items():
        arr = [0.0] * n
        for lon, lat, m2 in cells:
            i = loc.cell(lon, lat)
            if i >= 0:
                arr[i] += m2
        built[y] = [round(arr[i]) if uae[i] else None for i in range(n)]
    print(f"    built-up 2020 on UAE hexes: {sum(v for v in built['2020'] if v) / 1e6:,.0f} km2")

    # --- night lights (mean brightness per hex) ---------------------------------------------------------------
    nt = load_interim("ae_ntl")["years"]
    ntl = {}
    for y, g in nt.items():
        co = raster_to_hex(loc, {"lon0": g["lon0"], "lat_top": g["lat_top"], "dx": g["dx"], "dy": g["dy"],
                                 "rows_n": g["rows_n"], "cols": g["cols"]})
        m = means(co, g["rows"], n)
        ntl[y] = [round(m[i], 3) if uae[i] and m[i] is not None else None for i in range(n)]

    # --- climate (nearest NASA POWER sample point) --------------------------------------------------------------
    cl = load_interim("ae_climate")
    climate = {k: [None] * n for k in ("hot_days", "summer_tmax", "rain_mm")}
    cp = [(loc.xy(p["lon"], p["lat"]), p) for p in cl["points"]]
    for i in range(n):
        if not uae[i]:
            continue
        cx, cy = grid.center(*grid.col_row(i))
        best, bd = None, CLIMATE_MAX_KM
        for (px, py), p in cp:
            d = math.hypot(px - cx, py - cy)
            if d < bd:
                best, bd = p, d
        if best:
            for k in climate:
                climate[k][i] = best[k]

    # --- main roads (OSM motorway, trunk, primary): km per hex ---------------------------------------------------
    osm = load_interim("ae_osm")
    road_km = {"all": [0.0] * n, "motorway": [0.0] * n}
    for r in osm["roads"]:
        pts = [loc.xy(lon, lat) for lon, lat in r["pts"]]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            d = math.hypot(x1 - x0, y1 - y0)
            steps = max(1, int(d / 0.5))
            for s in range(steps):
                t = (s + 0.5) / steps
                i = grid.cell_at(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
                if i >= 0:
                    road_km["all"][i] += d / steps
                    if r["class"] == "motorway":
                        road_km["motorway"][i] += d / steps
    roads = {k: [round(v[i], 2) if uae[i] else None for i in range(n)] for k, v in road_km.items()}

    # --- protected land (OSM protected areas): share of the hex's land -------------------------------------------
    prot_shapes = []
    for a in osm["areas"]:
        if a["kind"] != "protected":
            continue
        rings = a.get("rings") or ([a["ring"]] if a.get("ring") else [])
        if rings:
            prot_shapes.append(Shape([[loc.xy(lon, lat) for lon, lat in r] for r in rings]))
    pidx = ShapeIndex(prot_shapes, cell_km=20)
    protected = [None] * n
    offs = []
    half = grid.radius * math.sqrt(3) / 2
    k = int(grid.radius // LATTICE_KM) + 1
    for iy in range(-k, k + 1):
        for ix in range(-k, k + 1):
            x, y = ix * LATTICE_KM, iy * LATTICE_KM
            if abs(x) <= half and abs(y) <= grid.radius - abs(x) / math.sqrt(3):
                offs.append((x, y))
    for i in range(n):
        if not uae[i]:
            continue
        cx, cy = grid.center(*grid.col_row(i))
        hit = sum(1 for dx, dy in offs if pidx.locate(cx + dx, cy + dy) >= 0)
        protected[i] = round(min(1.0, hit / len(offs) / max(land_share[i], 0.05)), 3) if hit else 0.0

    # --- distance to the sea (km, hex steps of the grid) -------------------------------------------------------
    dist = [None] * n
    q: deque[int] = deque()
    for i in range(n):
        if water[i] != LAND:
            dist[i] = 0.0
            q.append(i)
    step = grid.radius * math.sqrt(3)
    while q:
        i = q.popleft()
        for j in grid.neighbours(i):
            if dist[j] is None:
                dist[j] = dist[i] + step
                q.append(j)
    sea_km = [round(dist[i], 1) if uae[i] and dist[i] is not None else None for i in range(n)]

    # --- per community / district / region: residents (WorldPop 100 m) and built-up surface (GHSL 100 m) ----------------
    shapes_by_level: dict[int, list[tuple[int, Shape]]] = {10: [], 8: [], 6: []}
    geoids = world["counties"]
    for k, cs in enumerate(world["county_shapes"]):
        shapes_by_level[cs["level"]].append((geoids.index(cs["geoid"]), Shape([[tuple(p) for p in r] for r in cs["rings"]])))
    idx = {lv: (ShapeIndex([sh for _, sh in lst], cell_km=10), [i for i, _ in lst]) for lv, lst in shapes_by_level.items() if lst}

    def county_at(x, y) -> int:
        for lv in (10, 8, 6):
            if lv in idx:
                j = idx[lv][0].locate(x, y)
                if j >= 0:
                    return idx[lv][1][j]
        return -1

    fine = wp["fine"]
    ncty = len(geoids)
    cty_pop = [0.0] * ncty
    for r, row in enumerate(fine["rows"]):
        lat = fine["lat_top"] - (r + 0.5) * fine["dy"]
        for c, v in enumerate(row):
            if v:
                k = county_at(*loc.xy(fine["lon0"] + (c + 0.5) * fine["dx"], lat))
                if k >= 0:
                    cty_pop[k] += v
    cty_built = {}
    for y in ("2000", "2020"):
        arr = [0.0] * ncty
        for lon, lat, m2 in gh["epochs"][y]:
            k = county_at(*loc.xy(lon, lat))
            if k >= 0:
                arr[k] += m2
        cty_built[y] = [round(v) for v in arr]
    print(f"    residents in communities, districts and regions: {sum(cty_pop):,.0f}")

    # --- Abu Dhabi regions by hex centre (level 6 outlines) ------------------------------------------------------
    region = [None] * n
    if 6 in idx:
        for i in range(n):
            if uae[i] and owner[i] == 0:
                region[i] = county_at_level(idx, 6, *grid.center(*grid.col_row(i)))

    save_interim("_cells", {
        "county": {"pop2025": [round(v, 1) for v in cty_pop], "built_m2": cty_built}, "region": region,
        "area_land_km2": area_land, "pop": pop, "built_m2": built, "ntl": ntl, "climate": climate, "roads_km": roads,
        "protected": protected, "sea_km": sea_km,
        "notes": ["population: WorldPop R2025A 1 km unadjusted grids summed per hex",
                  "built-up: GHS-BUILT-S R2023A 100 m summed per hex", "night lights: mean of the pixels in the hex"],
    })
