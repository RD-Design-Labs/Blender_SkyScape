"""Tests for ``skyscape/sky/skymodel.py``: the numpy Nishita sky against Blender's own Sky Texture node.

Reference radiance comes from Cycles renders of a bare ``ShaderNodeTexSky`` (``scripts/make_sky_reference.py``,
``tests/data/nishita_reference.json``), never from the code under test.
"""

import json
import math
import os

import numpy as np
import pytest

from skyscape.sky.skymodel import AtmosphereParams, sky_radiance, sun_disc_radiance

_DATA = os.path.join(os.path.dirname(__file__), "data", "nishita_reference.json")
with open(_DATA, encoding="utf-8") as _fh:
    REF = json.load(_fh)

VIEW_ELEVATION_RAD = np.radians(np.array(REF["view_elevation_deg"]))
AZIMUTH_FROM_SUN_RAD = np.radians(np.array(REF["azimuth_from_sun_deg"]))

# "Upper sky" for the error gates: view elevation at least 5 degrees above the horizon. The horizon band and the ground
# stay in the JSON (later tasks use them) but are not gated here: Blender reads the sky from a 512 x 256 texture whose
# rows crowd the horizon, and its ground is a texture fade, so those points measure the texture, not the model.
UPPER_SKY_MIN_DEG = 5.0
# Relative error is |model - blender| / max(blender, floor), per RGB channel. With the sun 3 or 8 degrees below the
# horizon the sky is near black and some channels are near zero; the floor keeps those from blowing up the metric.
# It is 1e-4 in node units, under 1/1000 of the zenith brightness at sun elevation 0.5 degrees.
REL_FLOOR = 1e-4


def _params(case: dict) -> AtmosphereParams:
    return AtmosphereParams(
        altitude_m=case["altitude_m"],
        air_density=case["air_density"],
        aerosol_density=case["aerosol_density"],
        ozone_density=case["ozone_density"],
        multiple_scattering=case["sky_type"] == "MULTIPLE_SCATTERING",
    )


def _case_id(case: dict) -> str:
    kind = "ms" if case["sky_type"] == "MULTIPLE_SCATTERING" else "ss"
    return f"{kind}-alt{case['altitude_m']:.0f}-aer{case['aerosol_density']:g}-el{case['sun_elevation_deg']:g}"


def _upper_sky_errors(case: dict) -> np.ndarray:
    model = sky_radiance(_params(case), math.radians(case["sun_elevation_deg"]), VIEW_ELEVATION_RAD, AZIMUTH_FROM_SUN_RAD)
    blender = np.array(case["rgb"])
    upper = np.degrees(VIEW_ELEVATION_RAD) >= UPPER_SKY_MIN_DEG
    return (np.abs(model - blender) / np.maximum(blender, REL_FLOOR))[upper].ravel()


SINGLE = [c for c in REF["cases"] if c["sky_type"] == "SINGLE_SCATTERING"]
MULTIPLE = [c for c in REF["cases"] if c["sky_type"] == "MULTIPLE_SCATTERING"]


@pytest.mark.parametrize("case", SINGLE, ids=_case_id)
def test_single_scattering_matches_blender(case):
    err = _upper_sky_errors(case)
    assert err.mean() <= 0.02, f"mean {err.mean():.4f}"
    assert np.percentile(err, 99) <= 0.06, f"p99 {np.percentile(err, 99):.4f}"


@pytest.mark.parametrize("case", MULTIPLE, ids=_case_id)
def test_multiple_scattering_matches_blender(case):
    err = _upper_sky_errors(case)
    assert err.mean() <= 0.04, f"mean {err.mean():.4f}"
    assert np.percentile(err, 99) <= 0.10, f"p99 {np.percentile(err, 99):.4f}"


@pytest.mark.parametrize("case", REF["cases"], ids=_case_id)
def test_port_is_close_to_exact(case):
    """Tighter than the plan's gates, which a model off by a few percent would pass: the port reproduces Blender's
    arithmetic (measured worst upper-sky p99 0.14%), and for single scattering its texture's half-texel offsets
    (without them: about 1% mean, 5% p99 near the zenith)."""
    err = _upper_sky_errors(case)
    assert np.percentile(err, 99) <= 0.005, f"p99 {np.percentile(err, 99):.4f}"


@pytest.mark.parametrize("case", [c for c in REF["cases"] if c["sun_elevation_deg"] >= 0.5], ids=_case_id)
def test_sun_disc_matches_blender(case):
    on, off = np.array(case["disc_on"]), np.array(case["disc_off"])
    blender = on - off  # the disc the node adds over the sky
    model = np.array(sun_disc_radiance(_params(case), math.radians(case["sun_elevation_deg"])))
    # Cycles clamps negative channels after adding disc and sky (xyz_to_rgb_clamped): a channel that renders 0 with the
    # disc on (blue of the reddened disc at 0.5 degrees) carries no disc value to compare.
    measured = on > 0.0
    assert measured.sum() >= 2
    rel = np.abs(model - blender)[measured] / blender[measured]
    assert np.all(rel <= 0.05), f"model {model} blender {blender} rel {rel}"


