"""OpenStreetMap in the United Arab Emirates: boundaries of communities and districts, places, roads, railways,
metro and tram lines, stations, airports, ports, power plants, desalination, protected areas and wadis.

One national extract (OpenStreetMap France, daily, ODbL) is read once with the standard-library PBF reader in
`_pbf.py`. Nothing from outside the UAE map window is kept.
"""

from __future__ import annotations

import math

from ..core.geo import AE_LAT, AE_LON
from ..core.source import Source, SourceInfo
from . import _pbf
from ._osm import ODBL_NOTE, simplify

URL = "https://download.openstreetmap.fr/extracts/asia/united_arab_emirates.osm.pbf"
FILE = "united_arab_emirates.osm.pbf"
PAD = 0.2
BOX = (AE_LON[0] - PAD, AE_LAT[0] - PAD, AE_LON[1] + PAD, AE_LAT[1] + PAD)

ROAD_CLASSES = {"motorway", "trunk", "primary"}
RAIL_KINDS = {"rail", "subway", "light_rail", "tram", "monorail", "narrow_gauge"}
ADMIN_LEVELS = {"6", "8", "10"}
ROUTE_TYPES = {"subway", "light_rail", "tram", "monorail", "train"}
PLACE_NODES = {"city", "town", "village", "suburb", "neighbourhood", "quarter", "island", "islet", "locality", "hamlet"}
NAME_KEYS = ("name", "name:en", "name:ar", "alt_name", "official_name", "short_name", "int_name")


def inside(lon: float, lat: float) -> bool:
    return BOX[0] <= lon <= BOX[2] and BOX[1] <= lat <= BOX[3]


def is_plant(t: dict) -> bool:
    return t.get("power") == "plant"


def is_desal(t: dict) -> bool:
    blob = " ".join(str(t.get(k, "")) for k in ("man_made", "water_works", "plant:method", "name", "name:en", "description", "industrial", "product", "desalination")).lower()
    return "desal" in blob or "reverse_osmosis" in blob or "multi_stage_flash" in blob


LANDMARK_TOURISM = {"attraction", "museum", "zoo", "theme_park", "gallery"}
LANDMARK_HISTORIC = {"fort", "castle", "archaeological_site", "monument", "memorial", "ruins", "tower"}


def is_landmark(t: dict) -> bool:
    """A named place a visitor would call a landmark. OpenStreetMap carries many; the wonders builder picks by name."""
    if not (t.get("name:en") or t.get("name")):
        return False
    if t.get("tourism") in LANDMARK_TOURISM or t.get("historic") in LANDMARK_HISTORIC:
        return True
    if t.get("natural") == "peak":
        return True
    return bool(t.get("wikidata")) and (t.get("amenity") == "place_of_worship" or t.get("building") in ("mosque", "tower", "skyscraper"))


def poly_kind(t: dict) -> str | None:
    """The kind of an area feature we keep, or None."""
    if t.get("aeroway") == "aerodrome":
        return "airport"
    if is_plant(t):
        return "plant"
    if is_desal(t) and (t.get("man_made") in ("water_works", "works", "desalination_plant") or t.get("power") or t.get("amenity")):
        return "desal"
    if t.get("landuse") == "port" or t.get("harbour") == "yes" or t.get("industrial") == "port":
        return "port"
    if t.get("place") in ("island", "islet"):
        return "island"
    if t.get("boundary") == "protected_area" or t.get("leisure") == "nature_reserve":
        return "protected"
    if is_landmark(t):
        return "landmark"
    return None


def keep_way(t: dict) -> bool:
    if t.get("highway") in ROAD_CLASSES or t.get("railway") in RAIL_KINDS or poly_kind(t):
        return True
    if t.get("railway") == "construction" or t.get("waterway") in ("wadi", "river", "canal") or t.get("aeroway") == "runway":
        return True
    return False


def keep_node(t: dict) -> bool:
    if t.get("place") in PLACE_NODES:
        return True
    if t.get("railway") in ("station", "halt", "tram_stop") or t.get("public_transport") == "station":
        return True
    if poly_kind(t) in ("airport", "plant", "desal", "port", "landmark"):
        return True
    return False


def pick(t: dict, keys=NAME_KEYS, extra=()) -> dict:
    out = {k: t[k] for k in tuple(keys) + tuple(extra) if t.get(k)}
    return out


