"""Desalination plants of the UAE (resources.json), from OpenStreetMap.

Power plants are not here: build/energy.py draws them once, from Global Energy Monitor, OpenStreetMap and WRI
(web/data/energy.json). A combined power and water plant is one desalination site here and one power plant there; the
site carries no MW, so its capacity is counted once.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

from ..core.store import load_interim, load_interim_payload, write_web
from .infrastructure import Locator

REQUIRES = ["_world", "ae_osm"]
PRODUCES = ["resources.json"]

SAME_SITE_KM = 2.0  # a smaller plant of the same type this close to a larger one is a unit of it


def _type(id_, name, category, icon, emoji, color, unit, description):
    return {"id": id_, "name": name, "category": category, "icon": icon, "emoji": emoji, "color": color, "unit": unit,
            "description": description, "source": "ae_osm"}


TYPES = [
    _type("desalination", "Desalination plant", "energy", "r-desal", "D", "#2a8fae", "sites",
          "Desalination plants named in OpenStreetMap, standalone or combined with a power plant. OpenStreetMap "
          "does not map their water capacity, so it stays unknown."),
]
TYPE_IDS = {t["id"] for t in TYPES}


# OpenStreetMap carries only an Arabic name on these; the English name is the operator's own.
NAME_FIX = {
    "relation/12163496": "Mohammed bin Rashid Al Maktoum Solar Park",
}


def clean_name(t: dict, oid: str | None = None) -> str | None:
    if oid in NAME_FIX:
        return NAME_FIX[oid]
    n = t.get("name:en") or t.get("name") or t.get("official_name")
    if n and re.search(r"[A-Za-z]", n):
        return n
    return None


def is_water(t: dict) -> bool:
    n = (clean_name(t) or "").lower()
    return "desal" in n or "water" in n or "iwpp" in n


def dedupe(items: list[dict]) -> list[dict]:
    """Drop the units of a plant that a larger item of the same type already stands for."""
    kept: list[dict] = []
    for it in sorted(items, key=lambda i: -(i["value"] or 0)):
        near = [k for k in kept if k["type"] == it["type"] and math.hypot(k["_lon"] - it["_lon"], k["_lat"] - it["_lat"]) * 105 <
                (SAME_SITE_KM + (1.5 * math.sqrt(k["_km2"] / math.pi) if k["_km2"] > 20 else 0.0))]
        if near and (it["value"] or 0) <= (near[0]["value"] or 0):
            continue
        kept.append(it)
    return kept


def build() -> None:
    world = load_interim("_world")
    payload = load_interim_payload("ae_osm")
    osm = payload["data"]
    locator = Locator(world)
    items = []
    for a in osm["areas"]:
        t = a["tags"]
        kind = a["kind"]
        name = clean_name(t, a["id"])
        if kind == "plant":
            # a power plant named as a water plant is also a desalination site; the power side is in energy.json
            if name and is_water(t):
                items.append({"id": a["id"] + "#water", "type": "desalination", "name": name, "value": None, "operator": t.get("operator"),
                              "ref": f"https://www.openstreetmap.org/{a['id']}", "_lon": a["lon"], "_lat": a["lat"], "_km2": a["km2"],
                              "combined_water": True})
        elif kind == "desal":
            if name:
                items.append({"id": a["id"], "type": "desalination", "name": name, "value": None, "operator": t.get("operator"),
                              "ref": f"https://www.openstreetmap.org/{a['id']}", "_lon": a["lon"], "_lat": a["lat"], "_km2": a["km2"]})
    # standalone desalination areas first, so a combined plant on the same site is dropped as a unit of it
    items = dedupe(sorted(items, key=lambda i: bool(i.get("combined_water"))))
    out = []
    for it in items:
        at = locator.place(it["_lon"], it["_lat"])
        if at is None:
            continue
        detail = " - ".join(x for x in [it.get("operator"), "Power and desalination plant" if it.get("combined_water") else None] if x) or None
        row = {k: v for k, v in it.items() if not k.startswith("_") and k != "combined_water"}
        out.append({**row, "status": None, "status_label": None, "status_note": None, "detail": detail, "year": None, **at})
    rank = {t["id"]: i for i, t in enumerate(TYPES)}
    out.sort(key=lambda i: (rank[i["type"]], -(i["value"] or -1), i["name"]))

    national, states = {}, defaultdict(dict)
    for t in TYPES:
        sel = [i for i in out if i["type"] == t["id"]]
        vals = [i["value"] for i in sel if isinstance(i.get("value"), (int, float))]
        national[t["id"]] = {"count": len(sel), "value": round(sum(vals), 1) if vals and t["unit"] == "MW" else None, "unit": t["unit"],
                             "by_status": {"unknown": {"count": len(sel), "value": round(sum(vals), 1) if vals and t["unit"] == "MW" else None}}}
    for st in sorted({i["state"] for i in out if i.get("state")}):
        for t in TYPES:
            sel = [i for i in out if i.get("state") == st and i["type"] == t["id"]]
            if sel:
                vals = [i["value"] for i in sel if isinstance(i.get("value"), (int, float))]
                states[st][t["id"]] = {"count": len(sel), "value": round(sum(vals), 1) if vals and t["unit"] == "MW" else None, "unit": t["unit"]}
    rule = ("Rule: every named desalination plant in OpenStreetMap, standalone or a power plant named as a water plant. "
            "A site within 2 km of a larger one counts as a unit of it. OpenStreetMap does not map water capacity or the "
            "commissioning date, so the map shows neither.")
    write_web("resources.json", {
        "version": 1,
        "vintage": {"desalination": payload.get("vintage")},
        "sources": ["ae_osm"],
        "types": TYPES,
        "items": out,
        "summary": {"note": "Totals cover the mapped sites only, as tagged in OpenStreetMap.", "national": national, "states": dict(states)},
        "rules": {"desalination": rule},
    })
    print(f"    {len(out)} sites: " + ", ".join(f"{n} {k}" for k, n in ((t['id'], sum(1 for i in out if i['type'] == t['id'])) for t in TYPES)))


def check(web_dir) -> list[tuple[str, str]]:
    web_dir = Path(web_dir)
    path = web_dir / "resources.json"
    if not path.exists():
        return [("NOTE", "resources.json not built")]
    out = []
    try:
        doc = json.loads(path.read_text())
        world = json.loads((web_dir / "world.json").read_text())
    except (OSError, ValueError) as exc:
        return [("FAIL", f"resources.json: cannot read output: {exc}")]
    size = int(world["grid"]["cols"]) * int(world["grid"]["rows"])
    type_ids = [t.get("id") for t in doc.get("types") or []]
    if len(type_ids) != len(set(type_ids)) or not type_ids:
        out.append(("FAIL", "resources.json: resource type ids are empty or duplicated"))
    bad = [i.get("id") for i in doc.get("items") or [] if i.get("type") not in type_ids or not isinstance(i.get("cell"), int) or not 0 <= i["cell"] < size]
    if bad:
        out.append(("FAIL", f"resources.json: {len(bad)} items have an unknown type or invalid cell"))
    if not any(level == "FAIL" for level, _ in out):
        out.append(("PASS", f"resources: {len(doc.get('items') or [])} sites, {len(type_ids)} types"))
    return out