@pytest.mark.parametrize("case", [c for c in REF["cases"] if c["sun_elevation_deg"] < 0.0], ids=_case_id)
def test_sun_disc_is_dark_below_the_horizon(case):
    assert sun_disc_radiance(_params(case), math.radians(case["sun_elevation_deg"])) == (0.0, 0.0, 0.0)
    assert np.allclose(case["disc_on"], case["disc_off"])  # Blender draws none either


@pytest.mark.parametrize("multiple", [False, True], ids=["ss", "ms"])
@pytest.mark.parametrize("sun_deg", [-6.0, -1.0, 0.5, 4.0, 30.0, 89.0])
def test_table_rows_match_exact_evaluation(multiple, sun_deg):
    """Many directions per elevation take the interpolated-in-mu path; a few per call take the exact path."""
    params = AtmosphereParams(0.0, 1.0, 1.0, 1.0, multiple)
    view_el = np.radians(np.array([-4.0, 0.0, 0.3, 2.0, 7.0, 20.0, 45.0, 80.0]))
    view_az = np.linspace(0.0, np.pi, 192)
    el, az = np.meshgrid(view_el, view_az, indexing="ij")
    rows = sky_radiance(params, math.radians(sun_deg), el, az)
    exact = np.concatenate(
        [sky_radiance(params, math.radians(sun_deg), el[:, i : i + 1], az[:, i : i + 1]) for i in range(az.shape[1])],
        axis=1,
    )
    # largest channel error relative to the pixel's brightest channel (a near-zero channel of a bright pixel is not
    # visible); measured worst 0.62% with the sun below the horizon (multiple scattering), 0.08% from 0.5 degrees up
    rel = np.abs(rows - exact).max(axis=-1) / np.maximum(exact.max(axis=-1), REL_FLOOR)
    assert rel.max() <= (1e-3 if sun_deg >= 0.5 else 1e-2), f"worst {rel.max():.2e}"


@pytest.mark.parametrize("multiple", [False, True], ids=["ss", "ms"])
def test_radiance_is_finite_and_non_negative(multiple):
    params = AtmosphereParams(0.0, 1.0, 1.0, 1.0, multiple)
    view_el, view_az = np.meshgrid(np.radians(np.linspace(-90, 90, 37)), np.radians(np.linspace(0, 180, 13)))
    for sun_deg in range(-90, 91):
        rgb = sky_radiance(params, math.radians(sun_deg), view_el, view_az)
        assert rgb.shape == (*view_el.shape, 3)
        assert np.all(np.isfinite(rgb)) and np.all(rgb >= 0.0), f"sun {sun_deg} deg"
        disc = np.array(sun_disc_radiance(params, math.radians(sun_deg)))
        assert np.all(np.isfinite(disc)) and np.all(disc >= 0.0), f"disc at sun {sun_deg} deg"


@pytest.mark.parametrize("multiple", [False, True], ids=["ss", "ms"])
@pytest.mark.parametrize("sun_deg", [-6.0, -1.0, 0.8, 20.0])
def test_interpolated_rows_do_not_depend_on_the_call(multiple, sun_deg):
    """A direction in a many-directions-per-elevation row gets the same value whatever else is in the call (the mu
    nodes are fixed per elevation and sun), so tiles and pieces of a table evaluated separately cannot seam."""
    params = AtmosphereParams(0.0, 1.0, 1.0, 1.0, multiple)
    view_el = np.radians(np.array([-3.0, 0.4, 2.0, 11.0, 35.0, 70.0]))
    az_full = (np.arange(256) + 0.5) / 256 * np.pi
    az_part = az_full[96:160][::-1]  # a narrower, reversed slice of the same columns, still > 48 per elevation
    sun = math.radians(sun_deg)
    full = sky_radiance(params, sun, *np.meshgrid(view_el, az_full, indexing="ij"))[:, 96:160][:, ::-1]
    extra = np.radians(np.array([5.0, 50.0]))  # other rows in the call change its shape and its mu range
    el_part = np.concatenate([view_el, extra])
    part = sky_radiance(params, sun, *np.meshgrid(el_part, az_part, indexing="ij"))[: view_el.size]
    rel = np.abs(part - full).max(axis=-1) / np.maximum(full.max(axis=-1), REL_FLOOR)
    assert rel.max() <= 1e-4, f"worst {rel.max():.2e}"
