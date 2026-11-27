"""Population through time (timeline.json): per-hex density and change since 2015 for every year 2015 to 2025, for
the time slider of the density and change lenses (the Population over time animation).

Density is modelled residents per km2 of the hex's land (WorldPop R2025A, 1 km, as in lenses.py); change is the
residents of the year divided by the residents of 2015, minus 1, with the same rules as the change lens. Values are
stored only for UAE land cells (the `cells` list), as integers: density x 10 and change x 1000.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.store import load_interim, load_interim_payload, write_web

REQUIRES = ["_world", "_cells", "ae_pop_worldpop", "lenses.json"]
PRODUCES = ["timeline.json"]

NOTES = [
    "Density: modelled residents per km2 of the hex's land in each year (WorldPop R2025A, 1 km). Change: residents of "
    "the year divided by residents of 2015, minus 1.",
    "WorldPop fits every year to a national total, so most hexes rise by about a third between 2015 and 2025; the "
    "years show where the model puts the growth, not a count of people.",
]


def build() -> None:
    world = load_interim("_world")
    cells_i = load_interim("_cells")
    payload = load_interim_payload("ae_pop_worldpop")
    owner = world["owner"]
    cells = [i for i, o in enumerate(owner) if o >= 0]
    area = cells_i["area_land_km2"]
    pop = cells_i["pop"]
    years = sorted(pop)
    dates = [f"{y}-12-31" for y in years]
    p15 = pop["2015"]
    density, change = [], []
    for y in years:
        py = pop[y]
        density.append([round(py[i] / area[i] * 10) if py[i] is not None and area[i] and area[i] > 1.0 else None for i in cells])
        change.append([round((py[i] / p15[i] - 1) * 1000) if p15[i] and p15[i] >= 200 and py[i] is not None else None for i in cells])
    lenses = json.loads((Path(__file__).resolve().parents[2] / "web" / "data" / "lenses.json").read_text())
    dom = {l["id"]: l.get("domain") for l in lenses["lenses"] if l["id"] in ("density", "growth")}
    write_web("timeline.json", {
        "version": 1,
        "vintage": payload.get("vintage"),
        "sources": ["ae_pop_worldpop"],
        "dates": dates,
        "labels": years,
        "lens_dates": {"density": dates[-1], "growth": dates[-1]},
        "scale": {"density": 10, "growth": 1000},
        "domains": dom,
        "cells": cells,
        "density": density,
        "growth": change,
        "notes": NOTES,
        "rules": NOTES,
    })
    print(f"    {len(dates)} dates x {len(cells)} cells")


def check(web_dir) -> list[tuple[str, str]]:
    path = Path(web_dir) / "timeline.json"
    if not path.exists():
        return [("NOTE", "timeline.json missing (optional)")]
    doc = json.loads(path.read_text())
    out = []
    n, cells = len(doc.get("dates") or []), doc.get("cells") or []
    for key in ("density", "growth"):
        arr = doc.get(key) or []
        if len(arr) != n or any(len(a) != len(cells) for a in arr):
            out.append(("FAIL", f"timeline.json: {key} must have one array per date, one value per cell"))
        else:
            filled = sum(v is not None for v in arr[-1])
            out.append(("PASS", f"timeline.json {key}: {n} dates x {len(cells)} cells, {filled} with data on the last date"))
    world = Path(web_dir) / "world.json"
    if world.exists() and cells:
        w = json.loads(world.read_text())
        if any(c < 0 or c >= len(w["owner"]) or w["owner"][c] < 0 for c in cells):
            out.append(("FAIL", "timeline.json: every cell must be UAE land"))
    if doc.get("lens_dates", {}).get("density") not in (doc.get("dates") or []):
        out.append(("FAIL", "timeline.json: the density lens date is not among the dates"))
    return out
