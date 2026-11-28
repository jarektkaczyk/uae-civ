# uae-civ: The Emirates, the Civ way

**Live map:** [softonsofa.com/uae-civ](https://softonsofa.com/uae-civ/)

![The Emirates, the Civ way: painted terrain, the Gulf coast with its islands, the Hajar mountains and city banners](docs/images/hero.jpg)

A visualizer (not a game) that draws the **real** United Arab Emirates, the Civ way. Hex terrain comes from elevation and land-cover data. The coast comes from OpenStreetMap land polygons and is drawn as vectors over the hexes, so the two palms, The World and the Abu Dhabi islands are recognisable at close zoom. Towns carry their estimated residents. Ports and airports are drawn as outlines. Every number traces back to a public source in the in-app **Almanac**.

## What is on the map

- **The map.** 4,371 land hexes: the Gulf coast with its islands and reclaimed land, the Hajar mountains, the Liwa dunes and the Empty Quarter edge, oases, mangroves and the cities.
- **Towns.** 75 towns and cities in 7 emirates, with 462 communities and districts. Residents are estimates (WorldPop), because no open official count exists per town.
- **Lenses.** 23 lenses in seven groups: people (density, change 2015 to 2025, density by community), built-up land (surface, growth, land cover, main roads), light (night lights and their growth), land (farmland, palms, desert scrub, mangroves, elevation, distance to the sea, protected land), climate (days at 45 C or above, summer highs, rainfall) official (Abu Dhabi emirate density and growth from SCAD) and energy (power capacity and solar and wind capacity per emirate).
- **Layers.** Roads, railways (with the Dubai Metro and tram), ports and airports, and heritage, plus desalination plants and every operating power plant (Barakah, the solar parks, the gas plants) from the Global Integrated Power Tracker, OpenStreetMap and WRI. The 23 heritage sites follow published rules (UNESCO properties, parks, record landmarks, museums, mosques).
- **Animations.** Population from 2015 to 2025, and power plants by the year they started, with the national electricity mix (Ember).
- **Advisors.** Chief Engineer, Surveyor, Curator and a Cartographer that turns any column into a table and a chart linked to the map.

## Quick start

You need [uv](https://docs.astral.sh/uv/) (Python 3.11+). Nothing else.

```bash
uv run python -m pipeline serve --port 5978        # http://127.0.0.1:5978
```

The built data (`web/data/`) is included. `web/` is a static site: plain ES modules and Canvas 2D, no framework, no build step.

To rebuild the data from the publishers:

```bash
uv run python -m pipeline all                      # download (cached in data/raw/), process, build, check
uv run python -m unittest discover -s tests
```

The pipeline is standard-library Python. Sources live in `pipeline/sources/`, builders in `pipeline/build/`, and the shape of every data file in `docs/DATA_CONTRACTS.md`.

## Data sources

17 public sources. The Global Integrated Power Tracker file comes from a form on the publisher's site; the pipeline never fetches it. The rest need no key. The Almanac (Sources page) and `web/data/sources.json` give each one's publisher, licence, vintage and files. Main publishers:

| Publisher | Used for |
|---|---|
| OpenStreetMap contributors (openstreetmap.fr, osmdata), geoBoundaries | Coast, roads, railways, airports, ports, boundaries, towns |
| WorldPop, European Commission JRC (GHSL) | Residents, built-up land |
| Statistics Centre - Abu Dhabi (SCAD) | Abu Dhabi emirate population |
| ESA WorldCover, NOAA ETOPO 2022, Natural Earth | Land cover, relief, neighbours |
| NASA POWER | Heat and rainfall |
| Harvard Dataverse (extended VIIRS-like series) | Night lights |
| UNESCO, Wikipedia coordinates | Heritage and landmark sites |
| Global Energy Monitor, Ember, WRI, TransitionZero | Power plants, capacity and the electricity mix |

## Reading the map honestly

- **Positions are schematic.** Each hex shows the place it covers.
- **Town populations are estimates.** They come from gridded population, not from a census per town.
- **Missing data stays missing.** It is null, never 0.
- **Selections are rules.** Heritage sites and resources are picked by rules published in the data files and shown in the app.

## Licence and credits

A fork of pol-civ by Jarek Tkaczyk (https://softonsofa.com/pol-civ/), itself a fork of usaciv by Andrej Karpathy (MIT).

The code is MIT-licensed (see [LICENSE](LICENSE)). The licence covers the code only. The data belong to their publishers and are used under their terms: OpenStreetMap data (c) OpenStreetMap contributors under the ODbL, so the derived coast, road and rail data in `web/data/` stay under the ODbL; WorldPop, GHSL and ESA WorldCover are CC BY 4.0; the night-lights series is CC0; SCAD data fall under the UAE Federal Open Data License and are cited.
