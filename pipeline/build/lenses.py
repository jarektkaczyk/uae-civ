"""Lenses (lenses.json) and the table of communities, districts and regions (counties.json).

Most lenses are gridded data summed or averaged per hex (WorldPop, GHSL, VIIRS-like night lights, ERA5-Land,
WorldCover, OpenStreetMap). Two lenses use official figures per Abu Dhabi region (SCAD). One lens averages the
residents per km2 of the communities and districts under a hex's 7 sample points.

A community's, district's or region's residents in counties.json are the WorldPop 2025 estimate, marked as an estimate:
no open official figure exists per OpenStreetMap boundary.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

from ..core.hexgrid import HexGrid
from ..core.store import load_interim, load_interim_payload, write_web

REQUIRES = ["_world", "_cells", "ae_osm", "ae_pop_worldpop", "ae_ghsl_built", "ae_ntl", "ae_climate", "ae_geo_worldcover",
            "ae_geo_etopo", "ae_scad_population"]
PRODUCES = ["lenses.json", "counties.json"]

GROUPS = [
    {"id": "people", "name": "People"},
    {"id": "built", "name": "Built environment"},
    {"id": "light", "name": "Night lights"},
    {"id": "land", "name": "Land"},
    {"id": "climate", "name": "Climate"},
    {"id": "official", "name": "Official figures"},
]

R = {  # ramps, dark to light
    "plum": ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"],
    "gold": ["#3a1c0b", "#7a4413", "#b8781f", "#e3b23c", "#f6e27f", "#fffbe0"],
    "teal": ["#0b2a2e", "#165a5c", "#2f8f83", "#7cc29a", "#d4ecb0", "#ffffe0"],
    "fire": ["#03051a", "#4c1d4b", "#a11a5b", "#e83f3f", "#f69c73", "#faebdd"],
    "cividis": ["#00224e", "#35456c", "#666970", "#948e77", "#c8b866", "#fee838"],
    "mako": ["#0b0405", "#382a54", "#395d9c", "#3497a9", "#60ceac", "#def5e5"],
    "blue": ["#08203e", "#0f4c81", "#2a7fc1", "#5fa8e0", "#a6d1f2", "#eaf5ff"],
    "rose": ["#2b0b1e", "#5e1742", "#93275f", "#c84f7c", "#ea8fa8", "#fbd9e1"],
    "rust": ["#1a0505", "#4a0f0f", "#80201a", "#b8452b", "#e07b54", "#f9c9a8"],
    "forest": ["#0b1f0f", "#14401c", "#1f6b2b", "#3a9443", "#7fc07a", "#d5efcd"],
    "farm": ["#141d05", "#2f4510", "#557019", "#84a02a", "#b8cf55", "#eef7b8"],
    "built": ["#121218", "#2c2c3c", "#4b4b66", "#727294", "#a3a3c2", "#e2e2f0"],
    "night": ["#05060f", "#1a1a46", "#4a2a7a", "#b0408a", "#f2874a", "#fff2a0"],
    "heat": ["#1d2b53", "#4c5d8a", "#9da6a0", "#f2c46a", "#e8782a", "#a31d1d"],
    "rain": ["#2b1d0b", "#6d4a1c", "#b08a3a", "#8fb8a0", "#3d8fb8", "#0f4c81"],
    "earth": ["#27200f", "#5e4a21", "#957a3d", "#c3a869", "#e3d3a2", "#f8f0d6"],
}

DIGITS = {"pct": 3, "float": 2, "int": 0}
DOMAIN_NOTE = "Colours span the 2nd to 98th percentile of hexes; values beyond are drawn at the end colours."  # Almanac only


def nice(v: float, up: bool) -> float:
    """v rounded outward (up or down) to 2 significant digits."""
    if v == 0:
        return 0
    mag = 10 ** (math.floor(math.log10(abs(v))) - 1)
    return round((math.ceil if up else math.floor)(v / mag) * mag, 10)


def percentile_domain(values: list, log: bool) -> list[float] | None:
    vals = sorted(v for v in values if v is not None and (v > 0 or not log))
    if not vals:
        return None
    lo, hi = vals[int(0.02 * (len(vals) - 1))], vals[int(0.98 * (len(vals) - 1))]
    lo, hi = nice(lo, False), nice(hi, True)
    return [lo, hi] if hi > lo else [lo, nice(vals[-1], True)]


def build() -> None:
    world = load_interim("_world")
    cells = load_interim("_cells")
    scad = load_interim_payload("ae_scad_population")
    grid = HexGrid(**world["grid"])
    n = grid.size
    owner, land_share = world["owner"], world["land_share"]
    uae = [o >= 0 for o in owner]
    area = cells["area_land_km2"]
    hex_km2 = 1.5 * math.sqrt(3) * grid.radius ** 2
    pop, built, ntl, clim = cells["pop"], cells["built_m2"], cells["ntl"], cells["climate"]
    pct = world["pct"]
    cover = world["cover"]

    def per_hex(f):
        return [f(i) if uae[i] else None for i in range(n)]

    lenses = []

    def add(lid, group, name, unit, fmt, scale, ramp, values, source, description, *, icon=None, emoji=None, higher="neutral", note=None,
            short=None, domain=None, method=None):
        if not any(v is not None for v in values):
            print(f"    lens {lid}: no data")
            return
        d = {"id": lid, "group": group, "name": name, "icon": icon, "emoji": emoji or "\U0001F4CD", "unit": unit, "format": fmt, "scale": scale,
             "ramp": R[ramp], "higher_is": higher, "source": source, "description": description, "values": values}
        if note:
            d["note"] = note
        if method:
            d["scale_note"] = method  # method text: the Almanac only
        if short:
            d["short_name"] = short
        if domain:
            d["domain"] = domain
        lenses.append(d)

    # --- people -----------------------------------------------------------------------------------------------------
    p25, p15 = pop["2025"], pop["2015"]
    dens = per_hex(lambda i: round(p25[i] / area[i], 1) if p25[i] is not None and area[i] and area[i] > 1.0 else None)
    add("density", "people", "Residents per km2", "people per km2", "int", "log", "plum", dens, "ae_pop_worldpop",
        "Modelled residents of 2025 per km2 of the hex's land.", icon="l-density", emoji="\U0001F465",
        method="A WorldPop model estimate, not a census count.")
    growth = per_hex(lambda i: round(p25[i] / p15[i] - 1, 3) if p15[i] and p15[i] >= 200 and p25[i] is not None else None)
    add("growth", "people", "Population change 2015 to 2025", "change in residents", "pct", "linear", "teal", growth,
        "ae_pop_worldpop", "Change in modelled residents from 2015 to 2025.", emoji="\U0001F4C8", short="Population change",
        method="A WorldPop model estimate. WorldPop fits every year to a national total, so most hexes rise by about a third: "
             "look for hexes far above or below that. Blank where the hex had fewer than 200 residents in 2015.")
    # community and district density
    cinfo = world["county_info"]
    cpop = cells["county"]["pop2025"]
    cdens = []
    for k, c in enumerate(cinfo):
        cdens.append(round(cpop[k] / c["km2"], 1) if c["km2"] and c["km2"] > 0.05 else None)
    cs = world["county_samples"]
    cd_hex = [None] * n
    for i in range(n):
        if not uae[i] or not cs[i]:
            continue
        vals = [cdens[k] for k in cs[i] if k >= 0 and cdens[k] is not None]
        if vals:
            cd_hex[i] = round(sum(vals) / len(vals), 1)
    add("community_density", "people", "Residents per km2 by community", "people per km2", "int", "log", "plum", cd_hex, "ae_osm",
        "Modelled residents of 2025 divided by the area of the community (Dubai) or district (Abu Dhabi, Sharjah and other "
        "cities) under the hex's sample points.", short="Density by community",
        method="Communities and districts are OpenStreetMap boundaries; residents are a WorldPop estimate for 2025. Blank "
             "where no community or district is mapped.")

    # --- built environment ------------------------------------------------------------------------------------------
    b20, b00 = built["2020"], built["2000"]
    land_m2 = [(area[i] or 0) * 1e6 for i in range(n)]
    add("built_share", "built", "Built-up surface 2020", "share of land", "pct", "log", "built",
        per_hex(lambda i: round(min(1.0, b20[i] / land_m2[i]), 4) if b20[i] is not None and land_m2[i] > 1e6 else None),
        "ae_ghsl_built", "Building footprint area in 2020 as a share of the hex's land.", icon="l-developed", emoji="\U0001F3D9",
        short="Built-up surface")
    add("built_growth", "built", "Built-up growth since 2000", "points of land", "pct", "linear", "fire",
        per_hex(lambda i: round(min(1.0, max(0.0, b20[i] - b00[i]) / land_m2[i]), 4) if b20[i] is not None and b00[i] is not None and land_m2[i] > 1e6 else None),
        "ae_ghsl_built", "Building footprint area added between 2000 and 2020, as a share of the hex's land.", emoji="\U0001F3D7",
        method="The 2000 and 2005 epochs are modelled from Landsat.", short="Built-up growth")
    add("urban_cover", "built", "Built-up land cover 2021", "share of land", "pct", "linear", "built",
        per_hex(lambda i: round(pct["developed"][i] / 100, 2) if cover[i] else None), "ae_geo_worldcover",
        "Share of the hex's land that is built up (ESA WorldCover 2021, 10 m).", short="Built-up cover", domain=[0, 0.6])
    roads = cells["roads_km"]["all"]
    add("roads", "built", "Main roads", "km per 100 km2", "float", "linear", "gold",
        per_hex(lambda i: round(roads[i] / area[i] * 100, 1) if roads[i] is not None and area[i] and area[i] > 1.0 else None), "ae_osm",
        "Length of motorways, trunk roads and primary roads per 100 km2 of land.", emoji="\U0001F6E3",
        method="Both carriageways of a motorway count.", short="Main roads")

    # --- night lights ------------------------------------------------------------------------------------------------
    n25, n14 = ntl["2025"], ntl["2014"]
    add("ntl", "light", "Night lights 2025", "nW per cm2 per sr", "float", "log", "night", per_hex(lambda i: n25[i] if n25[i] is not None else None),
        "ae_ntl", "Mean brightness of the hex at night in 2025 (extended VIIRS-like series).", emoji="\U0001F303")
    add("ntl_growth", "light", "Night-light growth since 2014", "nW per cm2 per sr", "float", "linear", "fire",
        per_hex(lambda i: round(n25[i] - n14[i], 3) if n25[i] is not None and n14[i] is not None else None), "ae_ntl",
        "Change in mean night brightness from 2014 to 2025.", emoji="\U0001F4A1", short="Night-light growth",
        method="Negative where the hex got darker.")

    # --- land -----------------------------------------------------------------------------------------------------
    def land_lens(lid, name, keys, ramp, desc, emoji, icon=None, short=None, domain=None):
        vals = per_hex(lambda i: round(sum(pct[k][i] for k in keys) / 100, 2) if cover[i] else None)
        add(lid, "land", name, "share of land", "pct", "linear", ramp, vals, "ae_geo_worldcover", desc, emoji=emoji, icon=icon, short=short,
            domain=domain)

    land_lens("farmland", "Farmland", ["crop"], "farm", "Share of the hex's land in cropland (ESA WorldCover 2021).", "\U0001F69C", "l-farmland", domain=[0, 0.3])
    land_lens("trees", "Trees and palms", ["forest"], "forest", "Share of the hex's land with tree cover (ESA WorldCover 2021).",
              "\U0001F334", "l-forest", domain=[0, 0.25])
    land_lens("scrub", "Desert scrub", ["shrub"], "earth", "Share of the hex's land with shrubland (ESA WorldCover 2021).", "\U0001F335", domain=[0, 0.35])
    land_lens("wetland", "Mangroves and wetland", ["wetland"], "teal", "Share of the hex's land in herbaceous wetland or mangroves "
              "(ESA WorldCover 2021).", "\U0001F33F", short="Mangroves", domain=[0, 0.5])
    elev = world["elev"]
    add("elevation", "land", "Elevation", "m above sea level", "int", "linear", "earth", per_hex(lambda i: elev[i] if world["water"][i] == 0 else None),
        "ae_geo_etopo", "Mean height of the hex's land (ETOPO 2022).", emoji="\u26f0")
    add("sea_distance", "land", "Distance to the sea", "km", "float", "linear", "blue", cells["sea_km"], "ae_geo_etopo",
        "Distance from the hex centre to the nearest sea or lake hex, in steps of the grid.", emoji="\U0001F30A", short="Distance to sea",
        method="Counted in whole hex steps of 4.3 km.")
    add("protected", "land", "Protected land", "share of land", "pct", "linear", "forest", cells["protected"], "ae_osm",
        "Share of the hex's land inside an OpenStreetMap protected area or nature reserve.", emoji="\U0001F98C",
        method="Only areas mapped in OpenStreetMap count.", domain=[0, 1])

    # --- climate -----------------------------------------------------------------------------------------------------
    add("hot_days", "climate", "Days at 45 C or above", "days per year", "float", "linear", "heat", clim["hot_days"], "ae_climate",
        "Days a year when the highest air temperature at 2 m reached 45 C, mean of 2022 to 2024.", emoji="\U0001F321",
        method="NASA POWER cells (MERRA-2) are about 50 km wide: a city street is hotter than its cell.", short="Days at 45 C")
    add("summer_tmax", "climate", "Summer highs", "C", "float", "linear", "heat", clim["summer_tmax"], "ae_climate",
        "Mean daily highest air temperature at 2 m in June, July and August, mean of 2022 to 2024.", emoji="\u2600",
        method="NASA POWER cells (MERRA-2) are about 50 km wide.")
    add("rain", "climate", "Rainfall", "mm per year", "int", "linear", "rain", clim["rain_mm"], "ae_climate",
        "Mean annual precipitation, 2022 to 2024 (NASA POWER, 0.5 degree grid).", emoji="\U0001F327", method="Three years only: rain in the UAE varies a lot from year to year.")

    # --- official figures: Abu Dhabi regions (SCAD) --------------------------------------------------------------------
    regions = scad["data"]["regions"]
    region = cells["region"]
    cinfo_by_osm = {c["osm"]: c for c in cinfo}
    reg_rows = {}
    for k, c in enumerate(cinfo):
        if c["level"] == 6:
            key = {"Abu Dhabi": "abu_dhabi", "Al Ain": "al_ain", "Al Dhafrah Region": "al_dhafra"}.get(c["name"])
            if key:
                reg_rows[k] = (key, c)
    dens_reg, gr_reg = {}, {}
    for k, (key, c) in reg_rows.items():
        r = regions[key]
        dens_reg[k] = round(r["population"] / c["km2"], 1)
        gr_reg[k] = r["growth_2024"]
    add("ad_region_density", "official", "Abu Dhabi emirate: residents per km2, 2024", "people per km2", "float", "log", "plum",
        [dens_reg.get(region[i]) if region[i] is not None else None for i in range(n)], "ae_scad_population",
        "Residents of each Abu Dhabi region in 2024 (SCAD register-based census) per km2 of the region.", emoji="\U0001F4CA",
        short="Abu Dhabi regions",
        note="Per region: Abu Dhabi, Al Ain and Al Dhafra. Other emirates have no value.")
    add("ad_region_growth", "official", "Abu Dhabi emirate: population growth 2024", "change in residents", "pct", "linear", "teal",
        [round(gr_reg[region[i]] / 100, 4) if region[i] in gr_reg else None for i in range(n)], "ae_scad_population",
        "Growth of each Abu Dhabi region's population in 2024 (SCAD).", emoji="\U0001F4C8", short="Abu Dhabi growth 2024",
        note="Per region: Abu Dhabi, Al Ain and Al Dhafra. Other emirates have no value.")

    short = {
        "density": "Residents per km2 of land.", "growth": "Change in residents, 2015 to 2025.",
        "community_density": "Residents per km2 of the community or district.", "built_share": "Share of land covered by buildings.",
        "built_growth": "Building area added since 2000, as a share of land.", "urban_cover": "Share of land that is built up.",
        "roads": "Main road length per 100 km2.", "ntl": "Brightness at night, 2025.", "ntl_growth": "Change in night brightness, 2014 to 2025.",
        "farmland": "Share of land in farms.", "trees": "Share of land under trees and palms.", "scrub": "Share of land under desert scrub.",
        "wetland": "Share of land in mangroves and wetland.", "elevation": "Height above sea level.", "sea_distance": "Distance to the sea.",
        "protected": "Share of land that is protected.", "hot_days": "Days a year at 45 C or above.",
        "summer_tmax": "Typical daily high from June to August.", "rain": "Rain per year.",
        "ad_region_density": "Residents per km2 of each Abu Dhabi region, 2024.", "ad_region_growth": "Population growth of each Abu Dhabi region in 2024.",
    }
    for lens in lenses:
        # The legend shows one plain sentence; how the numbers were made goes to the Almanac (scale_note).
        full = lens["description"]
        lens["description"] = short.get(lens["id"], full)
        if lens["description"] != full:
            lens["scale_note"] = " ".join(x for x in (full, lens.get("scale_note")) if x)
    for lens in lenses:
        if "domain" not in lens:
            lens["domain"] = percentile_domain(lens["values"], lens["scale"] == "log")
            lens["scale_note"] = " ".join(x for x in (lens.get("scale_note"), DOMAIN_NOTE) if x)
    groups = [g for g in GROUPS if any(l["group"] == g["id"] for l in lenses)]
    write_web("lenses.json", {"vintage": "WorldPop 2025; GHSL 2020; night lights 2025; NASA POWER 2022-2024; WorldCover 2021; SCAD 2024",
                              "groups": groups, "lenses": lenses})
    print(f"    {len(lenses)} lenses: " + ", ".join(l["id"] for l in lenses))

    # --- counties.json: one row per community, district and region -------------------------------------------------------
    def tf(key, label, fmt="text", unit=None, desc=""):
        return {"key": key, "label": label, "format": fmt, "unit": unit, "higher_is": "neutral", "source": "ae_osm", "description": desc,
                "level": "gmina", "group": "people"}

    fields = [
        tf("geoid", "Code"), tf("name", "Name"), tf("type", "Kind", desc="Community (Dubai), district (Abu Dhabi, Sharjah and other cities) or region (Abu Dhabi emirate)."),
        tf("district", "Emirate"), tf("state", "Emirate code"),
        {"key": "population", "label": "Residents, estimate 2025", "format": "int", "unit": "people", "higher_is": "neutral",
         "source": "ae_pop_worldpop", "description": "Estimated residents inside the boundary in 2025 (WorldPop model).",
         "level": "gmina", "group": "people"},
        {"key": "area_km2", "label": "Area", "format": "km2", "unit": "km2", "higher_is": "neutral", "source": "ae_osm",
         "description": "Area of the boundary.", "level": "gmina", "group": "people"},
        {"key": "density", "label": "Residents per km2, estimate 2025", "format": "int", "unit": "people per km2", "higher_is": "neutral",
         "source": "ae_pop_worldpop", "description": "Estimated residents per km2 of the boundary in 2025 (WorldPop model).",
         "level": "gmina", "group": "people"},
        {"key": "built_share", "label": "Built-up surface 2020", "format": "pct", "unit": "share of area", "higher_is": "neutral",
         "source": "ae_ghsl_built", "description": "Building footprint area in 2020 as a share of the boundary's area.", "level": "gmina",
         "group": "built"},
        {"key": "built_growth", "label": "Built-up growth since 2000", "format": "pct", "unit": "points of area", "higher_is": "neutral",
         "source": "ae_ghsl_built", "description": "Building footprint area added from 2000 to 2020 as a share of the boundary's area.",
         "level": "gmina", "group": "built"},
        tf("cbsa", "Town", desc="The town whose hexes hold this boundary, if any."),
        {"key": "cell", "label": "Hex", "format": "int", "unit": None, "higher_is": "neutral", "source": "ae_osm", "description": "A hex of the boundary.",
         "level": "gmina", "group": "people"},
    ]
    em_names = {e["abbr"]: e["name"] for e in world["emirates_info"]}
    kind_cell = {}
    for i, c in enumerate(world["county"]):
        if c >= 0 and c not in kind_cell:
            kind_cell[c] = i
    rows = []
    for k, c in enumerate(cinfo):
        km2 = c["km2"]
        pop_k = round(cpop[k]) if cpop[k] else 0
        b = cells["county"]["built_m2"]
        rows.append([c["geoid"], c["name"], c["type"], em_names.get(c["emirate"], c["emirate"]), c["emirate"], pop_k, km2,
                     round(cpop[k] / km2, 1) if km2 and km2 > 0.05 else None,
                     round(min(1.0, b["2020"][k] / (km2 * 1e6)), 4) if km2 and km2 > 0.05 else None,
                     round(min(1.0, max(0.0, b["2020"][k] - b["2000"][k]) / (km2 * 1e6)), 4) if km2 and km2 > 0.05 else None,
                     None, kind_cell.get(k)])
    write_web("counties.json", {"vintage": "WorldPop 2025; GHSL 2000-2020; OpenStreetMap boundaries", "fields": fields,
                                "columns": [f["key"] for f in fields], "rows": rows})


def check(web_dir) -> list[tuple[str, str]]:
    path = Path(web_dir) / "lenses.json"
    if not path.exists():
        return [("NOTE", "lenses.json missing (pipeline.check reports it)")]
    doc = json.loads(path.read_text())
    out = []
    by_id = {l.get("id"): l for l in doc.get("lenses", []) if isinstance(l, dict)}
    out.append(("PASS" if len(by_id) >= 20 else "NOTE", f"{len(by_id)} lenses (target 20 or more)"))
    for lid, lens in by_id.items():
        vals = [v for v in lens.get("values") or [] if v is not None]
        if vals:
            vals.sort()
            out.append(("PASS", f"lens {lid}: {len(vals)} hexes, median {vals[len(vals) // 2]}"))
    return out
