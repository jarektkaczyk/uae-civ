"""Hand-picked landmarks, heritage and natural sites of the UAE (no download: the list is in ae_landmarks.json)."""

from __future__ import annotations

import json
from pathlib import Path

from ..core import fetch
from ..core.source import Source, SourceInfo

FILE = Path(__file__).with_name("ae_landmarks.json")


class AeLandmarks(Source):
    info = SourceInfo(
        id="ae_landmarks",
        title="Landmarks, heritage and natural sites of the UAE (curated list)",
        publisher="This project, from UNESCO, Wikipedia and OpenStreetMap",
        homepage="https://whc.unesco.org/en/statesparties/ae",
        license="Facts and coordinates are not copyrightable; each item links the page it comes from. Wikipedia text "
        "is not copied. Coordinates are checked against OpenStreetMap (ODbL).",
        description="The UNESCO World Heritage property in the UAE, the best-known natural sites, records, museums, "
        "forts, old quarters and places of worship that stand as national landmarks. Places of worship are shown as "
        "quiet markers.",
        used_for=["Heritage markers on the map"],
    )

    def fetch(self, force=False):
        doc = json.loads(FILE.read_text(encoding="utf-8"))
        fetch.record_curated(self.id, FILE, FILE.name, doc["page"], doc["read"])

    def process(self):
        doc = json.loads((self.raw_dir / FILE.name).read_text(encoding="utf-8"))
        return {"vintage": "curated list, 2026-11-27", "_files": [FILE.name], "rule": doc["rule"], "points": doc["items"]}
