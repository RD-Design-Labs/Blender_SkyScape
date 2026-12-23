"""The cloud noise texture: tileable gradient noise computed once and read by every cloud layer and by the cloud shadows.
Pure Python plus numpy, no bpy.

Evaluating noise in the shader cost up to 42 multi-octave noises per pixel (344 ms a redraw on an integrated GPU), and
in the shadow-map pass of the 64 km cloud-shadow plane it hung the GPU driver. A texture read costs the same whatever
the number of octaves, so all the noise is precomputed here and only read in the shader.

Layout: one ``SIZE`` x ``SIZE`` RGBA float image that repeats every ``PERIOD`` noise units (one unit is one cloud feature).

* R, G: two independent fields of ``OCTAVES`` octaves of 4D gradient noise (Blender's fBM, roughness ``ROUGHNESS``).
  The shader turns one into the other, ``R cos(angle) + G sin(angle)``: the pattern evolves with constant contrast.
  Finer octaves are the same fields read again ``FINE_SCALE`` times smaller, because fBM is self-similar.
* B, A: the x and y of the domain-warp field, ``OCTAVES`` octaves of 3D gradient noise with features ``WARP_FEATURE`` units
  across; read at the same place as R and G.

``build_shadow_noise`` is the same image with R and G already warped, by the typical amount ``SHADOW_WARP``: the shadow pass
shades so many texels that saving one of two reads per layer is worth a slightly different edge (tens of metres, inside
the shadow's own blur).

All channels are centred on 0.5, like Blender's normalised Noise Texture. A blank image (its pixels are not saved in a
.blend) therefore reads far below the mean, which the density threshold turns into a clear sky.
"""

from concurrent.futures import ThreadPoolExecutor

import numpy as np

SIZE = 1024
PERIOD = 32  # noise units per repeat: 32 cloud features, 35 km of cumulus
OCTAVES = 3
ROUGHNESS = 0.55
WARP_ROUGHNESS = 0.5
WARP_FEATURE = 1.6
SHADOW_WARP = 0.6  # the kinds that cast shadows use 0.4 to 0.7
FINE_SCALE = 2**OCTAVES  # reading the fields this much smaller continues the octave series
_SEED = 20261223  # a fixed pattern: the user's seed moves the window on it
# Standard deviation of Blender 5.1's Noise Texture (4D at roughness 0.55, 3D at 0.5; three octaves, rendered in Cycles
# over 64 x 64 units: tests/test_cloudnoise.py measures it again).
SPREAD = {4: 0.0758, 3: 0.0896}


def _gradients(rng: np.random.Generator, dims: int, shape: tuple[int, ...]) -> np.ndarray:
    """Perlin's gradient set: every vector with exactly one zero (4D) or one zero (3D) and the rest +-1, drawn at random."""
    grad = rng.choice(np.array([-1.0, 1.0], dtype=np.float32), size=(*shape, dims))
    zero = rng.integers(0, dims, size=shape)
    np.put_along_axis(grad, zero[..., None], 0.0, axis=-1)
    return grad


def _fade(t: np.ndarray) -> np.ndarray:
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def _octave(rng: np.random.Generator, cells: int, dims: int) -> np.ndarray:
    """One octave: a flat slice, at a random height inside a cell, of ``dims``-dimensional gradient noise that repeats after ``cells`` cells."""
    extra = dims - 2
    depth = rng.uniform(0.2, 0.8, extra).astype(np.float32)
    gx, gy, const = (np.zeros((cells, cells), dtype=np.float32) for _ in range(3))
    for corner in np.ndindex(*(2,) * extra):  # fold the out-of-plane corners into one gradient and constant per lattice point
        g = _gradients(rng, dims, (cells, cells))
        weight = np.float32(np.prod([_fade(d) if c else 1.0 - _fade(d) for d, c in zip(depth, corner, strict=True)]))
        gx += weight * g[..., 0]
        gy += weight * g[..., 1]
        const += weight * sum(g[..., 2 + j] * (depth[j] - corner[j]) for j in range(extra))
    at = (np.arange(SIZE, dtype=np.float32) + 0.5) * (cells / SIZE)
    cell = at.astype(np.int64)
    t = at - cell
    f = _fade(t)
    out = np.zeros((SIZE, SIZE), dtype=np.float32)
    for cy in (0, 1):
        rows, wy = (cell + cy) % cells, (f if cy else 1.0 - f)[:, None]
        for cx in (0, 1):
            corner = np.ix_(rows, (cell + cx) % cells)
            wx = (f if cx else 1.0 - f)[None, :]
            out += wy * wx * (gx[corner] * (t - cx)[None, :] + gy[corner] * (t - cy)[:, None] + const[corner])
    return out


