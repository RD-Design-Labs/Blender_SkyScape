"""Apparent solar time and the equation of time.

Apparent (sundial) solar time at a longitude is mean solar time plus the equation of time. Solar noon
is the instant it reads 12:00, which is exactly the sun's transit. Units: hours, minutes, degrees.
"""

import math
from datetime import UTC, date, datetime, timedelta

from .sun import sun_position
from .timeutil import delta_t_seconds, julian_day

_J2000_JD = 2451545.0


def equation_of_time_minutes(jd_ut: float) -> float:
    """Apparent minus mean solar time, in minutes (Meeus ch. 28). Positive when the sundial runs fast."""
    t = (jd_ut + delta_t_seconds(2000.0 + (jd_ut - _J2000_JD) / 365.25) / 86400.0 - _J2000_JD) / 36525.0
    mean_longitude = 280.46646 + 36000.76983 * t + 0.0003032 * t**2
    omega = math.radians(125.04 - 1934.136 * t)
    obliquity = math.radians(23.439291 - 0.0130042 * t + 0.00256 * math.cos(omega))
    nutation_in_ra = -0.00478 * math.sin(omega) * math.cos(obliquity)
    apparent_ra = sun_position(jd_ut, 0.0, 0.0, refraction=False).right_ascension_deg
    e = mean_longitude - 0.0057183 - apparent_ra + nutation_in_ra
    return ((e + 180.0) % 360.0 - 180.0) * 4.0


def utc_to_solar_hour(dt: datetime, lon_deg: float) -> float:
    """Apparent solar time at an east-positive longitude, as hours in [0, 24)."""
    utc = dt.astimezone(UTC)
    ut_hours = utc.hour + utc.minute / 60.0 + (utc.second + utc.microsecond / 1e6) / 3600.0
    return (ut_hours + lon_deg / 15.0 + equation_of_time_minutes(julian_day(dt)) / 60.0) % 24.0


def solar_to_utc(day: date, solar_hour: float, lon_deg: float) -> datetime:
    """The UTC instant when apparent solar time at ``lon_deg`` reads ``solar_hour`` on solar date ``day``.

    ``day`` is the date on the sundial at that longitude, not the UTC date; the result can fall on a
    neighbouring UTC date. ``solar_hour`` must lie in [0, 24).
    """
    if not 0.0 <= solar_hour < 24.0:
        raise ValueError(f"solar_hour must be in [0, 24), got {solar_hour}")
    base = datetime(day.year, day.month, day.day, tzinfo=UTC)
    when = base + timedelta(hours=solar_hour - lon_deg / 15.0)
    for _ in range(4):  # the equation of time barely moves over the correction, so this converges at once
        eot = equation_of_time_minutes(julian_day(when))
        when = base + timedelta(hours=solar_hour - lon_deg / 15.0 - eot / 60.0)
    return when
