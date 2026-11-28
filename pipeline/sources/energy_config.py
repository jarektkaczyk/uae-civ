"""The one country setting of the energy module (sources energy_*, builder build/energy.py, web/js/ext/energy).

Change ENERGY_COUNTRY to port the module to another country map. Nothing else in the module names a country.

  iso3        ISO 3166-1 alpha-3: the Ember "ISO 3 code" and the WRI "country" column
  iso2        ISO 3166-1 alpha-2: the OpenStreetMap country area (area["ISO3166-1"=iso2][admin_level=2])
  ember_name  the Ember "Area" name, used only when a row has no ISO 3 code
  gem_names   the GEM "Country/area" names of the country
  bbox        (south, west, north, east) in degrees: the Overpass query is cut into bands of `band_deg` latitude
"""

ENERGY_COUNTRY = {
    "iso3": "ARE",
    "iso2": "AE",
    "ember_name": "United Arab Emirates",
    "gem_names": ["United Arab Emirates"],
    "bbox": (22.4, 51.4, 26.2, 56.5),
    "band_deg": 2.0,
}

# Words that name the kind of plant, not the plant, per language. The plant matcher (pipeline/build/energy.py
# name_key) drops them from every name; every language applies to every country, so a port only adds words.
# Words are folded the same way as names (lower case, Latin diacritics removed, l-with-stroke to l), so they may be
# written with or without diacritics. Non-Latin letters are written as \u escapes (the code is ASCII). An entry with
# a space is a phrase ("phong dien", wind power): its words go only together. "ur" is Urdu (Pakistan): bijli ghar,
# power plant, station, solar, wind, hydro (pan bijli), project, energy, farm, thermal, dam.
ENERGY_GENERIC_WORDS = {
    "en": ["power", "plant", "station", "solar", "wind", "farm", "park", "hydropower", "hydroelectric", "hydro", "thermal", "coal", "gas", "fired", "project", "pv", "energy", "the", "of", "and", "complex", "dam", "phase", "generation", "lng", "offshore", "onshore", "nearshore", "intertidal", "floating", "cluster", "center", "centre", "desalination", "water", "integrated", "independent", "iwpp", "ipp", "iwp", "international", "company", "combined", "cycle", "ccgt", "power and water", "al", "ph", "field", "plc", "electricity", "electric"],
    "vi": ["nha", "may", "nhiet", "thuy", "dien", "mat", "troi", "gio", "khi", "dap", "ho", "chua", "cong", "ty", "tnhh", "giai", "doan", "va", "so", "nmd", "nmdg", "nmtd", "nmnd", "dmt", "cum", "phong dien", "trang trai"],
    "pl": ["elektrownia", "elektrowni", "elektrociep\u0142ownia", "farma", "farmy", "wiatrowa", "wiatrowe", "wiatrowych", "fotowoltaiczna", "fotowoltaiczne", "s\u0142oneczna", "wodna", "w\u0119glowa", "gazowa", "j\u0105drowa", "zesp\u00f3\u0142", "blok"],
    "th": ["\u0e42\u0e23\u0e07\u0e44\u0e1f\u0e1f\u0e49\u0e32", "\u0e1e\u0e25\u0e31\u0e07\u0e07\u0e32\u0e19\u0e41\u0e2a\u0e07\u0e2d\u0e32\u0e17\u0e34\u0e15\u0e22\u0e4c", "\u0e1e\u0e25\u0e31\u0e07\u0e07\u0e32\u0e19\u0e25\u0e21", "\u0e40\u0e02\u0e37\u0e48\u0e2d\u0e19", "\u0e42\u0e0b\u0e25\u0e32\u0e23\u0e4c\u0e1f\u0e32\u0e23\u0e4c\u0e21", "\u0e1e\u0e25\u0e31\u0e07\u0e19\u0e49\u0e33", "\u0e1e\u0e25\u0e31\u0e07\u0e07\u0e32\u0e19"],
    "ar": ["\u0645\u062d\u0637\u0629", "\u0643\u0647\u0631\u0628\u0627\u0621", "\u0627\u0644\u0643\u0647\u0631\u0628\u0627\u0621", "\u0644\u0644\u0643\u0647\u0631\u0628\u0627\u0621", "\u062a\u0648\u0644\u064a\u062f", "\u0644\u062a\u0648\u0644\u064a\u062f", "\u0637\u0627\u0642\u0629", "\u0627\u0644\u0637\u0627\u0642\u0629", "\u0644\u0644\u0637\u0627\u0642\u0629", "\u0634\u0645\u0633\u064a\u0629", "\u0627\u0644\u0634\u0645\u0633\u064a\u0629", "\u0627\u0644\u0631\u064a\u0627\u062d", "\u0631\u064a\u0627\u062d", "\u0645\u0632\u0631\u0639\u0629", "\u0627\u0644\u0643\u0647\u0631\u0628\u0627\u0626\u064a\u0629", "\u0643\u0647\u0631\u0628\u0627\u0626\u064a\u0629", "\u0645\u0634\u0631\u0648\u0639"],
    "bn": ["\u09ac\u09bf\u09a6\u09cd\u09af\u09c1\u09ce", "\u09ac\u09bf\u09a6\u09cd\u09af\u09c1\u09ce\u0995\u09c7\u09a8\u09cd\u09a6\u09cd\u09b0", "\u0995\u09c7\u09a8\u09cd\u09a6\u09cd\u09b0", "\u09b8\u09cc\u09b0", "\u09aa\u09cd\u09b0\u0995\u09b2\u09cd\u09aa", "\u09aa\u09be\u0993\u09af\u09bc\u09be\u09b0", "\u09aa\u09cd\u09b2\u09cd\u09af\u09be\u09a8\u09cd\u099f"],
    "ur": ["\u0628\u062c\u0644\u06cc", "\u06af\u06be\u0631", "\u067e\u0627\u0648\u0631", "\u067e\u0644\u0627\u0646\u0679", "\u0627\u0633\u0679\u06cc\u0634\u0646", "\u0633\u0679\u06cc\u0634\u0646", "\u0634\u0645\u0633\u06cc", "\u0648\u0646\u0688", "\u067e\u0646", "\u0645\u0646\u0635\u0648\u0628\u06c1", "\u062a\u0648\u0627\u0646\u0627\u0626\u06cc", "\u0641\u0627\u0631\u0645", "\u06c1\u0627\u0626\u06cc\u0688\u0631\u0648", "\u062a\u06be\u0631\u0645\u0644", "\u0688\u06cc\u0645"],
}

