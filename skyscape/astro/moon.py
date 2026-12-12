"""Moon position, phase, rise and set, supermoon flag and illuminance.

Position is the full lunar theory of Meeus, *Astronomical Algorithms* (2nd ed.) ch. 47 (60 periodic terms
each for longitude/distance and latitude, about 10 arcseconds), turned topocentric with a parallax vector.
Phase quantities follow ch. 48 from the true sun and moon positions. Illuminance follows the
Krisciunas and Schaefer (1991) lunar magnitude model.

Units: degrees, kilometres, days, lux. Azimuth is from true north, clockwise. ``jd_ut`` is a UT Julian day.
"""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Literal

from .coords import equatorial_to_horizontal
from .sun import refraction_deg, sun_position
from .timeutil import delta_t_seconds, julian_day, local_sidereal_deg

_J2000_JD = 2451545.0
_UNIX_EPOCH_JD = 2440587.5
_UNIX_EPOCH_DT = datetime(1970, 1, 1, tzinfo=UTC)  # not fromtimestamp: it rejects negative values on Windows
_EARTH_RADIUS_KM = 6378.14
_MOON_RADIUS_KM = 1737.4
_AU_KM = 149597870.7
_MEAN_DISTANCE_KM = 384400.0
_MEAN_ELONGATION_RATE_DEG_PER_DAY = 12.190749
SUPERMOON_DISTANCE_KM = 360000.0
_FULL_MOON_LUX_AT_MEAN_DISTANCE = 2.54e-6  # illuminance of a magnitude 0 body, lux (multiplied by 10**(-0.4 m))
_EXTINCTION_MAG_PER_AIRMASS = 0.21
_HORIZON_REFRACTION_DEG = 0.5667

