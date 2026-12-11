"""Tests for ``skyscape/astro/sun.py``.

Reference rows come from PyEphem (``scripts/make_astro_reference.py``), an independent implementation,
never from the code under test.
"""

import json
import math
import os
from datetime import UTC, datetime
from itertools import pairwise

import pytest

from skyscape.astro.sun import refraction_deg, sun_position
from skyscape.astro.timeutil import julian_day

_DATA = os.path.join(os.path.dirname(__file__), "data", "sun_reference.json")
with open(_DATA, encoding="utf-8") as _fh:
    ROWS = json.load(_fh)["rows"]

# Meeus's low-accuracy sun is good to about 0.01 degrees (it omits planetary perturbations). Measured worst case
# against PyEphem over these rows: elevation 0.0069, declination 0.0025, right ascension 0.0075, azimuth 0.0106
# (below 60 degrees elevation), distance 8e-5 AU. The ceiling sits just above, so a dropped aberration term,
# equation of equinoxes or equation-of-centre term turns the test red. The two nutation terms (at most 0.0048
# and 0.0026 degrees) are below the algorithm's own noise and cannot be pinned individually by this data.
TOL_DEG = 0.013
# Azimuth is ill-conditioned near the zenith (position error is amplified by 1/cos(elevation)), so only
# compare it where the amplification is at most 2x.
AZ_MAX_ELEVATION = 60.0
TOL_DISTANCE_AU = 2e-4


def _label(row):
    return f"{row['place']} {row['utc']}"


@pytest.mark.parametrize("row", ROWS, ids=_label)
def test_matches_independent_reference(row):
    s = sun_position(row["jd_ut"], row["lat_deg"], row["lon_deg"], refraction=False)
    assert s.elevation_deg == pytest.approx(row["elevation_deg"], abs=TOL_DEG)
    assert s.declination_deg == pytest.approx(row["declination_deg"], abs=TOL_DEG)
    ra_error = abs((s.right_ascension_deg - row["right_ascension_deg"] + 180.0) % 360.0 - 180.0)
    assert ra_error < TOL_DEG
    if abs(row["elevation_deg"]) < AZ_MAX_ELEVATION:
        az_error = abs((s.azimuth_deg - row["azimuth_deg"] + 180.0) % 360.0 - 180.0)
        assert az_error < TOL_DEG
    assert s.distance_au == pytest.approx(row["distance_au"], abs=TOL_DISTANCE_AU)


def test_declination_at_the_june_solstice():
    jd = julian_day(datetime(2026, 6, 21, 8, 24, tzinfo=UTC))
    assert sun_position(jd, 47.6, -122.3, refraction=False).declination_deg == pytest.approx(23.44, abs=0.02)


def test_declination_at_the_december_solstice():
    jd = julian_day(datetime(2026, 12, 21, 20, 50, tzinfo=UTC))
    assert sun_position(jd, 47.6, -122.3, refraction=False).declination_deg == pytest.approx(-23.44, abs=0.02)


def test_parallax_lowers_the_elevation_by_the_solar_parallax():
    # At the north pole the geometric elevation of any body equals its declination, at every hour,
    # so the only shift from declination is the topocentric parallax: 8.794 arcsec / R * cos(dec).
    for row in ROWS[:12]:
        s = sun_position(row["jd_ut"], 90.0, 0.0, refraction=False)
        parallax = 8.794 / 3600.0 / s.distance_au * math.cos(math.radians(s.declination_deg))
        assert s.elevation_deg == pytest.approx(s.declination_deg - parallax, abs=1e-6)


def test_azimuth_is_in_zero_to_360():
    for row in ROWS:
        assert 0.0 <= sun_position(row["jd_ut"], row["lat_deg"], row["lon_deg"]).azimuth_deg < 360.0


def test_refraction_at_the_horizon_is_about_half_a_degree():
    # For a TRUE (geometric) altitude of 0 the apparent altitude is about 0.48 degrees.
    assert refraction_deg(0.0) == pytest.approx(0.483, abs=0.01)


@pytest.mark.parametrize(("true_el", "expected"), [(10.0, 0.090), (45.0, 0.0166), (90.0, 0.0)])
def test_refraction_known_values(true_el, expected):
    assert refraction_deg(true_el) == pytest.approx(expected, abs=0.002)


def test_refraction_fades_to_zero_deep_below_the_horizon():
    assert refraction_deg(-5.0) == 0.0
    assert refraction_deg(-60.0) == 0.0


def test_refraction_is_continuous_and_never_increases_with_height():
    values = [refraction_deg(h / 10.0) for h in range(-80, 901)]
    assert all(abs(a - b) < 0.02 for a, b in pairwise(values))
    above_horizon = [refraction_deg(h / 10.0) for h in range(-10, 901)]
    assert all(a >= b - 1e-9 for a, b in pairwise(above_horizon))


def test_refraction_flag_adds_exactly_the_refraction_term():
    row = ROWS[10]
    plain = sun_position(row["jd_ut"], row["lat_deg"], row["lon_deg"], refraction=False)
    refracted = sun_position(row["jd_ut"], row["lat_deg"], row["lon_deg"], refraction=True)
    assert refracted.elevation_deg - plain.elevation_deg == pytest.approx(refraction_deg(plain.elevation_deg), abs=1e-9)
    assert refracted.azimuth_deg == plain.azimuth_deg
