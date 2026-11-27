"""WorldPop R2025A population grids for the UAE: 100 m for 2025 and 1 km for every year 2015 to 2025."""

from __future__ import annotations

from ..core.geo import AE_LAT, AE_LON
from ..core.source import Source, SourceInfo
from ._raster import GeoTiff

BASE = "https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A"
YEARS = list(range(2015, 2026))
BLOCK = 3  # the 100 m grid is summed in 3 x 3 blocks (about 280 m by 300 m)


def url_1km(year: int) -> str:
    return f"{BASE}/{year}/ARE/v1/1km_ua/constrained/are_pop_{year}_CN_1km_R2025A_UA_v1.tif"


def url_100m(year: int) -> str:
    return f"{BASE}/{year}/ARE/v1/100m/constrained/are_pop_{year}_CN_100m_R2025A_v1.tif"


def file_1km(year: int) -> str:
    return f"are_pop_{year}_1km.tif"


FILE_100M = "are_pop_2025_100m.tif"


def read_grid(path, block: int = 1) -> dict:
    """Population per pixel (people, rounded to 0.1) as rows of floats north first, summed in `block` x `block`
    pixels; no-data and negative pixels count as null where the whole block is no-data."""
    g = GeoTiff(path)
    try:
        h, w = g.height // block, g.width // block
        sums = [[0.0] * w for _ in range(h)]
        seen = [[False] * w for _ in range(h)]
        nd = g.nodata
        for r0, c0, bw, a in g.blocks_in(0, g.width, 0, g.height):
            for k, v in enumerate(a):
                if v == nd or v < 0 or v != v:
                    continue
                r, c = r0 + k // bw, c0 + k % bw
                if r >= g.height or c >= g.width:
                    continue
                rr, cc = r // block, c // block
                if rr < h and cc < w:
                    sums[rr][cc] += v
                    seen[rr][cc] = True
        rows = [[round(sums[r][c], 1) if seen[r][c] else None for c in range(w)] for r in range(h)]
        return {"lon0": g.x0, "lat_top": g.y0, "dx": g.dx * block, "dy": g.dy * block, "cols": w, "rows_n": h, "rows": rows}
    finally:
        g.close()


class AePopWorldPop(Source):
    info = SourceInfo(
        id="ae_pop_worldpop",
        title="WorldPop population counts, R2025A, United Arab Emirates",
        publisher="WorldPop, University of Southampton",
        homepage="https://www.worldpop.org/",
        license="CC BY 4.0. WorldPop (www.worldpop.org - School of Geography and Environmental Science, University "
        "of Southampton). Global 2015-2030 100m Constrained population counts, release R2025A, version 1. "
        "doi:10.5258/SOTON/WP00839",
        description="Modelled population on a 100 m grid (2025) and a 1 km grid (2015 to 2025), built from census "
        "totals, building footprints and satellite data. They are estimates: the 1 km unadjusted grids keep each "
        "year's model output and are not forced to the official totals.",
        used_for=["Population density and growth below the emirate level", "Population per Dubai community"],
    )

    def fetch(self, force=False):
        for y in YEARS:
            self.download(url_1km(y), file_1km(y), force=force, expect_binary=True)
        self.download(url_100m(2025), FILE_100M, force=force, expect_binary=True)

    def process(self):
        out = {}
        for y in YEARS:
            g = read_grid(self.raw_dir / file_1km(y))
            out[str(y)] = g
        fine = read_grid(self.raw_dir / FILE_100M, BLOCK)
        total = {y: round(sum(v for row in g["rows"] for v in row if v)) for y, g in out.items()}
        print(f"    1 km totals: {total}")
        grids_1km = {y: g["rows"] for y, g in out.items()}
        head = out["2025"]
        return {
            "vintage": "WorldPop R2025A v1, 2015-2025",
            "_files": [file_1km(y) for y in YEARS] + [FILE_100M],
            "km1": {"lon0": head["lon0"], "lat_top": head["lat_top"], "dx": head["dx"], "dy": head["dy"],
                    "cols": head["cols"], "rows_n": head["rows_n"], "years": YEARS, "grids": grids_1km},
            "fine": {**fine, "block": BLOCK},
            "totals_1km": total,
        }
