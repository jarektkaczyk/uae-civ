"""Unit tests for the UAE sources and builders: land mask, coast clipping, OSM readers, towns, lenses, infrastructure."""

import json
import math
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from pipeline.build import infrastructure, lenses, places, resources, world
from pipeline.core.hexgrid import HexGrid
from pipeline.sources import _osm, _pbf, _raster, ae_climate, ae_ghsl_built, ae_osm, ae_osm_land, ae_scad_population


class LandMaskTest(unittest.TestCase):
    def test_square_with_a_hole(self):
        outer = [(1.0, 1.0), (9.0, 1.0), (9.0, 9.0), (1.0, 9.0)]
        hole = [(4.0, 4.0), (6.0, 4.0), (6.0, 6.0), (4.0, 6.0)]
        rows = world.rasterise_land([[outer, hole]], 10.0, 10.0, 0.5)
        at = lambda x, y: rows[int(y / 0.5)][int(x / 0.5)]
        self.assertEqual(at(2.0, 2.0), 1)
        self.assertEqual(at(5.0, 5.0), 0)
        self.assertEqual(at(0.2, 0.2), 0)
        self.assertEqual(at(8.5, 8.5), 1)

    def test_overlapping_polygons_are_a_union(self):
        a = [(1.0, 1.0), (6.0, 1.0), (6.0, 6.0), (1.0, 6.0)]
        b = [(4.0, 4.0), (9.0, 4.0), (9.0, 9.0), (4.0, 9.0)]
        rows = world.rasterise_land([[a], [b]], 10.0, 10.0, 0.5)
        self.assertEqual(rows[int(5.0 / 0.5)][int(5.0 / 0.5)], 1)  # inside both: still land

    def test_clip_ring_to_rectangle(self):
        ring = [(-5.0, -5.0), (15.0, -5.0), (15.0, 15.0), (-5.0, 15.0)]
        clipped = world.clip_ring_rect(ring, 0.0, 0.0, 10.0, 10.0)
        self.assertEqual(sorted(set(clipped)), [(0.0, 0.0), (0.0, 10.0), (10.0, 0.0), (10.0, 10.0)])
        self.assertEqual(world.clip_ring_rect([(20.0, 20.0), (30.0, 20.0), (30.0, 30.0)], 0.0, 0.0, 10.0, 10.0), [])


class OsmReaderTest(unittest.TestCase):
    def test_varint_and_zigzag(self):
        self.assertEqual(_pbf._varint(bytes([0xAC, 0x02]), 0), (300, 2))
        self.assertEqual([_pbf._zigzag(v) for v in (0, 1, 2, 3, 4)], [0, -1, 1, -2, 2])
        self.assertEqual(_pbf._packed_delta(bytes([2, 2, 3])), [1, 2, 0])

    def test_assemble_rings_joins_fragments(self):
        a, b, c = (0, 0), (1, 0), (1, 1)
        d = (0, 1)
        rings = ae_osm.assemble_rings([[a, b, c], [c, d, a]])
        self.assertEqual(len(rings), 1)
        self.assertEqual(rings[0][0], rings[0][-1])
        self.assertEqual(ae_osm.assemble_rings([[a, b], [c, d]]), [])  # open fragments are dropped

    def test_ring_stats_area(self):
        ring = [(55.0, 25.0), (55.01, 25.0), (55.01, 25.01), (55.0, 25.01), (55.0, 25.0)]
        _, _, km2 = ae_osm.ring_stats(ring)
        self.assertAlmostEqual(km2, 1.007 * 1.106, delta=0.05)

    def test_power_units_and_names(self):
        self.assertEqual(_osm.parse_mw("2 GW"), 2000.0)
        self.assertIsNone(_osm.parse_mw("yes"))
        self.assertTrue(resources.is_water({"name:en": "Fujairah F2 power and desalination plant"}))
        self.assertFalse(resources.is_water({"name:en": "Layyah Power Plant"}))
        self.assertEqual(resources.clean_name({"name": "\u0645\u062d\u0637\u0629"}), None)

    def test_dedupe_keeps_the_larger_site(self):
        big = {"type": "gas_plant", "value": 9547.0, "_lon": 55.12, "_lat": 25.06, "_km2": 2.9, "name": "Complex"}
        unit = {"type": "gas_plant", "value": 2885.0, "_lon": 55.121, "_lat": 25.061, "_km2": 0.6, "name": "Unit"}
        far = {"type": "gas_plant", "value": 1000.0, "_lon": 55.5, "_lat": 25.2, "_km2": 0.3, "name": "Far"}
        self.assertEqual([i["name"] for i in resources.dedupe([unit, far, big])], ["Complex", "Far"])


