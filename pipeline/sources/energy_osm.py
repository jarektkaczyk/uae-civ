"""Power plants of the ENERGY_COUNTRY from OpenStreetMap (Overpass API): every power=plant with its energy source,
electrical output, start date and end date where the mappers recorded them. Where Overpass is unreachable, the
plants come from the map's own country extract (ae_osm)."""

from __future__ import annotations

import json
import re

from ..core.fetch import manifest_path, read_manifest
from ..core.source import Source, SourceInfo
from ..core.store import atomic_write_text, load_interim_payload
from .energy_common import bands, country_area, overpass, overpass_ok, parse_mw, tech_of, unit_at, unit_outlines, year_of
from .energy_config import ENERGY_COUNTRY, ENERGY_EDGE_KM, ENERGY_EXCLUDE

ODBL = ("Map data (c) OpenStreetMap contributors, available under the Open Database Licence (ODbL 1.0), "
        "https://www.openstreetmap.org/copyright.")


def aliases(tags: dict) -> list[str]:
    """Other names of an OSM plant: alt_name, old_name, official_name, short_name, name:vi (";" lists), and the last
    part of a source or website link when it is a slug of three words or more
    (".../nha-may-dien-gio-hung-hai-gia-lai/" -> "nha may dien gio hung hai gia lai")."""
    out = []
    for k in ("alt_name", "old_name", "official_name", "short_name", "name:vi"):
        out += [v.strip() for v in str(tags.get(k) or "").split(";") if v.strip()]
    for k in ("source", "website"):
        v = str(tags.get(k) or "")
        if v.startswith("http"):
            slug = v.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            words = [w for w in re.split(r"[-_]", slug.split(".")[0]) if w.isalpha()]
            if len(words) >= 3:
                out.append(" ".join(words))
    return [v for v in dict.fromkeys(out) if v != tags.get("name")]


def plant_point(el: dict) -> dict | None:
    """One Overpass element -> a plant dict, or None without a position or a known energy source."""
    tags = el.get("tags") or {}
    if "lat" in el and "lon" in el:
        lon, lat = el["lon"], el["lat"]
    elif el.get("center"):
        lon, lat = el["center"]["lon"], el["center"]["lat"]
    else:
        return None
    tech = tech_of(tags.get("plant:source"), tags.get("generator:source"))
    if tech is None:
        return None
    mw = parse_mw(tags.get("plant:output:electricity"))
    end = year_of(tags.get("end_date"), tags.get("disused:start_date"))
    building = (any(k in tags for k in ("construction:power", "planned:power", "proposed:power"))
                or tags.get("construction") == "power" or tags.get("landuse") == "construction")
    status = ("retired" if end or any(k.startswith(("disused:", "abandoned:")) for k in tags)
              else "planned" if building else "operating")  # planned: in construction or proposed, never drawn
    name, name_en = tags.get("name") or None, tags.get("name:en") or None
    local = None
    if name and not re.search(r"[A-Za-z]", name):  # a name in another script: kept for matching, not shown
        name, local = name_en, name
    return {"id": f"osm:{el['type']}/{el['id']}", "tech": tech, "name": name, "name_local": local,
            "name_en": name_en, "aliases": aliases(tags), "owner": tags.get("operator") or None, "mw": None if mw is None else round(mw, 2),
            "start": year_of(tags.get("start_date"), tags.get("opening_date")), "end": end, "status": status,
            "lon": round(lon, 5), "lat": round(lat, 5)}


