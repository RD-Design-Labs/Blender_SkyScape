"""Tests for skyscape.sky.skytable: tile spacing, the table layout and the reference lookup against the sky model.

The lookup is compared with ``sky_radiance`` evaluated directly at random directions (each its own elevation, so the
model takes its exact path, independent of the table's grid). Each table is built once per module (a few seconds).
"""

import math

import numpy as np
import pytest

from skyscape.sky import skytable
from skyscape.sky.skymodel import AtmosphereParams, sky_radiance

K = skytable.TILES_X * skytable.TILES_Y
# Relative error is |lookup - model| / max(model, floor), per RGB channel; the floor (node units, the same as
# test_skymodel's) keeps near-black channels of the deepest twilight tile from dominating the mean.
REL_FLOOR = 1e-4

PARAM_SETS = {
    "alt0-aer1": {"altitude_m": 0.0, "air_density": 1.0, "aerosol_density": 1.0, "ozone_density": 1.0},
    "alt2000-aer4": {"altitude_m": 2000.0, "air_density": 1.0, "aerosol_density": 4.0, "ozone_density": 1.0},
}
CASES = [(name, multiple) for name in PARAM_SETS for multiple in (False, True)]


def _params(name: str, multiple: bool) -> AtmosphereParams:
    return AtmosphereParams(multiple_scattering=multiple, **PARAM_SETS[name])


@pytest.fixture(scope="module", params=CASES, ids=[f"{'ms' if m else 'ss'}-{n}" for n, m in CASES])
def built(request):
    params = _params(*request.param)
    return params, skytable.build_table(params)