def assemble_rings(ways: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Join way fragments end to end into closed rings; fragments that do not close are dropped."""
    parts = [list(w) for w in ways if len(w) >= 2]
    rings = []
    while parts:
        ring = parts.pop()
        grew = True
        while grew and ring[0] != ring[-1]:
            grew = False
            for k, p in enumerate(parts):
                if p[0] == ring[-1]:
                    ring += p[1:]
                elif p[-1] == ring[-1]:
                    ring += p[::-1][1:]
                elif p[-1] == ring[0]:
                    ring = p[:-1] + ring
                elif p[0] == ring[0]:
                    ring = p[::-1][:-1] + ring
                else:
                    continue
                parts.pop(k)
                grew = True
                break
        if len(ring) >= 4 and ring[0] == ring[-1]:
            rings.append(ring)
    return rings


def ring_stats(ring) -> tuple[float, float, float]:
    """(centroid lon, centroid lat, area km2) of a lon/lat ring (planar approximation at its latitude)."""
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx, ky = 111.32 * math.cos(math.radians(lat0)), 110.57
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(a) < 1e-18:
        return ring[0][0], ring[0][1], 0.0
    return cx / (3 * a), cy / (3 * a), abs(a) / 2 * kx * ky


def r5(coords) -> list[list[float]]:
    return [[round(x, 5), round(y, 5)] for x, y in coords]


class AeOsm(Source):
    info = SourceInfo(
        id="ae_osm",
        title="OpenStreetMap, United Arab Emirates extract",
        publisher="OpenStreetMap contributors (extract by OpenStreetMap France)",
        homepage="https://www.openstreetmap.org/",
        license=ODBL_NOTE,
        description="Boundaries of Dubai communities and the districts of Abu Dhabi, Sharjah and other cities; "
        "towns and neighbourhoods; motorways, trunk and primary roads; railways, metro, tram and monorail lines "
        "and their stations; airports; ports; power plants; desalination plants; protected areas and wadis.",
        used_for=["Communities and districts", "Towns and place names", "Roads and rail", "Metro and tram", "Airports and ports",
                  "Power plants and desalination", "Protected areas", "Wadis"],
    )

    def fetch(self, force=False):
        self.download(URL, FILE, force=force, expect_binary=True)

    def process(self):
        path = self.raw_dir / FILE
        stamp = _pbf.header_timestamp(path)
        print(f"    extract timestamp {stamp}")
        # Pass 1: relations (boundaries, routes, multipolygon plants and protected areas).
        rels, need_ways = [], set()
        for r in _pbf.relations(path):
            t = r["tags"]
            kind = None
            if t.get("boundary") == "administrative" and t.get("admin_level") in ADMIN_LEVELS:
                kind = "admin"
            elif t.get("type") == "route" and t.get("route") in ROUTE_TYPES:
                kind = "route"
            elif t.get("type") in ("multipolygon", "boundary") and poly_kind(t) in ("plant", "protected", "port", "airport", "desal"):
                kind = "poly"
            if kind:
                rels.append((kind, r))
                need_ways.update(ref for ty, ref, role in r["members"] if ty == 1)
        print(f"    {len(rels)} relations of interest, {len(need_ways)} member ways")
        # Pass 2: ways.
        ways = {}
        for w in _pbf.ways(path, need_ways, keep_way):
            ways[w["id"]] = w
        need_nodes = {n for w in ways.values() for n in w["refs"]}
        print(f"    {len(ways)} ways, {len(need_nodes)} nodes needed")
        # Pass 3: nodes.
        coord, tagged = {}, []
        for nid, lon, lat, tags in _pbf.nodes(path, need_nodes, keep_node):
            if nid in need_nodes:
                coord[nid] = (lon, lat)
            if tags and keep_node(tags) and inside(lon, lat):
                tagged.append((nid, lon, lat, tags))
        print(f"    {len(coord)} node coordinates, {len(tagged)} tagged nodes")

        def line(w):
            pts = [coord[n] for n in w["refs"] if n in coord]
            return pts

        roads, rails, wadis, areas, admin, protected, routes, runways = [], [], [], [], [], [], [], []
        route_of_way: dict[int, list[int]] = {}
        for kind, r in rels:
            if kind == "route":
                for ty, ref, role in r["members"]:
                    if ty == 1:
                        route_of_way.setdefault(ref, []).append(r["id"])
        for w in ways.values():
            t = w["tags"]
            pts = line(w)
            if len(pts) < 2 or not any(inside(*p) for p in pts[:: max(1, len(pts) // 8)]):
                continue
            if t.get("highway") in ROAD_CLASSES:
                roads.append({"id": w["id"], "class": t["highway"], "ref": t.get("ref"), "name": t.get("name:en") or t.get("name"),
                              "tunnel": t.get("tunnel") in ("yes", "building_passage", "culvert"), "bridge": bool(t.get("bridge")) and t.get("bridge") != "no",
                              "pts": r5(simplify(pts, 60.0))})
            elif t.get("railway") in RAIL_KINDS or t.get("railway") == "construction":
                if t.get("service") in ("siding", "yard", "spur", "crossover") and t.get("railway") == "rail":
                    continue
                kind = t["railway"] if t["railway"] != "construction" else "construction:" + str(t.get("construction") or "rail")
                rails.append({"id": w["id"], "kind": kind, "usage": t.get("usage"), "name": t.get("name:en") or t.get("name"),
                              "ref": t.get("ref"), "electrified": t.get("electrified"), "gauge": t.get("gauge"),
                              "tunnel": t.get("tunnel") in ("yes", "building_passage"), "bridge": bool(t.get("bridge")) and t.get("bridge") != "no",
                              "routes": route_of_way.get(w["id"], []), "pts": r5(simplify(pts, 40.0))})
            elif t.get("aeroway") == "runway":
                runways.append({"id": w["id"], "ref": t.get("ref"), "pts": r5(simplify(pts, 15.0))})
            elif t.get("waterway") in ("wadi", "river", "canal"):
                wadis.append({"id": w["id"], "waterway": t["waterway"], "name": t.get("name:en") or t.get("name"),
                              "pts": r5(simplify(pts, 80.0))})
            pk = poly_kind(t)
            if pk and pts[0] == pts[-1] and len(pts) >= 4:
                cx, cy, km2 = ring_stats(pts)
                if inside(cx, cy):
                    item = {"id": f"way/{w['id']}", "kind": pk, "lon": round(cx, 5), "lat": round(cy, 5), "km2": round(km2, 3),
                            "tags": {k: v for k, v in t.items() if not k.startswith(("addr:", "source", "building", "roof"))}}
                    if pk in ("protected", "port", "airport"):
                        item["ring"] = r5(simplify(pts, 150.0))
                    areas.append(item)
        for kind, r in rels:
            t = r["tags"]
            if kind == "route":
                routes.append({"id": r["id"], "route": t.get("route"), "name": t.get("name:en") or t.get("name"), "ref": t.get("ref"),
                               "colour": t.get("colour"), "operator": t.get("operator"), "network": t.get("network"), "from": t.get("from"), "to": t.get("to")})
                continue
            outer = [line(ways[ref]) for ty, ref, role in r["members"] if ty == 1 and role in ("outer", "") and ref in ways]
            inner = [line(ways[ref]) for ty, ref, role in r["members"] if ty == 1 and role == "inner" and ref in ways]
            rings = assemble_rings(outer)
            if not rings:
                continue
            holes = assemble_rings(inner)
            if kind == "admin":
                cx, cy, km2 = ring_stats(max(rings, key=lambda g: ring_stats(g)[2]))
                if not inside(cx, cy):
                    continue
                admin.append({"id": r["id"], "level": int(t["admin_level"]), "name": t.get("name:en") or t.get("name"), "name_ar": t.get("name:ar"),
                              "ref": t.get("ref"), "wikidata": t.get("wikidata"), "population": t.get("population"),
                              "rings": [r5(simplify(g, 25.0)) for g in rings], "holes": [r5(simplify(g, 25.0)) for g in holes],
                              "lon": round(cx, 5), "lat": round(cy, 5), "km2": round(km2, 3)})
            else:
                pk = poly_kind(t)
                big = max(rings, key=lambda g: ring_stats(g)[2])
                cx, cy, km2 = ring_stats(big)
                if not inside(cx, cy):
                    continue
                item = {"id": f"relation/{r['id']}", "kind": pk, "lon": round(cx, 5), "lat": round(cy, 5),
                        "km2": round(sum(ring_stats(g)[2] for g in rings), 3),
                        "tags": {k: v for k, v in t.items() if not k.startswith(("addr:", "source"))}}
                if pk in ("protected", "port", "airport"):
                    item["ring"] = r5(simplify(big, 150.0))
                    item["rings"] = [r5(simplify(g, 150.0)) for g in rings]
                areas.append(item)
        nodes_out = []
        for nid, lon, lat, tags in tagged:
            pk = poly_kind(tags)
            nodes_out.append({"id": f"node/{nid}", "lon": round(lon, 5), "lat": round(lat, 5), "place": tags.get("place"),
                              "railway": tags.get("railway"), "station": tags.get("station"), "kind": pk,
                              "tags": {k: v for k, v in tags.items() if not k.startswith(("addr:", "source"))}})
        print(f"    roads {len(roads)}, rail {len(rails)}, wadis {len(wadis)}, areas {len(areas)}, admin {len(admin)}, "
              f"routes {len(routes)}, tagged nodes {len(nodes_out)}")
        return {"vintage": f"OpenStreetMap, extract of {stamp[:10] if stamp else 'unknown date'}", "_files": [FILE], "timestamp": stamp,
                "roads": roads, "rails": rails, "wadis": wadis, "runways": runways, "areas": areas, "admin": admin, "routes": routes, "nodes": nodes_out}
