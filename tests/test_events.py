"""Tests for ``skyscape/astro/events.py``.

References: PyEphem crossings (all events) and the US Naval Observatory API (sunrise, sunset, transit, civil
twilight), both written by ``scripts/make_astro_reference.py``. Neither is derived from the code under test.
"""

import json
import os
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from skyscape.astro.events import SolarEvents, solar_events
from skyscape.astro.sun import sun_position
from skyscape.astro.timeutil import julian_day

with open(os.path.join(os.path.dirname(__file__), "data", "solar_events_reference.json"), encoding="utf-8") as _fh:
    ROWS = json.load(_fh)["rows"]

# Event -> sun centre elevation in degrees at the moment it happens (spec S5.3: golden -4..+6, blue -8..-4).
ELEVATION = {
    "astro_dawn": -18.0, "nautical_dawn": -12.0, "civil_dawn": -6.0, "blue_hour_morning_start": -8.0,
    "golden_hour_morning_start": -4.0, "sunrise": -0.833, "golden_hour_morning_end": 6.0,
    "golden_hour_evening_start": 6.0, "sunset": -0.833, "golden_hour_evening_end": -4.0,
    "blue_hour_evening_end": -8.0, "civil_dusk": -6.0, "nautical_dusk": -12.0, "astro_dusk": -18.0,
}
# Measured worst case against PyEphem is under 40 s; USNO times are rounded to the minute.
TOL_SECONDS = 90.0


def _tz(row):
    return timezone(timedelta(hours=row["utc_offset_hours"]))


def _events(row) -> SolarEvents:
    return solar_events(date.fromisoformat(row["date"]), row["lat_deg"], row["lon_deg"], _tz(row))


def _label(row):
    return f"{row['place']} {row['date']}"


def _ref(iso):
    return None if iso is None else datetime.fromisoformat(iso).replace(tzinfo=UTC)


@pytest.mark.parametrize("row", ROWS, ids=_label)
def test_every_event_matches_the_independent_reference(row):
    ev = _events(row)
    for name, iso in row["pyephem"].items():
        expected, got = _ref(iso), getattr(ev, name)
        if expected is None:
            assert got is None, f"{name}: reference says it does not occur, got {got}"
        else:
            assert got is not None, f"{name}: reference has {expected}, got None"
            assert abs((got - expected).total_seconds()) < TOL_SECONDS, f"{name}: {got} vs {expected}"


@pytest.mark.parametrize("row", ROWS, ids=_label)
def test_sunrise_sunset_transit_and_civil_twilight_match_usno_within_90_seconds(row):
    ev = _events(row)
    for name, hhmm in row["usno"].items():
        got = getattr(ev, name)
        if hhmm is None:
            if name != "solar_noon":  # USNO omits the transit when the sun stays below the horizon
                assert got is None, f"{name}: USNO has no event, got {got}"
            continue
        assert got is not None, f"{name}: USNO has {hhmm}, got None"
        h, m = map(int, hhmm.split(":"))
        local = got.astimezone(_tz(row))
        diff = (local.hour * 3600 + local.minute * 60 + local.second) - (h * 3600 + m * 60)
        assert abs((diff + 43200) % 86400 - 43200) < TOL_SECONDS, f"{name}: {local:%H:%M:%S} vs USNO {hhmm}"


@pytest.mark.parametrize("row", ROWS, ids=_label)
def test_sun_is_at_the_stated_elevation_at_each_event(row):
    ev = _events(row)
    for name, elevation in ELEVATION.items():
        when = getattr(ev, name)
        if when is None:
            continue
        s = sun_position(julian_day(when), row["lat_deg"], row["lon_deg"], refraction=False)
        assert s.elevation_deg == pytest.approx(elevation, abs=0.05), name


def test_polar_day_longyearbyen_in_june():
    ev = solar_events(date(2026, 6, 21), 78.2232, 15.6267, timezone(timedelta(hours=2)))
    assert ev.status == "polar_day"
    assert ev.sunrise is None
    assert ev.sunset is None
    assert ev.day_length_hours is None
    assert ev.solar_noon is not None  # the sun still transits
    assert ev.golden_hour_morning_end is None  # it never gets low enough for golden hour either


def test_polar_night_longyearbyen_in_december():
    ev = solar_events(date(2026, 12, 21), 78.2232, 15.6267, timezone(timedelta(hours=1)))
    assert ev.status == "polar_night"
    assert ev.sunrise is None
    assert ev.sunset is None
    assert ev.day_length_hours is None
    assert ev.civil_dawn is None  # not even civil twilight reaches that far
    assert ev.nautical_dawn is not None  # but nautical twilight does, the reference shows it


def test_reykjavik_midsummer_has_a_sunset_but_no_twilight_events():
    ev = solar_events(date(2026, 6, 21), 64.1466, -21.9426, UTC)
    assert ev.status == "normal"
    assert ev.sunrise is not None
    assert ev.sunset is not None
    assert ev.civil_dawn is None
    assert ev.nautical_dawn is None
    assert ev.astro_dawn is None
    assert ev.astro_dusk is None


def test_day_length_matches_usno_for_seattle_midsummer():
    ev = solar_events(date(2026, 6, 21), 47.6062, -122.3321, timezone(timedelta(hours=-7)))
    assert ev.status == "normal"
    assert ev.day_length_hours == pytest.approx((21 * 60 + 11 - (5 * 60 + 12)) / 60.0, abs=0.03)


def test_a_normal_day_is_in_chronological_order():
    ev = solar_events(date(2026, 3, 20), 47.6062, -122.3321, timezone(timedelta(hours=-7)))
    order = [
        ev.solar_midnight, ev.astro_dawn, ev.nautical_dawn, ev.blue_hour_morning_start, ev.civil_dawn,
        ev.golden_hour_morning_start, ev.sunrise, ev.golden_hour_morning_end, ev.solar_noon,
        ev.golden_hour_evening_start, ev.sunset, ev.golden_hour_evening_end, ev.civil_dusk,
        ev.blue_hour_evening_end, ev.nautical_dusk, ev.astro_dusk,
    ]
    assert all(t is not None for t in order)
    assert order == sorted(order)


def test_events_are_returned_in_the_requested_timezone():
    tz = timezone(timedelta(hours=-7))
    ev = solar_events(date(2026, 6, 21), 47.6062, -122.3321, tz)
    assert ev.sunrise.tzinfo is tz
    assert ev.solar_noon.utcoffset() == timedelta(hours=-7)


def test_solar_midnight_is_about_twelve_hours_before_solar_noon():
    ev = solar_events(date(2026, 9, 5), -33.8688, 151.2093, timezone(timedelta(hours=10)))
    gap = (ev.solar_noon - ev.solar_midnight).total_seconds() / 3600.0
    assert gap == pytest.approx(12.0, abs=0.02)


def test_sun_nearly_overhead_at_the_equator_still_gives_events():
    ev = solar_events(date(2026, 3, 20), -0.1807, -78.4678, timezone(timedelta(hours=-5)))
    assert ev.status == "normal"
    assert ev.sunrise is not None
    assert ev.sunset is not None
    assert ev.day_length_hours == pytest.approx(12.1, abs=0.1)


def test_naive_zone_free_datetimes_are_never_returned():
    ev = solar_events(date(2026, 6, 21), 47.6062, -122.3321, UTC)
    assert all(
        v is None or (isinstance(v, datetime) and v.tzinfo is not None)
        for v in (ev.sunrise, ev.sunset, ev.solar_noon, ev.solar_midnight, ev.civil_dawn)
    )
