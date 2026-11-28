"""Official population figures for the builders (a helper, not a builder): the UAE, the emirates and named places.

A place is shown with an official figure when its statistics office publishes one: the Sharjah Census 2025 cities and
areas, Fujairah City and Dibba (Fujairah Statistics Centre), Hatta (a Dubai community), and the districts of the three
Abu Dhabi regions (SCAD). Dubai and Ajman show their emirate, Abu Dhabi and Al Ain their SCAD region. A district or a
community is shown as part of its parent, which keeps its own total.
"""

from __future__ import annotations

import re

from ..core.i18n import official_name

SCAD_TOWNS = {"Abu Dhabi": "abu_dhabi", "Al Ain": "al_ain"}  # cities that show their SCAD region
SCAD_REGIONS = {"Abu Dhabi": "abu_dhabi", "Al Ain": "al_ain", "Al Dhafrah Region": "al_dhafra"}  # OSM level-6 name -> SCAD key
REGION_NAMES = {"abu_dhabi": "Abu Dhabi Region", "al_ain": "Al Ain Region", "al_dhafra": "Al Dhafra Region"}
ABU_DHABI = "01"
# OpenStreetMap town name -> SCAD district name, where the two spell it differently.
SCAD_DISTRICT_OF = {
    "Dalma": "Delma and Surrounding Islands", "Al Dhannah": "Jabal Al Dhannah", "Al Mirfa": "Al Marfa", "Sila": "Al Sila'",
    "Ash Shiweb": "Al Shiwayb", "Gantout": "Ghantout", "Bateen Liwa": "Bateen Liwa&Al Mirayr",
}


def norm(name: str) -> str:
    """A name for matching: official spelling, no apostrophes or modifier letters, lower case."""
    s = official_name(name).replace("\u02bb", "").replace("'", "")
    return re.sub(r"\s+", " ", s).strip().lower()


def official_places(off: dict, scad: dict) -> dict[str, dict]:
    """OpenStreetMap town name -> its official figure {name, population, year, kind, area, emirate?, region?, part_of?,
    scope?}. Abu Dhabi and Al Ain take their SCAD region. SCAD districts are matched by `district_figure`."""
    out = {}
    for name, p in off["places"].items():
        out[p.get("osm", name)] = {"name": name, "population": p["population"], "year": p["year"], "kind": p.get("kind", "count"),
                                   "area": p["area"], "emirate": p.get("emirate"), "part_of": p.get("part_of"),
                                   "publisher": p["publisher"]}
    for name, key in SCAD_TOWNS.items():
        r = scad["regions"][key]
        out[name] = {"name": name, "population": r["population_2024"], "year": 2024, "kind": "count", "area": "region",
                     "region": key, "emirate": ABU_DHABI, "scope": REGION_NAMES[key], "publisher": "SCAD"}
    return out


def district_figure(scad: dict, region: str | None, name: str) -> dict | None:
    """The SCAD 2024 district figure of an Abu Dhabi town, matched by name within its region; None when there is none."""
    if not region:
        return None
    table = (scad.get("districts_2024") or {}).get(region) or {}
    want = norm(SCAD_DISTRICT_OF.get(name, name))
    for district, pop in table.items():
        if norm(district) == want:
            return {"name": name, "district": district, "population": pop, "year": 2024, "kind": "count", "area": "district",
                    "region": region, "emirate": ABU_DHABI, "part_of": REGION_NAMES[region], "publisher": "SCAD"}
    return None


def emirate_figures(off: dict, scad: dict) -> dict[str, dict]:
    """Emirate code -> {population, year, kind, growth, pop_series, publisher}; Abu Dhabi is the sum of the SCAD regions.
    Growth is the change over 2025 where the office publishes both years (or the rate itself), else None."""
    out = {}
    for code, e in off["emirates"].items():
        growth = e.get("growth_2025")
        series = {str(e["year"]): e["population"]}
        if e.get("population_2024") and e["year"] == 2025:
            series = {"2024": e["population_2024"], **series}
            if growth is None:
                growth = round(e["population"] / e["population_2024"] - 1, 4)
        out[code] = {"population": e["population"], "year": e["year"], "kind": e.get("kind", "count"), "growth": growth,
                     "pop_series": series, "publisher": e["publisher"]}
    regions = scad["regions"]
    out[ABU_DHABI] = {"population": sum(r["population_2024"] for r in regions.values()), "year": 2024, "kind": "count",
                      "growth": None,
                      "pop_series": {"2023": sum(r["population_2023"] for r in regions.values()),
                                     "2024": sum(r["population_2024"] for r in regions.values())}, "publisher": "SCAD"}
    return out


def national_figure(off: dict) -> dict:
    """The UAE: population, year, date, growth over 2025 (from the 2024 figure) and the published series."""
    n = off["national"]
    growth = round(n["population"] / n["population_2024"] - 1, 4) if n.get("population_2024") and n["year"] == 2025 else None
    series = {str(y): n[f"population_{y}"] for y in (2020, 2024) if n.get(f"population_{y}")}
    return {"population": n["population"], "year": n["year"], "date": n.get("date") or str(n["year"]), "growth": growth,
            "kind": n.get("kind", "count"), "pop_series": {**series, str(n["year"]): n["population"]}}


def region_keys(world: dict) -> dict[int, str]:
    """County index of each Abu Dhabi region (OpenStreetMap level 6) -> SCAD key."""
    return {k: SCAD_REGIONS[c["name"]] for k, c in enumerate(world["county_info"])
            if c.get("level") == 6 and c["name"] in SCAD_REGIONS}