def _field(rng: np.random.Generator, dims: int, roughness: float, cells: int = PERIOD) -> np.ndarray:
    """``OCTAVES`` octaves, centred on 0.5 with exactly the spread of Blender's Noise Texture (coverage thresholds it)."""
    total = np.zeros((SIZE, SIZE), dtype=np.float32)
    for k in range(OCTAVES):
        total += roughness**k * _octave(rng, cells * 2**k, dims)
    return 0.5 + (total - total.mean()) * (SPREAD[dims] / total.std())


def build_noise() -> np.ndarray:
    """The noise image, float32 (SIZE, SIZE, 4); always the same values."""
    warp_cells = round(PERIOD / WARP_FEATURE)
    kinds = ((4, ROUGHNESS, PERIOD), (4, ROUGHNESS, PERIOD), (3, WARP_ROUGHNESS, warp_cells), (3, WARP_ROUGHNESS, warp_cells))
    with ThreadPoolExecutor(len(kinds)) as pool:  # numpy releases the GIL; each field has a generator of its own
        fields = pool.map(lambda job: _field(np.random.default_rng([_SEED, job[0]]), *job[1]), enumerate(kinds))
        return np.stack(list(fields), axis=-1)


def build_shadow_noise(noise: np.ndarray) -> np.ndarray:
    """``noise`` (``build_noise``) with its R and G warped by its B and A, as the sky shader does it with a warp of
    ``SHADOW_WARP``; same shape, B = 0, A = 1."""
    texels = np.arange(SIZE, dtype=np.float32)
    per_unit = SIZE / PERIOD
    x = texels[None, :] + (noise[..., 2] - 0.5) * 2.0 * SHADOW_WARP * per_unit
    y = texels[:, None] + (noise[..., 3] - 0.5) * 2.0 * SHADOW_WARP * per_unit
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    rg = noise[..., :2].reshape(-1, 2)

    def at(dy: int, dx: int) -> np.ndarray:
        return rg.take(((y0 + dy) % SIZE) * SIZE + (x0 + dx) % SIZE, axis=0)

    out = np.ones_like(noise)
    out[..., :2] = (at(0, 0) * (1.0 - fx) + at(0, 1) * fx) * (1.0 - fy) + (at(1, 0) * (1.0 - fx) + at(1, 1) * fx) * fy
    out[..., 2] = 0.0
    return out


def octave_weights(octaves: int) -> tuple[float, float]:
    """Weights of the base and the fine read that together make an fBM of ``octaves`` octaves (at least ``OCTAVES``),
    normalised over all of them, so each quality tier keeps the contrast its octave count had."""
    amplitude = [ROUGHNESS**k for k in range(max(octaves, OCTAVES))]
    base = sum(amplitude[:OCTAVES])
    return base / sum(amplitude), base * ROUGHNESS**OCTAVES / sum(amplitude)


def seed_offset(seed: int) -> tuple[float, float]:
    """Where a layer's window on the noise starts, noise units in [0, PERIOD): two low-discrepancy sequences of the seed."""
    return (seed * 0.6180339887498949) % 1.0 * PERIOD, (seed * 0.7548776662466927) % 1.0 * PERIOD
