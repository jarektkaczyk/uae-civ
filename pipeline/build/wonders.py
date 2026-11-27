"""Heritage and landmark markers of the UAE (wonders.json): UNESCO site, natural sites, landmarks, places of worship."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from ..core.store import load_interim, load_interim_payload, write_web
from .infrastructure import Locator

REQUIRES = ["_world", "ae_landmarks"]
PRODUCES = ["wonders.json"]

KIND_RULE = {"unesco": "unesco_property", "natural": "natural_site", "landmark": "landmark", "sacred": "worship"}
RULES = [
    {"id": "unesco_property", "kind": "unesco", "text": "The UNESCO World Heritage property in the UAE: the Cultural Sites of "
     "Al Ain. Its Hili Archaeological Park and the Al Ain Oasis are marked."},
    {"id": "natural_site", "kind": "natural", "text": "Natural sites that the UAE and its emirates present as their own: "
     "the highest mountains, the wetland of Ras Al Khor, the Liwa dunes and Sir Bani Yas."},
    {"id": "landmark", "kind": "landmark", "text": "Records, museums, forts and old quarters named in published lists of the "
     "emirates' heritage."},
    {"id": "worship", "kind": "sacred", "text": "Mosques that stand as national landmarks. They are marked quietly."},
]


def build() -> None:
    world = load_interim("_world")
    payload = load_interim_payload("ae_landmarks")
    points = payload["data"]["points"]
    loc = Locator(world)
    sites = []
    for p in points:
        at = loc.place(p["lon"], p["lat"], keep_water=False, rings=3)
        if at is None:
            print(f"    ! {p['name']} is not on a UAE hex")
            continue
        kind = p["kind"]
        sites.append({
            "id": p["id"], "name": p["name"], "short": p.get("short") or p["name"], "kind": kind, "rule": KIND_RULE[kind],
            "rank": None, "curated": True, "metrics": p.get("metrics") or {}, "ref": p["ref"],
            "component": p.get("component"), "component_id": None, "record": p.get("record"),
            "x": at["x"], "y": at["y"], "cell": at["cell"], "cells": None, "county": at["county"], "cbsa": None, "state": at["state"],
        })
    counts = Counter(s["kind"] for s in sites)
    write_web("wonders.json", {
        "version": 1,
        "vintage": {"heritage": payload.get("vintage")},
        "sources": ["ae_landmarks"],
        "rules": RULES,
        "national": {"unesco_properties": 1, "sacred_sites": counts.get("sacred", 0)},
        "wonders": sites,
    })
    print(f"    {len(sites)} markers: {dict(counts)}")


def check(web_dir) -> list[tuple[str, str]]:
    path = Path(web_dir) / "wonders.json"
    if not path.exists():
        return [("NOTE", "wonders.json not built")]
    try:
        doc = json.loads(path.read_text())
        world = json.loads((Path(web_dir) / "world.json").read_text())
    except (OSError, ValueError) as exc:
        return [("FAIL", f"wonders.json: cannot read output: {exc}")]
    size = int(world["grid"]["cols"]) * int(world["grid"]["rows"])
    sites = doc.get("wonders") or []
    ids = [s.get("id") for s in sites]
    out = []
    if len(ids) != len(set(ids)):
        out.append(("FAIL", "wonders.json: duplicate ids"))
    bad = [s.get("id") for s in sites if not isinstance(s.get("cell"), int) or not 0 <= s["cell"] < size]
    if bad:
        out.append(("FAIL", f"wonders.json: {len(bad)} sites have invalid cells"))
    rules = {r["id"] for r in doc.get("rules") or []}
    if any(s.get("rule") not in rules for s in sites):
        out.append(("FAIL", "wonders.json: a site names an unknown rule"))
    if not any(level == "FAIL" for level, _ in out):
        out.append(("PASS", f"wonders: {len(sites)} markers"))
    return out