# Table 47.A: D, M, M', F, sum of longitude (1e-6 deg), sum of distance (1e-3 km)
_LR_TERMS = (
    (0, 0, 1, 0, 6288774, -20905355), (2, 0, -1, 0, 1274027, -3699111), (2, 0, 0, 0, 658314, -2955968),
    (0, 0, 2, 0, 213618, -569925), (0, 1, 0, 0, -185116, 48888), (0, 0, 0, 2, -114332, -3149),
    (2, 0, -2, 0, 58793, 246158), (2, -1, -1, 0, 57066, -152138), (2, 0, 1, 0, 53322, -170733),
    (2, -1, 0, 0, 45758, -204586), (0, 1, -1, 0, -40923, -129620), (1, 0, 0, 0, -34720, 108743),
    (0, 1, 1, 0, -30383, 104755), (2, 0, 0, -2, 15327, 10321), (0, 0, 1, 2, -12528, 0),
    (0, 0, 1, -2, 10980, 79661), (4, 0, -1, 0, 10675, -34782), (0, 0, 3, 0, 10034, -23210),
    (4, 0, -2, 0, 8548, -21636), (2, 1, -1, 0, -7888, 24208), (2, 1, 0, 0, -6766, 30824),
    (1, 0, -1, 0, -5163, -8379), (1, 1, 0, 0, 4987, -16675), (2, -1, 1, 0, 4036, -12831),
    (2, 0, 2, 0, 3994, -10445), (4, 0, 0, 0, 3861, -11650), (2, 0, -3, 0, 3665, 14403),
    (0, 1, -2, 0, -2689, -7003), (2, 0, -1, 2, -2602, 0), (2, -1, -2, 0, 2390, 10056),
    (1, 0, 1, 0, -2348, 6322), (2, -2, 0, 0, 2236, -9884), (0, 1, 2, 0, -2120, 5751),
    (0, 2, 0, 0, -2069, 0), (2, -2, -1, 0, 2048, -4950), (2, 0, 1, -2, -1773, 4130),
    (2, 0, 0, 2, -1595, 0), (4, -1, -1, 0, 1215, -3958), (0, 0, 2, 2, -1110, 0),
    (3, 0, -1, 0, -892, 3258), (2, 1, 1, 0, -810, 2616), (4, -1, -2, 0, 759, -1897),
    (0, 2, -1, 0, -713, -2117), (2, 2, -1, 0, -700, 2354), (2, 1, -2, 0, 691, 0),
    (2, -1, 0, -2, 596, 0), (4, 0, 1, 0, 549, -1423), (0, 0, 4, 0, 537, -1117),
    (4, -1, 0, 0, 520, -1571), (1, 0, -2, 0, -487, -1739), (2, 1, 0, -2, -399, 0),
    (0, 0, 2, -2, -381, -4421), (1, 1, 1, 0, 351, 0), (3, 0, -2, 0, -340, 0),
    (4, 0, -3, 0, 330, 0), (2, -1, 2, 0, 327, 0), (0, 2, 1, 0, -323, 1165),
    (1, 1, -1, 0, 299, 0), (2, 0, 3, 0, 294, 0), (2, 0, -1, -2, 0, 8752),
)
# Table 47.B: D, M, M', F, sum of latitude (1e-6 deg)
_B_TERMS = (
    (0, 0, 0, 1, 5128122), (0, 0, 1, 1, 280602), (0, 0, 1, -1, 277693), (2, 0, 0, -1, 173237),
    (2, 0, -1, 1, 55413), (2, 0, -1, -1, 46271), (2, 0, 0, 1, 32573), (0, 0, 2, 1, 17198),
    (2, 0, 1, -1, 9266), (0, 0, 2, -1, 8822), (2, -1, 0, -1, 8216), (2, 0, -2, -1, 4324),
    (2, 0, 1, 1, 4200), (2, 1, 0, -1, -3359), (2, -1, -1, 1, 2463), (2, -1, 0, 1, 2211),
    (2, -1, -1, -1, 2065), (0, 1, -1, -1, -1870), (4, 0, -1, -1, 1828), (0, 1, 0, 1, -1794),
    (0, 0, 0, 3, -1749), (0, 1, -1, 1, -1565), (1, 0, 0, 1, -1491), (0, 1, 1, 1, -1475),
    (0, 1, 1, -1, -1410), (0, 1, 0, -1, -1344), (1, 0, 0, -1, -1335), (0, 0, 3, 1, 1107),
    (4, 0, 0, -1, 1021), (4, 0, -1, 1, 833), (0, 0, 1, -3, 777), (4, 0, -2, 1, 671),
    (2, 0, 0, -3, 607), (2, 0, 2, -1, 596), (2, -1, 1, -1, 491), (2, 0, -2, 1, -451),
    (0, 0, 3, -1, 439), (2, 0, 2, 1, 422), (2, 0, -3, -1, 421), (2, 1, -1, 1, -366),
    (2, 1, 0, 1, -351), (4, 0, 0, 1, 331), (2, -1, 1, 1, 315), (2, -2, 0, -1, 302),
    (0, 0, 1, 3, -283), (2, 1, 1, -1, -229), (1, 1, 0, -1, 223), (1, 1, 0, 1, 223),
    (0, 1, -2, -1, -220), (2, 1, -1, -1, -220), (1, 0, 1, 1, -185), (2, -1, -2, -1, 181),
    (0, 1, 2, 1, -177), (4, 0, -2, -1, 176), (4, -1, -1, -1, 166), (1, 0, 1, -1, -164),
    (4, 0, 1, -1, 132), (1, 0, -1, -1, -119), (4, -1, 0, -1, 115), (2, -2, 0, 1, 107),
)


@dataclass(frozen=True)
class MoonPosition:
    azimuth_deg: float
    elevation_deg: float  # topocentric; includes refraction only when requested
    illuminated_fraction: float  # 0 new, 1 full
    phase_angle_deg: float  # sun-moon-earth angle: 0 full, 180 new
    age_days: float  # days since the last new moon
    distance_km: float  # centre of the earth to centre of the moon
    angular_diameter_deg: float  # geocentric
    bright_limb_angle_deg: float  # position angle of the bright limb, from celestial north through east


@dataclass(frozen=True)
class MoonEvents:
    """Moonrise, moonset and transit as aware datetimes in the requested zone, or ``None`` if none that day."""

    moonrise: datetime | None
    moonset: datetime | None
    transit: datetime | None


@dataclass(frozen=True)
class _Geocentric:
    ra_deg: float  # apparent, of date
    dec_deg: float
    distance_km: float
    longitude_deg: float  # apparent ecliptic longitude
    equation_of_equinoxes_deg: float
    sun_ra_deg: float
    sun_dec_deg: float
    sun_longitude_deg: float
    sun_distance_km: float


def _from_jd(jd: float) -> datetime:
    return _UNIX_EPOCH_DT + timedelta(seconds=(jd - _UNIX_EPOCH_JD) * 86400.0)


