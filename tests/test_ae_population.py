"""Official population figures: the curated tables, their merge, and the town and emirate rules of places.py."""

import copy
import json
import unittest

from pipeline.build import official, places
from pipeline.core.hexgrid import HexGrid
from pipeline.sources import ae_official_population, ae_scad_population


def merged() -> dict:
    return ae_official_population.merge(ae_official_population.load()["tables"])


def scad() -> dict:
    doc = json.loads(ae_scad_population.FILE.read_text())
    return {"regions": doc["regions"], "districts_2024": doc["districts_2024"]}


class OfficialTablesTest(unittest.TestCase):
    def test_newest_official_figures(self):
        off = merged()
        self.assertEqual(off["national"]["population"], 12063953)  # FCSC, end of 2025
        self.assertEqual(off["national"]["population_2024"], 11294243)
        e = off["emirates"]
        self.assertEqual((e["02"]["population"], e["02"]["year"]), (4580300, 2025))  # Digital Dubai, end of 2025
        self.assertEqual(e["03"]["population"], 2135888)  # Sharjah Census 2025
        self.assertEqual((e["04"]["population"], e["04"]["year"], e["04"]["kind"]), (583105, 2024, "estimate"))  # Ajman SCC
        self.assertEqual((e["06"]["population"], e["06"]["year"], e["06"]["kind"]), (394000, 2023, "count"))  # RAK census
        self.assertEqual((e["07"]["population"], e["07"]["kind"]), (328495, "estimate"))  # Fujairah, mid-2025
        self.assertNotIn("05", e)  # Umm Al Quwain: nothing after the 2005 census

    def test_named_places(self):
        p = merged()["places"]
        self.assertEqual(p["Sharjah"]["population"], 1899202)
        self.assertEqual(p["Khor Fakkan"]["population"], 61936)
        self.assertEqual(p["Kalba"]["population"], 59401)
        self.assertEqual(p["Al Bataeh"]["osm"], "Al Batayih")
        self.assertEqual(p["Fujairah"]["population"], 121538)
        self.assertEqual(p["Dibba Al Fujairah"]["population"], 52431)  # table 1-1, Dibba City
        self.assertEqual((p["Hatta"]["population"], p["Hatta"]["year"], p["Hatta"]["part_of"]), (13023, 2024, "Dubai"))
        self.assertEqual((p["Dubai"]["area"], p["Dubai"]["emirate"]), ("emirate", "02"))
        self.assertEqual(merged()["complete"], ["03"])

    def test_every_table_names_its_official_page(self):
        for rel, tb in ae_official_population.load()["tables"].items():
            self.assertTrue(tb["page"].startswith("https://"), rel)
            self.assertFalse(any(h in tb["page"] for h in ("gulfnews", "zawya", "emirates247", "gulftoday")), rel)
            self.assertTrue(tb["publisher"], rel)

    def test_complete_table_must_add_up(self):
        tables = copy.deepcopy(ae_official_population.load()["tables"])
        tables["dscd_sharjah_census_2025.json"]["places"]["Kalba"]["population"] += 10000
        with self.assertRaises(ValueError):
            ae_official_population.merge(tables)

    def test_a_figure_given_twice_is_an_error(self):
        tables = copy.deepcopy(ae_official_population.load()["tables"])
        tables["extra.json"] = {"publisher": "x", "page": "https://x", "emirates": {"02": {"population": 1, "year": 2025}}}
        with self.assertRaises(ValueError):
            ae_official_population.merge(tables)


