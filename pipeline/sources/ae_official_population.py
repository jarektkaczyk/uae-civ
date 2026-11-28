"""Official population figures: the UAE (FCSC), Dubai and Hatta (DDSE), Sharjah (DSCD census 2025), Ajman (SCC),
Fujairah (FSC), Ras Al Khaimah (RAK Statistics Center, census 2023).

The figures are typed from each publisher's page into `ae_official_population.json`: one table per publisher with its
official page, the release date, a note where a figure was read from a press report of the release, and every figure
with its kind (count or official estimate). Each table is cached as its own curated file, so the Almanac cites each
publisher with its own page. Abu Dhabi comes from `ae_scad_population`. Umm Al Quwain has no published figure after the
2005 federal census, so it has no entry here.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from ..core import fetch
from ..core.source import Source, SourceInfo

FILE = Path(__file__).with_name("ae_official_population.json")
TOLERANCE = 0.001  # the named places of a complete table may differ from the total by rounding (Sharjah: 99 people)


def load(path: Path = FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def merge(tables: dict) -> dict:
    """One view of every table: national, emirates {code}, places {name}, and the emirates whose named places cover all
    their land (`complete`). A figure that two tables give is an error."""
    out = {"national": None, "emirates": {}, "places": {}, "complete": []}
    for rel, tb in tables.items():
        cite = {"publisher": tb["publisher"], "page": tb["page"], "file": rel}
        if "national" in tb:
            if out["national"]:
                raise ValueError(f"{rel}: a second national figure")
            out["national"] = {**tb["national"], **cite}
        for code, e in (tb.get("emirates") or {}).items():
            if code in out["emirates"]:
                raise ValueError(f"{rel}: emirate {code} is given twice")
            out["emirates"][code] = {**e, **cite}
        codes = list((tb.get("emirates") or {}))
        for name, p in (tb.get("places") or {}).items():
            if name in out["places"]:
                raise ValueError(f"{rel}: place {name} is given twice")
            out["places"][name] = {**p, **cite, "emirate": codes[0] if len(codes) == 1 else None}
        if tb.get("complete"):
            (code,) = codes
            total = tb["emirates"][code]["population"]
            parts = sum(p["population"] for p in tb["places"].values())
            if abs(parts - total) > TOLERANCE * total:
                raise ValueError(f"{rel}: the named places ({parts:,}) do not add up to the emirate ({total:,})")
            out["complete"].append(code)
    return out


class AeOfficialPopulation(Source):
    info = SourceInfo(
        id="ae_official_population",
        title="Population of the UAE, its emirates and cities: newest official figures, curated",
        publisher="FCSC; Dubai Data and Statistics Establishment (Digital Dubai); Sharjah Department of Statistics and "
        "Community Development; Ajman Statistics and Competitiveness Centre; Fujairah Statistics Centre; Ras Al Khaimah "
        "Statistics Center",
        homepage="https://fcsc.gov.ae/",
        license="Published statistics of the federal and emirate statistics offices, cited with their publisher. "
        "No account or sign-up.",
        description="Residents of the UAE at the end of 2025 (FCSC), of Dubai at the end of 2025 and of Hatta at the end "
        "of 2024 (Digital Dubai), of Sharjah and its nine cities and areas in the Sharjah Census 2025, of Ajman in 2024 "
        "(SCC official estimate), of Fujairah, Fujairah City and Dibba in mid-2025 (Fujairah Statistics Centre official "
        "estimates) and of Ras Al Khaimah in its 2023 census (RAK Statistics Center, in thousands). The Sharjah Census "
        "lists nine cities and areas that add up to 2,135,789, 99 fewer than its total of 2,135,888. The exact FCSC and "
        "Dubai totals are read from press reports of the releases, because the publishers' sites refuse automated requests.",
        used_for=["UAE population", "Emirate population", "City and town population"],
    )

    def fetch(self, force=False):
        doc = load()
        for rel, tb in doc["tables"].items():
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / rel
                src.write_text(json.dumps(tb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                fetch.record_curated(self.id, src, rel, tb["page"], doc["read"])

    def process(self):
        doc = load()
        tables = {rel: json.loads((self.raw_dir / rel).read_text(encoding="utf-8")) for rel in doc["tables"]}
        data = merge(tables)
        return {"vintage": "FCSC 2025; Digital Dubai 2025; Sharjah Census 2025; Ajman SCC 2024; Fujairah FSC 2025; "
                           "Ras Al Khaimah census 2023",
                "_files": sorted(tables), **data, "notes": [doc["note"]]}
