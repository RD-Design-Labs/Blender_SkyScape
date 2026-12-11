"""Tests for skyscape.geo.tz: bundled zone data and predictable DST resolution."""

import zoneinfo
from datetime import UTC, datetime

import pytest

from skyscape.geo import tz


def _utc(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def test_gap_resolves_forward():
    # 2026-03-08 02:30 does not exist in Los Angeles; it becomes 03:30 PDT = 10:30 UTC.
    la = tz.get_tz("America/Los_Angeles")
    assert tz.local_to_utc(datetime(2026, 3, 8, 2, 30), la) == _utc(2026, 3, 8, 10, 30)


def test_overlap_picks_first():
    # 2026-11-01 01:30 happens twice; first is PDT (UTC-7) = 08:30 UTC.
    la = tz.get_tz("America/Los_Angeles")
    assert tz.local_to_utc(datetime(2026, 11, 1, 1, 30), la) == _utc(2026, 11, 1, 8, 30)


def test_ordinary_time_unchanged_by_rule():
    la = tz.get_tz("America/Los_Angeles")
    assert tz.local_to_utc(datetime(2026, 7, 1, 12, 0), la) == _utc(2026, 7, 1, 19, 0)
    assert tz.local_to_utc(datetime(2026, 1, 1, 12, 0), la) == _utc(2026, 1, 1, 20, 0)


def test_half_hour_zone():
    kol = tz.get_tz("Asia/Kolkata")
    assert tz.local_to_utc(datetime(2026, 6, 1, 12, 0), kol) == _utc(2026, 6, 1, 6, 30)
    dt = datetime(2026, 6, 1, 12, 0, tzinfo=kol)
    assert tz.offset_label(dt) == "UTC+5:30 (IST)"


def test_offset_label_negative_whole_hour():
    la = tz.get_tz("America/Los_Angeles")
    assert tz.offset_label(datetime(2026, 1, 15, 12, 0, tzinfo=la)) == "UTC-8 (PST)"
    assert tz.offset_label(datetime(2026, 7, 15, 12, 0, tzinfo=la)) == "UTC-7 (PDT)"


def test_date_line_neighbours():
    akl = tz.get_tz("Pacific/Auckland")
    kir = tz.get_tz("Pacific/Kiritimati")
    # Auckland 2026-01-01 00:30 is NZDT (+13): 2025-12-31 11:30 UTC.
    assert tz.local_to_utc(datetime(2026, 1, 1, 0, 30), akl) == _utc(2025, 12, 31, 11, 30)
    # Kiritimati is +14 with no DST: 2026-01-01 00:30 is 2025-12-31 10:30 UTC.
    assert tz.local_to_utc(datetime(2026, 1, 1, 0, 30), kir) == _utc(2025, 12, 31, 10, 30)
    assert tz.offset_label(datetime(2026, 1, 1, tzinfo=kir)).startswith("UTC+14")


def test_unknown_zone_message():
    with pytest.raises(KeyError, match="Not/AZone"):
        tz.get_tz("Not/AZone")


def test_works_without_system_tzdata(monkeypatch):
    monkeypatch.setattr(zoneinfo, "TZPATH", ())
    zoneinfo.ZoneInfo.clear_cache()
    try:
        london = tz.get_tz("Europe/London")
        assert tz.local_to_utc(datetime(2026, 7, 1, 12, 0), london) == _utc(2026, 7, 1, 11, 0)
    finally:
        zoneinfo.ZoneInfo.clear_cache()
