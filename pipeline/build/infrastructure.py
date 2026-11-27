"""The UAE's motorways, highways, railways, metro and tram lines, ports and airports on the hex map."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from ..core.geo import MapProjection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, load_interim_payload, write_web

REQUIRES = ["_world", "ae_osm"]
PRODUCES = ["infrastructure.json"]

SAMPLE_KM = 2.5
SITE_RINGS = 3

ROAD_CLASSES = [
    {"id": "motorway", "name": "Motorway"},
    {"id": "trunk", "name": "Highway"},
]
RAIL_TIERS = [
    {"id": "main", "name": "Etihad Rail"},
    {"id": "urban", "name": "Metro, tram and monorail"},
]

RULES = {
    "roads": (
        "Every motorway and trunk road of the UAE in the OpenStreetMap extract, tunnels and bridges included. Each "
        "line is sampled every 2.5 km and snapped to neighbouring hex-centre links."
    ),
    "rail": (
        "Every railway line in the OpenStreetMap extract that is not a siding or a yard. Etihad Rail and the other "
        "mainline tracks use the main tier. Dubai Metro, Dubai Tram and the Palm Jumeirah monorail use the urban "
        "tier. Lines under construction are left out."
    ),
    "ports": (
        "Commercial ports of the UAE that OpenStreetMap maps as port areas. Several terminals of one port are one "
        "port. Ports are ranked and sized by the area of their mapped port land, because no open official cargo "
        "figure covers every port."
    ),
    "airports": (
        "Airports with an IATA code in OpenStreetMap, ranked by the area of the airfield. Military air bases and "
        "private airstrips are left out."
    ),
}


def map_projection(config: dict) -> MapProjection:
    """Build the shifted map projection from the shared interim metadata."""
    return MapProjection(**{key: config[key] for key in ("min_x", "max_y", "margin")})


def _axial(grid: HexGrid, cell: int) -> tuple[int, int]:
    col, row = grid.col_row(cell)
    return col - (row - (row & 1)) // 2, row


def _from_axial(grid: HexGrid, q: int, r: int) -> int:
    col = q + (r - (r & 1)) // 2
    if 0 <= col < grid.cols and 0 <= r < grid.rows:
        return grid.index(col, r)
    return -1


def hex_distance(grid: HexGrid, a: int, b: int) -> int:
    (q1, r1), (q2, r2) = _axial(grid, a), _axial(grid, b)
    return (abs(q1 - q2) + abs(r1 - r2) + abs((q1 + r1) - (q2 + r2))) // 2


def hex_walk(grid: HexGrid, a: int, b: int) -> list[int]:
    """Return the cells on the straight hex line from a to b, including both ends."""
    n = hex_distance(grid, a, b)
    if n <= 1:
        return [a, b] if a != b else [a]
    (q1, r1), (q2, r2) = _axial(grid, a), _axial(grid, b)
    out = []
    for i in range(n + 1):
        t = i / n
        x = q1 + (q2 - q1) * t + 1e-6
        z = r1 + (r2 - r1) * t + 1e-6
        y = -x - z
        rx, ry, rz = round(x), round(y), round(z)
        dx, dy, dz = abs(rx - x), abs(ry - y), abs(rz - z)
        if dx > dy and dx > dz:
            rx = -ry - rz
        elif dy <= dz:
            rz = -rx - ry
        cell = _from_axial(grid, rx, rz)
        if cell >= 0 and (not out or out[-1] != cell):
            out.append(cell)
    return out


def sample_cells(grid: HexGrid, pts: list[tuple[float, float]]) -> list[list[int]]:
    """Sample a projected line and return runs of distinct cells."""
    runs, run = [], []

    def add(x: float, y: float) -> None:
        cell = grid.cell_at(x, y)
        if cell >= 0 and (not run or run[-1] != cell):
            run.append(cell)

    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        steps = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / SAMPLE_KM))
        for i in range(steps):
            t = i / steps
            add(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    if pts:
        add(*pts[-1])
    if len(run) > 1:
        runs.append(run)
    return runs


def straighten(grid: HexGrid, run: list[int]) -> list[int]:
    """Remove corner-clipping detours that make a line zigzag between two rows."""
    out = []
    for cell in run:
        while len(out) >= 2 and cell in grid.neighbours(out[-2]):
            out.pop()
        if not out or out[-1] != cell:
            out.append(cell)
    return out


def links_of(grid: HexGrid, run: list[int]) -> list[tuple[int, int]]:
    if len(run) < 2:
        return []
    filled = [run[0]]
    for a, b in zip(run, run[1:]):
        filled.extend(hex_walk(grid, a, b)[1:])
    filled = straighten(grid, filled)
    out = []
    for a, b in zip(filled, filled[1:]):
        path = hex_walk(grid, a, b)
        for u, v in zip(path, path[1:]):
            if u != v:
                out.append((u, v) if u < v else (v, u))
    return out


def _route_key(name: str) -> tuple:
    digits = "".join(ch for ch in name if ch.isdigit())
    return (int(digits) if digits else 99999, name)


def build_roads(grid: HexGrid, proj: MapProjection, owner: list[int], roads: list[dict]) -> list[list]:
    class_of: dict[tuple[int, int], int] = {}
    names: dict[tuple[int, int], Counter] = defaultdict(Counter)
    for feature in roads:
        kind = feature.get("class")
        if kind not in {"motorway", "trunk"}:
            continue
        cls = 0 if kind == "motorway" else 1
        name = feature.get("ref") or feature.get("name")
        pts = [proj(lon, lat) for lon, lat in feature.get("pts") or []]
        for run in sample_cells(grid, pts):
            for pair in links_of(grid, run):
                a, b = pair
                if owner[a] < 0 and owner[b] < 0:
                    continue
                previous = class_of.get(pair, 9)
                if cls < previous:
                    class_of[pair] = cls
                    names[pair].clear()
                if cls == class_of.get(pair) and name:
                    names[pair][name] += 1
    out = []
    for (a, b), cls in sorted(class_of.items()):
        name = min(names[(a, b)], key=_route_key) if names[(a, b)] else None
        out.append([a, b, cls, name])
    return out


URBAN_RAIL = {"subway", "tram", "monorail", "light_rail"}


def build_rail(grid: HexGrid, proj: MapProjection, owner: list[int], rails: list[dict]) -> list[list]:
    tier_of: dict[tuple[int, int], int] = {}
    for feature in rails:
        kind = feature.get("kind")
        if kind in URBAN_RAIL:
            if "APM" in (feature.get("name") or "") or "People Mover" in (feature.get("name") or ""):
                continue
            tier = 1
        elif kind in ("rail", "narrow_gauge"):
            tier = 0
        else:
            continue  # under construction
        pts = [proj(lon, lat) for lon, lat in feature.get("pts") or []]
        for run in sample_cells(grid, pts):
            for pair in links_of(grid, run):
                a, b = pair
                if owner[a] < 0 and owner[b] < 0:
                    continue
                tier_of[pair] = min(tier, tier_of.get(pair, 9))
    return [[a, b, tier] for (a, b), tier in sorted(tier_of.items())]


class Locator:
    """Place a lon/lat point and attach its emirate and community."""

    def __init__(self, world: dict):
        self.world = world
        self.grid = HexGrid(**world["grid"])
        self.proj = map_projection(world["projection"])
        self.owner = world["owner"]
        self.county = world["county"]
        self.counties = world["counties"]
        self.states = world["states"]

    def nearest_land(self, cell: int, rings: int = SITE_RINGS) -> int:
        if cell < 0:
            return -1
        if self.owner[cell] >= 0:
            return cell
        seen, frontier = {cell}, [cell]
        for _ in range(rings):
            nxt = []
            for current in frontier:
                for near in self.grid.neighbours(current):
                    if near not in seen:
                        seen.add(near)
                        nxt.append(near)
            land = [near for near in nxt if self.owner[near] >= 0]
            if land:
                x, y = self.grid.center(*self.grid.col_row(cell))
                return min(land, key=lambda near: math.dist(self.grid.center(*self.grid.col_row(near)), (x, y)))
            frontier = nxt
        return -1

    def place(self, lon, lat, *, keep_water: bool = False, rings: int = SITE_RINGS) -> dict | None:
        if lon is None or lat is None:
            return None
        x, y = self.proj(float(lon), float(lat))
        true_cell = self.grid.cell_at(x, y)
        land_cell = self.nearest_land(true_cell, rings)
        if land_cell < 0:
            return None
        cell = true_cell if keep_water and true_cell >= 0 else land_cell
        state_index = self.owner[land_cell]
        county_index = self.county[land_cell]
        return {
            "x": round(x, 1), "y": round(y, 1), "cell": cell,
            "county": self.counties[county_index] if county_index >= 0 else None,
            "cbsa": None, "state": STATE_ABBR.get(self.states[state_index]) if state_index >= 0 else None,
        }


STATE_ABBR = {"01": "AZ", "02": "DU", "03": "SH", "04": "AJ", "05": "UQ", "06": "RK", "07": "FU"}

# Port groups: name, OSM way/relation ids (or names) of the mapped port land, true position when the OSM areas lie
# apart. A port is the sum of its mapped terminals.
PORT_GROUPS = [
    ("Jebel Ali Port", ("way/664469615", "way/914508042", "way/360048210", "relation/10016553", "way/914508043")),
    ("Khalifa Port", ("way/1303931592", "way/1079452939", "way/1079459994", "way/243045263", "way/1079832161", "way/243045268",
                      "way/542906657", "way/1180213938", "way/1079456651")),
    ("Port of Fujairah", ("way/1135530100", "way/1135530101", "way/99983246")),
    ("Mina Zayed", ("relation/1858703",)),
    ("Saqr Port", ("way/1346137201",)),
    ("Khor Fakkan Port", ("way/166809993",)),
    ("Port Rashid", ("way/530975835",)),
    ("Sharjah Container Terminal", ("way/546091853",)),
    ("Ahmed Bin Rashid Port", ("way/166382875", "way/166254432")),
    ("Ajman Port", ("way/545695462",)),
    ("Dibba Port", ("relation/19260597",)),
    ("Mugharraq Port", ("way/1079440444",)),
    ("Jazeera Port", ("way/330883275",)),
    ("Mussafah Port", ("way/1359255731",)),
]
AIRPORT_MIN_KM2 = 1.0


def flat(proj, ring) -> list[float]:
    return [round(v, 2) for lon, lat in ring for v in proj(lon, lat)]


def build_ports(locator: Locator, areas: list[dict]) -> list[dict]:
    by_id = {a["id"]: a for a in areas if a["kind"] == "port"}
    groups = []
    for name, ids in PORT_GROUPS:
        parts = [by_id[i] for i in ids if i in by_id]
        if not parts:
            continue
        km2 = sum(p["km2"] for p in parts)
        tot = sum(p["km2"] for p in parts) or 1.0
        lon = sum(p["lon"] * p["km2"] for p in parts) / tot if tot > 0.01 else parts[0]["lon"]
        lat = sum(p["lat"] * p["km2"] for p in parts) / tot if tot > 0.01 else parts[0]["lat"]
        groups.append((km2, name, lon, lat, [p["id"] for p in parts], [flat(locator.proj, p["ring"]) for p in parts if p.get("ring")]))
    groups.sort(key=lambda g: -g[0])
    out = []
    for km2, name, lon, lat, ids, rings in groups:
        at = locator.place(lon, lat, keep_water=True)
        if at is None:
            continue
        out.append({"id": f"port:{len(out) + 1:02d}", "name": name, "type": "seaport", "rank": len(out) + 1,
                    "area_km2": round(km2, 2), "tier": 0 if km2 >= 5 else 1 if km2 >= 1 else 2,
                    "cargo_kt": None, "international_kt": None, "teu": None, "year": None, "status": "operating",
                    "osm": ids, "rings": rings, **at})
    return out


def build_airports(locator: Locator, areas: list[dict], runways: list[dict]) -> list[dict]:
    cand = [a for a in areas if a["kind"] == "airport" and a["tags"].get("iata") and a["km2"] >= AIRPORT_MIN_KM2
            and not a["tags"].get("military") and "Air Base" not in (a["tags"].get("name:en") or a["tags"].get("name") or "")]
    seen = set()
    out = []
    for a in sorted(cand, key=lambda a: -a["km2"]):
        iata = a["tags"]["iata"]
        if iata in seen:
            continue
        seen.add(iata)
        at = locator.place(a["lon"], a["lat"])
        if at is None:
            continue
        t = a["tags"]
        ring = a.get("ring") or []
        runs = []
        if ring:
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            pad = 0.004
            for rw in runways:
                mid = rw["pts"][len(rw["pts"]) // 2]
                if min(xs) - pad <= mid[0] <= max(xs) + pad and min(ys) - pad <= mid[1] <= max(ys) + pad:
                    runs.append(flat(locator.proj, rw["pts"]))
        out.append({"id": f"airport:{t.get('icao') or iata}", "ring": flat(locator.proj, ring) if ring else None, "runways": runs, "name": t.get("name:en") or t.get("name"), "icao": t.get("icao"), "iata": iata,
                    "rank": len(out) + 1, "area_km2": a["km2"], "tier": 0 if a["km2"] >= 10 else 1 if a["km2"] >= 5 else 2,
                    "passengers": None, "passengers_prev": None, "freight_t": None, "year": None, "status": "operating",
                    "osm": a["id"], "wikidata": t.get("wikidata"), **at})
    return out


def _line_km(lines, key="pts") -> float:
    total = 0.0
    for f in lines:
        pts = f.get(key) or []
        for (lo0, la0), (lo1, la1) in zip(pts, pts[1:]):
            total += math.hypot((lo1 - lo0) * 111.32 * math.cos(math.radians((la0 + la1) / 2)), (la1 - la0) * 110.57)
    return total


def build() -> None:
    world = load_interim("_world")
    osm_payload = load_interim_payload("ae_osm")
    osm = osm_payload["data"]

    grid = HexGrid(**world["grid"])
    proj = map_projection(world["projection"])
    roads = build_roads(grid, proj, world["owner"], osm.get("roads") or [])
    rail = build_rail(grid, proj, world["owner"], osm.get("rails") or [])
    locator = Locator(world)
    ports = build_ports(locator, osm.get("areas") or [])
    airports = build_airports(locator, osm.get("areas") or [], osm.get("runways") or [])
    rails = osm.get("rails") or []
    totals = {
        "network": {
            "motorway_km": round(_line_km([r for r in osm["roads"] if r["class"] == "motorway"])),
            "trunk_km": round(_line_km([r for r in osm["roads"] if r["class"] == "trunk"])),
            "rail_km": round(_line_km([r for r in rails if r["kind"] in ("rail", "narrow_gauge")])),
            "metro_km": round(_line_km([r for r in rails if r["kind"] == "subway"])),
            "tram_km": round(_line_km([r for r in rails if r["kind"] == "tram"])),
            "note": "Lengths of every OpenStreetMap way, both carriageways and both tracks counted.",
        },
        "ports": {"count": len(ports)}, "airports": {"count": len(airports)},
    }

    write_web("infrastructure.json", {
        "version": 1,
        "vintage": {"roads": osm_payload.get("vintage"), "rail": osm_payload.get("vintage"),
                    "ports": osm_payload.get("vintage"), "airports": osm_payload.get("vintage")},
        "sources": ["ae_osm"],
        "rules": RULES,
        "road_classes": ROAD_CLASSES,
        "rail_tiers": RAIL_TIERS,
        "roads": roads,
        "rail": rail,
        "ports": ports,
        "airports": airports,
        "totals": totals,
    })
    print(f"    {len(roads)} road links, {len(rail)} rail links, {len(ports)} ports, {len(airports)} airports")


def check(web_dir) -> list[tuple[str, str]]:
    web_dir = Path(web_dir)
    path = web_dir / "infrastructure.json"
    if not path.exists():
        return [("NOTE", "infrastructure.json not built")]
    out = []
    fail = lambda message: out.append(("FAIL", f"infrastructure.json: {message}"))
    try:
        doc = json.loads(path.read_text())
        world = json.loads((web_dir / "world.json").read_text())
    except (OSError, ValueError) as exc:
        return [("FAIL", f"infrastructure.json: cannot read output: {exc}")]
    size = int(world["grid"]["cols"]) * int(world["grid"]["rows"])
    grid = HexGrid(**world["grid"])
    for key in ("version", "vintage", "sources", "rules", "roads", "rail", "ports", "airports"):
        if key not in doc:
            fail(f"missing key {key}")
    for label, rows in (("roads", doc.get("roads") or []), ("rail", doc.get("rail") or [])):
        bad = [row for row in rows if len(row) < 3 or not (0 <= row[0] < row[1] < size) or row[1] not in grid.neighbours(row[0])]
        if bad:
            fail(f"{len(bad)} malformed or non-neighbouring {label} links")
    for label in ("ports", "airports"):
        bad = [site.get("id") for site in doc.get(label) or [] if not isinstance(site.get("cell"), int) or not 0 <= site["cell"] < size]
        if bad:
            fail(f"{len(bad)} {label} have invalid cells")
    if not any(level == "FAIL" for level, _ in out):
        out.append(("PASS", f"infrastructure: {len(doc['roads'])} road links, {len(doc['rail'])} rail links, "
                            f"{len(doc['ports'])} ports, {len(doc['airports'])} airports"))
    return out
