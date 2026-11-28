# Data contracts (UAE build)

The pipeline (Python) and the browser (`web/js`) agree on the files in `web/data/`. All coordinates are map km: Albers
equal-area (lat1 23.5, lat2 25.5, lat0 24.5, lon0 54.0), origin top-left, y down (`pipeline/core/geo.py`). Per-cell arrays
have length `grid.cols * grid.rows`, index `row * cols + col`, pointy-top odd-r layout (`pipeline/core/hexgrid.py` and
`web/js/hex.js`). `null` always means "no data": a real zero is `0`.

## Pipeline conventions

- Sources (`pipeline/sources/*.py`) are found automatically: any `Source` subclass with `info = SourceInfo(...)`. `process()`
  returns a dict with `vintage` and `_files` (the raw files it used; the Almanac cites only those).
- Every download goes through `Source.download()` and is cached in `data/raw/<id>/` with a manifest entry (url, sha256, bytes,
  retrieved). A hand-typed table (`ae_scad_population`, `ae_landmarks`) is stored as a json file in `pipeline/sources/` and cached
  with `fetch.record_curated()`: the manifest entry holds the page URL, the read date and `curated: true`.
- Builders (`pipeline/build/*.py`) are found automatically: `REQUIRES`, `PRODUCES`, `build()`, and optionally
  `check(web_dir)` returning `[(level, message)]` with level PASS, NOTE, WARN or FAIL. A missing output is a NOTE.
- Interims made by builders start with `_`. `_world` and `_cells` carry the per-hex arrays to the other builders.
- Python is standard library only. `data/raw/` and `data/interim/` are never committed.
- Dates in `web/data` are ISO text. Text is ASCII except names (`name_ar` keeps Arabic).

## world.json

`version 2`, `grid {radius, cols, rows}`, `width`, `height`, `projection`, and one array per hex:

- `owner`: -1 sea, -2 foreign land (Oman, Saudi Arabia, Qatar, Iran), >= 0 index into `states`.
- `county`: index into `counties` (community, district or region), -1 none. `elev`, `elev_max`: metres.
- `water`: 0 land, 1 open sea, 2 coastal water, 3 lake. `relief`: 0 flat, 1 dunes and hills, 2 mountains (3 is unused).
- `cover`: land-cover id (0 none, 3 trees and palms, 4 scrub, 6 grass, 7 farmland, 8 mangroves, 9 built-up, 10 sand and rock;
  1, 2, 5 and 11 are unused). `pct`: share of the hex's land per class (forest, crop, pasture, grass, shrub, wetland, developed), 0..100.
- `tables`: water, relief and cover names, colours and rules. `states`: the 7 emirates `{fips 01-07, abbr, name, name_ar}`.
  `counties`: `{geoid AE<emirate><nnn>, name, name_ar, state, type community | district | region}`.
- `rivers`: named wadis (OpenStreetMap), `pts` in map km, no discharge. `lakes`: WorldCover water bodies not touching the sea.
- `coast`: every OpenStreetMap land polygon clipped to the map: `{rings: [[x0, y0, ...]], lines: [[x0, y0, ...]]}`. `rings` are
  filled over the sea hexes; `lines` are the real coast (the chunk edges of the source tiling are left out) and are stroked.
- `seapatch`: outlines of the sea inside coastal land hexes (200 m), painted in water colour over those hexes. `spits` is empty.

## cities.json

Towns sorted by `size`. Each: `id` (slug), `community` (= id), `name`, `name_ar`, `full`, `states [abbr]`, `kind city | town`,
`area` (what the figure covers: emirate | region | city | district | community | town), `part_of` (parent area of a district
or community, else null), `size` (drawing and order only, never shown), `population` (official figure or null),
`population_year`, `population_kind` (count | estimate: an official estimate), `population_estimated` (false, or null without
a figure), `growth` and `growth_years` (null), `pop_series {year: residents}` or null, `x`, `y`, `cell`, `footprint` (hexes
with residents or buildings), `urban` (hexes with 2% built-up surface or 4,000 residents, most built first; the page draws
them as city tiles), `ranks {population, growth}`, `peers`. Economic fields (`yields`, `jobs`, wage, GDP) are empty or null.

Population (pipeline/build/places.py, official.py): official figures only (`ae_official_population`, `ae_scad_population`):
the nine cities and areas of the Sharjah Census 2025, Fujairah City and Dibba Al Fujairah (Fujairah Statistics Centre
estimates), Hatta (Digital Dubai, part of Dubai), the SCAD 2024 districts matched by name within their region (part of the
region), Dubai and Ajman as their whole emirate, Abu Dhabi and Al Ain as their SCAD region. Any other town is shown by name
only (`population` null) when the WorldPop 2025 estimate over its hexes (within 40 km of a city or 12 km of a town) reaches
6,000; `size` is then that estimate, capped at 20,000 for a town.

