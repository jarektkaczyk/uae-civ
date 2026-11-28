"""Towns, emirates and the country: cities.json, states.json, nation.json.

A town is an OpenStreetMap city or town node of the UAE. Every UAE land hex with residents belongs to the nearest
town of its own emirate (a city claims its hexes within 40 km first, a town within 12 km); the hexes make the town's
footprint on the map.

Populations are official figures only (ae_official_population, ae_scad_population, pipeline/build/official.py):
- the country: FCSC; an emirate: its own statistics office (Abu Dhabi: the sum of the three SCAD regions). Umm Al
  Quwain has no figure after the 2005 census and shows the WorldPop 2025 estimate, marked `population_estimated`;
- a town shows its own published figure, with its year and kind (count or official estimate): the Sharjah Census
  cities and areas, Fujairah City and Dibba, Hatta and the SCAD districts (as `part_of` their parent). Dubai and Ajman
  show their emirate, Abu Dhabi and Al Ain their SCAD region (`area`);
- any other town is shown by name only (`population` null) when the WorldPop estimate over its hexes reaches
  MIN_TOWN_POP. `size` (the official figure, else that estimate) orders the towns and sizes their drawing; it is never
  shown.
Growth is the official change from 2024 to 2025 where both years are published (the UAE, Dubai, Fujairah), else null.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from ..core.geo import MapProjection, Shape, ShapeIndex
from ..core.hexgrid import HexGrid
from ..core.i18n import official_name
from ..core.store import load_interim, write_web
from .official import ABU_DHABI, district_figure, emirate_figures, national_figure, official_places, region_keys

REQUIRES = ["_world", "_cells", "ae_osm", "ae_geo_admin", "ae_official_population", "ae_scad_population"]
PRODUCES = ["cities.json", "states.json", "nation.json"]

NAME_ONLY_SIZE = 20000  # a town shown by name only is drawn no bigger than a town of this size (cities keep their estimate)
MIN_TOWN_POP = 6000  # a town without an official figure is shown (by name) when its hexes hold this many modelled residents
MAX_LINK_KM = 12.0
CITY_REACH_KM = 40.0
CITY_VIEW_MIN = 40000
URBAN_POP = 4000  # or 4,000 modelled residents in 16 km2 (250 per km2)
URBAN_SHARE = 0.02  # a hex whose GHSL built-up surface is 2% of its area is part of the city
CAPITALS = {"01": "Abu Dhabi", "02": "Dubai", "03": "Sharjah", "04": "Ajman", "05": "Umm Al Quwain", "06": "Ras Al Khaimah",
            "07": "Fujairah"}
CITY_NAMES = {"Abu Dhabi", "Dubai", "Sharjah", "Ajman", "Umm Al Quwain", "Ras Al Khaimah", "Fujairah", "Al Ain"}  # claim a metro first
SKIP_NAMES = {"Deira", "Al Hili",  # quarters of Dubai and Al Ain that OSM also tags as towns
              "Al Buraimi", "Madha"}  # Omani towns next to the border
OMIT_NAMES = {"Qaraytaysah"}  # a hamlet name that the model gave Dubai's inland camps; no banner without a figure
# (Names that start with "Shabiyyat", public-housing quarters, get no banner without a figure either.)
RENAME = {"Al-Buraimi": "Al Buraimi"}
EMIRATE_OF = {"Manama": "04"}  # an Ajman exclave that the geoBoundaries outlines draw inside Fujairah
QUARTER_KM = 4.0  # a town node this close to a city node of its emirate is a quarter of the city (Khuzam in Ras Al Khaimah)
NODE_RINGS = 2  # a node outside every emirate outline (Ras Al Khaimah city sits on its creek) takes the land hex this close
GROWTH_YEARS = [2024, 2025]  # the one growth window: official change over 2025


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


def node_emirate(em_idx: ShapeIndex, grid: HexGrid, owner: list[int], x: float, y: float) -> int:
    """Index of the emirate whose outline holds (x, y), else the owner of the nearest land hex within NODE_RINGS, else -1."""
    e = em_idx.locate(x, y)
    if e >= 0:
        return e
    cell = grid.cell_at(x, y)
    if cell < 0:
        return -1
    seen, frontier = {cell}, [cell]
    best = (owner[cell], 0.0) if owner[cell] >= 0 else None
    for _ in range(NODE_RINGS):
        if best:
            break
        frontier = [nb for c in frontier for nb in grid.neighbours(c) if nb not in seen]
        seen.update(frontier)
        land = [c for c in frontier if owner[c] >= 0]
        if land:
            c = min(land, key=lambda c: math.hypot(grid.center(*grid.col_row(c))[0] - x, grid.center(*grid.col_row(c))[1] - y))
            best = (owner[c], 0.0)
    return best[0] if best else -1


def drop_quarters(cand: list[dict]) -> list[dict]:
    """Town nodes within QUARTER_KM of a city node of the same emirate are quarters of that city."""
    cities = [c for c in cand if c["place"] == "city"]
    return [c for c in cand if c["place"] == "city"
            or not any(o["state"] == c["state"] and math.hypot(o["x"] - c["x"], o["y"] - c["y"]) < QUARTER_KM for o in cities)]


def town_figure(c: dict, places_off: dict, scad: dict) -> dict | None:
    """The official figure of a town candidate: a named place, else (Abu Dhabi emirate) its SCAD district; else None.
    A node whose hex lies outside the three region outlines (an island, the coast) takes the one region whose districts
    have its name."""
    if c["name"] in places_off:
        return places_off[c["name"]]
    if c.get("region"):
        return district_figure(scad, c["region"], c["name"])
    if c.get("emirate_code") != ABU_DHABI:
        return None
    hits = [f for f in (district_figure(scad, r, c["name"]) for r in (scad.get("districts_2024") or {})) if f]
    return hits[0] if len(hits) == 1 else None


def build() -> None:
    world = load_interim("_world")
    cells = load_interim("_cells")
    osm = load_interim("ae_osm")
    adm = load_interim("ae_geo_admin")
    off = load_interim("ae_official_population")
    scad = load_interim("ae_scad_population")
    g = world["grid"]
    grid = HexGrid(g["radius"], g["cols"], g["rows"])
    p = world["projection"]
    proj = MapProjection(p["min_x"], p["max_y"], p["margin"])
    n = grid.size
    owner = world["owner"]
    state_codes = world["states"]
    emirates = adm["emirates"]
    pop25 = [v or 0.0 for v in cells["pop"]["2025"]]
    pop_year = {y: [v or 0.0 for v in arr] for y, arr in cells["pop"].items()}
    built20 = [v or 0.0 for v in cells["built_m2"]["2020"]]
    region_key = region_keys(world)
    places_off = official_places(off, scad)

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
        if name in SKIP_NAMES:
            continue
        x, y = proj(nd["lon"], nd["lat"])
        e = node_emirate(em_idx, grid, owner, x, y) if name in CITY_NAMES else em_idx.locate(x, y)
        if name in EMIRATE_OF:
            e = state_codes.index(EMIRATE_OF[name])
        if e < 0:
            continue
        cell = grid.cell_at(x, y)
        reg = region_key.get(cells["region"][cell]) if cell >= 0 and cells["region"][cell] is not None else None
        cand.append({"name": name, "name_ar": t.get("name:ar"), "place": "city" if name in CITY_NAMES else "town", "x": x, "y": y, "state": e,
                     "emirate_code": state_codes[e], "region": reg, "osm": nd["id"], "wikidata": t.get("wikidata")})
    print(f"    {len(cand)} city and town nodes inside the emirates")
    n0 = len(cand)
    cand = drop_quarters(cand)
    seen_names: set[str] = set()
    uniq = []
    for c in cand:  # two OpenStreetMap nodes with one name (Habshan, Hameem): the first one stays
        if c["name"] not in seen_names:
            uniq.append(c)
            seen_names.add(c["name"])
    print(f"    {n0 - len(cand)} quarters of a city and {len(cand) - len(uniq)} repeated names dropped")
    cand = uniq
    missing = sorted(set(places_off) - {c["name"] for c in cand})
    if missing:
        raise ValueError(f"official places without an OpenStreetMap town node: {missing}")

    # --- assign hexes (the footprint drawn on the map) -----------------------------------------------------------------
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
        model = round(sum(pop25[i] for i in cs))  # drawing size only: never shown
        o = town_figure(c, places_off, scad)
        if o:
            towns.append({**c, "name": o["name"], "hexes": cs, "official": o, "size": o["population"]})
        elif model >= MIN_TOWN_POP and c["name"] not in OMIT_NAMES and not c["name"].startswith("Shabiyyat"):
            towns.append({**c, "hexes": cs, "official": None, "size": model if c["place"] == "city" else min(model, NAME_ONLY_SIZE)})
    towns.sort(key=lambda t: -t["size"])
    named = [t for t in towns if t["official"] is None]
    print(f"    {len(towns)} towns, {len(towns) - len(named)} with an official figure; name only: "
          + ", ".join(t["name"] for t in named))

    # --- banner cells (one town per hex) -------------------------------------------------------------------------
    used: set[int] = set()
    out = []
    ids = Counter()
    for t in towns:
        home = grid.cell_at(t["x"], t["y"])
        dist = lambda i: math.hypot(grid.center(*grid.col_row(i))[0] - t["x"], grid.center(*grid.col_row(i))[1] - t["y"])  # noqa: E731
        if home < 0 or owner[home] < 0:
            home = min(t["hexes"], key=dist) if t["hexes"] else home
        order = [home] + sorted(t["hexes"], key=dist)
        cell = next((i for i in order if i >= 0 and owner[i] >= 0 and i not in used), home)
        used.add(cell)
        cid = slug(t["name"])
        ids[cid] += 1
        if ids[cid] > 1:
            cid = f"{cid}-{ids[cid]}"
        em = emirates[t["state"]]
        o = t["official"] or {}
        area = o.get("area") or ("city" if t["name"] in CITY_NAMES else "town")
        if area == "emirate":  # the figure covers the whole emirate, Hatta included for Dubai
            full = f"Emirate of {em['name']}"
        elif area == "region":
            full = o["scope"] if o["scope"].startswith(em["name"]) else f"{o['scope']}, {em['name']}"
        else:
            full = t["name"] if t["name"] == em["name"] else f"{t['name']}, {em['name']}"
        out.append({
            "id": cid, "community": cid, "name": t["name"], "name_ar": t["name_ar"], "full": full, "states": [em["abbr"]], "state": em["code"],
            "kind": "city" if t["name"] in CITY_NAMES else "town", "area": area, "part_of": o.get("part_of"),
            "city_view": t["size"] >= CITY_VIEW_MIN, "metro": t["size"] >= CITY_VIEW_MIN, "capital": t["name"] == "Abu Dhabi",
            "x": round(t["x"], 1), "y": round(t["y"], 1), "cell": cell,
            "scope": "area", "size": t["size"], "population": o.get("population"), "population_year": o.get("year"),
            "population_kind": o.get("kind"), "population_estimated": False if o else None,
            "employed": None, "yields": {}, "jobs": {}, "wage": None, "unemployment": None, "pit_per_person": None,
            "gdp": None, "gdp_year": None, "growth": None, "growth_years": None,
            "pop_series": {str(o["year"]): o["population"]} if o else None,
            "footprint": sorted(set([cell] + [i for i in t["hexes"] if pop25[i] >= 1000 or built20[i] >= URBAN_SHARE * 16.2e6])),
            "urban": sorted((i for i in t["hexes"] if (built20[i] >= URBAN_SHARE * 16.2e6 or pop25[i] >= URBAN_POP) and i != cell),
                            key=lambda i: -(built20[i] / 16.2e6 + pop25[i] / 1e5)),
            "ranks": {}, "peers": [],
            "osm": t["osm"], "wikidata": t["wikidata"],
        })
    for key in ("population", "growth"):
        order = sorted((c for c in out if c.get(key) is not None), key=lambda c: -c[key])
        for c in out:
            c["ranks"][key] = None
        for r, c in enumerate(order, 1):
            c["ranks"][key] = r
    view = [c for c in out if c["city_view"]]
    for c in view:
        near = sorted((o for o in view if o is not c), key=lambda o: abs(math.log(o["size"] / c["size"])))
        c["peers"] = [o["id"] for o in near[:5]]
    write_web("cities.json", out)

    # --- emirates ------------------------------------------------------------------------------------------------
    figs = emirate_figures(off, scad)
    town_by_name = {c["name"]: c for c in out}
    states = []
    for k, e in enumerate(emirates):
        cs = [i for i in range(n) if owner[i] == k]
        f = figs.get(e["code"])
        if f is None:  # no official figure (Umm Al Quwain): the WorldPop 2025 estimate over the emirate's hexes
            f = {"population": round(sum(pop25[i] for i in cs)), "year": 2025, "kind": "model", "growth": None, "estimated": True,
                 "pop_series": {y: round(sum(pop_year[y][i] for i in cs)) for y in ("2015", "2020", "2025")}}
        pct = world["pct"]
        land = None
        if cs:
            ok = [i for i in cs if world["cover"][i] > 0]
            if ok:
                land = {key: round(sum(pct[key][i] for i in ok) / len(ok) / 100, 4) for key in pct}
        cap = town_by_name.get(CAPITALS[e["code"]])
        states.append({
            "fips": e["code"], "abbr": e["abbr"], "name": e["name"], "name_ar": e["name_ar"], "states": [e["abbr"]],
            "population": f["population"], "population_year": f["year"], "population_kind": f["kind"],
            "population_estimated": bool(f.get("estimated")),
            "employed": None, "yields": {}, "jobs": {}, "wage": None,
            "unemployment": None, "pit_per_person": None, "gdp": None, "gdp_year": None,
            "growth": f["growth"], "growth_years": GROWTH_YEARS if f["growth"] is not None else None,
            "pop_series": f["pop_series"], "ranks": {},
            "label": label_for([grid.center(*grid.col_row(i)) for i in cs]) if cs else {"x": 0, "y": 0, "angle": 0, "size": 8},
            "capitals": [{"community": cap["id"], "name": cap["name"], "role": "capital"}] if cap else [],
            "cells": len(cs), "land": land, "energy": None,
        })
    for key in ("population", "growth"):
        order = sorted((k for k in range(len(states)) if states[k][key] is not None), key=lambda k: -states[k][key])
        for s in states:
            s["ranks"][key] = None
        for r, k in enumerate(order, 1):
            states[k]["ranks"][key] = r
    write_web("states.json", states)

    nat = national_figure(off)
    parts = sum(s["population"] for s in states)
    detail = ", ".join(f"{s['abbr']} {s['population']:,} ({s['population_year']})" for s in states)
    print(f"    UAE {nat['population']:,} ({nat['year']}); the emirates add up to {parts:,}: {detail}")
    write_web("nation.json", {
        "vintage": str(nat["year"]), "year": nat["year"], "population_date": nat["date"],
        "gdp_vintage": None,
        "years": {"population": nat["year"]},
        "nation": {"population": nat["population"], "population_year": nat["year"], "population_kind": nat["kind"],
                   "population_estimated": False, "employed": None,
                   "yields": {}, "jobs": {}, "wage": None, "unemployment": None, "pit_per_person": None, "gdp": None, "gdp_year": None,
                   "growth": nat["growth"], "growth_years": GROWTH_YEARS if nat["growth"] is not None else None,
                   "pop_series": nat["pop_series"]},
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
    size = [c.get("size", c.get("population")) or 0 for c in cities]
    out.append(("PASS" if all(size[k] >= size[k + 1] for k in range(len(size) - 1)) else "FAIL", "towns sorted by size"))
    bad = [c["id"] for c in cities if c.get("population") is not None
           and "population_kind" in c
           and not (isinstance(c.get("population_year"), int) and c.get("population_kind") in ("count", "estimate"))]
    out.append(("PASS" if not bad else "FAIL", f"towns with a population have its year and kind ({len(bad)} without)"))
    named = sum(c.get("population") is None for c in cities)
    out.append(("NOTE", f"{len(cities) - named} towns with an official figure, {named} shown by name only"))
    return out
