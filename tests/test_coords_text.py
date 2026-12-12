"""Tests for skyscape.geo.coords_text.parse_coordinates."""

import pytest

from skyscape.geo.coords_text import parse_coordinates


def _close(got, lat, lon, tol=1e-4):
    assert got is not None
    assert got[0] == pytest.approx(lat, abs=tol) and got[1] == pytest.approx(lon, abs=tol)


@pytest.mark.parametrize("text", ["47.6062, -122.3321", "47.6062,-122.3321", "47.6062 -122.3321", " 47.6062 ; -122.3321 ", "(47.6062, -122.3321)"])
def test_parse_decimal_pairs(text):
    _close(parse_coordinates(text), 47.6062, -122.3321)


@pytest.mark.parametrize("text", ["47.6062 N 122.3321 W", "47.6062N, 122.3321W", "N 47.6062 W 122.3321", "47.6062° N, 122.3321° W", "122.3321 W 47.6062 N"])
def test_parse_hemisphere_letters(text):
    _close(parse_coordinates(text), 47.6062, -122.3321)


def test_parse_southern_and_eastern_hemispheres():
    _close(parse_coordinates("33.8688 S 151.2093 E"), -33.8688, 151.2093)


@pytest.mark.parametrize("text", ["47°36'22\"N 122°19'59\"W", "47° 36′ 22″ N, 122° 19′ 59″ W", "47°36'22.0\"N 122°19'59.0\"W"])
def test_parse_degrees_minutes_seconds(text):
    _close(parse_coordinates(text), 47 + 36 / 60 + 22 / 3600, -(122 + 19 / 60 + 59 / 3600), tol=1e-3)


def test_parse_degrees_and_decimal_minutes():
    _close(parse_coordinates("47°36.37'N 122°19.98'W"), 47.60617, -122.333, tol=1e-3)


def test_parse_osm_urls():
    _close(parse_coordinates("https://www.openstreetmap.org/#map=12/47.6062/-122.3321"), 47.6062, -122.3321)
    _close(parse_coordinates("https://www.openstreetmap.org/?mlat=47.6062&mlon=-122.3321#map=15/47.6/-122.3"), 47.6062, -122.3321)
    _close(parse_coordinates("https://www.openstreetmap.org/#map=5/-33.87/151.21&layers=N"), -33.87, 151.21)


def test_parse_google_maps_urls():
    _close(parse_coordinates("https://www.google.com/maps/@47.6062,-122.3321,12z"), 47.6062, -122.3321)
    _close(parse_coordinates("https://www.google.com/maps/place/Seattle,+WA/@47.6062,-122.3321,11z/data=!3m1"), 47.6062, -122.3321)


def test_parse_rejects_lat_91_and_garbage():
    for text in ["91, 10", "-91, 10", "10, 181", "10, -181", "91.0 N 10 E", "47°61'00\"N 10°E", "", "   ", "hello", "47.6062",
                 "1, 2, 3", "47.6062 N 122.3321 N", "47.6062 W 122.3321 E", "nan, 5", "1e3, 5", "https://example.com/", "12/47.6/-122.3",
                 "https://www.openstreetmap.org/#map=12/95/10"]:
        assert parse_coordinates(text) is None, text


def test_edge_values_are_accepted():
    _close(parse_coordinates("90, 180"), 90.0, 180.0)
    _close(parse_coordinates("-90, -180"), -90.0, -180.0)
    _close(parse_coordinates("0, 0"), 0.0, 0.0)


def test_non_string_input_is_none():
    assert parse_coordinates(None) is None  # type: ignore[arg-type]


def test_pathological_whitespace_does_not_freeze_the_parser():
    """Review finding: runs of whitespace made the pair regex backtrack for minutes (200 spaces never finished)."""
    import time

    start = time.perf_counter()
    assert parse_coordinates("47.6" + " " * 300 + "x") is None
    assert parse_coordinates("47.6" + " " * 300 + "-122.3") == pytest.approx((47.6, -122.3))
    assert time.perf_counter() - start < 1.0