## states.json, nation.json

`states.json`: the 7 emirates in `world.json` order: `fips`, `abbr`, `name`, `name_ar`, `population`, `population_year`,
`population_kind` (count | estimate | model), `population_estimated`, `growth`, `growth_years`, `pop_series`, `ranks`,
`label {x, y, angle, size}`, `capitals [{community, name, role}]`, `cells`, `land` (cover shares 0..1). An emirate's
population is its statistics office's newest figure (Abu Dhabi: the sum of the three SCAD regions; Ras Al Khaimah: census
2023, in thousands); Umm Al Quwain has none and shows the WorldPop 2025 estimate (`model`). `nation.json`: `year`, `vintage`,
`population_date`, `nation {population, population_year, population_kind, growth, growth_years, pop_series}` (FCSC, end of
2025), `yields: []`, `industries: {}`. Growth has one window, 2024 to 2025: the UAE, Dubai and Fujairah; null elsewhere.
The emirates do not add up to the national total (different years, one model estimate).

## lenses.json

`groups [{id, name}]`, `lenses [{id, group, name, icon, emoji, unit, format int | float | pct, scale log | linear, domain, ramp,
higher_is, source, description, values, note?, scale_note?, short_name?}]`. `values` has one number or null per hex. `description`
is one plain sentence that the legend shows; `scale_note` holds the method and is shown only in the Almanac; `note` is a short
legend caveat. `source` is a source id of `sources.json`. Domains are the 2nd to 98th percentile unless fixed.

## counties.json

`fields` (one per column: `key`, `label`, `format`, `unit`, `higher_is`, `source`, `description`), `columns` (the same keys in
order: geoid, name, type, district (the emirate name), state, population, area_km2, density, built_share, built_growth, cbsa, cell),
`rows` in `world.json` `counties` order. `population` and `density` are WorldPop 2025 estimates, labelled as such.

## infrastructure.json

`roads` `[cellA, cellB, class, ref]` (class 0 motorway, 1 trunk road) and `rail` `[cellA, cellB, tier]` (tier 0 Etihad Rail, 1 metro,
tram and monorail) are links between neighbouring hexes. `ports` and `airports` are sites with `name`, `rank`, `tier`, `x`, `y`,
`cell`, `state`; airports carry `ring` and `runways` and ports carry `rings` (flat map km), which the page draws as areas.
Traffic figures are null: no open official figure covers every port and airport.

## resources.json, wonders.json

`resources.json`: `types` (desalination only: power plants are in `energy.json`), `items` (name, value null, operator, cell, state),
`summary`, `rules`. `wonders.json`: `rules` and `wonders` with `kind` unesco | natural | landmark | sacred (a place of worship, drawn
as a quiet mosque marker), `ref` (the page the fact comes from), `x`, `y`, `cell`.

## energy.json

Power plants and the national electricity series (the energy module; docs/ENERGY_PORT.md in the private repo has the matching
rules). `version`, `iso3`, `techs` (solar, wind, hydro, coal, gas, oil, nuclear, biomass, other), `years` (first plant start year to
the newest year), `srcs` (plant sources in priority order), `sources` (source ids for the Almanac), `vintage`, `coverage`
(yearly: Ember has no monthly series for the UAE), `rules`, `national`, `recent` (null here) and `units` (operating MW per
emirate code, by technology). `plants.rows` are `[x, y, tech, mw, start, end, operating, src, name, cell, tz]`: map km, a `techs`
index, MW or null, start and end years or null, 1 or 0, an index into `srcs`, name or null, the land hex, and 1 for a solar plant
with a TransitionZero ID (CC BY-NC 4.0). Rows are sorted by MW, largest first. The two energy lenses (`energy_capacity`,
`energy_solar_wind`) hold one value per hex like the other lenses.

## timeline.json

The Population over time animation: `dates` (2015-12-31 to 2025-12-31), `cells` (UAE land hexes), `density` (x10) and `growth`
(x1000) arrays, one per date. The last date equals the lenses `density` and `growth`.

## sources.json

The Almanac's list: every source with title, publisher, homepage, licence, description, vintage and the raw files it used (url,
retrieved, sha256, bytes).

## Files this build does not make

`citizens`, `districts`, `military`, `economy`, `trade`, `trains`, `metros` and other optional files of the engine do not exist.
The browser resolves them to `null` without a request (`ABSENT_DATA` in `web/js/main.js`).