class RasterTest(unittest.TestCase):
    def test_uncompressed_float_strips(self):
        """A 4 x 2 float32 TIFF written by hand reads back, with its geotransform."""
        w, h = 4, 2
        data = struct.pack("<8f", *range(8))
        entries = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 1, 32), (259, 3, 1, 1), (273, 4, 1, 0), (278, 3, 1, h), (279, 4, 1, len(data)),
                   (339, 3, 1, 3)]
        n = len(entries)
        ifd_off = 8
        data_off = ifd_off + 2 + n * 12 + 4
        entries[4] = (273, 4, 1, data_off)
        blob = b"II*\x00" + struct.pack("<I", ifd_off) + struct.pack("<H", n)
        for tag, typ, cnt, val in entries:
            blob += struct.pack("<HHII", tag, typ, cnt, val)
        blob += struct.pack("<I", 0) + data
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.tif"
            path.write_bytes(blob)
            g = _raster.GeoTiff(path)
            try:
                self.assertEqual((g.width, g.height, g.code), (4, 2, "f"))
                vals = [v for _, _, _, a in g.blocks_in(0, 4, 0, 2) for v in a]
                self.assertEqual(vals, [float(v) for v in range(8)])
            finally:
                g.close()

    def test_lzw_fixture_still_decodes(self):
        raw = (Path(__file__).parent / "fixtures" / "lzw_predictor.tif").read_bytes()
        endian, big, first = _raster.tiff_header(raw)
        self.assertTrue(_raster.read_ifds(raw, 0, endian, big, first))

    def test_mollweide_inverse_round_trip(self):
        lon, lat = 55.3, 25.2
        theta = lat_to_theta(lat)
        x = 2 * math.sqrt(2) / math.pi * ae_ghsl_built.R * math.radians(lon) * math.cos(theta)
        y = math.sqrt(2) * ae_ghsl_built.R * math.sin(theta)
        got = ae_ghsl_built.mollweide_inverse(x, y)
        self.assertAlmostEqual(got[0], lon, places=4)
        self.assertAlmostEqual(got[1], lat, places=4)


def lat_to_theta(lat):
    phi = math.radians(lat)
    theta = phi
    for _ in range(50):
        theta -= (2 * theta + math.sin(2 * theta) - math.pi * math.sin(phi)) / (2 + 2 * math.cos(2 * theta))
    return theta


class LandPolygonFileTest(unittest.TestCase):
    def test_shapefile_window(self):
        def record(num, ring):
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            body = struct.pack("<i4d2i", 5, min(xs), min(ys), max(xs), max(ys), 1, len(ring)) + struct.pack("<i", 0)
            body += b"".join(struct.pack("<2d", *p) for p in ring)
            return struct.pack(">2i", num, len(body) // 2) + body

        inside = [(55.0, 25.0), (55.1, 25.0), (55.1, 25.1), (55.0, 25.1), (55.0, 25.0)]
        outside = [(10.0, 10.0), (10.1, 10.0), (10.1, 10.1), (10.0, 10.1), (10.0, 10.0)]
        shp = struct.pack(">i", 9994) + b"\x00" * 96 + record(1, inside) + record(2, outside)
        import io

        got = ae_osm_land.read_shp_window(io.BytesIO(shp), (51.0, 22.0, 57.0, 27.0))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0][0], (55.0, 25.0))


class SourceTest(unittest.TestCase):
    def test_scad_curated_table_is_consistent(self):
        doc = json.loads(ae_scad_population.FILE.read_text())
        for key, r in doc["regions"].items():
            growth = round((r["population_2024"] / r["population_2023"] - 1) * 100, 1)
            self.assertAlmostEqual(growth, r["growth_2024"], delta=0.15, msg=key)
        self.assertEqual(doc["regions"]["al_dhafra"]["population_2023"], 306595)

    def test_climate_lattice_stays_inside_the_window(self):
        land = [(51.0, 22.0), (57.0, 22.0), (57.0, 27.0), (51.0, 27.0), (51.0, 22.0)]
        pts = ae_climate.lattice([land])
        self.assertTrue(pts)
        self.assertTrue(all(22.0 <= la <= 27.0 and 51.0 <= lo <= 57.0 for la, lo in pts))


class TownAndLensTest(unittest.TestCase):
    def test_slug_and_label(self):
        self.assertEqual(places.slug("Ras Al Khaimah"), "ras-al-khaimah")
        lab = places.label_for([(0.0, 0.0), (40.0, 0.0), (80.0, 0.0), (0.0, 1.0)])
        self.assertTrue(8 <= lab["size"] <= 40 and -35 <= lab["angle"] <= 35)

    def test_percentile_domain_ignores_non_positive_on_log(self):
        vals = [None, 0.0, 1.0, 10.0, 100.0, 1000.0]
        dom = lenses.percentile_domain(vals, True)
        self.assertGreater(dom[0], 0)
        self.assertGreater(dom[1], dom[0])
        self.assertEqual(lenses.percentile_domain([None, None], False), None)

    def test_hex_walk_joins_neighbours(self):
        grid = HexGrid(2.5, 10, 10)
        path = infrastructure.hex_walk(grid, 0, 35)
        self.assertEqual(path[0], 0)
        self.assertEqual(path[-1], 35)
        for a, b in zip(path, path[1:]):
            self.assertIn(b, grid.neighbours(a))


if __name__ == "__main__":
    unittest.main()
