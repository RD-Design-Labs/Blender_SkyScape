"""The sky table: Blender's Nishita sky (``skymodel.sky_radiance``) precomputed for a range of sun elevations, read by
the world shader. Pure Python plus numpy, no bpy.

Layout. ``TILES_X x TILES_Y`` tiles, one per sun elevation, tile ``i`` at column ``i % TILES_X`` and row
``i // TILES_X``; row 0 of the array is the bottom of the image (Blender's pixel order). Sun elevations are spaced
evenly in ``x = sign(e) * sqrt(|e| / 90 deg)`` from ``SUN_EL_MIN_DEG`` to ``SUN_EL_MAX_DEG``, so tiles crowd the horizon
where twilight changes fast. Inside a tile, ``u = azimuth from the sun / pi`` (0..1, the sky is mirror-symmetric about
the sun's vertical plane) and ``v = 0.5 + 0.5 * sign(e) * sqrt(|e| / 90 deg)`` for view elevation ``e`` (rows crowd
the horizon); texel centres sit at ``(j + 0.5) / size``. RGB holds ``ln(max(L, LOG_FLOOR))`` of the linear radiance
at the node's scale in the working colour space of ``AtmosphereParams.xyz_to_rgb`` (part of the table key), A = 1.
The lookup multiplies by A, so a blank table (all zero, as Blender regenerates an image whose pixels were not saved)
reads black rather than ``exp(0) = 1``.

Lookup (``lookup``, which the world shader reproduces node for node): clamp u and v half a texel inside the tile,
bilinear in the tile (Blender's Linear image interpolation, Extend), blend the two tiles around the sun elevation
linearly in log space, then exp, times A of the lower tile's nearest lower-left texel. Log space keeps the blend between tiles a geometric mean, right for a sky whose
brightness changes by orders of magnitude between neighbouring twilight tiles.

Below the lowest tile (sun under ``SUN_EL_MIN_DEG``) the lowest tile is faded by ``exp(rate * (e - SUN_EL_MIN_DEG))``
(``below_fade_per_deg``): past nautical twilight the multiply scattered sky keeps its shape and dims by a fixed factor
per degree as the Earth's shadow deepens (the model's log radiance falls 0.29-0.30 per degree in every channel from -12
to -25 degrees, for every altitude and aerosol tried). Against the model: mean error at most 1% from -12 to -18 degrees,
3-6% at -19 to -25; deeper the sky is a few millionths of the daytime zenith. Single scattering has no light scattered
twice, so its last glow (at most 5e-4 node units at -12) is gone within about three degrees: a fast fade (2 per degree).

Units: angles in radians at the interface (degrees only in names that say so), radiance in node units.
"""

import hashlib
import math
import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np

from .skymodel import AtmosphereParams, sky_radiance

TILES_X = TILES_Y = 8
TILE_W = 256
TILE_H = 128
SUN_EL_MIN_DEG = -12.0
SUN_EL_MAX_DEG = 90.0
LOG_FLOOR = 1e-7
# log radiance lost per degree of sun below the lowest tile, by multiple_scattering (fitted to the model, -12 to -18)
BELOW_FADE_PER_DEG: dict[bool, float] = {True: 0.30, False: 2.0}

_K = TILES_X * TILES_Y
_X_MIN = -math.sqrt(-SUN_EL_MIN_DEG / 90.0)
_X_MAX = math.sqrt(SUN_EL_MAX_DEG / 90.0)
_DX = (_X_MAX - _X_MIN) / (_K - 1)
_TILE_POS_MAX = _K - 1 - 1e-4  # keeps the blend's second tile (floor + 1) inside the table
_TABLE_VERSION = 3  # bump when the layout, the model or the encoding changes, so stored tables are rebuilt (3: alpha)


def tile_elevation_deg(i: int) -> float:
    """Sun elevation (degrees) of tile ``i`` (0 .. TILES_X * TILES_Y - 1)."""
    x = _X_MIN + i * _DX
    return math.copysign(x * x * 90.0, x)


