"""GHSL built-up surface (GHS-BUILT-S R2023A, 100 m, Mollweide tiles) for the UAE, epochs 2000 to 2020."""

from __future__ import annotations

import math
import zipfile

from ..core.geo import AE_LAT, AE_LON
from ..core.source import Source, SourceInfo
from ._raster import GeoTiff

BASE = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_S_GLOBE_R2023A"
EPOCHS = [2000, 2005, 2010, 2015, 2020]
TILES = [(6, 23), (6, 24)]  # (row, column) of the 1,000 km Mollweide tiles that hold the UAE window
BLOCK = 5  # 100 m pixels are summed in 5 x 5 blocks (500 m)
R = 6378137.0
PAD = 0.1


def tile_name(year: int, row: int, col: int) -> str:
    return f"GHS_BUILT_S_E{year}_GLOBE_R2023A_54009_100_V1_0_R{row}_C{col}"


def tile_url(year: int, row: int, col: int) -> str:
    return f"{BASE}/GHS_BUILT_S_E{year}_GLOBE_R2023A_54009_100/V1-0/tiles/{tile_name(year, row, col)}.zip"


def mollweide_inverse(x: float, y: float) -> tuple[float, float]:
    """World Mollweide (ESRI:54009, sphere of radius 6378137 m) metres -> (lon, lat) degrees."""
    s = y / (math.sqrt(2) * R)
    theta = math.asin(max(-1.0, min(1.0, s)))
    lat = math.asin(max(-1.0, min(1.0, (2 * theta + math.sin(2 * theta)) / math.pi)))
    lon = math.pi * x / (2 * math.sqrt(2) * R * math.cos(theta))
    return math.degrees(lon), math.degrees(lat)


def read_tile(path, bbox) -> dict[tuple[int, int], int]:
    """{(super-row, super-col): built-up m2} for the 500 m blocks of the tile that lie in the lon/lat bbox."""
    g = GeoTiff(path)
    lon0, lat0, lon1, lat1 = bbox
    out: dict[tuple[int, int], int] = {}
    try:
        for r0, c0, bw, a in g.blocks_in(0, g.width, 0, g.height):
            if not any(a):
                continue
            # skip blocks whose centre is far outside the window (cheap test on the block's corners)
            cx = g.x0 + (c0 + bw / 2) * g.dx
            cy = g.y0 - (r0 + g.bh / 2) * -g.dy if False else g.y0 - (r0 + g.bh / 2) * g.dy
            lo, la = mollweide_inverse(cx, cy)
            if not (lon0 - 1.5 <= lo <= lon1 + 1.5 and lat0 - 1.5 <= la <= lat1 + 1.5):
                continue
            for k, v in enumerate(a):
                if v and v != 65535:
                    r, c = r0 + k // bw, c0 + k % bw
                    if r < g.height and c < g.width:
                        key = (r // BLOCK, c // BLOCK)
                        out[key] = out.get(key, 0) + v
    finally:
        g.close()
    return out


class AeGhslBuilt(Source):
    info = SourceInfo(
        id="ae_ghsl_built",
        title="GHS-BUILT-S R2023A: built-up surface, 100 m, epochs 2000 to 2020",
        publisher="European Commission, Joint Research Centre (GHSL)",
        homepage="https://human-settlement.emergency.copernicus.eu/ghs_buls2023.php",
        license="CC BY 4.0. Pesaresi, M., Politis, P. (2023): GHS-BUILT-S R2023A - GHS built-up surface grid, derived "
        "from Sentinel-2 composite and Landsat, multitemporal (1975-2030). European Commission, JRC. "
        "doi:10.2905/9F06F36F-4B11-47EC-ABB0-4F8B7B1D72EA",
        description="Built-up surface (square metres per 100 m cell) for 2000, 2005, 2010, 2015 and 2020, from "
        "Landsat and Sentinel-2. The map sums it per hex. The series is modelled for the epochs before 2018, so "
        "it shows where building grew, not the date of single buildings.",
        used_for=["Built-up share", "Built-up growth since 2000", "Built-up time-lapse"],
    )

    def fetch(self, force=False):
        for y in EPOCHS:
            for r, c in TILES:
                self.download(tile_url(y, r, c), f"{tile_name(y, r, c)}.zip", force=force, expect_binary=True)

    def process(self):
        bbox = (AE_LON[0] - PAD, AE_LAT[0] - PAD, AE_LON[1] + PAD, AE_LAT[1] + PAD)
        epochs, files = {}, []
        for y in EPOCHS:
            cells: list[list] = []
            for r, c in TILES:
                name = tile_name(y, r, c)
                files.append(f"{name}.zip")
                with zipfile.ZipFile(self.raw_dir / f"{name}.zip") as z:
                    tif = self.raw_dir / f"{name}.tif"
                    if not tif.exists():
                        tif.write_bytes(z.read(f"{name}.tif"))
                g = GeoTiff(tif)
                x0, y0, dx = g.x0, g.y0, g.dx
                g.close()
                blocks = read_tile(tif, bbox)
                tif.unlink()
                for (sr, sc), m2 in blocks.items():
                    lon, lat = mollweide_inverse(x0 + (sc * BLOCK + BLOCK / 2) * dx, y0 - (sr * BLOCK + BLOCK / 2) * dx)
                    if bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]:
                        cells.append([round(lon, 4), round(lat, 4), int(m2)])
            epochs[str(y)] = cells
            print(f"    {y}: {len(cells)} cells of 500 m, {sum(c[2] for c in cells) / 1e6:.0f} km2 built-up in the window")
        return {"vintage": "GHS-BUILT-S R2023A, epochs 2000-2020", "_files": files, "block_m": BLOCK * 100, "epochs": epochs}