def _wrap180(angle_deg: float) -> float:
    return (angle_deg + 180.0) % 360.0 - 180.0


def _geocentric(jd_ut: float) -> _Geocentric:
    """Apparent geocentric moon (Meeus 47) plus the sun's apparent place, for a UT Julian day."""
    jde = jd_ut + delta_t_seconds(2000.0 + (jd_ut - _J2000_JD) / 365.25) / 86400.0
    t = (jde - _J2000_JD) / 36525.0
    lp = 218.3164477 + 481267.88123421 * t - 0.0015786 * t**2 + t**3 / 538841.0 - t**4 / 65194000.0
    d = 297.8501921 + 445267.1114034 * t - 0.0018819 * t**2 + t**3 / 545868.0 - t**4 / 113065000.0
    m = 357.5291092 + 35999.0502909 * t - 0.0001536 * t**2 + t**3 / 24490000.0
    mp = 134.9633964 + 477198.8675055 * t + 0.0087414 * t**2 + t**3 / 69699.0 - t**4 / 14712000.0
    f = 93.2720950 + 483202.0175233 * t - 0.0036539 * t**2 - t**3 / 3526000.0 + t**4 / 863310000.0
    e = 1.0 - 0.002516 * t - 0.0000074 * t**2
    rd, rm, rmp, rf = (math.radians(x) for x in (d, m, mp, f))

    sum_l = sum_r = 0.0
    for td, tm, tmp, tf, cl, cr in _LR_TERMS:
        arg = td * rd + tm * rm + tmp * rmp + tf * rf
        ecc = e ** abs(tm)
        sum_l += cl * ecc * math.sin(arg)
        sum_r += cr * ecc * math.cos(arg)
    sum_b = 0.0
    for td, tm, tmp, tf, cb in _B_TERMS:
        sum_b += cb * (e ** abs(tm)) * math.sin(td * rd + tm * rm + tmp * rmp + tf * rf)

    a1 = math.radians(119.75 + 131.849 * t)
    a2 = math.radians(53.09 + 479264.290 * t)
    a3 = math.radians(313.45 + 481266.484 * t)
    rlp = math.radians(lp)
    sum_l += 3958.0 * math.sin(a1) + 1962.0 * math.sin(rlp - rf) + 318.0 * math.sin(a2)
    sum_b += (
        -2235.0 * math.sin(rlp) + 382.0 * math.sin(a3) + 175.0 * math.sin(a1 - rf) + 175.0 * math.sin(a1 + rf)
        + 127.0 * math.sin(rlp - rmp) - 115.0 * math.sin(rlp + rmp)
    )

    omega = math.radians(125.04 - 1934.136 * t)
    nutation_deg = -0.00478 * math.sin(omega)  # nutation in longitude, low accuracy
    obliquity = math.radians(23.439291 - 0.0130042 * t + 0.00256 * math.cos(omega))
    longitude = (lp + sum_l / 1e6 + nutation_deg) % 360.0
    latitude = math.radians(sum_b / 1e6)
    distance = 385000.56 + sum_r / 1000.0

    lam = math.radians(longitude)
    ra = math.degrees(math.atan2(math.sin(lam) * math.cos(obliquity) - math.tan(latitude) * math.sin(obliquity), math.cos(lam))) % 360.0
    dec = math.degrees(math.asin(math.sin(latitude) * math.cos(obliquity) + math.cos(latitude) * math.sin(obliquity) * math.sin(lam)))

    sun = sun_position(jd_ut, 0.0, 0.0, refraction=False)
    sra = math.radians(sun.right_ascension_deg)
    sdec = math.radians(sun.declination_deg)
    sun_lon = math.degrees(math.atan2(math.sin(sra) * math.cos(obliquity) + math.tan(sdec) * math.sin(obliquity), math.cos(sra))) % 360.0
    return _Geocentric(
        ra, dec, distance, longitude, nutation_deg * math.cos(obliquity),
        sun.right_ascension_deg, sun.declination_deg, sun_lon, sun.distance_au * _AU_KM,
    )


