"""Towns, emirates and the country: cities.json, states.json, nation.json.

A town is an OpenStreetMap city or town node of the UAE. Every UAE land hex with residents belongs to the nearest
town of its own emirate (within 30 km); a town's population is the WorldPop 2025 estimate over its hexes. The map
shows estimates, not census counts: no open official figure exists per town (docs/DATA_CONTRACTS.md, cities.json).
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from ..core.geo import MapProjection, Shape, ShapeIndex
from ..core.hexgrid import HexGrid
from ..core.i18n import official_name
from ..core.store import load_interim, write_web

REQUIRES = ["_world", "_cells", "ae_osm", "ae_geo_admin"]
PRODUCES = ["cities.json", "states.json", "nation.json"]

MIN_TOWN_POP = 6000  # a town node with fewer estimated residents is not shown
MAX_LINK_KM = 12.0
CITY_REACH_KM = 40.0
CITY_VIEW_MIN = 40000
URBAN_POP = 4000  # or 4,000 modelled residents in 16 km2 (250 per km2)
URBAN_SHARE = 0.02  # a hex whose GHSL built-up surface is 2% of its area is part of the city
CAPITALS = {"01": "Abu Dhabi", "02": "Dubai", "03": "Sharjah", "04": "Ajman", "05": "Umm Al Quwain", "06": "Ras Al Khaimah",
            "07": "Fujairah"}
CITY_NAMES = {"Abu Dhabi", "Dubai", "Sharjah", "Ajman", "Umm Al Quwain", "Ras Al Khaimah", "Fujairah", "Al Ain"}  # claim a metro first
SKIP_NAMES = {"Deira"}  # a quarter of Dubai that OSM also tags as a town
RENAME = {"Al-Buraimi": "Al Buraimi"}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def label_for(cells: list[tuple[float, float]]) -> dict:
    """Anchor, angle and size for an emirate name: centroid, principal axis (clamped) and a size from its extent."""
    n = len(cells)
    mx = sum(x for x, _ in cells) / n
    my = sum(y for _, y in cells) / n
    sxx = sum((x - mx) ** 2 for x, _ in cells) / n
    syy = sum((y - my) ** 2 for _, y in cells) / n
    sxy = sum((x - mx) * (y - my) for x, y in cells) / n
    ang = 0.5 * math.degrees(math.atan2(2 * sxy, sxx - syy))
    ang = max(-35.0, min(35.0, ang))
    size = max(8.0, min(40.0, 4.0 * math.sqrt(n) / 2.2))
    return {"x": round(mx, 1), "y": round(my, 1), "angle": round(ang, 1), "size": round(size, 1)}


def build() -> None:
    world = load_interim("_world")
    cells = load_interim("_cells")
    osm = load_interim("ae_osm")
    adm = load_interim("ae_geo_admin")
    g = world["grid"]
    grid = HexGrid(g["radius"], g["cols"], g["rows"])
    p = world["projection"]
    proj = MapProjection(p["min_x"], p["max_y"], p["margin"])
    n = grid.size
    owner, water = world["owner"], world["water"]
    state_codes = world["states"]
    emirates = adm["emirates"]
    abbr = [e["abbr"] for e in emirates]
    pop25 = [v or 0.0 for v in cells["pop"]["2025"]]
    pop_year = {y: [v or 0.0 for v in arr] for y, arr in cells["pop"].items()}
    built20 = [v or 0.0 for v in cells["built_m2"]["2020"]]

    em_idx = ShapeIndex([Shape([[proj(lon, lat) for lon, lat in r] for r in e["rings"]]) for e in emirates], cell_km=40)

    # --- town candidates --------------------------------------------------------------------------------------------
    cand = []
    for nd in osm["nodes"]:
        if nd.get("place") not in ("city", "town"):
            continue
        t = nd["tags"]
        name = t.get("name:en") or t.get("name")
        if not name or not re.search(r"[A-Za-z]", name) or name in SKIP_NAMES:
            continue
        name = official_name(RENAME.get(name, name))
        x, y = proj(nd["lon"], nd["lat"])
        e = em_idx.locate(x, y)
        if e < 0:
            continue
        cand.append({"name": name, "name_ar": t.get("name:ar"), "place": "city" if name in CITY_NAMES else "town", "x": x, "y": y, "state": e,
                     "osm": nd["id"], "wikidata": t.get("wikidata")})
    print(f"    {len(cand)} city and town nodes inside the emirates")

    # --- assign hexes ---------------------------------------------------------------------------------------------
    assigned: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        if owner[i] < 0 or (pop25[i] <= 0 and built20[i] <= 0):
            continue
        cx, cy = grid.center(*grid.col_row(i))
        best = None
        for places, reach in (("city", CITY_REACH_KM), ("town", MAX_LINK_KM)):  # a city claims its metro first
            bd = reach
            for k, c in enumerate(cand):
                if c["state"] != owner[i] or c["place"] != places:
                    continue
                d = math.hypot(c["x"] - cx, c["y"] - cy)
                if d < bd:
                    best, bd = k, d
            if best is not None:
                break
        if best is not None:
            assigned[best].append(i)
    towns = []
    for k, c in enumerate(cand):
        cs = assigned.get(k, [])
        pop = round(sum(pop25[i] for i in cs))
        if pop < MIN_TOWN_POP:
            continue
        series = {y: round(sum(pop_year[y][i] for i in cs)) for y in ("2015", "2020", "2025")}
        towns.append({**c, "hexes": cs, "population": pop, "series": series})
    towns.sort(key=lambda t: -t["population"])
    print(f"    {len(towns)} towns of {MIN_TOWN_POP:,} or more estimated residents; largest: "
          + ", ".join(f"{t['name']} {t['population']:,}" for t in towns[:6]))

    # --- banner cells (one town per hex) -------------------------------------------------------------------------
    used: set[int] = set()
    out = []
    ids = Counter()
    for t in towns:
        home = grid.cell_at(t["x"], t["y"])
        order = [home] + sorted(t["hexes"], key=lambda i: math.hypot(grid.center(*grid.col_row(i))[0] - t["x"],
                                                                      grid.center(*grid.col_row(i))[1] - t["y"]))
        cell = next((i for i in order if i >= 0 and owner[i] >= 0 and i not in used), home)
        used.add(cell)
        cid = slug(t["name"])
        ids[cid] += 1
        if ids[cid] > 1:
            cid = f"{cid}-{ids[cid]}"
        ser = t["series"]
        growth = round(ser["2025"] / ser["2015"] - 1, 4) if ser["2015"] else None
        em = emirates[t["state"]]
        full = t["name"] if t["name"] == em["name"] else f"{t['name']}, {em['name']}"
        out.append({
            "id": cid, "community": cid, "name": t["name"], "name_ar": t["name_ar"], "full": full, "states": [em["abbr"]], "state": em["code"],
            "kind": "city" if t["name"] in CITY_NAMES else "town", "city_view": t["population"] >= CITY_VIEW_MIN,
            "metro": t["population"] >= CITY_VIEW_MIN, "capital": t["name"] == "Abu Dhabi",
            "x": round(t["x"], 1), "y": round(t["y"], 1), "cell": cell,
            "scope": "area", "population": t["population"], "population_estimated": True,
            "employed": None, "yields": {}, "jobs": {}, "wage": None, "unemployment": None, "pit_per_person": None,
            "gdp": None, "gdp_year": None, "growth": growth, "growth_years": [2015, 2025],
            "pop_series": {y: v for y, v in ser.items()},
            "footprint": sorted(set([cell] + [i for i in t["hexes"] if pop25[i] >= 1000 or built20[i] >= URBAN_SHARE * 16.2e6])),
            "urban": sorted((i for i in t["hexes"] if (built20[i] >= URBAN_SHARE * 16.2e6 or pop25[i] >= URBAN_POP) and i != cell),
                            key=lambda i: -(built20[i] / 16.2e6 + pop25[i] / 1e5)),
            "ranks": {}, "peers": [],
            "osm": t["osm"], "wikidata": t["wikidata"],
        })
    for key in ("population", "growth"):
        order = sorted((c for c in out if c.get(key) is not None), key=lambda c: -c[key])
        for r, c in enumerate(order, 1):
            c["ranks"][key] = r
    view = [c for c in out if c["city_view"]]
    for c in view:
        near = sorted((o for o in view if o is not c), key=lambda o: abs(math.log(o["population"] / c["population"])))
        c["peers"] = [o["id"] for o in near[:5]]
    write_web("cities.json", out)

    # --- emirates ------------------------------------------------------------------------------------------------
    town_by_name = {c["name"]: c for c in out}
    states = []
    pops = []
    for k, e in enumerate(emirates):
        cs = [i for i in range(n) if owner[i] == k]
        pop = round(sum(pop25[i] for i in cs))
        pops.append(pop)
        ser = {y: round(sum(pop_year[y][i] for i in cs)) for y in ("2015", "2020", "2025")}
        pct = world["pct"]
        land = None
        if cs:
            ok = [i for i in cs if world["cover"][i] > 0]
            if ok:
                land = {key: round(sum(pct[key][i] for i in ok) / len(ok) / 100, 4) for key in pct}
        cap = town_by_name.get(CAPITALS[e["code"]])
        states.append({
            "fips": e["code"], "abbr": e["abbr"], "name": e["name"], "name_ar": e["name_ar"], "states": [e["abbr"]],
            "population": pop, "population_estimated": True, "employed": None, "yields": {}, "jobs": {}, "wage": None,
            "unemployment": None, "pit_per_person": None, "gdp": None, "gdp_year": None,
            "growth": round(ser["2025"] / ser["2015"] - 1, 4) if ser["2015"] else None, "growth_years": [2015, 2025],
            "pop_series": ser, "ranks": {},
            "label": label_for([grid.center(*grid.col_row(i)) for i in cs]) if cs else {"x": 0, "y": 0, "angle": 0, "size": 8},
            "capitals": [{"community": cap["id"], "name": cap["name"], "role": "capital"}] if cap else [],
            "cells": len(cs), "land": land, "energy": None,
        })
    for key in ("population", "growth"):
        order = sorted(range(len(states)), key=lambda k: -(states[k][key] or 0))
        for r, k in enumerate(order, 1):
            states[k]["ranks"][key] = r
    write_web("states.json", states)

    total = sum(pops)
    s25 = sum(s["pop_series"]["2025"] for s in states)
    write_web("nation.json", {
        "vintage": "2025", "year": 2025, "population_date": "2025",
        "gdp_vintage": None,
        "years": {"population": 2025},
        "nation": {"population": total, "population_estimated": True, "employed": None, "yields": {}, "jobs": {}, "wage": None,
                   "unemployment": None, "pit_per_person": None, "gdp": None, "gdp_year": None,
                   "growth": round(s25 / sum(s["pop_series"]["2015"] for s in states) - 1, 4), "growth_years": [2015, 2025],
                   "pop_series": {y: sum(s["pop_series"][y] for s in states) for y in ("2015", "2020", "2025")}},
        "yields": [], "industries": {},
    })


def check(web_dir) -> list[tuple[str, str]]:
    import json

    out = []
    path = web_dir / "cities.json"
    if not path.exists():
        return [("NOTE", "cities.json not built")]
    cities = json.loads(path.read_text())
    ids = [c["id"] for c in cities]
    out.append(("PASS" if len(set(ids)) == len(ids) else "FAIL", f"{len(cities)} towns with unique ids"))
    cells = [c["cell"] for c in cities]
    dup = len(cells) - len(set(cells))
    out.append(("PASS" if not dup else "WARN", f"{dup} towns share a banner hex"))
    out.append(("PASS" if all(cities[k]["population"] >= cities[k + 1]["population"] for k in range(len(cities) - 1)) else "FAIL",
                "towns sorted by population"))
    return out
