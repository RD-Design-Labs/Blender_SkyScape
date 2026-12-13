"""The sky table: Blender's Nishita sky (``skymodel.sky_radiance``) precomputed for a range of sun elevations, read by
the world shader. Pure Python plus numpy, no bpy.

Layout. ``TILES_X x TILES_Y`` tiles, one per sun elevation, tile ``i`` at column ``i % TILES_X`` and row
``i // TILES_X``; row 0 of the array is the bottom of the image (Blender's pixel order). Sun elevations are spaced
evenly in ``x = sign(e) * sqrt(|e| / 90 deg)`` from ``SUN_EL_MIN_DEG`` to ``SUN_EL_MAX_DEG``, so tiles crowd the horizon
where twilight changes fast. Inside a tile, ``u = azimuth from the sun / pi`` (0..1, the sky is mirror-symmetric about
the sun's vertical plane) and ``v = 0.5 + 0.5 * sign(e) * sqrt(|e| / 90 deg)`` for view elevation ``e`` (rows crowd
the horizon); texel centres sit at ``(j + 0.5) / size``. RGB holds ``ln(max(L, LOG_FLOOR))`` of the linear Rec.709
radiance at the node's scale, A = 1.

Lookup (``lookup``, which the world shader reproduces node for node): clamp u and v half a texel inside the tile,
bilinear in the tile (Blender's Linear image interpolation, Extend), blend the two tiles around the sun elevation
linearly in log space, then exp. Log space keeps the blend between tiles a geometric mean, right for a sky whose
brightness changes by orders of magnitude between neighbouring twilight tiles.

Units: angles in radians at the interface (degrees only in names that say so), radiance in node units.
"""

import hashlib
import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .skymodel import AtmosphereParams, sky_radiance

TILES_X = TILES_Y = 8
TILE_W = 256
TILE_H = 128
SUN_EL_MIN_DEG = -12.0
SUN_EL_MAX_DEG = 90.0
LOG_FLOOR = 1e-7

_K = TILES_X * TILES_Y
_X_MIN = -math.sqrt(-SUN_EL_MIN_DEG / 90.0)
_X_MAX = math.sqrt(SUN_EL_MAX_DEG / 90.0)
_DX = (_X_MAX - _X_MIN) / (_K - 1)
_TILE_POS_MAX = _K - 1 - 1e-4  # keeps the blend's second tile (floor + 1) inside the table
_TABLE_VERSION = 1  # bump when the layout or the model changes, so stored tables are rebuilt


def tile_elevation_deg(i: int) -> float:
    """Sun elevation (degrees) of tile ``i`` (0 .. TILES_X * TILES_Y - 1)."""
    x = _X_MIN + i * _DX
    return math.copysign(x * x * 90.0, x)


def tile_position(sun_elevation_rad: float) -> float:
    """Fractional tile index of a sun elevation (radians), clamped to [0, TILES_X * TILES_Y - 1 - 1e-4]."""
    e_deg = math.degrees(sun_elevation_rad)
    x = math.copysign(math.sqrt(abs(e_deg) / 90.0), e_deg)
    return min(max((x - _X_MIN) / _DX, 0.0), _TILE_POS_MAX)


def _tile_directions() -> tuple[np.ndarray, np.ndarray]:
    """(view elevation, azimuth from the sun) in radians at every texel centre of a tile, shape (TILE_H, TILE_W)."""
    s = 2.0 * (np.arange(TILE_H) + 0.5) / TILE_H - 1.0
    elev = np.sign(s) * s * s * (np.pi / 2.0)
    az = (np.arange(TILE_W) + 0.5) / TILE_W * np.pi
    return np.meshgrid(elev, az, indexing="ij")


def _workers() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def build_table(params: AtmosphereParams) -> np.ndarray:
    """The sky table for one atmosphere: float32 (TILES_Y * TILE_H, TILES_X * TILE_W, 4), RGB = ln(max(L, LOG_FLOOR)).

    Tiles are evaluated in a thread pool (numpy releases the GIL in its loops); the model caches its sun-independent
    per-elevation work, so all tiles share it."""
    elev, az = _tile_directions()
    table = np.ones((TILES_Y * TILE_H, TILES_X * TILE_W, 4), dtype=np.float32)

    def fill(i: int) -> None:
        rgb = sky_radiance(params, math.radians(tile_elevation_deg(i)), elev, az)
        tx, ty = i % TILES_X, i // TILES_X
        table[ty * TILE_H : (ty + 1) * TILE_H, tx * TILE_W : (tx + 1) * TILE_W, :3] = np.log(
            np.maximum(rgb, LOG_FLOOR)
        )

    fill(0)  # fills the model's per-atmosphere caches once, before the threads would all compute them at once
    with ThreadPoolExecutor(_workers()) as pool:
        list(pool.map(fill, range(1, _K)))
    return table


