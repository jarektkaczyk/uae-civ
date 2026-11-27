"""Climate over the UAE from NASA POWER daily data (MERRA-2): hot days, summer highs and rainfall."""

from __future__ import annotations

import json
import time
import urllib.parse
from pathlib import Path

from ..core.geo import AE_LAT, AE_LON, geojson_rings, load_geojson, ring_contains
from ..core.source import Source, SourceInfo

POWER = "https://power.larc.nasa.gov/api/temporal/daily/point"
START, END = "2022-01-01", "2024-12-31"
STEP = 0.5  # degrees: the MERRA-2 grid NASA POWER serves
HOT_C = 45.0
GEOJSON = "ae_geo_admin/ARE_ADM1.geojson"
PARAMS = "T2M_MAX,PRECTOTCORR"


def lattice(rings, step: float = STEP) -> list[tuple[float, float]]:
    """(lat, lon) points every `step` degrees inside the window with land of the UAE within 0.25 degrees."""
    pts = []
    nlat = int(round((AE_LAT[1] - AE_LAT[0]) / step)) + 1
    nlon = int(round((AE_LON[1] - AE_LON[0]) / step)) + 1
    for i in range(nlat):
        lat = round(AE_LAT[0] + 0.1 + i * step, 3)
        for j in range(nlon):
            lon = round(AE_LON[0] + 0.1 + j * step, 3)
            probes = [(lon, lat), (lon + 0.25, lat), (lon - 0.25, lat), (lon, lat + 0.25), (lon, lat - 0.25)]
            if any(ring_contains(r, x, y) for r in rings for x, y in probes):
                pts.append((lat, lon))
    return pts


def point_file(lat: float, lon: float) -> str:
    return f"power_daily_{START[:4]}-{END[:4]}_{lat:.2f}_{lon:.2f}.json"


class AeClimate(Source):
    info = SourceInfo(
        id="ae_climate",
        title="NASA POWER daily maximum temperature and rainfall, 2022-2024",
        publisher="NASA Langley Research Center, POWER project (MERRA-2 reanalysis)",
        homepage="https://power.larc.nasa.gov/",
        license="NASA data, free to use with acknowledgement; no account or key. Data obtained from the NASA Langley "
        "Research Center POWER Project, funded through the NASA Earth Science Directorate Applied Science Program.",
        description="Daily highest air temperature at 2 m and daily corrected precipitation on the 0.5 degree MERRA-2 grid, "
        "read at a sample point every 0.5 degrees over UAE land for 2022 to 2024. Each hex takes the value of its nearest "
        "sample point. The values are model reanalysis, not station readings.",
        used_for=["Days at 45 C or above", "Summer highs", "Rainfall"],
    )

    def _points(self):
        rings = [r for f in load_geojson(Path(self.raw_dir).parent / GEOJSON) for r in geojson_rings(f["geometry"])]
        return lattice(rings)

    def _url(self, lat: float, lon: float) -> str:
        q = {"parameters": PARAMS, "community": "RE", "longitude": lon, "latitude": lat,
             "start": START.replace("-", ""), "end": END.replace("-", ""), "format": "JSON"}
        return POWER + "?" + urllib.parse.urlencode(q)

    def fetch(self, force=False):
        pts = self._points()
        print(f"    {len(pts)} sample points")
        for lat, lon in pts:
            self.download(self._url(lat, lon), point_file(lat, lon), force=force)
            time.sleep(1.0)

    def process(self):
        out, files = [], []
        n_years = int(END[:4]) - int(START[:4]) + 1
        for lat, lon in self._points():
            files.append(point_file(lat, lon))
            d = json.loads((self.raw_dir / point_file(lat, lon)).read_text())
            par = d["properties"]["parameter"]
            tmax = [(day, v) for day, v in par["T2M_MAX"].items() if v > -900]
            rain = [v for v in par["PRECTOTCORR"].values() if v > -900]
            if len(tmax) < 0.9 * 1096 or len(rain) < 0.9 * 1096:
                continue
            summer = [v for day, v in tmax if day[4:6] in ("06", "07", "08")]
            out.append({"lat": d["geometry"]["coordinates"][1], "lon": d["geometry"]["coordinates"][0],
                        "elevation": d["geometry"]["coordinates"][2],
                        "hot_days": round(sum(1 for _, v in tmax if v >= HOT_C) / n_years, 1),
                        "summer_tmax": round(sum(summer) / len(summer), 1),
                        "rain_mm": round(sum(rain) / n_years, 1)})
        print(f"    {len(out)} land points with data")
        return {"vintage": f"NASA POWER (MERRA-2), {START[:4]} to {END[:4]}", "_files": files,
                "years": [int(START[:4]), int(END[:4])], "hot_c": HOT_C, "points": out}
