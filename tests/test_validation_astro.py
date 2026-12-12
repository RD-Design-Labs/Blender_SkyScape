"""Task 21: the astronomy against FRESH references (places and dates no earlier test used).

Positions from PyEphem, event times from the US Naval Observatory API: ``scripts/make_validation_reference.py``,
never from the code under test. Tolerances are the ones the module's own tests use.
"""

import json
import math
import os
from datetime import date, timedelta, timezone

import pytest

from skyscape.astro.events import solar_events
from skyscape.astro.moon import moon_position
from skyscape.astro.sun import sun_position

with open(os.path.join(os.path.dirname(__file__), "data", "validation_reference.json"), encoding="utf-8") as _fh:
    _DATA = json.load(_fh)
ROWS, EVENTS = _DATA["rows"], _DATA["events"]


def _angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


@pytest.mark.parametrize("row", ROWS, ids=lambda r: f"{r['place']} {r['utc']}")
def test_sun_and_moon_positions_match_fresh_reference(row):
    s = sun_position(row["jd_ut"], row["lat_deg"], row["lon_deg"], refraction=False)
    assert s.elevation_deg == pytest.approx(row["sun_elevation_deg"], abs=0.013)
    if abs(row["sun_elevation_deg"]) < 60.0:
        assert _angle_diff(s.azimuth_deg, row["sun_azimuth_deg"]) < 0.013
    m = moon_position(row["jd_ut"], row["lat_deg"], row["lon_deg"], refraction=False)
    assert m.elevation_deg == pytest.approx(row["moon_elevation_deg"], abs=0.01)
    if abs(row["moon_elevation_deg"]) < 85.0:
        assert _angle_diff(m.azimuth_deg, row["moon_azimuth_deg"]) * math.cos(math.radians(row["moon_elevation_deg"])) < 0.01
    assert m.illuminated_fraction == pytest.approx(row["moon_illuminated_fraction"], abs=0.005)


@pytest.mark.parametrize("row", EVENTS, ids=lambda r: f"{r['place']} {r['date']}")
def test_solar_events_match_fresh_usno_within_90_seconds(row):
    tz = timezone(timedelta(hours=row["utc_offset_hours"]))
    ev = solar_events(date.fromisoformat(row["date"]), row["lat_deg"], row["lon_deg"], tz)
    checked = 0
    for name, hhmm in row["usno"].items():
        if hhmm is None:
            continue
        got = getattr(ev, name)
        assert got is not None, name
        h, m = map(int, hhmm.split(":"))
        diff = (got.hour * 3600 + got.minute * 60 + got.second) - (h * 3600 + m * 60)
        assert abs((diff + 43200) % 86400 - 43200) < 90, f"{name}: {got:%H:%M:%S} vs USNO {hhmm}"
        checked += 1
    assert checked >= 4
