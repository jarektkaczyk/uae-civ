"""Statistics Centre Abu Dhabi: population of the three Abu Dhabi regions, 2023 (revised) and 2024, and of the districts of
each region in 2024.

The figures are typed from the portal's "Population by Region 2024" table into `ae_scad_population.json` (page URL, read
date, every figure). The portal blocks repeated requests with a bot check, so the page itself cannot be cached; the curated
file is cached and cited in its place.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core import fetch
from ..core.source import Source, SourceInfo

FILE = Path(__file__).with_name("ae_scad_population.json")
REL = "ae_scad_population.json"


class AeScadPopulation(Source):
    info = SourceInfo(
        id="ae_scad_population",
        title="Abu Dhabi Population Trends 2024 (Abu Dhabi Census portal), curated table",
        publisher="Statistics Centre - Abu Dhabi (SCAD)",
        homepage="https://census.scad.gov.ae/",
        license="SCAD publishes an open-data policy based on the UAE Federal Open Data License "
        "(https://scad.gov.ae/documents/d/guest/scad-open-data-policy). Cite SCAD.",
        description="Residents of the Abu Dhabi, Al Ain and Al Dhafra regions in 2023 (revised) and 2024, and of the "
        "districts of each region in 2024, from the register-based census of the emirate, typed from the portal tables. "
        "The map shows each region's residents per km2 and its growth in 2024, Abu Dhabi and Al Ain as their regions, "
        "and the towns that are districts of a region.",
        used_for=["Abu Dhabi regions: residents per km2 and growth in 2024", "Abu Dhabi emirate population",
                  "Abu Dhabi and Al Ain (their regions)", "Towns of Abu Dhabi emirate (their districts)"],
    )

    def fetch(self, force=False):
        doc = json.loads(FILE.read_text(encoding="utf-8"))
        fetch.record_curated(self.id, FILE, REL, doc["page"], doc["read"])

    def process(self):
        doc = json.loads((self.raw_dir / REL).read_text(encoding="utf-8"))
        regions = {}
        for key, r in doc["regions"].items():
            regions[key] = {**r, "population": r["population_2024"]}
            if r["population_2023"]:
                check = round((r["population_2024"] / r["population_2023"] - 1) * 100, 1)
                if abs(check - r["growth_2024"]) > 0.15:
                    raise ValueError(f"{key}: typed growth {r['growth_2024']} differs from the figures ({check})")
        districts = doc.get("districts_2024") or {}
        if districts:  # every resident is in a district of a region or among the unknown (SCAD rounds to 5)
            total = sum(sum(d.values()) for d in districts.values()) + doc["districts_unknown_2024"]
            if abs(total - sum(r["population_2024"] for r in regions.values())) > 5 * sum(len(d) for d in districts.values()):
                raise ValueError(f"districts and unknown add up to {total:,}, not the emirate total")
        return {"vintage": "SCAD, population 2024 (R1)", "_files": [REL], "regions": regions, "districts_2024": districts,
                "districts_unknown_2024": doc.get("districts_unknown_2024"), "districts_page": doc.get("districts_page"),
                "emirate_total_2024": sum(r["population_2024"] for r in regions.values()), "notes": [doc["note"]]}