def _topocentric(g: _Geocentric, jd_ut: float, lat_deg: float, lon_deg: float) -> tuple[float, float]:
    """Geometric topocentric ``(azimuth_deg, elevation_deg)``: the moon's parallax is about one degree."""
    u = math.atan(0.99664719 * math.tan(math.radians(lat_deg)))
    rho_sin = 0.99664719 * math.sin(u)
    rho_cos = math.cos(u)
    theta = math.radians(local_sidereal_deg(jd_ut, lon_deg) + g.equation_of_equinoxes_deg)
    r = g.distance_km / _EARTH_RADIUS_KM
    ra, dec = math.radians(g.ra_deg), math.radians(g.dec_deg)
    x = r * math.cos(dec) * math.cos(ra) - rho_cos * math.cos(theta)
    y = r * math.cos(dec) * math.sin(ra) - rho_cos * math.sin(theta)
    z = r * math.sin(dec) - rho_sin
    ra_t = math.degrees(math.atan2(y, x)) % 360.0
    dec_t = math.degrees(math.atan2(z, math.hypot(x, y)))
    return equatorial_to_horizontal(ra_t - g.equation_of_equinoxes_deg, dec_t, jd_ut, lat_deg, lon_deg)


def _elongation_deg(jd_ut: float) -> float:
    """Moon's ecliptic longitude minus the sun's, 0 to 360: 0 new, 90 first quarter, 180 full."""
    g = _geocentric(jd_ut)
    return (g.longitude_deg - g.sun_longitude_deg) % 360.0


def _phase_jd(target_deg: float, start_jd: float) -> float:
    """First Julian day after ``start_jd`` where the elongation equals ``target_deg``."""
    gap = (target_deg - _elongation_deg(start_jd)) % 360.0
    jd = start_jd + (gap if gap > 0.0 else 360.0) / _MEAN_ELONGATION_RATE_DEG_PER_DAY
    for _ in range(12):
        step = _wrap180(target_deg - _elongation_deg(jd)) / _MEAN_ELONGATION_RATE_DEG_PER_DAY
        jd += step
        if abs(step) < 1e-8:
            break
    if jd <= start_jd + 1e-5:  # the start is (within a second of) the phase itself: take the next one
        return _phase_jd(target_deg, start_jd + 1.0)
    return jd


def next_phase(after: datetime, phase: Literal["new", "full"]) -> datetime:
    """Instant of the next new or full moon strictly after the aware datetime ``after`` (UTC)."""
    if phase not in ("new", "full"):
        raise ValueError(f"phase must be 'new' or 'full', got {phase!r}")
    return _from_jd(_phase_jd(0.0 if phase == "new" else 180.0, julian_day(after)))


_MIN_LUNATION_DAYS = 29.2  # the shortest new-moon to new-moon gap is about 29.27 days
_last_new_cache: list[float] = []  # [new moon jd]: the answer holds for any later date within a lunation


def _last_new_moon_jd(jd_ut: float) -> float:
    """Julian day of the most recent new moon at or before ``jd_ut``."""
    if _last_new_cache and _last_new_cache[0] <= jd_ut < _last_new_cache[0] + _MIN_LUNATION_DAYS:
        return _last_new_cache[0]  # per-frame callers move a little each time: skip the 24-evaluation search
    found = _search_last_new_moon_jd(jd_ut)
    _last_new_cache[:] = [found]
    return found


def _search_last_new_moon_jd(jd_ut: float) -> float:
    new = _phase_jd(0.0, jd_ut - 29.9)
    while True:
        following = _phase_jd(0.0, new + 1.0)
        if following > jd_ut:
            return new
        new = following


def moon_position(jd_ut: float, lat_deg: float, lon_deg: float, refraction: bool = True) -> MoonPosition:
    """Moon position and appearance for a place and a UT Julian day."""
    g = _geocentric(jd_ut)
    azimuth, elevation = _topocentric(g, jd_ut, lat_deg, lon_deg)
    if refraction:
        elevation += refraction_deg(elevation)

    # Phase angle from the triangle earth-moon-sun (Meeus 48.3), using the true geocentric elongation.
    dec, sdec = math.radians(g.dec_deg), math.radians(g.sun_dec_deg)
    cos_psi = math.sin(dec) * math.sin(sdec) + math.cos(dec) * math.cos(sdec) * math.cos(math.radians(g.ra_deg - g.sun_ra_deg))
    psi = math.acos(max(-1.0, min(1.0, cos_psi)))
    phase_angle = math.degrees(math.atan2(g.sun_distance_km * math.sin(psi), g.distance_km - g.sun_distance_km * math.cos(psi)))
    fraction = (1.0 + math.cos(math.radians(phase_angle))) / 2.0

    # Position angle of the bright limb (Meeus 48.5).
    dra = math.radians(g.sun_ra_deg - g.ra_deg)
    limb = math.degrees(math.atan2(
        math.cos(sdec) * math.sin(dra),
        math.sin(sdec) * math.cos(dec) - math.cos(sdec) * math.sin(dec) * math.cos(dra),
    )) % 360.0
    return MoonPosition(
        azimuth, elevation, fraction, phase_angle, jd_ut - _last_new_moon_jd(jd_ut), g.distance_km,
        2.0 * math.degrees(math.asin(_MOON_RADIUS_KM / g.distance_km)), limb,
    )