class EnergyOsm(Source):
    info = SourceInfo(
        id="energy_osm",
        title="Power plants (OpenStreetMap)",
        publisher="OpenStreetMap contributors",
        homepage="https://www.openstreetmap.org/",
        license="ODbL 1.0. " + ODBL,
        description="Every power plant mapped in OpenStreetMap, with its energy source, its electrical output and its "
        "start year where they are recorded.",
        used_for=["Power plants by year", "Power capacity", "Power plants on the map"],
    )

    def _paths(self, force=False):
        paths = []
        for s, w, n, e in bands():
            q = (f"[out:json][timeout:180];{country_area()}"
                 f'(nwr["power"="plant"](area.c)({s},{w},{n},{e}););out tags center qt;')
            paths.append(overpass(self, q, f"plants/{ENERGY_COUNTRY['iso2']}_{s:g}_{w:g}.json", force=force, rounds=2, wait=10.0))
        return paths

    def fetch(self, force=False):
        try:
            self._paths(force=force)
        except RuntimeError as exc:
            if self._extract() is None:
                raise
            print(f"    {exc}; process reads the plants of the country extract (ae_osm) instead")

    def _cached(self) -> list:
        """The band answers when all are cached; else every complete cached Overpass answer in plants/ (for example
        answers of an earlier band layout), so a run without Overpass access still processes."""
        want = [self.raw_dir / f"plants/{ENERGY_COUNTRY['iso2']}_{s:g}_{w:g}.json" for s, w, _n, _e in bands()]
        if all(p.exists() and overpass_ok(p) for p in want):
            return want
        got = sorted(p for p in (self.raw_dir / "plants").glob("*.json") if overpass_ok(p))
        if not got:
            if self._extract() is not None:
                raise RuntimeError("no cached Overpass answer")  # process() reads the country extract
            return self._paths()
        print(f"    using {len(got)} cached Overpass answers (run fetch energy_osm --force for the newest data)")
        return got

    def _extract(self):
        """The power=plant areas of the map's own OpenStreetMap country extract (the ae_osm interim), or None. It is
        the same data as the Overpass answer (ways and relations; plants mapped as single nodes are missing)."""
        try:
            return load_interim_payload("ae_osm")
        except FileNotFoundError:
            return None

    def _process_extract(self, pay):
        points, outside = [], 0
        outlines = unit_outlines()
        for a in pay["data"]["areas"]:
            if a.get("kind") != "plant":
                continue
            if outlines and (unit_at(outlines, a["lon"], a["lat"], ENERGY_EDGE_KM)[0] is None
                             or str(a["tags"].get("name:en") or a["tags"].get("name")).lower() in {n.lower() for n in ENERGY_EXCLUDE}):
                outside += 1  # the extract covers the neighbours too (Oman, Saudi Arabia)
                continue
            kind, _, num = str(a["id"]).partition("/")
            pt = plant_point({"type": kind, "id": int(num), "tags": a["tags"], "center": {"lon": a["lon"], "lat": a["lat"]}})
            if pt:
                points.append(pt)
        print(f"    {len(points)} plants from the country extract ({pay.get('vintage')}), {outside} outside the country left out; {sum(1 for p in points if p['mw'])} with an output, "
              f"{sum(1 for p in points if p['start'])} with a start year")
        # The extract file is the source of these plants: cite it in this source's manifest (same url, date and hash).
        files = read_manifest("ae_osm")
        mine = read_manifest(self.id)
        mine.update(files)
        manifest_path(self.id).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(manifest_path(self.id), json.dumps(mine, indent=2, sort_keys=True))
        return {"vintage": pay.get("vintage") or "OpenStreetMap", "points": points, "notes": [ODBL], "_files": sorted(files)}

    def process(self):
        try:
            paths = self._cached()
        except RuntimeError:
            pay = self._extract()
            if pay is None:
                raise
            return self._process_extract(pay)
        seen, points, stamps = set(), [], []
        for p in paths:
            doc = json.loads(p.read_text(encoding="utf-8"))
            ts = (doc.get("osm3s") or {}).get("timestamp_osm_base")
            if ts:
                stamps.append(ts)
            for el in doc.get("elements", []):
                key = (el.get("type"), el.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                pt = plant_point(el)
                if pt:
                    points.append(pt)
        stamp = max(stamps) if stamps else ""
        print(f"    {len(points)} plants; {sum(1 for p in points if p['mw'])} with an output, "
              f"{sum(1 for p in points if p['start'])} with a start year")
        return {"vintage": f"OpenStreetMap extract {stamp[:10]}" if stamp else "OpenStreetMap", "points": points,
                "notes": [ODBL], "_files": [str(p.relative_to(self.raw_dir)) for p in paths]}
