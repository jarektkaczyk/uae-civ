"""The seven emirates: geoBoundaries ADM1 for the United Arab Emirates (OpenStreetMap-derived outlines)."""

from __future__ import annotations

import json

from ..core.geo import geojson_rings, load_geojson
from ..core.source import Source, SourceInfo

API = "https://www.geoboundaries.org/api/current/gbOpen/ARE/ADM1/"

# name as geoBoundaries writes it -> (code, abbreviation, English name, Arabic name)
EMIRATES = {
    "abu dhabi": ("01", "AZ", "Abu Dhabi", "\u0623\u0628\u0648\u0638\u0628\u064a"),
    "dubai": ("02", "DU", "Dubai", "\u062f\u0628\u064a"),
    "sharjah": ("03", "SH", "Sharjah", "\u0627\u0644\u0634\u0627\u0631\u0642\u0629"),
    "ajman": ("04", "AJ", "Ajman", "\u0639\u062c\u0645\u0627\u0646"),
    "umm al quwain": ("05", "UQ", "Umm Al Quwain", "\u0623\u0645 \u0627\u0644\u0642\u064a\u0648\u064a\u0646"),
    "ras al khaimah": ("06", "RK", "Ras Al Khaimah", "\u0631\u0623\u0633 \u0627\u0644\u062e\u064a\u0645\u0629"),
    "fujairah": ("07", "FU", "Fujairah", "\u0627\u0644\u0641\u062c\u064a\u0631\u0629"),
}


def norm(name: str) -> str:
    n = name.lower().replace("-", " ").replace("'", "").replace("emirate", "").replace("  ", " ").strip()
    for key in EMIRATES:
        if key.replace(" ", "") in n.replace(" ", ""):
            return key
    return n


class AeGeoAdmin(Source):
    info = SourceInfo(
        id="ae_geo_admin",
        title="geoBoundaries ADM1, United Arab Emirates",
        publisher="geoBoundaries (William and Mary geoLab), built from OpenStreetMap",
        homepage="https://www.geoboundaries.org/countryDownloads.html",
        license="Open Data Commons Open Database License 1.0 (ODbL); (c) OpenStreetMap contributors",
        description="Outlines of the seven emirates. They set which hexes belong to which emirate.",
        used_for=["Emirate borders and ownership of hexes"],
    )

    def fetch(self, force=False):
        meta = self.download(API, "api.json", force=force)
        url = json.loads(meta.read_text())["gjDownloadURL"]
        self.download(url, "ARE_ADM1.geojson", force=force)

    def process(self):
        meta = json.loads((self.raw_dir / "api.json").read_text())
        out = []
        for f in load_geojson(self.raw_dir / "ARE_ADM1.geojson"):
            p = f["properties"]
            key = norm(p.get("shapeName") or "")
            if key not in EMIRATES:
                raise ValueError(f"unknown emirate {p.get('shapeName')!r}")
            code, abbr, name, name_ar = EMIRATES[key]
            out.append({"code": code, "abbr": abbr, "name": name, "name_ar": name_ar, "rings": geojson_rings(f["geometry"])})
        out.sort(key=lambda e: e["code"])
        if len(out) != 7:
            raise ValueError(f"{len(out)} emirates, expected 7")
        return {
            "vintage": f"geoBoundaries gbOpen ARE ADM1, boundary year {meta.get('boundaryYear')}, build {meta.get('buildDate')}",
            "_files": ["api.json", "ARE_ADM1.geojson"],
            "emirates": out,
        }
