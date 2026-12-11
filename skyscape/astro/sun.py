"""Sun position, apparent, from Meeus *Astronomical Algorithms* (2nd ed.) ch. 25 (low accuracy, about 0.01 degrees).

Units: degrees, astronomical units, Julian days. Azimuth is from true north, clockwise.
"""

import math
from dataclasses import dataclass

from .coords import equatorial_to_horizontal
from .timeutil import delta_t_seconds

_J2000_JD = 2451545.0


@dataclass(frozen=True)
class SunPosition:
    azimuth_deg: float
    elevation_deg: float  # includes refraction only when requested
    declination_deg: float
    right_ascension_deg: float
    distance_au: float


def refraction_deg(true_elevation_deg: float) -> float:
    """Atmospheric refraction in degrees for a TRUE (geometric) elevation, standard conditions.

    Saemundsson's formula (1010 hPa, 10 C). It breaks down below the horizon, so below -1 degrees the value
    held at -1 fades linearly to zero at -5; it is also clamped at zero near the zenith. The result is
    continuous and never grows with height above the horizon.
    """
    h = max(true_elevation_deg, -1.0)
    arcmin = 1.02 / math.tan(math.radians(h + 10.3 / (h + 5.11)))
    degrees = max(arcmin, 0.0) / 60.0
    if true_elevation_deg < -1.0:
        degrees *= max(0.0, (true_elevation_deg + 5.0) / 4.0)
    return degrees


def sun_position(jd_ut: float, lat_deg: float, lon_deg: float, refraction: bool = True) -> SunPosition:
    """Apparent position of the sun for a place and a UT Julian day."""
    jde = jd_ut + delta_t_seconds(2000.0 + (jd_ut - _J2000_JD) / 365.25) / 86400.0
    t = (jde - _J2000_JD) / 36525.0

    mean_longitude = 280.46646 + 36000.76983 * t + 0.0003032 * t**2
    mean_anomaly = 357.52911 + 35999.05029 * t - 0.0001537 * t**2
    eccentricity = 0.016708634 - 0.000042037 * t - 0.0000001267 * t**2
    m = math.radians(mean_anomaly)
    centre = (
        (1.914602 - 0.004817 * t - 0.000014 * t**2) * math.sin(m)
        + (0.019993 - 0.000101 * t) * math.sin(2 * m)
        + 0.000289 * math.sin(3 * m)
    )
    true_longitude = mean_longitude + centre
    true_anomaly = m + math.radians(centre)
    distance_au = 1.000001018 * (1.0 - eccentricity**2) / (1.0 + eccentricity * math.cos(true_anomaly))

    # Nutation (low accuracy) and aberration, folded into the apparent longitude.
    omega = math.radians(125.04 - 1934.136 * t)
    apparent_longitude = math.radians(true_longitude - 0.00569 - 0.00478 * math.sin(omega))
    obliquity = math.radians(23.439291 - 0.0130042 * t + 0.00256 * math.cos(omega))

    ra = math.degrees(math.atan2(math.cos(obliquity) * math.sin(apparent_longitude), math.cos(apparent_longitude))) % 360.0
    dec = math.degrees(math.asin(math.sin(obliquity) * math.sin(apparent_longitude)))

    # The right ascension is measured from the TRUE equinox, so use apparent sidereal time:
    # mean sidereal time plus the equation of the equinoxes (nutation in longitude times cos(obliquity)).
    equation_of_equinoxes = -0.00478 * math.sin(omega) * math.cos(obliquity)
    azimuth, elevation = equatorial_to_horizontal(ra - equation_of_equinoxes, dec, jd_ut, lat_deg, lon_deg)
    # Topocentric parallax: the sun's equatorial horizontal parallax is 8.794 arcseconds at 1 AU.
    elevation -= (8.794 / 3600.0 / distance_au) * math.cos(math.radians(elevation))
    if refraction:
        elevation += refraction_deg(elevation)
    return SunPosition(azimuth, elevation, dec, ra, distance_au)
