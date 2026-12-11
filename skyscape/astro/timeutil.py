"""Time scales and sidereal time.

Units: Julian days (days), degrees, seconds. Formulas follow Meeus, *Astronomical Algorithms*
(2nd ed.) ch. 7 and 12, and Espenak and Meeus for delta T.
"""

from datetime import UTC, datetime

_UNIX_EPOCH_JD = 2440587.5
_J2000_JD = 2451545.0


def julian_day(dt: datetime) -> float:
    """Julian day (UT) of an aware datetime in any zone. Raises ``ValueError`` for a naive one."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("julian_day needs an aware datetime (got a naive one)")
    return _UNIX_EPOCH_JD + dt.astimezone(UTC).timestamp() / 86400.0


def delta_t_seconds(decimal_year: float) -> float:
    """TT - UT in seconds for a decimal year.

    1900 to 2005 use the Espenak and Meeus polynomials. From 2005 the published polynomial runs well
    ahead of observation (75 s for 2026 against about 69 s measured), so we ramp linearly to 69.4 s at
    2020 and then add 0.1 s per year. A few seconds of error moves the sun under 0.001 degrees and the
    moon under 0.005. The supported range is 1900 to 2150; outside it the value is held constant,
    which keeps the function continuous and does not matter for a sky tool.
    """
    y = min(max(decimal_year, 1900.0), 2150.0)
    if y < 1920.0:
        t = y - 1900.0
        return -2.79 + 1.494119 * t - 0.0598939 * t**2 + 0.0061966 * t**3 - 0.000197 * t**4
    if y < 1941.0:
        t = y - 1920.0
        return 21.20 + 0.84493 * t - 0.076100 * t**2 + 0.0020936 * t**3
    if y < 1961.0:
        t = y - 1950.0
        return 29.07 + 0.407 * t - t**2 / 233.0 + t**3 / 2547.0
    if y < 1986.0:
        t = y - 1975.0
        return 45.45 + 1.067 * t - t**2 / 260.0 - t**3 / 718.0
    if y < 2005.0:
        t = y - 2000.0
        return 63.86 + 0.3345 * t - 0.060374 * t**2 + 0.0017275 * t**3 + 0.000651814 * t**4 + 0.00002373599 * t**5
    if y < 2020.0:
        # Ramp from the 1986-2005 polynomial's end value to the 2020 anchor; tracks the observed 2010 and 2015 values.
        start = delta_t_seconds(2005.0 - 1e-9)
        return start + (69.4 - start) * (y - 2005.0) / 15.0
    return 69.4 + 0.1 * (y - 2020.0)


def gmst_deg(jd_ut: float) -> float:
    """Greenwich mean sidereal time in degrees, 0 to 360 (Meeus 12.4)."""
    t = (jd_ut - _J2000_JD) / 36525.0
    theta = 280.46061837 + 360.98564736629 * (jd_ut - _J2000_JD) + 0.000387933 * t**2 - t**3 / 38710000.0
    return theta % 360.0


def local_sidereal_deg(jd_ut: float, lon_deg: float) -> float:
    """Local mean sidereal time in degrees for an east-positive longitude."""
    return (gmst_deg(jd_ut) + lon_deg) % 360.0
