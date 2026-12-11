"""Tests for ``skyscape/astro/timeutil.py``."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from skyscape.astro.timeutil import delta_t_seconds, gmst_deg, julian_day, local_sidereal_deg


def test_julian_day_j2000():
    assert julian_day(datetime(2000, 1, 1, 12, tzinfo=UTC)) == 2451545.0


def test_julian_day_converts_other_zones_to_utc():
    seattle = timezone(timedelta(hours=-8))
    assert julian_day(datetime(2000, 1, 1, 4, tzinfo=seattle)) == 2451545.0


def test_julian_day_rejects_naive():
    with pytest.raises(ValueError, match="aware"):
        julian_day(datetime(2000, 1, 1, 12))


def test_gmst_at_j2000_is_the_published_constant():
    assert gmst_deg(2451545.0) == pytest.approx(280.46061837, abs=1e-6)


def test_gmst_advances_one_sidereal_day_in_a_day():
    # A solar day is 3m56s shorter than a sidereal one: GMST gains 0.98564736629 deg per day.
    gain = (gmst_deg(2451546.0) - gmst_deg(2451545.0)) % 360.0
    assert gain == pytest.approx(0.98564736629, abs=1e-6)


def test_local_sidereal_adds_east_longitude():
    assert local_sidereal_deg(2451545.0, 15.0) == pytest.approx(280.46061837 + 15.0, abs=1e-6)
    assert local_sidereal_deg(2451545.0, -122.33) == pytest.approx((280.46061837 - 122.33) % 360.0, abs=1e-6)


def test_delta_t_2026_is_about_69_seconds():
    assert delta_t_seconds(2026.0) == pytest.approx(69.0, abs=2.0)


@pytest.mark.parametrize(("year", "expected", "tol"), [(1900.0, -2.8, 0.5), (1970.0, 40.2, 0.5), (2000.0, 63.8, 0.3)])
def test_delta_t_matches_observed_anchors(year, expected, tol):
    assert delta_t_seconds(year) == pytest.approx(expected, abs=tol)


@pytest.mark.parametrize("boundary", [1920.0, 1941.0, 1961.0, 1986.0, 2005.0, 2020.0])
def test_delta_t_is_continuous_across_formula_boundaries(boundary):
    # Catches a mistyped coefficient in any one piece: real boundary gaps are under 0.05 s.
    assert abs(delta_t_seconds(boundary - 1e-6) - delta_t_seconds(boundary + 1e-6)) < 0.1


def test_delta_t_is_held_constant_outside_the_supported_1900_to_2150_range():
    assert delta_t_seconds(1800.0) == delta_t_seconds(1900.0)
    assert delta_t_seconds(2300.0) == delta_t_seconds(2150.0)
    assert delta_t_seconds(1899.999999) == pytest.approx(delta_t_seconds(1900.0), abs=1e-3)
