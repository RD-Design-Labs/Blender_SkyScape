"""Tests for skyscape.sky.night_math: pure helpers for the night sky layer."""

from itertools import pairwise

import pytest

from skyscape.sky.night_math import bv_to_rgb, night_factor, star_peak, star_sigma_px, sun_elevation_deg


def test_night_factor_is_zero_at_plus_10_and_one_at_minus_18():
    assert night_factor(10.0) == 0.0
    assert night_factor(45.0) == 0.0
    assert night_factor(-18.0) == 1.0
    assert night_factor(-60.0) == 1.0


def test_night_factor_rises_monotonically_through_twilight():
    values = [night_factor(e) for e in range(10, -19, -1)]
    assert all(b >= a for a, b in pairwise(values))
    assert 0.0 < night_factor(-4.0) < 1.0


def test_brighter_stars_are_brighter_and_wider():
    assert star_peak(0.0) > star_peak(3.0) > star_peak(6.0) > 0.0
    assert star_sigma_px(-1.0) > star_sigma_px(2.0) > star_sigma_px(6.0) == pytest.approx(0.7)


def test_hot_stars_are_bluer_than_cool_stars():
    rb, _, bb = bv_to_rgb(-0.2)  # Spica-like
    rr, _, br = bv_to_rgb(1.6)  # Betelgeuse-like
    assert bb / rb > 1.0 > br / rr


def test_sun_elevation_from_z():
    assert sun_elevation_deg(1.0) == pytest.approx(90.0)
    assert sun_elevation_deg(0.5) == pytest.approx(30.0)
    assert sun_elevation_deg(-1.5) == pytest.approx(-90.0)
