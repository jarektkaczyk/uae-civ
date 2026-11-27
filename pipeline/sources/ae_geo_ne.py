"""Natural Earth 1:10m country outlines around the UAE (Oman, Saudi Arabia, Qatar, Iran: shown under fog)."""

from ..core.geo import AE_LAT, AE_LON, bbox_intersects, geojson_rings, load_geojson
from ..core.source import Source, SourceInfo

TAG = "v5.1.2"  # pinned release, so the content (and sha256) cannot change under the same URL
BASE = f"https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{TAG}/geojson"
PAD = 1.0  # degrees around the map window, so outlines that cross its edge are kept whole
BBOX = (AE_LON[0] - PAD, AE_LAT[0] - PAD, AE_LON[1] + PAD, AE_LAT[1] + PAD)
FILE = "ne_10m_admin_0_countries"
SKIP = {"ARE"}  # the UAE itself comes from geoBoundaries


class AeGeoNe(Source):
    info = SourceInfo(
        id="ae_geo_ne",
        title="Natural Earth 1:10m country outlines",
        publisher="Natural Earth",
        homepage="https://www.naturalearthdata.com/",
        license="Public domain",
        description="Outlines of the countries around the UAE (Oman, Saudi Arabia, Qatar, Iran). They are drawn "
        f"under fog and mark no border claim. Pinned to the natural-earth-vector release {TAG}.",
        used_for=["Neighbouring land under fog"],
    )

    def fetch(self, force=False):
        self.download(f"{BASE}/{FILE}.geojson", f"{TAG}/{FILE}.geojson", force=force)

    def process(self):
        countries = []
        for f in load_geojson(self.raw_dir / TAG / f"{FILE}.geojson"):
            p = f["properties"]
            if p.get("ADM0_A3") in SKIP:
                continue
            rings = [r for r in geojson_rings(f["geometry"]) if bbox_intersects(r, BBOX)]
            if rings:
                countries.append({"iso": p.get("ADM0_A3"), "name": p.get("ADMIN"), "rings": rings})
        print(f"    {len(countries)} countries in the window: {', '.join(c['name'] for c in countries)}")
        return {"vintage": f"Natural Earth {TAG}", "_files": [f"{TAG}/{FILE}.geojson"], "countries": countries}