# Languages written without spaces between words: their generic words are also cut out of longer words.
ENERGY_GENERIC_CUT = ["th"]


# Outlines of the first-level units: (interim name, key of the list in its data). Each entry has `code` (the world
# `states` code), `rings` ([[lon, lat], ...] rings). The builder gives a plant to the unit whose outline holds it (else
# the nearest outline within ENERGY_UNIT_KM, for plants on reclaimed land), and the OSM extract drops plants outside
# every outline. None: use the hex under the plant.
ENERGY_UNITS = ("ae_geo_admin", "emirates")
ENERGY_UNIT_KM = 15.0
# OSM plants of the neighbours that lie within ENERGY_EDGE_KM of an outline (names, case-insensitive): the Musandam
# Power Plant of Oman stands at Tibat, 0.6 km from the Ras Al Khaimah outline.
ENERGY_EXCLUDE = ["Musandam Power Plant"]
ENERGY_EDGE_KM = 3.0  # an OSM plant farther than this outside every outline is not in the country

# Owner abbreviations: the owner matcher (pipeline/build/energy.py owners_of) reads the key as the long name. Keys are
# lower case; an abbreviation of fewer than 5 letters would otherwise be dropped.
ENERGY_OWNER_ALIASES = {
    "dewa": "Dubai Electricity and Water Authority",
    "sewa": "Sharjah Electricity and Water Authority",
    "fewa": "Federal Electricity and Water Authority",
    "adwea": "Abu Dhabi Water and Electricity Authority",
    "ega": "Emirates Global Aluminium",
    "taqa": "Abu Dhabi National Energy Company",
}

# Records of other sources that the name matcher cannot join to a tracker plant: any name that matches `match` (a
# regular expression, case-insensitive) within `km` of (lon, lat) also takes the name `name`. Used for units that a
# source maps as plants ("Phase 4 - Parabolic Trough 1" of the solar park) and for abbreviations.
ENERGY_SAME_PLANT = [
    {"name": "Mohammed Bin Rashid Al Maktoum Solar Park", "match": [r"^phase \d", r"MBRSP", r"Rashid Al Maktoum Solar Park"],
     "lon": 55.43, "lat": 24.74, "km": 12.0},
    {"name": "Taweelah B Power and Desalination Station", "match": [r"^Taweelah B\d", r"^Taweelah New B", r"^TAPCO", r"^Taweelah Power Plant"],
     "lon": 54.687, "lat": 24.766, "km": 3.0},
    {"name": "Emirates Aluminum Smelter Complex power station", "match": [r"Emirates Global Aluminium Al Taweelah"],
     "lon": 54.68, "lat": 24.73, "km": 10.0},
    {"name": "Al Aweer H Power and Desalination Station", "match": [r"Aweer"], "lon": 55.43, "lat": 25.15, "km": 4.0},
    {"name": "Umm Al Nar West and East Integrated Water and power plant", "match": [r"^APC UAN", r"Umm Al Nar"],
     "lon": 54.49, "lat": 24.44, "km": 4.0},
    {"name": "Fujairah F2 Integrated Water and power plant", "match": [r"^FAPCO"], "lon": 56.37, "lat": 25.31, "km": 3.0},
    {"name": "Fujairah F1 Integrated Water and power plant", "match": [r"^ESWPC", r"Qidfa F1"], "lon": 56.37, "lat": 25.31, "km": 3.0},
    {"name": "Hassyan Clean-Coal Power Project", "match": [r"Hessyan|Hassyan", "\u062d\u0635\u064a\u0627\u0646"], "lon": 54.92, "lat": 24.91, "km": 3.0},
    {"name": "Shams 1 solar farm", "match": [r"^Shams$"], "lon": 53.71, "lat": 23.57, "km": 3.0},
    {"name": "Wasit power station", "match": [r"Wasit"], "lon": 55.46, "lat": 25.37, "km": 3.0},
]
