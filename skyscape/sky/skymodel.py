"""Blender's Nishita sky (``ShaderNodeTexSky``, both Nishita types) ported to numpy. Pure Python plus numpy, no bpy.

Ported from Blender's ``blender-v5.1-release`` branch (head ec6e62d4, last change under ``intern/sky`` 632bd741,
2025-10-17), read-only on projects.blender.org:

* ``intern/sky/source/sky_single_scattering.cpp`` (Apache-2.0): the 2020 "Nishita improved" model, 21 spectral
  samples, 32 view-ray segments, 8-node Gauss-Laguerre optical depth towards the sun; lower hemisphere = the horizon
  row faded out.
* ``intern/sky/source/sky_multiple_scattering.cpp`` (MIT, Fernando García Liñán 2022): 4 spectral samples, 64
  view-ray steps, a 256 x 64 transmittance table, an analytic multiple-scattering fit plus ground bounce.
* ``intern/sky/source/sky_math.h``: ``sun_direction``, ``ray_sphere_intersection``.
* ``intern/cycles/kernel/svm/sky.h`` (``sky_radiance_nishita``): disc drawn at mix(bottom, top) * limb darkening, sky
  read from the texture, ``xyz_to_rgb_clamped`` (negative channels clamped to 0).
* ``intern/cycles/scene/shader_nodes.cpp`` and ``scene/image_sky.cpp``: the node's 512 x 256 texture and its inputs.

The XYZ to scene-linear matrix is the one Cycles builds (``intern/cycles/util/colorspace.cpp``,
``get_xyz_to_scene_linear_rgb``): Blender's OCIO config has an ``aces_interchange`` role, so XYZ is taken as D65 and
the result is the config's "Linear Rec.709" matrix from D65 XYZ (no E to D65 adaptation: checked against the rendered
sun disc, which this matrix matches to 0.15% in every channel and the E-adapted one misses by up to 18%). In a file
whose working space is not Rec.709, Cycles uses D65 XYZ to that working space (checked in an ACEScg file: the OCIO
"Linear CIE-XYZ D65" to ACEScg matrix matches the node to 0.05%); ``AtmosphereParams.xyz_to_rgb`` carries it.

Blender evaluates the sky into a 512 x 256 texture and Cycles interpolates it. Multiple scattering is evaluated directly
at the requested directions: its texels sit exactly where Cycles reads them, so the texture only adds interpolation
(measured 0.01% mean in the upper sky). Single scattering reproduces the texture (see ``_ss_sky``), whose texels are
half a texel off from where Cycles reads them (up to 0.7 degrees near the zenith, about 1% mean, 5% p99 if ignored).
Rows of many directions per elevation are sped up by interpolating in mu (see ``_phase_free_sums``).

Units: angles in radians, altitude in metres; radiance in Blender's node scale (the value the Sky Texture node
outputs), linear RGB in the space of ``AtmosphereParams.xyz_to_rgb`` (Rec.709 by default). The sky is mirror-symmetric about the sun's vertical plane, so a view direction is given by
its elevation and its azimuth measured from the sun's azimuth (0 = towards the sun, pi = away).
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

Matrix3 = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]

# XYZ (D65) -> linear Rec.709: Blender 5.1's config.ocio, colorspace "Linear Rec.709" (its MatrixTransform).
XYZ_TO_REC709_ROWS: Matrix3 = (
    (3.2409699, -1.5373832, -0.4986108),
    (-0.9692436, 1.8759675, 0.0415551),
    (0.0556301, -0.2039770, 1.0569715),
)


@dataclass(frozen=True)
class AtmosphereParams:
    """The Sky Texture node's Nishita inputs. ``altitude_m`` in metres; densities are the node's multipliers.

    ``xyz_to_rgb`` is the D65 XYZ to scene-linear matrix of the file's working colour space (rows; Rec.709 by
    default): the node outputs radiance in the working space, so the model does too."""

    altitude_m: float
    air_density: float
    aerosol_density: float
    ozone_density: float
    multiple_scattering: bool
    xyz_to_rgb: Matrix3 = XYZ_TO_REC709_ROWS


SUN_SIZE_RAD = np.radians(0.545)  # the disc size SkyScape uses (node default 0.545 degrees)

XYZ_TO_REC709 = np.array(XYZ_TO_REC709_ROWS)


def _xyz_to_rgb(xyz: np.ndarray, matrix: Matrix3 = XYZ_TO_REC709_ROWS) -> np.ndarray:
    """XYZ (..., 3) to linear RGB by ``matrix`` (rows), negative channels clamped to 0 like Cycles'
    ``xyz_to_rgb_clamped`` (which clamps in the working space)."""
    return np.maximum(xyz @ np.asarray(matrix, dtype=float).T, 0.0)


# ---------------------------------------------------------------------------------------------------------------------
# Single scattering (sky_single_scattering.cpp). Lengths in metres.
# ---------------------------------------------------------------------------------------------------------------------
_SS_RAYLEIGH_SCALE = 8e3
_SS_MIE_SCALE = 1.2e3
_SS_MIE_COEFF = 2e-5
_SS_MIE_G = 0.76
_SS_EARTH_RADIUS = 6360e3
_SS_ATMOSPHERE_RADIUS = 6420e3
_SS_STEPS = 32
_SS_STEP_LAMBDA = 20.0  # nm: (780 - 380) / (21 - 1)
_SS_IRRADIANCE = np.array([
    1.45756829855592995315, 1.56596305559738380175, 1.65148449067670455293,
    1.71496242737209314555, 1.75797983805020541226, 1.78256407885924539336,
    1.79095108475838560302, 1.78541550133410664714, 1.76815554864306845317,
    1.74122069647250410362, 1.70647127164943679389, 1.66556087452739887134,
    1.61993437242451854274, 1.57083597368892080581, 1.51932335059305478886,
    1.46628494965214395407, 1.41245852740172450623, 1.35844961970384092709,
    1.30474913844739281998, 1.25174963272610817455, 1.19975998755420620867])
_SS_RAYLEIGH_COEFF = np.array([
    0.00005424820087636473, 0.00004418549866505454, 0.00003635151910165377,
    0.00003017929012024763, 0.00002526320226989157, 0.00002130859310621843,
    0.00001809838025320633, 0.00001547057129129042, 0.00001330284977336850,
    0.00001150184784075764, 0.00000999557429990163, 0.00000872799973630707,
    0.00000765513700977967, 0.00000674217203751443, 0.00000596134125832052,
    0.00000529034598065810, 0.00000471115687557433, 0.00000420910481110487,
    0.00000377218381260133, 0.00000339051255477280, 0.00000305591531679811])
_SS_OZONE_COEFF = np.array([
    0.00000000325126849861, 0.00000000585395365047, 0.00000001977191155085,
    0.00000007309568762914, 0.00000020084561514287, 0.00000040383958096161,
    0.00000063551335912363, 0.00000096707041180970, 0.00000154797400424410,
    0.00000209038647223331, 0.00000246128056164565, 0.00000273551299461512,
    0.00000215125863128643, 0.00000159051840791988, 0.00000112356197979857,
    0.00000073527551487574, 0.00000046450130357806, 0.00000033096079921048,
    0.00000022512612292678, 0.00000014879129266490, 0.00000016828623364192])
_SS_CMF_XYZ = np.array([
    [0.00136800000, 0.00003900000, 0.00645000100], [0.01431000000, 0.00039600000, 0.06785001000],
    [0.13438000000, 0.00400000000, 0.64560000000], [0.34828000000, 0.02300000000, 1.74706000000],
    [0.29080000000, 0.06000000000, 1.66920000000], [0.09564000000, 0.13902000000, 0.81295010000],
    [0.00490000000, 0.32300000000, 0.27200000000], [0.06327000000, 0.71000000000, 0.07824999000],
    [0.29040000000, 0.95400000000, 0.02030000000], [0.59450000000, 0.99500000000, 0.00390000000],
    [0.91630000000, 0.87000000000, 0.00165000100], [1.06220000000, 0.63100000000, 0.00080000000],
    [0.85444990000, 0.38100000000, 0.00019000000], [0.44790000000, 0.17500000000, 0.00002000000],
    [0.16490000000, 0.06100000000, 0.00000000000], [0.04677000000, 0.01700000000, 0.00000000000],
    [0.01135916000, 0.00410200000, 0.00000000000], [0.00289932700, 0.00104700000, 0.00000000000],
    [0.00069007860, 0.00024920000, 0.00000000000], [0.00016615050, 0.00006000000, 0.00000000000],
    [0.00004150994, 0.00001499000, 0.00000000000]])
_SS_QUAD_NODES = np.array(
    [0.006811185292, 0.03614807107, 0.09004346519, 0.1706680068, 0.2818362161, 0.4303406404, 0.6296271457, 0.9145252695]
)
_SS_QUAD_WEIGHTS = np.array(
    [0.01750893642, 0.04135477391, 0.06678839063, 0.09507698807, 0.1283416365, 0.1707430204, 0.2327233347, 0.3562490486]
)


def _ss_densities(height_m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rayleigh, Mie and ozone density factors at a height above sea level (metres)."""
    return (
        np.exp(-height_m / _SS_RAYLEIGH_SCALE),
        np.exp(-height_m / _SS_MIE_SCALE),
        np.maximum(0.0, 1.0 - np.abs(height_m - 25000.0) / 15000.0),
    )