def tile_position(sun_elevation_rad: float) -> float:
    """Fractional tile index of a sun elevation (radians), clamped to [0, TILES_X * TILES_Y - 1 - 1e-4]."""
    e_deg = math.degrees(sun_elevation_rad)
    x = math.copysign(math.sqrt(abs(e_deg) / 90.0), e_deg)
    return min(max((x - _X_MIN) / _DX, 0.0), _TILE_POS_MAX)


def below_fade_per_deg(params: AtmosphereParams) -> float:
    """The fade rate below the lowest tile for an atmosphere (log radiance per degree of sun elevation)."""
    return BELOW_FADE_PER_DEG[bool(params.multiple_scattering)]


def _tile_directions() -> tuple[np.ndarray, np.ndarray]:
    """(view elevation, azimuth from the sun) in radians at every texel centre of a tile, shape (TILE_H, TILE_W)."""
    s = 2.0 * (np.arange(TILE_H) + 0.5) / TILE_H - 1.0
    elev = np.sign(s) * s * s * (np.pi / 2.0)
    az = (np.arange(TILE_W) + 0.5) / TILE_W * np.pi
    return np.meshgrid(elev, az, indexing="ij")


def _workers() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def tiles_for(sun_elevation_rad: float) -> tuple[int, int]:
    """The two tiles the lookup blends for a sun elevation (radians)."""
    i0 = math.floor(tile_position(sun_elevation_rad))
    return i0, min(i0 + 1, _K - 1)


def blank_table() -> np.ndarray:
    """An empty table (all zero, so alpha 0: it reads black until its tiles are filled)."""
    return np.zeros((TILES_Y * TILE_H, TILES_X * TILE_W, 4), dtype=np.float32)


def fill_tile(params: AtmosphereParams, table: np.ndarray, i: int) -> None:
    """Compute tile ``i`` of ``table`` in place. Safe to call from a worker thread (numpy only)."""
    elev, az = _tile_directions()
    rgb = sky_radiance(params, math.radians(tile_elevation_deg(i)), elev, az)
    tx, ty = i % TILES_X, i // TILES_X
    tile = table[ty * TILE_H : (ty + 1) * TILE_H, tx * TILE_W : (tx + 1) * TILE_W]
    tile[..., :3] = np.log(np.maximum(rgb, LOG_FLOOR))
    tile[..., 3] = 1.0


def fill_tiles(params: AtmosphereParams, table: np.ndarray, tiles: Iterable[int]) -> None:
    """Compute the given tiles of ``table`` in place, in a thread pool (numpy releases the GIL in its loops)."""
    todo = list(tiles)
    if len(todo) > 1:
        # one direction first: it fills the model's per-atmosphere caches, which the threads would otherwise all compute
        sky_radiance(params, 0.5, np.array([0.5]), np.array([0.0]))
        with ThreadPoolExecutor(min(_workers(), len(todo))) as pool:
            list(pool.map(lambda i: fill_tile(params, table, i), todo))
    elif todo:
        fill_tile(params, table, todo[0])


def build_table(params: AtmosphereParams) -> np.ndarray:
    """The whole sky table for one atmosphere: float32 (TILES_Y * TILE_H, TILES_X * TILE_W, 4), RGB =
    ln(max(L, LOG_FLOOR)), A = 1. A tile's values do not depend on which other tiles were built with it."""
    table = blank_table()
    fill_tiles(params, table, range(_K))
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


