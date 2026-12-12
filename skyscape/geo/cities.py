"""Offline city database and search. Pure Python, no bpy, no network.

Data: ``skyscape/data/cities.csv.gz``, built by ``scripts/build_city_db.py`` from GeoNames (CC BY 4.0): cities of at
least 100,000 people plus national capitals.

Search folds accents, case and punctuation, so ``"sao paulo"`` finds Sao Paulo, ``"zurich"`` finds Zurich and
``"st. louis"`` finds St. Louis. A query matches a city when the query's words are, in order, prefixes of
consecutive words of the city name (``"new y"`` finds New York, ``"york"`` finds New York). Results are ranked by
population, with names that start with the query ahead of names that only contain it as a later word.

Units: degrees, metres.
"""

import csv
import gzip
import io
import math
import os
import re
import unicodedata
from dataclasses import dataclass

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "cities.csv.gz")
_EARTH_RADIUS_KM = 6371.0088
_NON_WORD = re.compile(r"[\W_]+")  # keeps letters of every script, not only a-z
_SPECIAL = str.maketrans({"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "đ": "d", "ł": "l", "ð": "d", "þ": "th", "ı": "i"})


@dataclass(frozen=True)
class City:
    name: str
    admin1: str  # region, state or province; may be empty
    country: str  # ISO 3166-1 alpha-2 code
    lat_deg: float
    lon_deg: float
    elevation_m: float
    tz_name: str  # IANA zone
    population: int

    @property
    def label(self) -> str:
        """Display text such as ``"Seattle, Washington, US"``."""
        return ", ".join(part for part in (self.name, self.admin1, self.country) if part)


def fold(text: str) -> list[str]:
    """Lower-case words of ``text`` with accents and punctuation removed."""
    decomposed = unicodedata.normalize("NFKD", text.lower()).translate(_SPECIAL)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return [w for w in _NON_WORD.split(stripped) if w]


def _words_match(query: list[str], name_words: list[str]) -> int | None:
    """Index of the first name word where the query's words match consecutive name words by prefix, else None."""
    n = len(query)
    for start in range(len(name_words) - n + 1):
        if all(name_words[start + k].startswith(query[k]) for k in range(n)):
            return start
    return None


class CityDB:
    def __init__(self, cities: list[City]):
        self.cities = cities  # sorted by population, largest first
        self._keys: list[tuple[list[str], list[str]]] = [(fold(c.name), []) for c in cities]  # folded name, folded ASCII name

    @classmethod
    def open(cls, path: str | None = None) -> "CityDB":
        """Load the bundled database (or the CSV at ``path``; gzip is detected from the extension)."""
        path = path or DB_PATH
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rb") as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            reader = csv.DictReader(text)
            cities, ascii_names = [], []
            for row in reader:
                cities.append(City(
                    row["name"], row["admin1"], row["country"], float(row["lat_deg"]), float(row["lon_deg"]),
                    float(row["elevation_m"]), row["tz_name"], int(row["population"]),
                ))
                ascii_names.append(row["ascii_name"])
        order = sorted(range(len(cities)), key=lambda i: -cities[i].population)
        db = cls([cities[i] for i in order])
        db._keys = [(fold(db.cities[k].name), fold(ascii_names[i])) for k, i in enumerate(order)]
        return db

    def search(self, query: str, limit: int = 8) -> list[City]:
        """Cities whose name matches ``query`` (see the module docstring), best first. Empty query gives ``[]``."""
        words = fold(query)
        if not words or limit <= 0:
            return []
        starts, later = [], []
        for city, keys in zip(self.cities, self._keys, strict=True):
            hits = [h for h in (_words_match(words, k) for k in keys) if h is not None]
            if hits:
                (starts if min(hits) == 0 else later).append(city)
        return (starts + later)[:limit]

    def nearest(self, lat_deg: float, lon_deg: float) -> City:
        """The city closest to a point (great-circle distance)."""
        if not self.cities:
            raise LookupError("the city database is empty")
        return min(self.cities, key=lambda c: distance_km(lat_deg, lon_deg, c.lat_deg, c.lon_deg))


def distance_km(lat1_deg: float, lon1_deg: float, lat2_deg: float, lon2_deg: float) -> float:
    """Great-circle distance in kilometres (haversine)."""
    p1, p2 = math.radians(lat1_deg), math.radians(lat2_deg)
    dlat, dlon = p2 - p1, math.radians(lon2_deg - lon1_deg)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))