class ScadDistrictsTest(unittest.TestCase):
    def test_districts_add_up_to_the_emirate(self):
        doc = json.loads(ae_scad_population.FILE.read_text())
        total = sum(sum(d.values()) for d in doc["districts_2024"].values()) + doc["districts_unknown_2024"]
        self.assertLess(abs(total - 4135985), 200)  # SCAD rounds each district to 5

    def test_towns_take_their_district(self):
        sc = scad()
        want = {("Dalma", "al_dhafra"): 38700, ("Al Qou", "al_ain"): 19930, ("Al Hiyar", "al_ain"): 16010,
                ("Al Wiqan", "al_ain"): 14695, ("Rimah", "al_ain"): 12530, ("Sweihan", "al_ain"): 8585,
                ("Al Khaznah", "al_ain"): 7880, ("Zayed City", "al_dhafra"): 54760, ("Al Mirfa", "al_dhafra"): 12535}
        for (name, region), pop in want.items():
            f = official.district_figure(sc, region, name)
            self.assertIsNotNone(f, name)
            self.assertEqual(f["population"], pop, name)
            self.assertEqual(f["year"], 2024)
        self.assertEqual(official.district_figure(sc, "al_ain", "Sweihan")["part_of"], "Al Ain Region")
        self.assertEqual(official.district_figure(sc, "abu_dhabi", "Zayed City")["population"], 14985)  # same name, other region
        self.assertIsNone(official.district_figure(sc, "al_dhafra", "Liwa"))

    def test_a_node_outside_the_regions_takes_the_one_matching_district(self):
        sc = scad()
        c = {"name": "Dalma", "region": None, "emirate_code": "01"}
        self.assertEqual(places.town_figure(c, {}, sc)["population"], 38700)
        self.assertIsNone(places.town_figure({**c, "emirate_code": "02"}, {}, sc))


class OfficialFiguresTest(unittest.TestCase):
    def test_cities_with_a_region_or_emirate_figure(self):
        p = official.official_places(merged(), scad())
        self.assertEqual((p["Abu Dhabi"]["population"], p["Abu Dhabi"]["scope"]), (2823340, "Abu Dhabi Region"))
        self.assertEqual((p["Al Ain"]["population"], p["Al Ain"]["area"]), (986910, "region"))
        self.assertEqual(p["Dubai"]["population"], 4580300)
        self.assertEqual((p["Ajman"]["population"], p["Ajman"]["kind"]), (583105, "estimate"))
        self.assertEqual(p["Al Batayih"]["name"], "Al Bataeh")

    def test_emirates_and_growth(self):
        f = official.emirate_figures(merged(), scad())
        self.assertEqual((f["01"]["population"], f["01"]["year"]), (4135985, 2024))  # SCAD 2024: the three regions
        self.assertIsNone(f["01"]["growth"])  # 2023 to 2024 is outside the 2025 window
        self.assertEqual(f["02"]["growth"], 0.075)
        self.assertEqual(f["07"]["growth"], 0.0434)  # 314,829 -> 328,495
        self.assertEqual(f["06"]["population"], 394000)
        self.assertIsNone(f["06"]["growth"])
        nat = official.national_figure(merged())
        self.assertEqual((nat["population"], nat["growth"]), (12063953, 0.0682))
        self.assertEqual(nat["pop_series"], {"2020": 9289297, "2024": 11294243, "2025": 12063953})


class TownRulesTest(unittest.TestCase):
    def test_quarters_of_a_city_are_dropped(self):
        cand = [{"name": "Ras Al Khaimah", "place": "city", "state": 5, "x": 0.0, "y": 0.0},
                {"name": "Khuzam", "place": "town", "state": 5, "x": 1.2, "y": 0.0},
                {"name": "Shimal", "place": "town", "state": 5, "x": 9.0, "y": 0.0},
                {"name": "Other emirate", "place": "town", "state": 4, "x": 1.0, "y": 0.0}]
        self.assertEqual([c["name"] for c in places.drop_quarters(cand)], ["Ras Al Khaimah", "Shimal", "Other emirate"])

    def test_node_off_the_outline_takes_the_nearest_land_hex(self):
        grid = HexGrid(2.5, 6, 6)

        class NoOutline:
            def locate(self, x, y):
                return -1

        owner = [-1] * grid.size
        home = grid.cell_at(*grid.center(2, 2))
        owner[grid.neighbours(home)[0]] = 5  # the city node sits in water next to land of emirate 5
        self.assertEqual(places.node_emirate(NoOutline(), grid, owner, *grid.center(2, 2)), 5)
        self.assertEqual(places.node_emirate(NoOutline(), grid, [-1] * grid.size, *grid.center(2, 2)), -1)


if __name__ == "__main__":
    unittest.main()