def _random_upper_directions(n: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Directions uniform on the upper hemisphere: (view elevation, azimuth from the sun), radians."""
    rng = np.random.default_rng(seed)
    return np.arcsin(rng.uniform(0.0, 1.0, n)), rng.uniform(0.0, 2.0 * np.pi, n)


def _lookup_errors(params, table, sun_deg: float, el: np.ndarray, az: np.ndarray) -> np.ndarray:
    """|lookup - model| / max(model, REL_FLOOR) per direction and RGB channel."""
    sun = math.radians(sun_deg)
    looked = skytable.lookup(table, sun, el, az, fade_per_deg=skytable.below_fade_per_deg(params))
    model = sky_radiance(params, sun, el, az)
    assert looked.shape == model.shape
    return np.abs(looked - model) / np.maximum(model, REL_FLOOR)


def test_tile_position_round_trips():
    for i in range(K - 1):
        assert skytable.tile_position(math.radians(skytable.tile_elevation_deg(i))) == pytest.approx(i, abs=1e-6)
    # the last tile sits on the upper clamp (K - 1 - 1e-4), which keeps the second tile of the blend inside the table
    top = skytable.tile_position(math.radians(skytable.tile_elevation_deg(K - 1)))
    assert top == pytest.approx(K - 1 - 1e-4, abs=1e-6)


def test_tile_elevations_span_the_range_densest_at_the_horizon():
    el = np.array([skytable.tile_elevation_deg(i) for i in range(K)])
    assert el[0] == pytest.approx(skytable.SUN_EL_MIN_DEG) and el[-1] == pytest.approx(skytable.SUN_EL_MAX_DEG)
    steps = np.diff(el)
    assert np.all(steps > 0.0)
    assert steps[np.argmin(np.abs(el[:-1]))] < steps[-1] / 10.0


def test_table_layout(built):
    params, table = built
    assert table.dtype == np.float32
    assert table.shape == (skytable.TILES_Y * skytable.TILE_H, skytable.TILES_X * skytable.TILE_W, 4)
    assert np.all(table[..., 3] == 1.0)
    assert np.all(np.isfinite(table)) and table[..., :3].min() >= math.log(skytable.LOG_FLOOR) - 1e-6
    # one texel: tile 41 (column 1, row 5 from the bottom; sun 24 degrees), in-tile column 10 and row 100 hold ln L at
    # their centres (a daylight tile: the model's single direction is exact, the table's row is interpolated in mu)
    i, col, row = 41, 10, 100
    v = (row + 0.5) / skytable.TILE_H
    s = 2.0 * v - 1.0
    el = math.copysign(s * s * math.pi / 2.0, s)
    az = (col + 0.5) / skytable.TILE_W * math.pi
    expected = sky_radiance(params, math.radians(skytable.tile_elevation_deg(i)), np.array([el]), np.array([az]))[0]
    texel = table[5 * skytable.TILE_H + row, skytable.TILE_W + col, :3]
    np.testing.assert_allclose(np.exp(texel), np.maximum(expected, skytable.LOG_FLOOR), rtol=2e-3)


@pytest.mark.parametrize("sun_deg", [0.8, 3.3, 9.7, 20.7, 47.1, 80.0])
def test_lookup_matches_the_model_between_tiles(built, sun_deg):
    params, table = built
    el, az = _random_upper_directions(2000, seed=3)
    rel = _lookup_errors(params, table, sun_deg, el, az)
    assert rel.mean() <= 0.01, f"mean {rel.mean():.4f}, p99 {np.percentile(rel, 99):.4f}"


# Twilight band, every 0.25 degrees, down to -17.75 (below the lowest tile, -12, the lookup fades that tile): multiple
# scattering is gated at the plan's 2% mean everywhere (measured worst 1.81%, alt 2000 m / aerosol 4 at -2.25 degrees;
# 1.57% at alt 0, -5.50; below -12 at most 0.94%). Single scattering cannot meet that with the plan's
# tile layout (ruling R7 keeps the layout): Blender's single-scattering twilight is not log-linear between tiles (its
# Earth-shadow test sweeps through the air), so even exact tiles blended in log space are far off mid-way. Its gate is a
# regression guard: measured worst 21.8% (alt 2000 m / aerosol 4 at -6.25 degrees; 20.8% at alt 0, same elevation).
TWILIGHT_SUN_DEG = np.arange(-17.75, -1.0 + 1e-9, 0.25)
TWILIGHT_GATE = {True: 0.02, False: 0.25}  # multiple_scattering -> mean relative error gate


def test_lookup_matches_the_model_through_twilight(built):
    params, table = built
    el, az = _random_upper_directions(500, seed=3)  # 500 directions: means within 0.1 points of 2000's
    means = np.array([_lookup_errors(params, table, s, el, az).mean() for s in TWILIGHT_SUN_DEG])
    gate = TWILIGHT_GATE[params.multiple_scattering]
    bad = {f"{s:g}": f"{m:.4f}" for s, m in zip(TWILIGHT_SUN_DEG, means, strict=True) if m > gate}
    assert not bad, f"mean error over {gate:.0%} at sun (deg): {bad}; worst {means.max():.4f}"


def test_lookup_outside_the_table_is_safe(built):
    params, table = built
    rate = skytable.below_fade_per_deg(params)
    el, az = _random_upper_directions(500, seed=5)
    for sun_deg in (-90.0, -30.0, 90.0):
        rgb = skytable.lookup(table, math.radians(sun_deg), el, az, fade_per_deg=rate)
        assert np.all(np.isfinite(rgb)) and np.all(rgb >= 0.0), sun_deg
    np.testing.assert_allclose(  # below the table: the lowest tile, faded
        skytable.lookup(table, math.radians(-30.0), el, az, fade_per_deg=rate),
        skytable.lookup(table, math.radians(skytable.SUN_EL_MIN_DEG), el, az, fade_per_deg=rate)
        * math.exp(rate * (-30.0 - skytable.SUN_EL_MIN_DEG)),
        rtol=1e-6,
    )


# Night below the table, against the model directly. Relative gate where the sky is above an absolute floor of 1e-5 node
# units (about a millionth of the daytime horizon, far under the night layer); at or under the floor the absolute
# difference must stay under it. Measured worst (multiple scattering): mean 5.5% at -25 degrees, 3.4% at -19 to -22.
# Single scattering is black below -14 and its last glow is under 3e-5 there, so its floor is 5e-5 (absolute only).
NIGHT_SUN_DEG = (-14.0, -16.0, -19.0, -22.0, -25.0)
NIGHT_ABS_FLOOR = {True: 1e-5, False: 5e-5}  # multiple_scattering -> absolute floor (node units)


@pytest.mark.parametrize("sun_deg", NIGHT_SUN_DEG)
def test_lookup_follows_the_model_into_the_night(built, sun_deg):
    params, table = built
    el, az = _random_upper_directions(500, seed=11)
    sun = math.radians(sun_deg)
    looked = skytable.lookup(table, sun, el, az, fade_per_deg=skytable.below_fade_per_deg(params))
    model = sky_radiance(params, sun, el, az)
    floor = NIGHT_ABS_FLOOR[params.multiple_scattering]
    lit = model > floor
    assert np.all(np.abs(looked - model)[~lit] <= floor), float(np.abs(looked - model)[~lit].max(initial=0.0))
    if lit.any():
        rel = np.abs(looked - model)[lit] / model[lit]
        assert rel.mean() <= 0.07, f"mean {rel.mean():.4f}, p99 {np.percentile(rel, 99):.4f}"


def test_lookup_on_a_tile_returns_its_texel_centres(built):
    """At a tile's own sun elevation and a texel centre the lookup is the stored value, no blending."""
    params, table = built
    i, col, row = 37, 200, 90
    v = (row + 0.5) / skytable.TILE_H
    s = 2.0 * v - 1.0
    el = np.array([math.copysign(s * s * math.pi / 2.0, s)])
    az = np.array([(col + 0.5) / skytable.TILE_W * math.pi])
    tx, ty = i % skytable.TILES_X, i // skytable.TILES_X
    texel = table[ty * skytable.TILE_H + row, tx * skytable.TILE_W + col, :3]
    got = skytable.lookup(table, math.radians(skytable.tile_elevation_deg(i)), el, az, fade_per_deg=skytable.below_fade_per_deg(params))[0]
    np.testing.assert_allclose(got, np.exp(texel), rtol=1e-4)


def test_table_key_is_stable_and_rounded():
    a = AtmosphereParams(1000.0, 1.0, 1.0, 1.0, True)
    assert skytable.table_key(a) == skytable.table_key(AtmosphereParams(1003.0, 1.001, 0.999, 1.004, True))
    others = [
        AtmosphereParams(1010.0, 1.0, 1.0, 1.0, True),
        AtmosphereParams(1000.0, 1.01, 1.0, 1.0, True),
        AtmosphereParams(1000.0, 1.0, 1.02, 1.0, True),
        AtmosphereParams(1000.0, 1.0, 1.0, 0.98, True),
        AtmosphereParams(1000.0, 1.0, 1.0, 1.0, False),
    ]
    acescg = ((1.6605853, -0.3152955, -0.2415093), (-0.6599261, 1.6083915, 0.0172986), (0.0090026, -0.0035669, 0.9136433))
    others.append(AtmosphereParams(1000.0, 1.0, 1.0, 1.0, True, acescg))  # another working space: another table
    keys = {skytable.table_key(p) for p in others}
    assert skytable.table_key(a) not in keys and len(keys) == len(others)
    assert skytable.table_key(a).isalnum() and len(skytable.table_key(a)) <= 16


def test_a_blank_table_reads_black():
    """Final review I3: Blender regenerates a table whose pixels were not saved as all zeros (alpha 0). A zero log would
    read exp(0) = 1, a flat white sky; the lookup multiplies by alpha, so it reads black, day or night."""
    table = np.zeros((skytable.TILES_Y * skytable.TILE_H, skytable.TILES_X * skytable.TILE_W, 4), np.float32)
    el, az = _random_upper_directions(50, 3)
    for sun_deg in (60.0, 2.0, -20.0):
        assert np.all(skytable.lookup(table, math.radians(sun_deg), el, az, fade_per_deg=0.3) == 0.0)


@pytest.mark.parametrize("sun_deg", [60.0, 17.0, 3.0, -8.0])
@pytest.mark.parametrize("multiple", [False, True], ids=["ss", "ms"])
def test_sky_mean_is_the_average_of_the_model_over_the_upper_sky(sun_deg, multiple):
    """Against random directions of the model itself, uniform on the hemisphere."""
    params = _params("alt0-aer1", multiple)
    el, az = _random_upper_directions(20000, 7)
    expected = sky_radiance(params, math.radians(sun_deg), el, az).mean(axis=0)
    assert np.array(skytable.sky_mean(params, math.radians(sun_deg))) == pytest.approx(expected, rel=0.08)


def test_sky_mean_moves_smoothly_and_fades_below_the_table():
    params = _params("alt0-aer1", True)
    values = np.array([skytable.sky_mean(params, math.radians(e)) for e in np.arange(-25.0, 70.0, 0.25)])
    assert (values > 0.0).all() and np.abs(np.diff(np.log(values), axis=0)).max() < 0.25
    below = values[0] / values[52]  # 25 and 12 degrees down: the lookup's own fade
    assert below == pytest.approx(math.exp(-13.0 * skytable.below_fade_per_deg(params)), rel=1e-6)
