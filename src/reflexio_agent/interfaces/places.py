"""Public GeoNames reference data for on-device city matching. No device data."""

import gzip
import json
from functools import cache

from geonamescache import GeonamesCache

COUNTRIES = {code: row["iso3"] for code, row in GeonamesCache().get_countries().items()}


@cache
def city_index() -> bytes:
    # Send only the display fields and city centers. Device coordinates stay in the UI.
    rows = []
    # Prefer the larger place when a district and city share a distance band.
    cities = GeonamesCache().get_cities().values()
    for city in sorted(cities, key=lambda place: place["population"], reverse=True):
        code = city["countrycode"]
        parts = [city["name"]]
        if code == "US":
            parts.append(city["admin1code"])
        parts.append(COUNTRIES[code])
        rows.append((city["latitude"], city["longitude"], ", ".join(parts)))
    return json.dumps(rows, separators=(",", ":")).encode()


@cache
def compressed_index() -> bytes:
    return gzip.compress(city_index(), compresslevel=3)


@cache
def city_names() -> frozenset[str]:
    return frozenset(name for _, _, name in json.loads(city_index()))
