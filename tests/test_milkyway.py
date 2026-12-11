"""Tests for skyscape.astro.milkyway."""

from datetime import date, timedelta

from skyscape.astro import milkyway
from skyscape.astro.sun import sun_position
from skyscape.astro.timeutil import julian_day
from skyscape.geo import tz

SEATTLE = (47.6062, -122.3321)
LA = tz.get_tz("America/Los_Angeles")


def test_milky_way_core_summer_seattle():
    window = milkyway.milky_way_core_window(date(2026, 7, 1), *SEATTLE, LA)
    assert window is not None
    assert window.end > window.start
    assert 10.0 <= window.core_peak_elevation_deg < 14.0  # 90 - 47.6 - 28.9 = 13.5 at best


def test_milky_way_core_winter_seattle_is_none():
    assert milkyway.milky_way_core_window(date(2026, 12, 15), *SEATTLE, LA) is None


def test_milky_way_window_only_in_astronomical_night():
    for day in (date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 10)):
        window = milkyway.milky_way_core_window(day, *SEATTLE, LA)
        assert window is not None, day
        span = window.end - window.start
        for k in range(11):
            t = window.start + span * k / 10
            jd = julian_day(t)
            assert sun_position(jd, *SEATTLE, refraction=False).elevation_deg <= -17.95, (day, k)
            assert milkyway.core_elevation_deg(jd, *SEATTLE) >= 9.95, (day, k)
        # Just outside either end the conditions fail.
        for t in (window.start - timedelta(minutes=2), window.end + timedelta(minutes=2)):
            jd = julian_day(t)
            dark = sun_position(jd, *SEATTLE, refraction=False).elevation_deg <= -18.0
            high = milkyway.core_elevation_deg(jd, *SEATTLE) >= 10.0
            assert not (dark and high), (day, t)


def test_southern_hemisphere_gets_a_much_better_core():
    sydney = tz.get_tz("Australia/Sydney")
    window = milkyway.milky_way_core_window(date(2026, 6, 15), -33.8688, 151.2093, sydney)
    assert window is not None
    assert window.core_peak_elevation_deg > 70.0


def test_polar_summer_has_no_darkness_so_no_window():
    svalbard = tz.get_tz("Arctic/Longyearbyen")
    assert milkyway.milky_way_core_window(date(2026, 6, 21), 78.2232, 15.6267, svalbard) is None
