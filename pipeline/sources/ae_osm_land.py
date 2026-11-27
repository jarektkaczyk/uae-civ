"""OpenStreetMap land polygons (osmdata.openstreetmap.de): the coastline of the UAE as it is today."""

from __future__ import annotations

import struct
import urllib.request
import zipfile

from ..core.geo import AE_LAT, AE_LON
from ..core.source import Source, SourceInfo

URL = "https://osmdata.openstreetmap.de/download/land-polygons-split-4326.zip"
FILE = "land-polygons-split-4326.zip"
PAD = 0.3


def read_shp_window(f, bbox):
    """Polygon records of a shapefile stream whose bbox meets `bbox`: [(rings)] with rings as [(lon, lat)]."""
    hdr = f.read(100)
    if struct.unpack(">i", hdr[:4])[0] != 9994:
        raise ValueError("not a shapefile")
    lon0, lat0, lon1, lat1 = bbox
    out = []
    while True:
        rh = f.read(8)
        if len(rh) < 8:
            break
        (n,) = struct.unpack(">i", rh[4:8])
        body = f.read(n * 2)
        if len(body) < n * 2:
            break
        st = struct.unpack("<i", body[:4])[0]
        if st != 5:
            continue
        xmin, ymin, xmax, ymax = struct.unpack("<4d", body[4:36])
        if xmax < lon0 or xmin > lon1 or ymax < lat0 or ymin > lat1:
            continue
        nparts, npts = struct.unpack("<2i", body[36:44])
        parts = struct.unpack(f"<{nparts}i", body[44:44 + 4 * nparts])
        off = 44 + 4 * nparts
        pts = struct.unpack(f"<{2 * npts}d", body[off:off + 16 * npts])
        coords = [(pts[2 * k], pts[2 * k + 1]) for k in range(npts)]
        bounds = list(parts) + [npts]
        out.append([coords[bounds[k]:bounds[k + 1]] for k in range(nparts)])
    return out


class AeOsmLand(Source):
    info = SourceInfo(
        id="ae_osm_land",
        title="OpenStreetMap land polygons (split, WGS84)",
        publisher="OpenStreetMap contributors, processed by osmdata.openstreetmap.de (FOSSGIS)",
        homepage="https://osmdata.openstreetmap.de/data/land-polygons.html",
        license="Open Data Commons Open Database License 1.0 (ODbL); (c) OpenStreetMap contributors",
        description="Land areas of the world derived from the OpenStreetMap coastline. They give the coast of the "
        "UAE as mapped today: the two palms, The World, the Abu Dhabi islands and the reclaimed land of ports and "
        "airports. The emirate outlines are clipped to this land.",
        used_for=["Coastline, islands and reclaimed land", "Land and sea hexes"],
    )

    def fetch(self, force=False):
        self.download(URL, FILE, force=force, expect_binary=True)
        req = urllib.request.Request(URL, method="HEAD", headers={"User-Agent": "aeciv-pipeline/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                (self.raw_dir / "last_modified.txt").write_text(r.headers.get("Last-Modified") or "")
        except OSError:
            pass

    def process(self):
        bbox = (AE_LON[0] - PAD, AE_LAT[0] - PAD, AE_LON[1] + PAD, AE_LAT[1] + PAD)
        with zipfile.ZipFile(self.raw_dir / FILE) as z:
            name = next(n for n in z.namelist() if n.endswith(".shp"))
            with z.open(name) as f:
                polys = read_shp_window(f, bbox)
        lm = self.raw_dir / "last_modified.txt"
        stamp = lm.read_text().strip() if lm.exists() else ""
        rings = sum(len(p) for p in polys)
        print(f"    {len(polys)} land polygons ({rings} rings) in the window")
        return {"vintage": f"OpenStreetMap land polygons, file dated {stamp or 'unknown'}", "_files": [FILE], "file_date": stamp,
                "polygons": polys}
