"""The cloud noise texture: tileable gradient noise computed once and read by every cloud layer and by the cloud shadows.
Pure Python plus numpy, no bpy.

Evaluating noise in the shader cost up to 42 multi-octave noises per pixel (344 ms a redraw on an integrated GPU), and
in the shadow-map pass of the 64 km cloud-shadow plane it hung the GPU driver. A texture read costs the same whatever
the number of octaves, so all the noise is precomputed here and only read in the shader.

Layout: one ``SIZE`` x ``SIZE`` RGBA float image that repeats every ``PERIOD`` noise units (one unit is one cloud feature).

* R, G: two independent fields of ``OCTAVES`` octaves of 4D gradient noise (Blender's fBM, roughness ``ROUGHNESS``).
  The shader turns one into the other, ``R cos(angle) + G sin(angle)``: the pattern evolves with constant contrast.
  Finer octaves are the same fields read again ``FINE_SCALE`` times smaller, because fBM is self-similar.
* B, A: the x and y of the domain-warp field, ``OCTAVES`` octaves of 3D gradient noise.

All channels are centred on 0.5, like Blender's normalised Noise Texture. A blank image (its pixels are not saved in a
.blend) therefore reads far below the mean, which the density threshold turns into a clear sky.
"""

import numpy as np

SIZE = 1024
PERIOD = 32  # noise units per repeat: 32 cloud features, 35 km of cumulus
OCTAVES = 3
ROUGHNESS = 0.55
WARP_ROUGHNESS = 0.5
FINE_SCALE = 2**OCTAVES  # reading the fields this much smaller continues the octave series
_SEED = 20261223  # a fixed pattern: the user's seed moves the window on it
_SCALE_4D, _SCALE_3D = 0.8344, 0.9820  # Blender's gradient-noise range factors (blenlib noise.cc)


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
    n = SIZE // cells
    t = ((np.arange(n, dtype=np.float32) + 0.5) / n).astype(np.float32)
    f = _fade(t)
    out = np.zeros((cells, n, cells, n), dtype=np.float32)
    for cy in (0, 1):
        wy = (f if cy else 1.0 - f)[None, :, None, None]
        for cx in (0, 1):
            wx = (f if cx else 1.0 - f)[None, None, None, :]
            corner_x, corner_y, corner_c = (np.roll(a, (-cy, -cx), axis=(0, 1))[:, None, :, None] for a in (gx, gy, const))
            out += wy * wx * (corner_x * (t - cx)[None, None, None, :] + corner_y * (t - cy)[None, :, None, None] + corner_c)
    return out.reshape(SIZE, SIZE)


def _field(rng: np.random.Generator, dims: int, roughness: float) -> np.ndarray:
    """``OCTAVES`` octaves, normalised as Blender's Noise Texture does: 0.5 + 0.5 * sum / (sum of amplitudes)."""
    total = np.zeros((SIZE, SIZE), dtype=np.float32)
    for k in range(OCTAVES):
        total += roughness**k * _octave(rng, PERIOD * 2**k, dims)
    scale = _SCALE_4D if dims == 4 else _SCALE_3D
    return 0.5 + 0.5 * scale * total / sum(roughness**k for k in range(OCTAVES))


def build_noise() -> np.ndarray:
    """The noise image, float32 (SIZE, SIZE, 4); always the same values."""
    rng = np.random.default_rng(_SEED)
    fields = [_field(rng, 4, ROUGHNESS), _field(rng, 4, ROUGHNESS), _field(rng, 3, WARP_ROUGHNESS), _field(rng, 3, WARP_ROUGHNESS)]
    return np.stack(fields, axis=-1)


def octave_weights(octaves: int) -> tuple[float, float]:
    """Weights of the base and the fine read that together make an fBM of ``octaves`` octaves (at least ``OCTAVES``),
    normalised over all of them, so each quality tier keeps the contrast its octave count had."""
    amplitude = [ROUGHNESS**k for k in range(max(octaves, OCTAVES))]
    base = sum(amplitude[:OCTAVES])
    return base / sum(amplitude), base * ROUGHNESS**OCTAVES / sum(amplitude)


def seed_offset(seed: int) -> tuple[float, float]:
    """Where a layer's window on the noise starts, noise units in [0, PERIOD): two low-discrepancy sequences of the seed."""
    return (seed * 0.6180339887498949) % 1.0 * PERIOD, (seed * 0.7548776662466927) % 1.0 * PERIOD