def _tap_alpha(table: np.ndarray, i: np.ndarray, uc: np.ndarray, vc: np.ndarray) -> np.ndarray:
    """Alpha of the lower-left texel of the bilinear footprint in tile ``i`` (the shader's first tap), shape (n,)."""
    height, width = table.shape[:2]
    px = ((i % TILES_X) + uc) / TILES_X * width - 0.5
    py = ((i // TILES_X) + vc) / TILES_Y * height - 0.5
    x0 = np.clip(np.floor(px).astype(np.int64), 0, width - 1)
    y0 = np.clip(np.floor(py).astype(np.int64), 0, height - 1)
    return table[y0, x0, 3].astype(np.float64)


def lookup(
    table: np.ndarray,
    sun_elevation_rad: float,
    view_elevation_rad: np.ndarray,
    azimuth_from_sun_rad: np.ndarray,
    *,
    fade_per_deg: float,
) -> np.ndarray:
    """Sky radiance read from the table, linear RGB (the table's working space) at the node's scale, shape
    ``view.shape + (3,)``.

    The reference implementation of the world shader's lookup: half-texel clamp inside the tiles, bilinear in each
    tile, log-space blend of the two tiles around the sun elevation, the fade below the lowest tile, exp, times the
    table's alpha (black for a blank table). Angles in radians; any azimuth is folded into 0..pi like ``sky_radiance``. A sun above the table reads the top tile.
    ``fade_per_deg`` is ``below_fade_per_deg`` of the table's atmosphere."""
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
    below = fade_per_deg * min(math.degrees(float(sun_elevation_rad)) - SUN_EL_MIN_DEG, 0.0)
    alpha = _tap_alpha(table, np.full(n, i0), uc, vc)[:, None]  # 1 when filled, 0 in a blank table
    return (np.exp(log0 * (1.0 - frac) + log1 * frac + below) * alpha).reshape(*shape, 3)


@lru_cache(maxsize=512)
def _tile_mean_log(params: AtmosphereParams, i: int) -> tuple[float, float, float]:
    """ln of the mean radiance above the horizon under the sun of tile ``i``, by equal solid angles (within
    about 1% by day and a few percent in deep twilight, whose light is a thin band along the horizon)."""
    n_el, n_az = 48, 12
    elev, az = np.meshgrid(np.arcsin((np.arange(n_el) + 0.5) / n_el), (np.arange(n_az) + 0.5) / n_az * np.pi, indexing="ij")
    rgb = sky_radiance(params, math.radians(tile_elevation_deg(i)), elev, az).mean(axis=(0, 1))
    return tuple(float(c) for c in np.log(np.maximum(rgb, LOG_FLOOR)))  # type: ignore[return-value]


def sky_mean(params: AtmosphereParams, sun_elevation_rad: float) -> tuple[float, float, float]:
    """Mean radiance of the sky above the horizon, sun disc left out, linear RGB at the node's scale: the light a cloud gets
    from the sky. Follows the sun like ``lookup`` (blend of two tiles, the fade below the lowest). Cached per tile: a few
    milliseconds the first time, nothing after that."""
    position = tile_position(sun_elevation_rad)
    i0, i1 = tiles_for(sun_elevation_rad)
    share = position - i0
    below = below_fade_per_deg(params) * min(math.degrees(sun_elevation_rad) - SUN_EL_MIN_DEG, 0.0)
    low, high = _tile_mean_log(params, i0), _tile_mean_log(params, i1)
    return tuple(math.exp(a * (1.0 - share) + b * share + below) for a, b in zip(low, high, strict=True))  # type: ignore[return-value]


def table_key(params: AtmosphereParams) -> str:
    """Stable short hash of the atmosphere a table was built for: altitude rounded to 10 m, densities to 0.01, the
    scattering type, the working colour space matrix (to 1e-5), and the table layout version."""
    rgb = ",".join(f"{round(c, 5) + 0.0:.5f}" for row in params.xyz_to_rgb for c in row)
    text = "v{}|{}|{}|{:.0f}|{:.2f}|{:.2f}|{:.2f}|{}".format(
        _TABLE_VERSION,
        f"{TILES_X}x{TILES_Y}x{TILE_W}x{TILE_H}",
        "ms" if params.multiple_scattering else "ss",
        round(params.altitude_m / 10.0) * 10.0 + 0.0,
        round(params.air_density, 2) + 0.0,
        round(params.aerosol_density, 2) + 0.0,
        round(params.ozone_density, 2) + 0.0,  # + 0.0 turns -0.0 into 0.0
        rgb,
    )
    return hashlib.sha1(text.encode("ascii")).hexdigest()[:12]
