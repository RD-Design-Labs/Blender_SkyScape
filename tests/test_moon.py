"""Tests for skyscape.astro.moon against independent PyEphem reference data (tests/data/moon_reference.json)."""

import json
import math
import os
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from skyscape.astro import moon
from skyscape.astro.moon import MoonPosition

with open(os.path.join(os.path.dirname(__file__), "data", "moon_reference.json"), encoding="utf-8") as _f:
    REF = json.load(_f)
ROWS = REF["rows"]
FULL = REF["phases_2026"]["full"]
NEW = REF["phases_2026"]["new"]
EVENTS = REF["events"]


def _dt(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(tzinfo=UTC)


def _angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _pos(row, **kw):
    return moon.moon_position(row["jd_ut"], row["lat_deg"], row["lon_deg"], refraction=False, **kw)


def test_position_matches_reference():
    worst_az = worst_el = 0.0
    for row in ROWS:
        p = _pos(row)
        if row["elevation_deg"] > -85 and row["elevation_deg"] < 85:  # azimuth is ill-defined at the poles of the sky
            worst_az = max(worst_az, _angle_diff(p.azimuth_deg, row["azimuth_deg"]) * math.cos(math.radians(row["elevation_deg"])))
        worst_el = max(worst_el, abs(p.elevation_deg - row["elevation_deg"]))
    assert worst_el < 0.01, worst_el  # measured worst 0.0017
    assert worst_az < 0.01, worst_az  # measured worst 0.0020


def test_distance_and_size_match_reference():
    for row in ROWS:
        p = _pos(row)
        assert p.distance_km == pytest.approx(row["distance_km"], abs=60.0)
        # PyEphem reports the topocentric size, up to 1.7 percent larger than the geocentric one.
        assert p.angular_diameter_deg == pytest.approx(row["angular_diameter_deg"], rel=0.002)


def test_illuminated_fraction_matches_reference():
    for row in ROWS:
        assert _pos(row).illuminated_fraction == pytest.approx(row["illuminated_fraction"], abs=0.005)


def test_bright_limb_matches_reference():
    for row in ROWS:
        assert _angle_diff(_pos(row).bright_limb_angle_deg, row["bright_limb_angle_deg"]) < 0.5


def test_age_matches_reference():
    for row in ROWS[::6]:
        last_new = datetime.fromisoformat(row["last_new_moon_utc"]).replace(tzinfo=UTC)
        when = _dt(row["utc"])
        expected_days = (when - last_new).total_seconds() / 86400.0
        assert _pos(row).age_days == pytest.approx(expected_days, abs=0.002)  # about 3 minutes


def test_known_full_moons_2026():
    t = datetime(2025, 12, 31, tzinfo=UTC)
    for ref in FULL:
        t = moon.next_phase(t, "full")
        assert abs((t - _dt(ref["utc"])).total_seconds()) < 120, (t, ref["utc"])


def test_known_new_moons_2026():
    t = datetime(2025, 12, 31, tzinfo=UTC)
    for ref in NEW:
        t = moon.next_phase(t, "new")
        assert abs((t - _dt(ref["utc"])).total_seconds()) < 120, (t, ref["utc"])


def test_next_phase_is_strictly_after():
    full = moon.next_phase(_dt(FULL[0]["utc"]) - timedelta(days=3), "full")
    assert moon.next_phase(full, "full") > full + timedelta(days=28)
    assert abs((moon.next_phase(full - timedelta(seconds=30), "full") - full).total_seconds()) < 1.0
    with pytest.raises(ValueError):
        moon.next_phase(full, "gibbous")  # type: ignore[arg-type]


def test_phase_fraction_extremes():
    for ref in NEW:
        jd = moon.julian_day(_dt(ref["utc"]))
        assert moon.moon_position(jd, 47.6, -122.3).illuminated_fraction < 0.01
    for ref in FULL:
        jd = moon.julian_day(_dt(ref["utc"]))
        p = moon.moon_position(jd, 47.6, -122.3)
        assert p.illuminated_fraction > 0.99
        assert p.phase_angle_deg < 10.0


def test_age_is_zero_at_new_and_half_a_month_at_full():
    new = _dt(NEW[3]["utc"])
    assert moon.moon_position(moon.julian_day(new + timedelta(minutes=5)), 0.0, 0.0).age_days < 0.01
    full = _dt(FULL[3]["utc"])
    assert 14.0 < moon.moon_position(moon.julian_day(full), 0.0, 0.0).age_days < 15.5


def test_waxing_moon_bright_limb_faces_west():
    # Waxing: the sun is west (lower right ascension) of the moon, so the bright limb is toward position angle ~270.
    first_quarter = _dt(NEW[3]["utc"]) + timedelta(days=7.4)
    angle = moon.moon_position(moon.julian_day(first_quarter), 0.0, 0.0).bright_limb_angle_deg
    assert 230.0 < angle < 310.0


def test_supermoon_flag():
    flags = {ref["utc"]: moon.is_supermoon(_dt(ref["utc"])) for ref in FULL}
    expected = {ref["utc"]: ref["distance_km"] < 360000.0 for ref in FULL}
    assert flags == expected
    assert any(flags.values()) and not all(flags.values())  # the data really contains both cases


def _zone(hours: int) -> timezone:
    return timezone(timedelta(hours=hours))


@pytest.mark.parametrize("ev", EVENTS, ids=lambda e: f"{e['place']}-{e['date']}")
def test_events_match_reference(ev):
    tz = _zone(ev["utc_offset_hours"])
    got = moon.moon_events(date.fromisoformat(ev["date"]), ev["lat_deg"], ev["lon_deg"], tz)
    for name in ("moonrise", "moonset", "transit"):
        expected = ev[name]
        actual = getattr(got, name)
        if expected is None:
            assert actual is None, (name, actual)
        else:
            assert actual is not None, name
            assert abs((actual - _dt(expected)).total_seconds()) < 150.0, (name, actual, expected)


def test_event_may_not_exist_at_high_latitude():
    missing = [e for e in EVENTS if e["place"] == "Longyearbyen" and e["moonrise"] is None]
    assert missing, "reference has no moonrise-free day at 78N"
    ev = missing[0]
    got = moon.moon_events(date.fromisoformat(ev["date"]), ev["lat_deg"], ev["lon_deg"], _zone(ev["utc_offset_hours"]))
    assert got.moonrise is None


def test_illuminance_full_moon_range():
    full = MoonPosition(0.0, 60.0, 1.0, 0.0, 14.8, 384400.0, 0.52, 0.0)
    assert 0.1 < moon.moon_illuminance_lux(full) < 0.3
    row = max(ROWS, key=lambda r: r["illuminated_fraction"] * (r["elevation_deg"] > 30))
    real = moon.moon_position(row["jd_ut"], row["lat_deg"], row["lon_deg"])
    assert real.elevation_deg > 30 and real.illuminated_fraction > 0.9
    assert 0.03 < moon.moon_illuminance_lux(real) < 0.35  # phase angle ~25 deg and only 30 deg high


def test_illuminance_scales_with_phase_distance_and_height():
    base = MoonPosition(0.0, 60.0, 1.0, 0.0, 14.8, 384400.0, 0.52, 0.0)
    quarter = MoonPosition(0.0, 60.0, 0.5, 90.0, 7.4, 384400.0, 0.52, 270.0)
    near = MoonPosition(0.0, 60.0, 1.0, 0.0, 14.8, 356500.0, 0.56, 0.0)
    low = MoonPosition(0.0, 10.0, 1.0, 0.0, 14.8, 384400.0, 0.52, 0.0)
    below = MoonPosition(0.0, -5.0, 1.0, 0.0, 14.8, 384400.0, 0.52, 0.0)
    e = moon.moon_illuminance_lux
    assert e(quarter) < 0.2 * e(base)  # a quarter moon is about a tenth of full
    assert e(near) > 1.1 * e(base)
    assert e(low) < 0.5 * e(base)
    assert e(below) == 0.0