def _sample_tile(table: np.ndarray, i: np.ndarray, uc: np.ndarray, vc: np.ndarray) -> np.ndarray:
    """Blender's Linear + Extend image lookup of ``table`` at tile ``i`` and in-tile (uc, vc), shape (n, 3)."""
    height, width = table.shape[:2]
    u = ((i % TILES_X) + uc) / TILES_X
    v = ((i // TILES_X) + vc) / TILES_Y
    px, py = u * width - 0.5, v * height - 0.5
    x0, y0 = np.floor(px), np.floor(py)
    fx, fy = (px - x0)[:, None], (py - y0)[:, None]
    x0, y0 = x0.astype(np.int64), y0.astype(np.int64)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    x0, y0 = np.maximum(x0, 0), np.maximum(y0, 0)

    def texel(y: np.ndarray, x: np.ndarray) -> np.ndarray:
        return table[y, x, :3].astype(np.float64)

    top = texel(y1, x0) * (1.0 - fx) + texel(y1, x1) * fx
    bottom = texel(y0, x0) * (1.0 - fx) + texel(y0, x1) * fx
    return bottom * (1.0 - fy) + top * fy


def lookup(
    table: np.ndarray, sun_elevation_rad: float, view_elevation_rad: np.ndarray, azimuth_from_sun_rad: np.ndarray
) -> np.ndarray:
    """Sky radiance read from the table, linear Rec.709 at the node's scale, shape ``view.shape + (3,)``.

    The reference implementation of the world shader's lookup: half-texel clamp inside the tiles, bilinear in each
    tile, log-space blend of the two tiles around the sun elevation, exp. Angles in radians; any azimuth is folded into
    0..pi like ``sky_radiance``. A sun outside the table's range reads the nearest end tile."""
    elev, az = np.broadcast_arrays(np.asarray(view_elevation_rad, float), np.asarray(azimuth_from_sun_rad, float))
    shape = elev.shape
    elev = np.clip(elev.ravel(), -np.pi / 2.0, np.pi / 2.0)
    az = np.abs((az.ravel() + np.pi) % (2.0 * np.pi) - np.pi)
    u = az / np.pi
    v = 0.5 + 0.5 * np.sign(elev) * np.sqrt(np.abs(elev) / (np.pi / 2.0))
    uc = np.clip(u, 0.5 / TILE_W, 1.0 - 0.5 / TILE_W)
    vc = np.clip(v, 0.5 / TILE_H, 1.0 - 0.5 / TILE_H)
    tf = tile_position(float(sun_elevation_rad))
    i0 = math.floor(tf)
    frac = tf - i0
    i1 = min(i0 + 1, _K - 1)
    n = elev.size
    log0 = _sample_tile(table, np.full(n, i0), uc, vc)
    log1 = _sample_tile(table, np.full(n, i1), uc, vc)
    return np.exp(log0 * (1.0 - frac) + log1 * frac).reshape(*shape, 3)


def table_key(params: AtmosphereParams) -> str:
    """Stable short hash of the atmosphere a table was built for: altitude rounded to 10 m, densities to 0.01, the
    scattering type, and the table layout version."""
    text = "v{}|{}|{}|{:.0f}|{:.2f}|{:.2f}|{:.2f}".format(
        _TABLE_VERSION,
        f"{TILES_X}x{TILES_Y}x{TILE_W}x{TILE_H}",
        "ms" if params.multiple_scattering else "ss",
        round(params.altitude_m / 10.0) * 10.0 + 0.0,
        round(params.air_density, 2) + 0.0,
        round(params.aerosol_density, 2) + 0.0,
        round(params.ozone_density, 2) + 0.0,  # + 0.0 turns -0.0 into 0.0
    )
    return hashlib.sha1(text.encode("ascii")).hexdigest()[:12]
