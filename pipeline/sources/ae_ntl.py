"""Night lights over the UAE: the extended global NPP-VIIRS-like annual series (Chen et al.), years 2014 and 2025."""

from __future__ import annotations

import io
import zipfile

from ..core.geo import AE_LAT, AE_LON
from ..core.source import Source, SourceInfo
from ._raster import GeoTiff

DATAVERSE = "https://dataverse.harvard.edu/api/access/datafile"
# year -> Harvard Dataverse file id of "<year>_Version2.zip" (dataset doi:10.7910/DVN/YGIVCD)
FILES = {2014: 13295269, 2025: 14085060}
YEARS = sorted(FILES)


def zip_name(year: int) -> str:
    return f"{year}_Version2.zip"


class AeNtl(Source):
    info = SourceInfo(
        id="ae_ntl",
        title="Extended NPP-VIIRS-like nighttime light, 2000-2025",
        publisher="Chen, Z. et al., via Harvard Dataverse",
        homepage="https://doi.org/10.7910/DVN/YGIVCD",
        license="CC0 1.0 (public domain dedication). Chen, Z., Yu, B., Yang, C. et al. (2021), An extended time series "
        "(2000-2018) of global NPP-VIIRS-like nighttime light data from a cross-sensor calibration, Earth System "
        "Science Data 13, 889-906; later years added to the same dataset.",
        description="Annual night-light brightness (nW per cm2 per steradian) at about 500 m. The series joins the "
        "DMSP-OLS record to the VIIRS record, so the years are comparable. Each hex shows the mean brightness of the "
        "pixels inside it for 2025, and the change since 2014.",
        used_for=["Night lights", "Night-light growth since 2014"],
    )

    def fetch(self, force=False):
        for y in YEARS:
            self.download(f"{DATAVERSE}/{FILES[y]}", zip_name(y), force=force, expect_binary=True)

    def process(self):
        out = {}
        files = []
        for y in YEARS:
            files.append(zip_name(y))
            out[str(y)] = read_year(self.raw_dir / zip_name(y), y)
            vals = [v for row in out[str(y)]["rows"] for v in row if v is not None]
            print(f"    {y}: {out[str(y)]['cols']} x {out[str(y)]['rows_n']} pixels, mean {sum(vals) / max(1, len(vals)):.2f}")
        return {"vintage": "Extended NPP-VIIRS-like nighttime light V2, 2014 and 2025", "_files": files, "years": out}


def _tail(zf, name: str, nbytes: int = 4_000_000) -> bytes:
    """The last `nbytes` of a stored file, by streaming through it once (the TIFF header sits at its end)."""
    buf = b""
    with zf.open(name) as f:
        while chunk := f.read(1 << 24):
            buf = (buf + chunk)[-nbytes:]
    return buf


def read_year(path, year: int) -> dict:
    """Window of the global grid (the UAE map window) as rows of floats, north first.

    The TIFF inside the zip is uncompressed and tiled (128 x 128 float32), with its header at the end of the file.
    The zip is streamed twice: once for the header, once for the tiles of the window.
    """
    import array
    import sys

    from ._raster import (TAG_BPS_, TAG_COMPRESSION, TAG_HEIGHT, TAG_PIXEL_SCALE, TAG_SAMPLE_FORMAT, TAG_TIEPOINT,
                          TAG_TILE_COUNTS, TAG_TILE_H, TAG_TILE_OFFSETS, TAG_TILE_W, TAG_WIDTH, ifd_int, read_ifds,
                          tiff_header)

    name = f"nppviirs_like_V2_{year}.tif"
    with zipfile.ZipFile(path) as zf:
        size = zf.getinfo(name).file_size
        tail = _tail(zf, name)
        with zf.open(name) as f:
            head = f.read(16)
        endian, big, first = tiff_header(head)
        base = size - len(tail)
        ifds = read_ifds(tail, base, endian, big, first)
        if not ifds:
            raise ValueError(f"{name}: no IFD in the last {len(tail)} bytes")
        ifd = ifds[0]
        width, height = ifd_int(ifd, TAG_WIDTH), ifd_int(ifd, TAG_HEIGHT)
        bps, fmt = ifd_int(ifd, TAG_BPS_, 8), ifd_int(ifd, TAG_SAMPLE_FORMAT, 1)
        tw, th = ifd_int(ifd, TAG_TILE_W), ifd_int(ifd, TAG_TILE_H)
        if ifd_int(ifd, TAG_COMPRESSION, 1) != 1 or (bps, fmt) != (32, 3):
            raise ValueError(f"{name}: expected uncompressed float32 tiles")
        scale, tie = ifd[TAG_PIXEL_SCALE], ifd[TAG_TIEPOINT]
        dx, dy, x0, y0 = scale[0], scale[1], tie[3], tie[4]
        offs, counts = ifd[TAG_TILE_OFFSETS], ifd[TAG_TILE_COUNTS]
        across = -(-width // tw)
        c0, c1 = int((AE_LON[0] - x0) / dx), int((AE_LON[1] - x0) / dx) + 1
        r0, r1 = int((y0 - AE_LAT[1]) / dy), int((y0 - AE_LAT[0]) / dy) + 1
        wanted = sorted((offs[tr * across + tc], tr, tc) for tr in range(r0 // th, (r1 - 1) // th + 1)
                        for tc in range(c0 // tw, (c1 - 1) // tw + 1))
        grid = [[None] * (c1 - c0) for _ in range(r1 - r0)]
        pos = 0
        with zf.open(name) as f:
            for off, tr, tc in wanted:
                skip = off - pos
                while skip > 0:
                    n = len(f.read(min(skip, 1 << 24)))
                    if not n:
                        raise ValueError("unexpected end of file")
                    skip -= n
                    pos += n
                ln = counts[tr * across + tc]
                data = f.read(ln)
                pos += len(data)
                a = array.array("f")
                a.frombytes(data[: len(data) // 4 * 4])
                if (endian == ">") == (sys.byteorder == "little"):
                    a.byteswap()
                for k in range(th):
                    gr = tr * th + k
                    if not r0 <= gr < r1:
                        continue
                    row = a[k * tw:(k + 1) * tw]
                    for j, v in enumerate(row):
                        gc = tc * tw + j
                        if c0 <= gc < c1 and v == v and 0 <= v < 1e6:
                            grid[gr - r0][gc - c0] = round(v, 3)
    return {"lon0": x0 + c0 * dx, "lat_top": y0 - r0 * dy, "dx": dx, "dy": dy, "cols": c1 - c0, "rows_n": r1 - r0, "rows": grid}