def _ss_atmosphere_distance(pos: np.ndarray, direction: np.ndarray) -> np.ndarray:
    """Distance (m) from ``pos`` (..., 3) along unit ``direction`` (..., 3) to the top of the atmosphere."""
    b = 2.0 * np.sum(direction * pos, axis=-1)
    c = np.sum(pos * pos, axis=-1) - _SS_ATMOSPHERE_RADIUS**2
    return (-b + np.sqrt(b * b - 4.0 * c)) / 2.0


def _ss_optical_depth(pos: np.ndarray, direction: np.ndarray) -> np.ndarray:
    """``ray_optical_depth``: (Rayleigh, Mie, ozone) optical depth factors (m) from ``pos`` to space, shape (..., 3)."""
    length = _ss_atmosphere_distance(pos, direction)
    depth = np.zeros((*length.shape, 3))
    for node, weight in zip(_SS_QUAD_NODES, _SS_QUAD_WEIGHTS, strict=True):
        p = pos + (node * length)[..., None] * direction
        height = np.sqrt(np.sum(p * p, axis=-1)) - _SS_EARTH_RADIUS
        r, m, o = _ss_densities(height)
        depth[..., 0] += r * weight
        depth[..., 1] += m * weight
        depth[..., 2] += o * weight
    return depth * length[..., None]


