"""Tests for skyscape.astro.stars: sky rotation against PyEphem star places (tests/data/star_reference.json)."""

import json
import math
import os

import pytest

from skyscape.astro import stars

with open(os.path.join(os.path.dirname(__file__), "data", "star_reference.json"), encoding="utf-8") as _f:
    ROWS = json.load(_f)["rows"]


def _apply(m, v):
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))


def _unit(ra_deg, dec_deg):
    ra, dec = math.radians(ra_deg), math.radians(dec_deg)
    return (math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec))


def _det(m):
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def test_rotation_matrix_is_orthonormal():
    for jd, lat, lon, off in [(2461045.6, 47.6, -122.3, 0.0), (2451545.0, -33.9, 151.2, 37.0), (2470000.5, 89.0, 0.0, -120.0)]:
        m = stars.sky_rotation_matrix(jd, lat, lon, off)
        assert _det(m) == pytest.approx(1.0, abs=1e-9)
        for i in range(3):
            for j in range(3):
                dot = sum(m[i][k] * m[j][k] for k in range(3))
                assert dot == pytest.approx(1.0 if i == j else 0.0, abs=1e-9)


def test_stars_land_where_the_reference_puts_them():
    for row in ROWS:
        m = stars.sky_rotation_matrix(row["jd_ut"], row["lat_deg"], row["lon_deg"])
        east, north, up = _apply(m, _unit(row["ra2000_deg"], row["dec2000_deg"]))
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, up))))
        assert elevation == pytest.approx(row["elevation_deg"], abs=0.02), (row["star"], row["utc"])
        if abs(elevation) < 85:
            azimuth = math.degrees(math.atan2(east, north)) % 360.0
            diff = abs((azimuth - row["azimuth_deg"] + 180.0) % 360.0 - 180.0)
            assert diff * math.cos(math.radians(elevation)) < 0.02, (row["star"], row["utc"], diff)


def test_polaris_stays_put_in_the_north():
    polaris = _unit(37.95456, 89.26411)
    for hour in range(24):
        jd = 2461045.5 + hour / 24.0
        _, north, up = _apply(stars.sky_rotation_matrix(jd, 47.6, -122.3), polaris)
        elevation = math.degrees(math.asin(up))
        assert abs(elevation - 47.6) < 1.0, (hour, elevation)
        assert north > 0.5


def test_north_offset_rotates_clockwise_from_above():
    # With true north rotated 90 degrees clockwise from +Y, true north points along +X.
    jd = 2461045.6
    polaris = _unit(37.95456, 89.26411)
    x, y, _ = _apply(stars.sky_rotation_matrix(jd, 47.6, -122.3, 90.0), polaris)
    assert x > 0.5 and abs(y) < 0.1
    x0, y0, _ = _apply(stars.sky_rotation_matrix(jd, 47.6, -122.3, 0.0), polaris)
    assert y0 > 0.5 and abs(x0) < 0.1
