"""Tests for ``skyscape/astro/solartime.py``.

Reference: PyEphem transit times (``scripts/make_astro_reference.py``), independent of the code under test.
"""

import json
import os
from datetime import UTC, date, datetime, timedelta

import pytest

from skyscape.astro.solartime import equation_of_time_minutes, solar_to_utc, utc_to_solar_hour
from skyscape.astro.timeutil import julian_day

with open(os.path.join(os.path.dirname(__file__), "data", "solar_events_reference.json"), encoding="utf-8") as _fh:
    ROWS = json.load(_fh)["rows"]


def _utc(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(tzinfo=UTC)


def test_equation_of_time_stays_in_its_known_range_all_year():
    values = [equation_of_time_minutes(julian_day(datetime(2026, 1, 1, 12, tzinfo=UTC) + timedelta(days=d))) for d in range(365)]
    assert min(values) > -15.0
    assert max(values) < 17.0
    # The real extremes this year are about -14.2 (mid February) and +16.4 (early November).
    assert min(values) < -14.0
    assert max(values) > 16.0


def test_equation_of_time_has_the_right_sign_at_known_dates():
    assert equation_of_time_minutes(julian_day(datetime(2026, 2, 11, 12, tzinfo=UTC))) < -13.5
    assert equation_of_time_minutes(julian_day(datetime(2026, 11, 3, 12, tzinfo=UTC))) > 16.0
    assert abs(equation_of_time_minutes(julian_day(datetime(2026, 4, 15, 12, tzinfo=UTC)))) < 0.5  # one of the four zero crossings


@pytest.mark.parametrize("row", ROWS, ids=lambda r: f"{r['place']} {r['date']}")
def test_apparent_solar_noon_is_the_independent_transit(row):
    solar_date = date.fromisoformat(row["date"])
    ours = solar_to_utc(solar_date, 12.0, row["lon_deg"])
    # Measured worst case over these rows is 2.0 s (mean +0.9 s). The standard mean-sun convention in the equation of
    # time and the physical transit PyEphem reports differ by up to 1.4 s, so a tighter limit would fail for no real fault.
    assert abs((ours - _utc(row["pyephem"]["solar_noon"])).total_seconds()) < 2.5


@pytest.mark.parametrize("lon", [-122.33, -78.47, 0.0, 15.63, 151.21, 174.76, 179.9, -179.9])
@pytest.mark.parametrize("hour", [0.0, 3.25, 12.0, 18.5, 23.99])
def test_solar_time_round_trips_to_a_second(lon, hour):
    utc = solar_to_utc(date(2026, 6, 21), hour, lon)
    assert utc.tzinfo is not None
    back = utc_to_solar_hour(utc, lon)
    assert abs((back - hour + 12.0) % 24.0 - 12.0) < 1.0 / 3600.0


def test_solar_time_at_a_zero_longitude_differs_from_utc_by_exactly_the_equation_of_time():
    dt = datetime(2026, 2, 11, 12, tzinfo=UTC)
    eot = equation_of_time_minutes(julian_day(dt))
    assert utc_to_solar_hour(dt, 0.0) == pytest.approx(12.0 + eot / 60.0, abs=1e-9)


def test_solar_to_utc_rejects_hours_outside_a_day():
    with pytest.raises(ValueError, match="solar_hour"):
        solar_to_utc(date(2026, 6, 21), 24.5, 0.0)
