"""Fixed-star sky: the catalog and the celestial-to-world rotation.

The star shader samples a fixed celestial-sphere texture, so what changes with time and place is one rotation
matrix. ``sky_rotation_matrix`` maps a unit vector in J2000 equatorial coordinates (x toward RA 0, Dec 0; z toward
the north celestial pole) to Blender world axes (+X east, +Y north, +Z up), including precession since J2000
and the scene's ``north_offset_deg``.

Units: degrees, Julian days (UT), magnitudes.
"""

import math
import os
import struct
import sys
from array import array
from dataclasses import dataclass
from functools import lru_cache

from .timeutil import local_sidereal_deg

_J2000_JD = 2451545.0

STARS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "stars.bin")
_MAGIC = b"SKYSTAR1"


@dataclass(frozen=True)
class StarCatalog:
    """Parallel sequences, brightest star first. RA and Dec are J2000 degrees; ``bv`` is the B-V colour index."""

    ra_deg: tuple[float, ...]
    dec_deg: tuple[float, ...]
    magnitude: tuple[float, ...]
    bv: tuple[float, ...]

    def __len__(self) -> int:
        return len(self.ra_deg)


@lru_cache(maxsize=1)
def load_catalog(path: str = STARS_PATH) -> StarCatalog:
    """Read ``stars.bin`` (written by ``scripts/build_star_catalog.py``: Yale Bright Star Catalogue, 5th ed.)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != _MAGIC:
        raise ValueError(f"{path} is not a SkyScape star catalog")
    (count,) = struct.unpack("<I", data[8:12])
    values = array("f")
    values.frombytes(data[12 : 12 + 16 * count])
    if len(values) != 4 * count:
        raise ValueError(f"{path} is truncated: expected {count} stars")
    if sys.byteorder == "big":
        values.byteswap()
    columns = [tuple(float(v) for v in values[i::4]) for i in range(4)]
    return StarCatalog(*columns)


Matrix3 = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


def _mul(a: Matrix3, b: Matrix3) -> Matrix3:
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))  # type: ignore[return-value]


def _rz(angle_rad: float) -> Matrix3:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def _ry(angle_rad: float) -> Matrix3:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))


def precession_matrix(jd_ut: float) -> Matrix3:
    """Rotation from mean J2000 equatorial coordinates to mean equatorial coordinates of date (Meeus 21.2)."""
    t = (jd_ut - _J2000_JD) / 36525.0
    zeta = math.radians((2306.2181 * t + 0.30188 * t**2 + 0.017998 * t**3) / 3600.0)
    z = math.radians((2306.2181 * t + 1.09468 * t**2 + 0.018203 * t**3) / 3600.0)
    theta = math.radians((2004.3109 * t - 0.42665 * t**2 - 0.041833 * t**3) / 3600.0)
    return _mul(_rz(z), _mul(_ry(-theta), _rz(zeta)))  # type: ignore[arg-type]


def sky_rotation_matrix(jd_ut: float, lat_deg: float, lon_deg: float, north_offset_deg: float = 0.0) -> Matrix3:
    """3x3 matrix (row-major) taking J2000 celestial unit vectors to Blender world axes for a place and time.

    ``north_offset_deg`` is how far true north is rotated clockwise, seen from above, from +Y (as in
    ``coords.horizontal_to_direction``). Geometric: no refraction.
    """
    theta = math.radians(local_sidereal_deg(jd_ut, lon_deg))
    phi = math.radians(lat_deg)
    off = math.radians(north_offset_deg)
    st, ct, sp, cp, so, co = math.sin(theta), math.cos(theta), math.sin(phi), math.cos(phi), math.sin(off), math.cos(off)
    east = (-st, ct, 0.0)
    north = (-sp * ct, -sp * st, cp)
    up = (cp * ct, cp * st, sp)
    x_row = tuple(co * e + so * n for e, n in zip(east, north, strict=True))
    y_row = tuple(co * n - so * e for e, n in zip(east, north, strict=True))
    horizon: Matrix3 = (x_row, y_row, up)  # type: ignore[assignment]
    return _mul(horizon, precession_matrix(jd_ut))
