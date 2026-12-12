"""Equinoxes and solstices (spec S5.3 yearly events). Pure Python, no bpy.

A season starts when the sun's apparent right ascension reaches 0, 90, 180 or 270 degrees (its ecliptic longitude
differs from that by under 0.01 degree). Times are UTC instants found by bisection; accuracy is that of the sun model (about 0.01 degree, up to 14 minutes).
"""

from datetime import UTC, datetime, timedelta
from typing import Literal

from .sun import sun_position
from .timeutil import julian_day

Season = Literal["march_equinox", "june_solstice", "september_equinox", "december_solstice"]
SEASONS: tuple[Season, ...] = ("march_equinox", "june_solstice", "september_equinox", "december_solstice")
_TARGET_RA_DEG: dict[str, float] = {"march_equinox": 0.0, "june_solstice": 90.0, "september_equinox": 180.0, "december_solstice": 270.0}
_UNIX_EPOCH_JD = 2440587.5
_UNIX_EPOCH_DT = datetime(1970, 1, 1, tzinfo=UTC)  # not fromtimestamp: it rejects negative values on Windows


def _offset_deg(jd: float, target_deg: float) -> float:
    """Signed angle, -180 to 180, of the sun's right ascension ahead of ``target_deg``."""
    ra = sun_position(jd, 0.0, 0.0, refraction=False).right_ascension_deg
    return (ra - target_deg + 180.0) % 360.0 - 180.0


def next_season(after: datetime, season: Season) -> datetime:
    """UTC instant of the next ``season`` strictly after the aware datetime ``after``."""
    if season not in _TARGET_RA_DEG:
        raise ValueError(f"unknown season {season!r}")
    target = _TARGET_RA_DEG[season]
    start = julian_day(after)
    # The sun moves about 1 degree a day; scan in 2-day steps for the sign change from negative to positive.
    lo = start + 1e-5
    for _ in range(190):
        hi = lo + 2.0
        if _offset_deg(lo, target) < 0.0 <= _offset_deg(hi, target):
            for _ in range(45):
                mid = 0.5 * (lo + hi)
                if _offset_deg(mid, target) < 0.0:
                    lo = mid
                else:
                    hi = mid
            return _UNIX_EPOCH_DT + timedelta(seconds=(0.5 * (lo + hi) - _UNIX_EPOCH_JD) * 86400.0)
        lo = hi
    raise ArithmeticError("no season found within a year")  # unreachable: the sun returns every 365.25 days


def season_after(after: datetime) -> tuple[Season, datetime]:
    """The nearest upcoming season start after ``after`` and its name."""
    found = [(next_season(after, s), s) for s in SEASONS]
    when, name = min(found)
    return name, when
