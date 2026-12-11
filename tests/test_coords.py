"""Tests for ``skyscape/astro/coords.py``."""

import math

import pytest

from skyscape.astro.coords import equatorial_to_horizontal, horizontal_to_direction
from skyscape.astro.timeutil import local_sidereal_deg

JD = 2461000.5
LON = -122.33
LAT = 47.61


def test_object_on_the_meridian_at_the_latitude_is_at_the_zenith():
    ra = local_sidereal_deg(JD, LON)  # hour angle zero
    _az, el = equatorial_to_horizontal(ra, LAT, JD, LAT, LON)
    assert el == pytest.approx(90.0, abs=1e-6)


def test_object_on_the_meridian_south_of_zenith_is_due_south():
    ra = local_sidereal_deg(JD, LON)
    az, el = equatorial_to_horizontal(ra, 10.0, JD, LAT, LON)
    assert az == pytest.approx(180.0, abs=1e-6)
    assert el == pytest.approx(90.0 - (LAT - 10.0), abs=1e-6)


def test_object_east_of_the_meridian_has_azimuth_in_the_eastern_half():
    ra = local_sidereal_deg(JD, LON) + 30.0  # RA ahead of LST => hour angle negative => rising in the east
    az, _el = equatorial_to_horizontal(ra % 360.0, 10.0, JD, LAT, LON)
    assert 90.0 < az < 180.0


def test_celestial_pole_sits_at_the_latitude():
    az, el = equatorial_to_horizontal(0.0, 90.0, JD, LAT, LON)
    assert el == pytest.approx(LAT, abs=1e-6)
    assert az % 360.0 == pytest.approx(0.0, abs=1e-6) or az == pytest.approx(360.0, abs=1e-6)


def test_azimuth_is_always_in_zero_to_360():
    for ra in range(0, 360, 17):
        az, _el = equatorial_to_horizontal(float(ra), -20.0, JD, LAT, LON)
        assert 0.0 <= az < 360.0


@pytest.mark.parametrize(
    ("az", "el", "expected"),
    [(0.0, 0.0, (0.0, 1.0, 0.0)), (90.0, 0.0, (1.0, 0.0, 0.0)), (180.0, 0.0, (0.0, -1.0, 0.0)), (0.0, 90.0, (0.0, 0.0, 1.0))],
)
def test_direction_axes(az, el, expected):
    assert horizontal_to_direction(az, el) == pytest.approx(expected, abs=1e-9)


def test_north_offset_rotates_clockwise_seen_from_above():
    # True north has been rotated 90 deg clockwise from +Y, so it points along +X.
    assert horizontal_to_direction(0.0, 0.0, north_offset_deg=90.0) == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)


def test_direction_is_a_unit_vector():
    x, y, z = horizontal_to_direction(123.4, 56.7, north_offset_deg=33.0)
    assert math.sqrt(x * x + y * y + z * z) == pytest.approx(1.0, abs=1e-12)
