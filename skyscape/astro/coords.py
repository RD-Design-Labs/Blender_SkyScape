"""Celestial to local coordinates and Blender direction vectors.

Units: degrees. Azimuth is measured from true north, clockwise (east = 90). Elevation is above the horizon.
"""

import math

from .timeutil import local_sidereal_deg


def equatorial_to_horizontal(
    ra_deg: float, dec_deg: float, jd_ut: float, lat_deg: float, lon_deg: float
) -> tuple[float, float]:
    """Convert right ascension and declination to ``(azimuth_deg, elevation_deg)`` for a place and time.

    Geometric (no refraction). Azimuth is in [0, 360).
    """
    hour_angle = math.radians(local_sidereal_deg(jd_ut, lon_deg) - ra_deg)
    dec = math.radians(dec_deg)
    lat = math.radians(lat_deg)
    sin_el = math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(hour_angle)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, sin_el))))
    azimuth = math.degrees(
        math.atan2(
            -math.cos(dec) * math.sin(hour_angle),
            math.sin(dec) * math.cos(lat) - math.cos(dec) * math.sin(lat) * math.cos(hour_angle),
        )
    )
    azimuth %= 360.0
    if azimuth >= 360.0:  # a tiny negative value can round up to exactly 360
        azimuth -= 360.0
    return azimuth, elevation


def horizontal_to_direction(
    azimuth_deg: float, elevation_deg: float, north_offset_deg: float = 0.0
) -> tuple[float, float, float]:
    """Unit vector toward a point in the sky, in Blender world axes (+X east, +Y north, +Z up).

    ``north_offset_deg`` is how far true north is rotated clockwise, seen from above, from the
    scene's +Y axis. With 90, true north points along +X.
    """
    az = math.radians(azimuth_deg + north_offset_deg)
    el = math.radians(elevation_deg)
    return (math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el))