def _ss_phases(mu: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    g, g2 = _SS_MIE_G, _SS_MIE_G * _SS_MIE_G
    rayleigh = (0.1875 / np.pi) * (1.0 + mu * mu)
    mie = (3.0 * (1.0 - g2) * (1.0 + mu * mu)) / (8.0 * np.pi * (2.0 + g2) * (1.0 + g2 - 2.0 * g * mu) ** 1.5)
    return rayleigh, mie


# (direction, step) cells per vectorised block. Big enough that numpy's loops, which release the GIL, dominate
# Python's overhead (tiles are built in threads); small enough to stay in cache. Measured on 64-tile table builds.
_SS_CELLS = 16384
_MS_CELLS = 32768
_MU_NODES = 48  # see _phase_free_sums
_ROWS_CACHE_MAX = 512  # per-elevation data is cached across calls (table tiles share it) for up to this many elevations
_SS_NODES_MIN_SUN_RAD = np.radians(0.5)


def _blocks(rows: int, cols: int, steps: int, cells: int):
    """Yield (row slice, column slice) blocks of a (rows, cols) direction grid, about ``cells / steps`` each."""
    cols_per = max(1, min(cols, cells // steps))
    rows_per = max(1, cells // (cols_per * steps))
    for r in range(0, rows, rows_per):
        for c in range(0, cols, cols_per):
            yield slice(r, r + rows_per), slice(c, c + cols_per)


def _exact_sums(core, inv: np.ndarray, mu: np.ndarray) -> np.ndarray:
    """``core`` at each (elevation index, mu) pair exactly, shape (n, 9). Directions of the same elevation are grouped
    into the rows of a grid (rows of equal length together), so per-elevation data is shared, not copied per direction."""
    order = np.argsort(inv, kind="stable")
    rows, start, counts = np.unique(inv[order], return_index=True, return_counts=True)
    out = np.empty((mu.size, 9))
    for count in np.unique(counts):
        sel = np.flatnonzero(counts == count)
        idx = order[start[sel, None] + np.arange(count)]  # (rows of this length, count) original positions
        out[idx.ravel()] = core(rows[sel], mu[idx]).reshape(-1, 9)
    return out


def _phase_free_sums(
    core, inv: np.ndarray, mu: np.ndarray, lo: np.ndarray, hi: np.ndarray, use_nodes: bool
) -> np.ndarray:
    """``core(k, mu) -> (R, M, 9)`` (three XYZ sums, phase functions not applied) for elevation indices ``k`` (R,) and
    mu = cos(view, sun) (R, M), evaluated for directions with elevation index ``inv`` and mu ``mu``, shape (n, 9).

    For a fixed view elevation and sun, the sums along the view ray depend on the azimuth only through mu, and smoothly
    (the sharp aerosol forward peak is in the phase function, applied afterwards, exactly). With ``use_nodes``, an
    elevation with more than ``_MU_NODES`` directions (a table row) is evaluated at ``_MU_NODES`` mu values evenly
    spanning the elevation's whole azimuth range, ``lo`` (azimuth pi) to ``hi`` (azimuth 0), and interpolated linearly,
    about 5x faster for a 256-column row; others are evaluated exactly. The nodes depend only on the elevation and the
    sun, never on the rest of the call, so a direction gets the same value in any call that makes its row dense.
    Measured against exact evaluation on 256 x 128 grids (largest error over a pixel's channels, relative to its
    brightest channel): multiple scattering at most 0.62% with the sun below the horizon (the Earth's shadow edge),
    0.02% from 0.5 degrees up; single scattering 0.08% from 0.5 degrees up, but far worse below the horizon (each
    segment's shadow test is a step in mu), so single scattering only uses nodes with the sun 0.5 degrees up or more."""
    counts = np.bincount(inv, minlength=lo.size)
    dense = counts > _MU_NODES if use_nodes else np.zeros(lo.size, dtype=bool)
    if not dense.any():
        return _exact_sums(core, inv, mu)
    out = np.empty((mu.size, 9))
    sparse_q = ~dense[inv]
    if sparse_q.any():
        out[sparse_q] = _exact_sums(core, inv[sparse_q], mu[sparse_q])
    dense_rows = np.flatnonzero(dense)
    node_mu = lo[dense_rows, None] + (hi - lo)[dense_rows, None] * np.linspace(0.0, 1.0, _MU_NODES)
    nodes = core(dense_rows, node_mu)  # (dense rows, nodes, 9)
    row_pos = np.zeros(lo.size, dtype=np.int64)
    row_pos[dense_rows] = np.arange(dense_rows.size)
    q = np.flatnonzero(dense[inv])
    k = inv[q]
    span = (hi - lo)[k]
    pos = np.where(span > 0.0, (mu[q] - lo[k]) / np.where(span > 0.0, span, 1.0) * (_MU_NODES - 1), 0.0)
    i0 = np.clip(np.floor(pos).astype(np.int64), 0, _MU_NODES - 2)
    f = (pos - i0)[:, None]
    rp = row_pos[k]
    out[q] = nodes[rp, i0] * (1.0 - f) + nodes[rp, i0 + 1] * f
    return out


def _mu_range(ce: np.ndarray, se: np.ndarray, cs: float, ss: float) -> tuple[np.ndarray, np.ndarray]:
    """mu = cos(view, sun) at azimuth pi and 0 from the sun, for view elevations with cosines/sines ``ce``/``se``."""
    return -ce * cs + se * ss, ce * cs + se * ss


@lru_cache(maxsize=8)
def _ss_rows(params: AtmosphereParams, elev_bytes: bytes) -> dict:
    """Single scattering's sun-independent data per view elevation (float64 bytes of the distinct elevations)."""
    ue = np.frombuffer(elev_bytes)
    altitude = min(max(params.altitude_m, 1.0), 59999.0)
    r0 = _SS_EARTH_RADIUS + altitude
    scale = np.array([params.air_density, params.aerosol_density, params.ozone_density])
    se, ce = np.sin(ue), np.cos(ue)
    b = 2.0 * r0 * se
    seg = (-b + np.sqrt(b * b - 4.0 * (r0 * r0 - _SS_ATMOSPHERE_RADIUS**2))) / 2.0 / _SS_STEPS  # (m,)
    t = (np.arange(_SS_STEPS) + 0.5) * seg[:, None]  # segment midpoints, (m, steps)
    r = np.sqrt(r0 * r0 + 2.0 * r0 * se[:, None] * t + t * t)  # |P|
    density = np.stack(_ss_densities(r - _SS_EARTH_RADIUS), axis=-1) * scale  # (m, steps, 3)
    depth = np.cumsum(density * seg[:, None, None], axis=1)  # optical depth up to and including each segment
    return {
        "r0": r0, "se": se, "ce": ce, "t": t, "r": r,
        "r2_minus_earth2": (r * r - _SS_EARTH_RADIUS**2).astype(np.float32),
        "depth": np.moveaxis(depth, -1, 0).astype(np.float32),  # (3, m, steps)
        "w_rm": (density[..., 0:2] * seg[:, None, None]).astype(np.float32),  # (m, steps, 2): Rayleigh, Mie
    }


_SS_TO_XYZ_R = ((_SS_IRRADIANCE * _SS_RAYLEIGH_COEFF)[:, None] * _SS_CMF_XYZ * _SS_STEP_LAMBDA).astype(np.float32)
_SS_TO_XYZ_M = ((_SS_IRRADIANCE * _SS_MIE_COEFF)[:, None] * _SS_CMF_XYZ * _SS_STEP_LAMBDA).astype(np.float32)
_SS_EXT = np.stack(
    [_SS_RAYLEIGH_COEFF, np.full_like(_SS_RAYLEIGH_COEFF, 1.11 * _SS_MIE_COEFF), _SS_OZONE_COEFF]
).astype(np.float32)  # (3 densities, wavelengths)
_SS_NEG_EXT = -_SS_EXT
_SS_QUAD_NODES_32 = _SS_QUAD_NODES.astype(np.float32)
_SS_QUAD_WEIGHTS_32 = _SS_QUAD_WEIGHTS.astype(np.float32)
_SS_EARTH2_32 = np.float32(_SS_EARTH_RADIUS**2)
_SS_MIN_HEIGHT = -5e4  # m: a path to the sun this deep in the Earth is black anyway; keeps float32 densities finite


def _ss_sky_xyz(params: AtmosphereParams, sun_elevation_rad: float, elev: np.ndarray, az: np.ndarray) -> np.ndarray:
    """``single_scattering`` + ``spec_to_xyz`` for view directions at or above the horizon (flat arrays), shape (n, 3).

    Vectorised by structure: heights, densities and view-ray optical depth depend on the view elevation only, so they
    are computed once per distinct elevation (and cached across calls); the azimuth and the sun enter through
    mu = cos(view, sun), which fixes the cosine between each segment's position and the sun. The sun's optical depth
    keeps Blender's 8-node quadrature. View-ray geometry is float64; quadrature heights (computed without cancellation),
    densities, attenuation and sums are float32, as in Blender.
    A path to the sun through the Earth (Blender only tests that when the sun is below the world horizon) is clamped
    to ``_SS_MIN_HEIGHT``: its attenuation still underflows to 0, as in Blender.
    """
    ss, cs = np.sin(sun_elevation_rad), np.cos(sun_elevation_rad)
    scale = np.array([params.air_density, params.aerosol_density, params.ozone_density], dtype=np.float32)
    ue, inv = np.unique(elev, return_inverse=True)
    rows = (_ss_rows if ue.size <= _ROWS_CACHE_MAX else _ss_rows.__wrapped__)(params, ue.tobytes())
    r0, t_rows, r_rows = rows["r0"], rows["t"], rows["r"]

    def core(k: np.ndarray, mu: np.ndarray) -> np.ndarray:
        out = np.zeros((*mu.shape, 9))
        for rs, cs_ in _blocks(*mu.shape, _SS_STEPS, _SS_CELLS):
            kk = k[rs]
            rk = r_rows[kk][:, None]  # (r, 1, steps)
            p_dot_sun = r0 * ss + t_rows[kk][:, None] * mu[rs, cs_][..., None]  # (r, c, steps)
            # ray_optical_depth(P, sun): distance to the top of the atmosphere, then the quadrature along it
            bl = 2.0 * p_dot_sun
            length = (-bl + np.sqrt(bl * bl - 4.0 * (rk * rk - _SS_ATMOSPHERE_RADIUS**2))) / 2.0
            shape = length.shape
            # surface_intersection: only a downward (world z) sun can be blocked, and blocked cells are black. When
            # most cells are blocked (deep twilight) only the lit ones are evaluated; otherwise blocked ones are masked.
            blocked = (bl * bl - 4.0 * (rk * rk - _SS_EARTH_RADIUS**2) >= 0.0) if ss < 0.0 else None
            cells = np.flatnonzero(~blocked) if blocked is not None and blocked.mean() > 0.5 else None

            def lit(a: np.ndarray, shape: tuple = shape, cells: np.ndarray | None = cells) -> np.ndarray:
                flat = np.broadcast_to(a, shape).ravel()
                return flat if cells is None else flat[cells]

            # Quadrature heights in float32 without cancellation: |P + d sun|^2 - R^2 = (|P|^2 - R^2) + d (2 P.sun + d).
            # Arrays are flat over the (lit) cells with the quadrature node and wavelength axes first, so numpy's inner
            # loops run over whole blocks (and the small contractions use einsum: BLAS is much slower at these shapes).
            length32 = lit(length).astype(np.float32)
            d = _SS_QUAD_NODES_32[:, None] * length32  # (8, cells)
            x = d * (lit(bl).astype(np.float32) + d)
            x += lit(rows["r2_minus_earth2"][kk][:, None])
            h = x / (np.sqrt(np.maximum(x + _SS_EARTH2_32, 0.0)) + np.float32(_SS_EARTH_RADIUS))
            np.maximum(h, np.float32(_SS_MIN_HEIGHT), out=h)
            light_r = np.einsum("j,jn->n", _SS_QUAD_WEIGHTS_32, np.exp(h * np.float32(-1.0 / _SS_RAYLEIGH_SCALE)))
            light_m = np.einsum("j,jn->n", _SS_QUAD_WEIGHTS_32, np.exp(h * np.float32(-1.0 / _SS_MIE_SCALE)))
            ozone = np.abs(h - np.float32(25000.0), out=h)
            ozone *= np.float32(-1.0 / 15000.0)
            ozone += np.float32(1.0)
            light_o = np.einsum("j,jn->n", _SS_QUAD_WEIGHTS_32, np.maximum(ozone, np.float32(0.0), out=ozone))
            total = np.empty((3, length32.size), dtype=np.float32)
            for j, light in enumerate((light_r, light_m, light_o)):
                np.multiply(light, length32, out=total[j])
                total[j] *= scale[j]
                total[j] += lit(rows["depth"][j, kk][:, None])
            if blocked is not None and cells is None:
                total[0][blocked.ravel()] = np.float32(1e30)  # exp(-1e30 * extinction) = 0
            attenuation = np.einsum("jw,jn->wn", _SS_NEG_EXT, total)  # (wavelengths, cells)
            np.exp(attenuation, out=attenuation)
            if cells is not None:
                full = np.zeros((attenuation.shape[0], length.size), dtype=np.float32)
                full[:, cells] = attenuation
                attenuation = full
            # sum over the view-ray segments with Rayleigh and Mie weights: (wavelengths, r, c, 2)
            spectra = np.matmul(attenuation.reshape(-1, *shape), rows["w_rm"][kk])
            n = shape[0] * shape[1]
            out[rs, cs_, 0:3] = (spectra[..., 0].reshape(-1, n).T @ _SS_TO_XYZ_R).reshape(*shape[:2], 3)
            out[rs, cs_, 3:6] = (spectra[..., 1].reshape(-1, n).T @ _SS_TO_XYZ_M).reshape(*shape[:2], 3)
        return out

    mu = rows["ce"][inv] * np.cos(az) * cs + rows["se"][inv] * ss  # cos(view, sun) with the sun at azimuth 0
    lo, hi = _mu_range(rows["ce"], rows["se"], cs, ss)
    sums = _phase_free_sums(core, inv, mu, lo, hi, use_nodes=sun_elevation_rad >= _SS_NODES_MIN_SUN_RAD)
    phase_r, phase_m = _ss_phases(mu)
    return phase_r[:, None] * sums[:, 0:3] + phase_m[:, None] * sums[:, 3:6]


_TEX_W, _TEX_H = 512, 256  # the node's sky texture (scene/image_sky.cpp)


def _ss_sky(params: AtmosphereParams, sun_elevation_rad: float, elev: np.ndarray, az: np.ndarray) -> np.ndarray:
    """Single scattering as Cycles shows it: read from Blender's 512 x 256 texture with its exact texel positions.

    ``SKY_single_scattering_precompute_texture`` stores row y at elevation pi/2 * (y / 128 - 1)^2 and column x at
    longitude 2 pi x / 512 - pi (mirrored), half a texel off from where ``sky_radiance_nishita`` reads them, so near the
    zenith the shift reaches 0.7 degrees; rows below the horizon hold the horizon row faded out. Only the texels the
    queries touch are computed, then bilinearly interpolated with EXTEND, as Cycles' linear image lookup does.
    """
    half_w, half_h = _TEX_W // 2, _TEX_H // 2
    cx = (half_w - 0.5) + az * (_TEX_W / (2.0 * np.pi))  # the sun is at u = 0.5; take the mirror side x >= 256
    v = np.sign(elev) * np.sqrt(np.abs(elev) * (2.0 / np.pi)) * 0.5 + 0.5
    cy = v * _TEX_H - 0.5
    x0, y0 = np.floor(cx), np.floor(cy)
    fx, fy = cx - x0, cy - y0
    x0 = x0.astype(np.int64)
    y0 = y0.astype(np.int64)
    xs = (np.clip(x0, 0, _TEX_W - 1), np.clip(x0 + 1, 0, _TEX_W - 1))
    ys = (np.clip(y0, 0, _TEX_H - 1), np.clip(y0 + 1, 0, _TEX_H - 1))

    def column(x: np.ndarray) -> np.ndarray:  # texel column -> 1..256, the column's distance from the sun
        return np.where(x >= half_w, x - (half_w - 1), half_w - x)

    def row_elevation(y: np.ndarray) -> np.ndarray:
        return (np.pi / 2) * (y / half_h - 1.0) ** 2

    # the texels needed: (row at or above the horizon, column); rows below use the horizon row
    keys = np.concatenate([np.maximum(y, half_h) * (half_w + 1) + column(x) for y in ys for x in xs])
    uniq, where = np.unique(keys, return_inverse=True)
    values = _ss_sky_xyz(
        params,
        sun_elevation_rad,
        row_elevation(uniq // (half_w + 1)),
        (uniq % (half_w + 1)) * (2.0 * np.pi / _TEX_W),
    )
    out = np.zeros((elev.size, 3))
    n = elev.size
    for i, (y, wy) in enumerate(((ys[0], 1.0 - fy), (ys[1], fy))):
        z = np.sin(row_elevation(y))  # below the horizon the texture mirrors the elevation into the fade
        fade = np.where(y >= half_h, 1.0, np.where(z < 0.4, (1.0 - 2.5 * z) ** 3, 0.0))
        for j, wx in enumerate((1.0 - fx, fx)):
            idx = where[(2 * i + j) * n : (2 * i + j + 1) * n]
            out += values[idx] * (wy * wx * fade)[:, None]
    return out


def _ss_sun_xyz(params: AtmosphereParams, elevation_rad: float, solid_angle: float) -> np.ndarray:
    altitude = min(max(params.altitude_m, 1.0), 59999.0)
    origin = np.array([0.0, 0.0, _SS_EARTH_RADIUS + altitude])
    direction = np.array([np.cos(elevation_rad), 0.0, np.sin(elevation_rad)])
    depth = _ss_optical_depth(origin, direction)
    tau = _SS_RAYLEIGH_COEFF * depth[0] * params.air_density + 1.11 * _SS_MIE_COEFF * depth[1] * params.aerosol_density
    spectrum = _SS_IRRADIANCE * np.exp(-tau) / solid_angle
    return spectrum @ _SS_CMF_XYZ * _SS_STEP_LAMBDA


# ---------------------------------------------------------------------------------------------------------------------
# Multiple scattering (sky_multiple_scattering.cpp). Lengths in kilometres; 4 spectral samples (630, 560, 490, 430 nm).
# ---------------------------------------------------------------------------------------------------------------------
_MS_GROUND_ALBEDO = 0.3
_MS_G = 0.8
_MS_EARTH_RADIUS = 6371.0
_MS_ATMOSPHERE_THICKNESS = 100.0
_MS_ATMOSPHERE_RADIUS = _MS_EARTH_RADIUS + _MS_ATMOSPHERE_THICKNESS
_MS_TRANSMITTANCE_STEPS = 64
_MS_IN_SCATTERING_STEPS = 64
_MS_LUT_X, _MS_LUT_Y = 256, 64
_MS_SUN_IRRADIANCE = np.array([1.679, 1.828, 1.986, 1.307])
_MS_MOLECULAR_SCATTERING_BASE = np.array([6.605e-3, 1.067e-2, 1.842e-2, 3.156e-2])
_MS_OZONE_CROSS_SECTION = np.array([3.472e-25, 3.914e-25, 1.349e-25, 11.03e-27])
_MS_OZONE_MEAN_DOBSON = 334.5
_MS_AEROSOL_ABSORPTION_CS = np.array([2.8722e-24, 4.6168e-24, 7.9706e-24, 1.3578e-23])
_MS_AEROSOL_SCATTERING_CS = np.array([1.5908e-22, 1.7711e-22, 2.0942e-22, 2.4033e-22])
_MS_AEROSOL_BASE_DENSITY = 1.3681e20
_MS_AEROSOL_BACKGROUND_DENSITY = 2e6
_MS_AEROSOL_HEIGHT_SCALE = 0.73
_MS_SPECTRAL_XYZ = np.array(
    [
        [53.386917738564668023, 22.981337506691024754, 0.0],
        [43.904844466369358263, 71.347795700053393866, 0.102506867965741307],
        [1.6137278251608962005, 18.422960591455485011, 31.742921188390805758],
        [20.762668673810577145, 2.3614213523314368527, 110.48009643252140334],
    ]
)
_MS_MS_FIT = 0.02 * np.array([0.217, 0.347, 0.594, 1.0])


def _ms_coefficients(altitude_km: np.ndarray, air: float, aerosol: float, ozone: float):
    """(scattering_molecular, scattering_aerosol, extinction) per km at an altitude, each shape (..., 4)."""
    h = altitude_km[..., None]
    aerosol_density = (
        _MS_AEROSOL_BASE_DENSITY
        * (np.exp(-h / _MS_AEROSOL_HEIGHT_SCALE) + _MS_AEROSOL_BACKGROUND_DENSITY / _MS_AEROSOL_BASE_DENSITY)
        * aerosol
    )
    aer_abs = _MS_AEROSOL_ABSORPTION_CS * aerosol_density
    aer_sca = _MS_AEROSOL_SCATTERING_CS * aerosol_density
    log_h = np.log(np.maximum(h, 1e-4))
    ozone_density = 3.78547397e20 * np.exp(-((log_h - 3.22261) ** 2) * 5.55555555 - log_h)
    mol_abs = _MS_OZONE_CROSS_SECTION * _MS_OZONE_MEAN_DOBSON * ozone_density * ozone
    mol_sca = _MS_MOLECULAR_SCATTERING_BASE * np.exp(-0.07771971 * h**1.16364243) * air
    return mol_sca, aer_sca, aer_abs + aer_sca + mol_abs + mol_sca


def _ray_sphere(pos: np.ndarray, direction: np.ndarray, radius: float) -> np.ndarray:
    """sky_math.h ``ray_sphere_intersection``: distance to the sphere, -1 when missed or behind."""
    b = np.sum(pos * direction, axis=-1)
    c = np.sum(pos * pos, axis=-1) - radius * radius
    d = b * b - c
    sq = np.sqrt(np.maximum(d, 0.0))
    t = np.where(d >= b * b, -b + sq, -b - sq)
    return np.where(((c > 0.0) & (b > 0.0)) | (d < 0.0), -1.0, t)


@lru_cache(maxsize=1)
def _ms_depth_luts() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Optical depth to the sun of the air, aerosol and ozone alone at density 1, each (64 altitudes, 256 sun zenith
    cosines, 4). Extinction is linear in the three densities, so these never change: one 0.2 s build per session serves
    every atmosphere."""
    u = np.arange(_MS_LUT_X) / (_MS_LUT_X - 1)
    v = np.arange(_MS_LUT_Y) / (_MS_LUT_Y - 1)
    cos_theta = (u * 2.0 - 1.0)[None, :]
    radius = (_MS_EARTH_RADIUS + v * _MS_ATMOSPHERE_THICKNESS)[:, None] * np.ones_like(cos_theta)
    sin_theta = np.sqrt(1.0 - cos_theta * cos_theta) * np.ones_like(radius)
    cos_theta = cos_theta * np.ones_like(radius)
    origin = np.stack([np.zeros_like(radius), np.zeros_like(radius), radius], axis=-1)
    sun = np.stack([-sin_theta, np.zeros_like(radius), cos_theta], axis=-1)
    t_step = _ray_sphere(origin, sun, _MS_ATMOSPHERE_RADIUS) / _MS_TRANSMITTANCE_STEPS
    depths = tuple(np.zeros((*radius.shape, 4)) for _ in range(3))
    for step in range(_MS_TRANSMITTANCE_STEPS):
        t = (step + 0.5) * t_step
        # |origin + sun * t| with origin on the z axis
        dist = np.sqrt(radius * radius + 2.0 * radius * cos_theta * t + t * t)
        altitude = np.maximum(dist - _MS_EARTH_RADIUS, 0.0)
        for depth, densities in zip(depths, ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), strict=True):
            depth += _ms_coefficients(altitude, *densities)[2] * t_step[..., None]
    return depths


@lru_cache(maxsize=16)
def _ms_transmittance_lut(air: float, aerosol: float, ozone: float) -> np.ndarray:
    """``precompute_lut``: transmittance to the sun, shape (64 altitudes, 256 sun zenith cosines, 4)."""
    d_air, d_aerosol, d_ozone = _ms_depth_luts()
    return np.exp(-(d_air * air + d_aerosol * aerosol + d_ozone * ozone))


def _ms_sun_direction(elevation_rad: float) -> np.ndarray:
    c = np.cos(np.pi / 2 - elevation_rad)
    return np.array([-np.sqrt(1.0 - c * c), 0.0, c])


@lru_cache(maxsize=8)
def _ms_rows(params: AtmosphereParams, elev_bytes: bytes) -> dict:
    """Multiple scattering's sun-independent data per view elevation (float64 bytes of the distinct elevations).

    Per (elevation, step): the step's distance and radius, its transmittance-table row pair, and the step weights
    folded with the spectral-to-XYZ matrix (elevations, steps x 4 spectral channels, XYZ)."""
    ue = np.frombuffer(elev_bytes)
    air, aerosol, ozone = params.air_density, params.aerosol_density, params.ozone_density
    lut = _ms_transmittance_lut(air, aerosol, ozone)  # (64, 256, 4)
    altitude_km = min(max(params.altitude_m, 1.0), 99999.0) / 1000.0
    r0 = _MS_EARTH_RADIUS + altitude_km
    se, ce = np.sin(ue), np.cos(ue)
    origin = np.array([0.0, 0.0, r0])
    # Distances depend on the elevation only. They are computed in float32 like Blender: near the ground,
    # |origin|^2 - radius^2 cancels badly (r0 = 6371.001 km at the 1 m minimum altitude: 12.0 instead of 12.74 in float32),
    # which makes Blender's ground about 6% darker at altitude 0; float64 would not reproduce the node.
    ray0 = np.stack([ce, np.zeros_like(ce), se], axis=-1).astype(np.float32)
    origin32 = origin.astype(np.float32)
    atmos = _ray_sphere(origin32, ray0, np.float32(_MS_ATMOSPHERE_RADIUS)).astype(float)
    ground = _ray_sphere(origin32, ray0, np.float32(_MS_EARTH_RADIUS)).astype(float)
    dt = np.where(ground < 0.0, atmos, ground) / _MS_IN_SCATTERING_STEPS  # (m,)
    t = (np.arange(_MS_IN_SCATTERING_STEPS) + 0.5) * dt[:, None]  # (m, steps)
    dist = np.sqrt(r0 * r0 + 2.0 * r0 * se[:, None] * t + t * t)
    altitude = np.maximum(dist - _MS_EARTH_RADIUS, 0.0)
    normalized = altitude / _MS_ATMOSPHERE_THICKNESS
    mol_sca, aer_sca, ext = _ms_coefficients(altitude, air, aerosol, ozone)  # (m, steps, 4)
    step_t = np.exp(-dt[:, None, None] * ext)
    before = np.cumprod(np.concatenate([np.ones_like(step_t[:, :1]), step_t[:, :-1]], axis=1), axis=1)
    weight = before * (1.0 - step_t) / np.maximum(ext, 1e-7) * _MS_SUN_IRRADIANCE  # S_int / S, times the sun
    w_mol, w_aer = weight * mol_sca, weight * aer_sca
    w_ms = w_mol + w_aer
    # transmittance-table rows for each step's altitude (lookup_transmittance's y), and the ground-bounce factor
    yv = (_MS_LUT_Y - 1) * np.clip(normalized, 0.0, 1.0)
    y1 = yv.astype(np.int64)
    y2 = np.minimum(y1 + 1, _MS_LUT_Y - 1)
    fy = yv - y1
    sun_col = lut[:, -1]  # lookup_transmittance_to_sun reads the cos = 1 column
    t_sun_at_sample = sun_col[y1] * (1.0 - fy[..., None]) + sun_col[y2] * fy[..., None]
    omega = 2.0 * np.pi * (1.0 - np.sqrt(np.maximum(1.0 - (_MS_EARTH_RADIUS / dist) ** 2, 0.0)))
    ground_k = (
        (1.0 / (4.0 * np.pi)) * omega[..., None] * (_MS_GROUND_ALBEDO / np.pi) * (sun_col[0] / t_sun_at_sample)
    )  # times T_to_ground(cos) * cos gives L_ground
    w_ground = w_ms * ground_k  # times T_to_ground(cos) * cos

    def to_xyz(w: np.ndarray) -> np.ndarray:  # (m, steps, 4) -> (m, steps * 4, 3): each (step, channel)'s XYZ
        return (w[..., None] * _MS_SPECTRAL_XYZ).reshape(w.shape[0], -1, 3).astype(np.float32)

    return {
        "r0": r0, "se": se, "ce": ce, "t": t, "dist": dist,
        "row1": y1 * _MS_LUT_X, "row2": y2 * _MS_LUT_X, "fy": fy.astype(np.float32),
        "w_ma": np.concatenate([to_xyz(w_mol), to_xyz(w_aer)], axis=-1),  # (m, steps * 4, 6)
        "w_g": to_xyz(w_ground),  # (m, steps * 4, 3)
        "fit": ((w_ms * _MS_MS_FIT) @ _MS_SPECTRAL_XYZ).astype(np.float32),  # (m, steps, 3): times the fit's factor
        "lut": lut.reshape(-1, 4).astype(np.float32),  # (64 * 256, 4)
        "lut0": lut[0].astype(np.float32),  # (256, 4): lookup_transmittance_at_ground
    }


def _ms_sky_xyz(params: AtmosphereParams, sun_elevation_rad: float, elev: np.ndarray, az: np.ndarray) -> np.ndarray:
    """``get_inscattering`` + ``spectral_to_xyz`` for any view direction (flat arrays), shape (n, 3).

    Vectorised by structure, as ``_ss_sky_xyz``: everything along a view ray but the sun lookups depends on the view
    elevation only (computed once per distinct elevation and cached across calls), and the phase functions factor out
    of the sum over steps, so per (direction, step) only the transmittance-table lookups and the multiple-scattering
    fit remain. Same arithmetic as Blender's loop; the lookups and sums run in float32, as in Blender.
    """
    sun = _ms_sun_direction(sun_elevation_rad)
    ss, cs = sun[2], -sun[0]
    ue, inv = np.unique(elev, return_inverse=True)
    rows = (_ms_rows if ue.size <= _ROWS_CACHE_MAX else _ms_rows.__wrapped__)(params, ue.tobytes())
    r0, t_rows, dist_rows, lut, lut0 = rows["r0"], rows["t"], rows["dist"], rows["lut"], rows["lut0"]

    def core(k: np.ndarray, mu: np.ndarray) -> np.ndarray:
        out = np.empty((*mu.shape, 9))
        for rs, cs_ in _blocks(*mu.shape, _MS_IN_SCATTERING_STEPS, _MS_CELLS):
            kk = k[rs]
            # dot(zenith at each step's sample, sun), (r, c, steps)
            c = (r0 * ss + t_rows[kk][:, None] * mu[rs, cs_][..., None]) / dist_rows[kk][:, None]
            x = (_MS_LUT_X - 1) * np.clip(c * 0.5 + 0.5, 0.0, 1.0)  # lookup_transmittance
            x1 = x.astype(np.intp)
            x2 = np.minimum(x1 + 1, _MS_LUT_X - 1)
            fx = (x - x1).astype(np.float32)
            row1, row2 = rows["row1"][kk][:, None], rows["row2"][kk][:, None]
            # bilinear transmittance to the sun, (r, c, steps, 4): gathers of whole 4-channel rows are the fast kind
            fx4 = fx[..., None]
            lo = lut.take(row1 + x1, axis=0)
            lo += (lut.take(row1 + x2, axis=0) - lo) * fx4
            hi = lut.take(row2 + x1, axis=0)
            hi += (lut.take(row2 + x2, axis=0) - hi) * fx4
            t_sun = lo
            t_sun += (hi - lo) * rows["fy"][kk][:, None, :, None]
            c32 = c.astype(np.float32)
            t_ground = lut0.take(x1, axis=0)
            t_ground += (lut0.take(x2, axis=0) - t_ground) * fx4
            t_ground *= c32[..., None]
            fit = 1.0 / (1.0 + 5.0 * np.exp(np.float32(-17.92) * c32))
            n_r, n_c = c.shape[:2]
            out[rs, cs_, 0:6] = np.matmul(t_sun.reshape(n_r, n_c, -1), rows["w_ma"][kk])
            out[rs, cs_, 6:9] = np.matmul(t_ground.reshape(n_r, n_c, -1), rows["w_g"][kk]) + np.matmul(
                fit, rows["fit"][kk]
            )
        return out

    mu = rows["ce"][inv] * np.cos(az) * cs + rows["se"][inv] * ss  # ray . sun, the sun at azimuth 0
    lo, hi = _mu_range(rows["ce"], rows["se"], cs, ss)
    sums = _phase_free_sums(core, inv, mu, lo, hi, use_nodes=True)
    cos_theta = -mu  # get_inscattering's dot(-ray_dir, sun_dir)
    mol_phase = (3.0 / 16.0 / np.pi) * (1.0 + cos_theta * cos_theta)
    den = 1.0 + _MS_G * _MS_G + 2.0 * _MS_G * cos_theta
    aer_phase = (1.0 / (4.0 * np.pi)) * (1.0 - _MS_G * _MS_G) / (den * np.sqrt(den))
    return mol_phase[:, None] * sums[:, 0:3] + aer_phase[:, None] * sums[:, 3:6] + sums[:, 6:9]


def _ms_sun_xyz(params: AtmosphereParams, elevation_rad: float, solid_angle: float) -> np.ndarray:
    """``get_sun_xyz``: transmittance computed directly (64 steps), not through the LUT."""
    altitude_km = min(max(params.altitude_m, 1.0), 99999.0) / 1000.0
    radius = _MS_EARTH_RADIUS + altitude_km
    sun = _ms_sun_direction(elevation_rad)
    origin = np.array([0.0, 0.0, radius])
    t_step = float(_ray_sphere(origin, sun, _MS_ATMOSPHERE_RADIUS)) / _MS_TRANSMITTANCE_STEPS
    t = (np.arange(_MS_TRANSMITTANCE_STEPS) + 0.5) * t_step
    dist = np.sqrt(radius * radius + 2.0 * radius * sun[2] * t + t * t)
    _, _, ext = _ms_coefficients(
        np.maximum(dist - _MS_EARTH_RADIUS, 0.0), params.air_density, params.aerosol_density, params.ozone_density
    )
    transmittance = np.exp(-np.sum(ext, axis=0) * t_step)
    return (_MS_SUN_IRRADIANCE * transmittance / solid_angle) @ _MS_SPECTRAL_XYZ


# ---------------------------------------------------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------------------------------------------------
def sky_radiance(
    params: AtmosphereParams,
    sun_elevation_rad: float,
    view_elevation_rad: np.ndarray,
    azimuth_from_sun_rad: np.ndarray,
) -> np.ndarray:
    """Sky radiance without the sun disc, linear RGB (``params.xyz_to_rgb``) at the node's scale, shape ``view.shape + (3,)``.

    ``view_elevation_rad`` and ``azimuth_from_sun_rad`` (radians, broadcast together) give view directions; below the
    horizon the result is the ground the node draws (single scattering: the horizon faded out; multiple scattering:
    the air between the viewer and the ground). Any azimuth is accepted: the sky is mirror-symmetric about the sun's
    vertical plane, so it is folded into 0..pi."""
    elev, az = np.broadcast_arrays(np.asarray(view_elevation_rad, float), np.asarray(azimuth_from_sun_rad, float))
    shape = elev.shape
    elev = np.clip(elev.ravel(), -np.pi / 2, np.pi / 2)
    az = np.abs((az.ravel() + np.pi) % (2.0 * np.pi) - np.pi)
    if params.multiple_scattering:
        xyz = _ms_sky_xyz(params, float(sun_elevation_rad), elev, az)
    else:
        xyz = _ss_sky(params, float(sun_elevation_rad), elev, az)
    return _xyz_to_rgb(xyz, params.xyz_to_rgb).reshape(*shape, 3)


def earth_intersection_angle(altitude_m: float) -> float:
    """``SKY_earth_intersection_angle``: how far below the horizon the Earth's limb is (radians)."""
    return float(np.pi / 2 - np.arcsin(_MS_EARTH_RADIUS / (_MS_EARTH_RADIUS + altitude_m / 1000.0)))


def sun_disc_edges(
    params: AtmosphereParams, sun_elevation_rad: float
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """The node's two sun pixels (``pixel_bottom``, ``pixel_top``): disc radiance at the bottom and top edge of the
    disc (sun size 0.545 degrees, intensity 1), linear RGB (``params.xyz_to_rgb``), sky not included.

    Cycles draws the disc at ``mix(bottom, top, y)`` with ``y = (view elevation - sun elevation) / size + 0.5``, times
    limb darkening, only where the view elevation is above the Earth's limb (``-earth_intersection_angle``), then adds
    the sky. Each edge is clamped to 0 on its own (Cycles clamps after adding the sky; ignored here). Zeros when the
    node draws no disc: the disc centre below the Earth's limb (or, for single scattering, the whole disc below the
    horizon). Single scattering evaluates an edge below the horizon at the horizon, like the node."""
    el = float(sun_elevation_rad)
    half = SUN_SIZE_RAD / 2.0
    zero = (0.0, 0.0, 0.0)
    if el <= -earth_intersection_angle(params.altitude_m):
        return zero, zero
    solid_angle = 2.0 * np.pi * (1.0 - np.cos(half))
    if params.multiple_scattering:
        bottom = _ms_sun_xyz(params, el - half, solid_angle)
        top = _ms_sun_xyz(params, el + half, solid_angle)
    else:
        if el + half <= 0.0:
            return zero, zero
        bottom = _ss_sun_xyz(params, max(el - half, 0.0), solid_angle)
        top = _ss_sun_xyz(params, max(el + half, 0.0), solid_angle)
    rgb = _xyz_to_rgb(np.stack([bottom, top]), params.xyz_to_rgb)
    return tuple(float(c) for c in rgb[0]), tuple(float(c) for c in rgb[1])  # type: ignore[return-value]


def sun_disc_radiance(params: AtmosphereParams, sun_elevation_rad: float) -> tuple[float, float, float]:
    """Radiance the node adds at the centre of the sun disc (sun size 0.545 degrees, intensity 1), linear RGB
    (``params.xyz_to_rgb``): the mean of ``sun_disc_edges``. Zeros when the node draws no disc."""
    bottom, top = sun_disc_edges(params, sun_elevation_rad)
    return tuple(0.5 * (b + t) for b, t in zip(bottom, top, strict=True))  # type: ignore[return-value]
