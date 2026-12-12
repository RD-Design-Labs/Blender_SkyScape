"""Tests for skyscape.geo.cities: the bundled GeoNames city database and offline search."""

import os
from pathlib import Path

import pytest

from skyscape.geo import cities, tz


@pytest.fixture(scope="module")
def db():
    return cities.CityDB.open()


def _first(db, query, country=None):
    found = [c for c in db.search(query, limit=50) if country is None or c.country == country]
    return found[0] if found else None


def test_search_is_accent_insensitive(db):
    assert _first(db, "sao paulo").name == "São Paulo"
    assert _first(db, "zurich").name == "Zürich"
    assert _first(db, "São Paulo").name == "São Paulo"  # accents in the query work too
    assert _first(db, "ZÜRICH").name == "Zürich"
    assert _first(db, "zuerich").name == "Zürich"  # the GeoNames ASCII spelling


def test_search_is_punctuation_and_case_insensitive(db):
    assert _first(db, "st louis", "US").name == "St. Louis"
    assert _first(db, "ST.  LOUIS", "US").name == "St. Louis"
    assert _first(db, "sao   paulo").name == "São Paulo"


def test_search_matches_prefixes_and_later_words(db):
    assert _first(db, "seat").name == "Seattle"
    assert _first(db, "new y").name == "New York City"
    names = [c.name for c in db.search("york", limit=50)]
    assert "New York City" in names and names[0] != "New York City"  # names starting with the query come first


def test_search_ranks_by_population(db):
    results = db.search("london")
    assert results[0].name == "London" and results[0].country == "GB"
    assert results[1].name == "London" and results[1].country == "CA"
    populations = [c.population for c in results if c.name == "London"]
    assert populations == sorted(populations, reverse=True)


def test_search_limit(db):
    assert len(db.search("san", limit=3)) == 3
    assert db.search("san", limit=0) == []


def test_empty_and_no_match_return_empty_list(db):
    assert db.search("") == []
    assert db.search("   ") == []
    assert db.search("...") == []
    assert db.search("qzxqzxqzx") == []


def test_every_city_has_valid_fields(db):
    assert 3000 <= len(db.cities) <= 10000
    zones = {}
    for c in db.cities:
        assert c.name and c.country and len(c.country) == 2
        assert -90.0 <= c.lat_deg <= 90.0 and -180.0 <= c.lon_deg <= 180.0, c
        assert -500.0 <= c.elevation_m <= 6000.0, c
        assert c.population >= 0
        zones[c.tz_name] = c
    for name, c in zones.items():
        assert tz.get_tz(name) is not None, (name, c.name)


def test_known_cities_present(db):
    seattle = _first(db, "seattle", "US")
    assert seattle.admin1 == "Washington" and seattle.tz_name == "America/Los_Angeles"
    assert seattle.label == "Seattle, Washington, US"
    assert _first(db, "quito").tz_name == "America/Guayaquil"
    assert _first(db, "kolkata").tz_name == "Asia/Kolkata"
    assert _first(db, "reykjavik") is not None  # a capital below 100,000 people is kept


def test_nearest_of_exact_coordinates(db):
    for c in [*db.cities[:200], _first(db, "seattle", "US")]:
        near = db.nearest(c.lat_deg, c.lon_deg)
        assert (near.lat_deg, near.lon_deg) == (c.lat_deg, c.lon_deg)
    assert db.nearest(47.7, -122.2).name in {"Seattle", "Bellevue", "Everett", "Kirkland", "Bothell", "Shoreline"}


def test_nearest_across_the_date_line(db):
    assert db.nearest(-17.0, 179.99).country in {"FJ", "TO", "WS", "NZ"}  # not a city 20,000 km away


def test_distance_km():
    assert cities.distance_km(0, 0, 0, 90) == pytest.approx(10007.5, abs=1.0)
    assert cities.distance_km(47.6, -122.3, 47.6, -122.3) == 0.0


def test_database_size_and_credit():
    assert os.path.getsize(cities.DB_PATH) < 2 * 1024 * 1024
    readme = Path(__file__).resolve().parent.parent.joinpath("README.md").read_text(encoding="utf-8")
    assert "GeoNames" in readme and "CC BY 4.0" in readme


def test_open_a_plain_csv(tmp_path):
    path = tmp_path / "tiny.csv"
    path.write_text(
        "name,ascii_name,admin1,country,lat_deg,lon_deg,elevation_m,tz_name,population\n"
        "Zürich,Zuerich,Zurich,CH,47.36667,8.55,429,Europe/Zurich,415367\n",
        encoding="utf-8",
    )
    small = cities.CityDB.open(str(path))
    assert [c.name for c in small.search("zurich")] == ["Zürich"]
    assert small.nearest(0.0, 0.0).name == "Zürich"


def test_fold_keeps_non_latin_letters():
    """Review finding: fold deleted every non-Latin letter, so a Cyrillic, Greek or Japanese query folded to nothing."""
    assert cities.fold("Москва") == ["москва"]
    assert cities.fold("東京") == ["東京"]
    assert cities.fold("São Paulo") == ["sao", "paulo"]