def is_supermoon(full_moon: datetime) -> bool:
    """True when the moon is nearer than 360,000 km at the given instant (pass a full moon time)."""
    return _geocentric(julian_day(full_moon)).distance_km < SUPERMOON_DISTANCE_KM


def moon_illuminance_lux(position: MoonPosition) -> float:
    """Illuminance on a horizontal surface from the moon, lux; 0 when it is below the horizon.

    Lunar magnitude from phase angle (Krisciunas and Schaefer 1991), scaled for distance, dimmed by
    atmospheric extinction (0.21 mag per airmass, Kasten and Young airmass). Roughly 0.25 lux for a full moon
    high in the sky at mean distance.
    """
    if position.elevation_deg <= 0.0:
        return 0.0
    i = abs(position.phase_angle_deg)
    magnitude = -12.74 + 0.026 * i + 4e-9 * i**4 + 5.0 * math.log10(position.distance_km / _MEAN_DISTANCE_KM)
    el = position.elevation_deg
    airmass = 1.0 / (math.sin(math.radians(el)) + 0.50572 * (el + 6.07995) ** -1.6364)
    magnitude += _EXTINCTION_MAG_PER_AIRMASS * airmass
    return _FULL_MOON_LUX_AT_MEAN_DISTANCE * 10.0 ** (-0.4 * magnitude) * math.sin(math.radians(el))


def _bisect(f, lo: float, hi: float) -> float:
    """Root of ``f`` between ``lo`` and ``hi`` where it changes sign."""
    f_lo = f(lo)
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        f_mid = f(mid)
        if (f_mid < 0.0) == (f_lo < 0.0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def moon_events(day: date, lat_deg: float, lon_deg: float, tz: tzinfo) -> MoonEvents:
    """Moonrise, moonset and transit within the local calendar ``day`` in ``tz``.

    Rise and set are when the upper limb meets a horizon with standard refraction (0.5667 degrees).
    Transit is the meridian passage. Any of the three may be ``None``: the moon rises about 50 minutes later
    each day, so some days have no moonrise, and near the poles the moon can stay up or down for days.
    """
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=tz)
    jd0, jd1 = julian_day(start), julian_day(end)
    steps = max(1, round((jd1 - jd0) * 144.0))  # 10-minute grid
    grid = [jd0 + (jd1 - jd0) * k / steps for k in range(steps + 1)]

    def altitude_margin(jd: float) -> float:
        g = _geocentric(jd)
        semi_diameter = math.degrees(math.asin(_MOON_RADIUS_KM / g.distance_km))
        return _topocentric(g, jd, lat_deg, lon_deg)[1] + _HORIZON_REFRACTION_DEG + semi_diameter

    def hour_angle(jd: float) -> float:
        g = _geocentric(jd)
        return _wrap180(local_sidereal_deg(jd, lon_deg) + g.equation_of_equinoxes_deg - g.ra_deg)

    rise = sets = transit = None
    margins = [altitude_margin(jd) for jd in grid]
    hour_angles = [hour_angle(jd) for jd in grid]
    for k in range(steps):
        if rise is None and margins[k] < 0.0 <= margins[k + 1]:
            rise = _bisect(altitude_margin, grid[k], grid[k + 1])
        if sets is None and margins[k] >= 0.0 > margins[k + 1]:
            sets = _bisect(altitude_margin, grid[k], grid[k + 1])
        if transit is None and hour_angles[k] < 0.0 <= hour_angles[k + 1] and hour_angles[k + 1] - hour_angles[k] < 90.0:
            transit = _bisect(hour_angle, grid[k], grid[k + 1])

    def local(jd: float | None) -> datetime | None:
        return None if jd is None else _from_jd(jd).astimezone(tz)

    return MoonEvents(local(rise), local(sets), local(transit))
