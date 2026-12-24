"""Tests for skyscape.sky.cloud_nodes: procedural cloud layers in the World shader. Runs only under Blender."""

import math
import os
import tempfile
from typing import get_args

import numpy as np
import pytest

from skyscape.constants import OWNED_PROP, owned_name
from skyscape.sky.cloudmodel import CloudKind, CloudLayer, build_sky_state

bpy = pytest.importorskip("bpy")

from skyscape.sky.cloud_nodes import (  # isort: skip
    CLOUD_REFLECTANCE, DRIFT_FOLD, KIND_SHAPE, NO_SHADOW_KINDS, SUN_SAMPLES, build_clouds, celestial_transmittance, clouds_runtime,
    layer_distance_m, layers_runtime, shadow_base_m, shadow_layers, shadow_values,
    slant_cover,
)
from skyscape.sky.cloudmodel import MAX_LAYERS  # isort: skip
from skyscape.sky import cloudnoise  # isort: skip
from skyscape.sky.lighting import sun_light  # isort: skip
from skyscape.sky.runtime import FIELDS, LAYER_FIELDS, write_runtime  # isort: skip
from skyscape.sky.skytable import sky_mean  # isort: skip
from skyscape.sky.sun_light import SUN_ENERGY_PER_W_M2  # isort: skip
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime  # isort: skip

pytestmark = pytest.mark.blender

KINDS = get_args(CloudKind)
STATE = build_sky_state(0.0, 1)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
SUN = (0.0, 0.6, 0.8)  # 53 degrees up, toward north
DRAFT_SKY = atmosphere_params(STATE, "draft", 0.0)
WORLD_VALUES = world_runtime(SUN, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(STATE, "draft", 0.0))


def _layer(kind="cumulus", coverage=0.5, wind=10.0, from_deg=270.0, altitude=1500.0, seed=11):
    return CloudLayer(kind, altitude, 600.0, coverage, wind, from_deg, seed)


_shown: dict[str, tuple] = {}  # world name -> the layers ``_render_zenith`` writes to the scene it renders


def _clouds(world, layers, quality):
    """Cloud slots in ``world`` showing ``layers`` (the slots read them from the scene, not from the nodes)."""
    build_clouds(sky_tree(world), quality)
    _shown[world.name] = (tuple(layers), quality)


@pytest.fixture
def world():
    w = bpy.data.worlds.new("cloud test world")
    w[OWNED_PROP] = True
    build_world(w, STATE, "draft")
    _shown.clear()
    yield w
    bpy.data.worlds.remove(w)
    for group in [g for g in bpy.data.node_groups if g.get(OWNED_PROP)]:
        bpy.data.node_groups.remove(group)


def _render_zenith(world, size=24, samples=4, fov_deg=60.0, seconds=0.0, sky=None, sun=SUN, elevation_deg=90.0, extra=None):
    """Cycles render of the sky straight up at cloud clock ``seconds``. Camera right is world +X, image up is world -Y.
    ``extra`` overrides single runtime values. With ``elevation_deg`` below 90 the camera looks north at that elevation instead, with the image upright.
    ``sky`` replaces ``WORLD_VALUES`` (another sun, moon or night), with ``sun`` the direction the clouds are lit from."""
    scene = bpy.data.scenes.new("cloud render")
    scene.world = world
    write_runtime(scene, (sky or WORLD_VALUES) | layers_runtime(*_shown.get(world.name, ((), "draft")), seconds, sun) | clouds_runtime(seconds, sun, DRAFT_SKY) | (extra or {}))  # the world reads the moment from the scene that renders
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    cd = bpy.data.cameras.new("cloud cam")
    cd.angle = math.radians(fov_deg)
    cam = bpy.data.objects.new("cloud cam", cd)
    scene.collection.objects.link(cam)
    cam.rotation_euler = (math.pi if elevation_deg == 90.0 else math.radians(90.0 + elevation_deg), 0.0, 0.0)
    scene.camera = cam
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_cloud_"), "r.exr")
    scene.render.filepath = path
    try:
        bpy.ops.render.render(write_still=True, scene=scene.name)
        img = bpy.data.images.load(path)
        px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        os.remove(path)
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cd)
    return px.reshape(size, size, 4)[:, :, :3].sum(axis=2)[::-1]  # row 0 = image top


def _signature(tree):
    return len(tree.nodes), len(tree.links)


def _coordinate(values, slot, x, y):
    """(u, v) in noise units of a point (metres east, north), as the shader computes it."""
    u, v = values[f"cloud{slot}_u"], values[f"cloud{slot}_v"]
    return np.array([a * x + b * y + c for a, b, c in (u, v)]) * cloudnoise.PERIOD


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_gives_its_own_values(kind):
    """What a kind looks like is data on the scene, not nodes: feature size, streaks along the wind, warp, opacity, reach."""
    layer = _layer(kind, coverage=0.4, wind=10.0, from_deg=270.0, altitude=2000.0)
    values = layers_runtime((layer,), "standard", 0.0, SUN)
    size, stretch, warp, _softness, opacity, reach = KIND_SHAPE[kind]
    casts = kind not in NO_SHADOW_KINDS
    origin = _coordinate(values, 0, 0.0, 0.0)
    assert _coordinate(values, 0, size * stretch, 0.0) - origin == pytest.approx([1.0, 0.0], abs=1e-6)  # along the wind (east)
    assert _coordinate(values, 0, 0.0, size) - origin == pytest.approx([0.0, 1.0], abs=1e-6)
    assert values["cloud0_sheet"] == pytest.approx((2000.0, opacity, 2.0 * warp / cloudnoise.PERIOD))
    toward_sun = _coordinate(values, 0, 0.0, 600.0 * reach * 0.6 / 0.8) - origin  # the sun is north: up the sheet's own depth
    assert np.array(values["cloud0_step"][:2]) * cloudnoise.PERIOD == pytest.approx(toward_sun, abs=1e-6)
    assert shadow_base_m((layer,)) == (2000.0 if casts else None)
    assert len(shadow_values((layer,), "standard", 0.0, SUN, [(0.0, 0.0)])) == casts


def test_the_pattern_moves_with_the_wind_and_the_shadow_follows_the_sun():
    """After t seconds the pattern at P is what was at P - wind * t; from the shadow plane, a layer h metres higher is read
    where the sun ray through P reaches it. Both hold up to a whole repeat of the noise."""
    low, high = _layer("cumulus", altitude=1500.0), _layer("altocumulus", wind=8.0, from_deg=180.0, altitude=4000.0)
    then, now = (layers_runtime((low, high), "standard", t, SUN) for t in (0.0, 5000.0))
    for slot, (to_x, to_y) in enumerate(((10.0, 0.0), (0.0, 8.0))):
        moved = _coordinate(now, slot, 700.0 + to_x * 5000.0, -300.0 + to_y * 5000.0) - _coordinate(then, slot, 700.0, -300.0)
        turns = moved / DRIFT_FOLD
        assert turns == pytest.approx(np.round(turns), abs=1e-6)
    rise = 2500.0
    ray = _coordinate(then, 1, 700.0 + SUN[0] / SUN[2] * rise, -300.0 + SUN[1] / SUN[2] * rise)
    below, above = shadow_values((high, low), "standard", 0.0, SUN, [(700.0, -300.0)])
    assert np.array(above["coordinate"][0][:2]) * cloudnoise.PERIOD == pytest.approx(ray, abs=1e-6)
    at_plane = _coordinate(then, 0, 700.0, -300.0)  # the lowest layer is the plane
    assert np.array(below["coordinate"][0][:2]) * cloudnoise.PERIOD == pytest.approx(at_plane, abs=1e-6)
    assert below["base"] == then["cloud0_base"] and below["opacity"] == then["cloud0_sheet"][1]


def test_layer_slots_are_lowest_first_and_the_rest_are_empty():
    low, high = _layer("cumulus", altitude=1500.0, coverage=0.3), _layer("altocumulus", altitude=4000.0, coverage=0.6)
    cirrus = _layer("cirrus", altitude=9000.0)
    values = layers_runtime((high, low), "standard", 0.0, SUN)
    assert set(values) == {f"cloud{i}_{f}" for i in range(MAX_LAYERS) for f in LAYER_FIELDS}
    assert set(values) <= set(FIELDS)
    assert [values[f"cloud{i}_sheet"][0] for i in range(MAX_LAYERS)] == [1500.0, 4000.0, 0.0]
    assert values["cloud2_sheet"] == (0.0, 0.0, 0.0)
    assert [shadow_layers(ls) for ls in ((), (cirrus,), (cirrus, low), (cirrus, high, low))] == [[], [], [low], [low, high]]
    with pytest.raises(ValueError):
        layers_runtime((low,) * (MAX_LAYERS + 1), "standard", 0.0, SUN)


def test_every_cloud_node_is_tagged_and_rebuilding_does_not_duplicate(world):
    tree = sky_tree(world)
    build_clouds(tree, "standard")
    first = _signature(tree)
    build_clouds(tree, "standard")
    assert _signature(tree) == first
    assert all(n.get(OWNED_PROP) for n in tree.nodes)
    slots = [tree.nodes[owned_name(f"Cloud Layer {i}")] for i in range(MAX_LAYERS)]
    assert len({n.node_tree for n in slots}) == 1 and slots[0].node_tree.get(OWNED_PROP)


def test_quality_tiers_build_only_the_samples_they_use(world):
    """The GPU evaluates every node it is given, so a tier's layer group holds exactly its samples toward the sun; the
    tree around it is the same for every tier."""
    trees = {}
    for quality, samples in SUN_SAMPLES.items():
        build_clouds(sky_tree(world), quality)
        trees[quality] = _signature(sky_tree(world))
        group = sky_tree(world).nodes[owned_name("Cloud Layer 0")].node_tree
        assert sum(n.name.startswith(owned_name("Density Sun ")) for n in group.nodes) == samples
    assert len(set(trees.values())) == 1
    assert list(SUN_SAMPLES.values()) == [1, 3, 6]


@pytest.mark.parametrize("quality", ["draft", "standard", "high"])
def test_no_cloud_shader_evaluates_noise(world, quality):
    """Live noise in these groups cost 344 ms a redraw and hung the GPU driver in the shadow pass: texture reads only."""
    build_clouds(sky_tree(world), quality)
    groups = [g for g in bpy.data.node_groups if g.name.startswith(owned_name("Cloud "))]
    assert len(groups) >= 2
    kinds = {n.bl_idname for g in groups for n in g.nodes}
    assert "ShaderNodeTexImage" in kinds and "ShaderNodeTexNoise" not in kinds


def test_time_advance_moves_the_pattern(world):
    _clouds(world, (_layer(),), "draft")
    t0 = _render_zenith(world, seconds=0.0)
    again = _render_zenith(world, seconds=0.0)
    later = _render_zenith(world, seconds=3600.0)
    assert np.abs(t0 - again).max() < 1e-6
    assert np.abs(t0 - later).mean() > 0.02 * max(t0.mean(), 1e-6)


def _shift(a, b):
    """Integer (dx, dy) in image pixels that moves ``a`` onto ``b`` (cross-correlation peak)."""
    a = a - a.mean()
    b = b - b.mean()
    corr = np.fft.ifft2(np.fft.fft2(b) * np.conj(np.fft.fft2(a))).real
    dy, dx = np.unravel_index(corr.argmax(), corr.shape)
    n = a.shape[0]
    return (dx - n if dx > n // 2 else dx), (dy - n if dy > n // 2 else dy)


@pytest.mark.parametrize(("from_deg", "expect"), [(270.0, (1, 0)), (180.0, (0, 1))])
def test_wind_direction_moves_pattern_the_right_way(world, from_deg, expect):
    """Wind from the west moves clouds east (+X, image right); from the south moves them north (+Y, image up)."""
    clear = _render_zenith(world, size=48, fov_deg=110.0)
    _clouds(world, (_layer(coverage=0.45, wind=25.0, from_deg=from_deg, altitude=1000.0),), "draft")
    a = _render_zenith(world, size=48, fov_deg=110.0, seconds=0.0) - clear  # the clouds alone, without the sky gradient
    b = _render_zenith(world, size=48, fov_deg=110.0, seconds=20.0) - clear  # 500 m of drift over a view about 2900 m wide
    dx, dy_image = _shift(a, b)
    # Camera right = +X, image up = world -Y and row 0 is the top, so a +Y (north) move is a +row move.
    east, north = dx, dy_image
    assert dx != 0 or dy_image != 0
    if expect == (1, 0):
        assert east > 0 and abs(north) <= 1
    else:
        assert north > 0 and abs(east) <= 1


def test_coverage_zero_is_clear_sky(world):
    clear = _render_zenith(world)
    _clouds(world, (_layer(coverage=0.0),), "standard")
    zero = _render_zenith(world, seconds=500.0)
    assert abs(zero.mean() - clear.mean()) < 0.01 * clear.mean()
    assert np.abs(zero - clear).max() < 0.01 * clear.max()


def test_overcast_is_much_darker_than_clear_and_clouds_are_visible(world):
    clear = _render_zenith(world)
    _clouds(world, (_layer("stratus", coverage=1.0, altitude=800.0),), "standard")
    deck = _render_zenith(world)
    assert abs(deck.mean() - clear.mean()) > 0.05 * clear.mean()


UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
PARAMS = atmosphere_params(STATE, "draft", 0.0)
SUN_OVERHEAD = world_runtime(UP, DOWN, IDENTITY, {}, PARAMS)
MOON_OVERHEAD = world_runtime((0.0, 0.8, -0.6), UP, IDENTITY, {}, PARAMS)
STARS_ONLY = world_runtime(DOWN, DOWN, IDENTITY, {}, PARAMS)


@pytest.mark.parametrize("kind", ["stratus", "stratocumulus", "cumulus", "altostratus"])
def test_an_overcast_hides_the_sun_disc(world, kind):
    """The disc is about 300,000 times brighter than the sky: a layer that lets 5% of it through hides nothing."""
    clear = _render_zenith(world, fov_deg=1.6, sky=SUN_OVERHEAD, sun=UP)
    assert clear.max() > 1e5  # the disc is in view
    _clouds(world, (_layer(kind, coverage=1.0),), "standard")
    deck = _render_zenith(world, fov_deg=1.6, sky=SUN_OVERHEAD, sun=UP)
    assert deck.max() < 1.05 * deck[0].max()  # the middle of the picture is no brighter than its edge


def test_no_thin_patch_of_an_overcast_shows_the_sun_disc(world):
    """The stratus noise leaves patches of about 60% density at full coverage: still far too thick to see the sun."""
    for seed in range(1, 9):
        _clouds(world, (_layer("stratus", coverage=1.0, altitude=800.0, seed=seed),), "standard")
        deck = _render_zenith(world, size=16, fov_deg=1.6, sky=SUN_OVERHEAD, sun=UP)
        assert float(deck.max()) < 1.3 * float(deck[0].max()), seed


def test_celestial_transmittance_never_exceeds_what_the_cloud_lets_through():
    for kind, shape in KIND_SHAPE.items():
        opacity = shape[4]
        alphas = [opacity * i / 100 for i in range(101)]
        values = [celestial_transmittance(a, opacity) for a in alphas]
        assert values[0] == 1.0 and values == sorted(values, reverse=True), kind
        assert all(v <= 1.0 - a + 1e-12 or v < 1e-12 for a, v in zip(alphas, values, strict=True)), kind
        if kind in NO_SHADOW_KINDS:
            assert values[-1] > 0.05, kind  # thin high cloud only veils the sun
        else:
            assert values[-1] < 1e-8, kind


def test_the_sun_still_shines_through_thin_high_cloud(world):
    clear = _render_zenith(world, fov_deg=1.6, sky=SUN_OVERHEAD, sun=UP)
    _clouds(world, (_layer("cirrostratus", coverage=1.0, altitude=9000.0),), "standard")
    veiled = _render_zenith(world, fov_deg=1.6, sky=SUN_OVERHEAD, sun=UP)
    assert 0.05 * clear.max() < veiled.max() < 0.9 * clear.max()


@pytest.mark.parametrize(("sky", "sun", "fov_deg"), [(MOON_OVERHEAD, (0.0, 0.8, -0.6), 1.6), (STARS_ONLY, DOWN, 60.0)], ids=["moon", "stars"])
def test_an_overcast_hides_the_moon_and_the_stars(world, sky, sun, fov_deg):
    clear = _render_zenith(world, fov_deg=fov_deg, sky=sky, sun=sun)
    _clouds(world, (_layer("stratus", coverage=1.0, altitude=800.0),), "standard")
    deck = _render_zenith(world, fov_deg=fov_deg, sky=sky, sun=sun)
    assert clear.max() > 0.01
    assert deck.max() < 1e-3 * clear.max() + 1.05 * np.median(deck)


# ---------------------------------------------------------------- the horizon


@pytest.mark.parametrize("kind", ["stratus", "altostratus", "stratocumulus"])
def test_an_overcast_hides_the_stars_down_to_the_horizon(world, kind):
    """The layer follows the curved Earth down to the horizon: no strip of Milky Way is left between them."""
    view = {"size": 48, "samples": 16, "fov_deg": 10.0, "sky": STARS_ONLY, "sun": DOWN, "elevation_deg": 5.0}  # 0 to 10 degrees up
    clear = _render_zenith(world, **view)
    _clouds(world, (_layer(kind, coverage=1.0, altitude=1500.0),), "standard")
    deck = _render_zenith(world, **view)
    clear_rows, rows = clear.mean(axis=1)[:-2], deck.mean(axis=1)[:-2]  # the last rows touch the ground
    assert clear_rows.min() > 1e-4
    assert (rows / clear_rows).max() < 0.05


def test_stars_shine_between_scattered_far_clouds(world):
    """Far cloud is drawn as its average: it must dim the stars by the light its patches let through on average, not like
    one even sheet, which would hide them at a cover of 15%."""
    view = {"size": 32, "samples": 16, "fov_deg": 1.0, "sky": STARS_ONLY, "sun": DOWN, "elevation_deg": 8.0}
    clear = _render_zenith(world, **view).mean()
    layer = CloudLayer("cumulus", 1500.0, 1.0, 0.16, 0.0, 0.0, 11)  # no depth: no gap closes at a slant
    _clouds(world, (layer,), "standard")
    values = layers_runtime((layer,), "standard", 0.0, DOWN)
    mean, slant, _scale = values["cloud0_far"]
    settled = {"cloud0_far": (mean, slant, 1.0)}  # settled at any distance: the average alone
    share = _render_zenith(world, **view, extra=settled).mean() / clear
    assert 0.1 < mean < 0.25
    # the reference is measured on the noise itself: a patch's thin edges block starlight too, so it is less than 1 - mean
    noise, (r, g, level) = cloudnoise.build_noise(), values["cloud0_base"]
    density = np.clip(noise[..., 0] * r + noise[..., 1] * g + level, 0.0, 1.0)[::8, ::8]
    expected = np.mean([celestial_transmittance(float(d), KIND_SHAPE["cumulus"][4]) for d in density.ravel()])
    assert share == pytest.approx(expected, abs=0.05)


@pytest.mark.parametrize("kind", ["cumulus", "cirrocumulus"])
def test_height_adds_no_cover_straight_up(world, kind):
    """From below a cloud hides the sky its base covers, however tall it is."""
    view = {"size": 64, "samples": 1, "fov_deg": 120.0, "sky": STARS_ONLY, "sun": DOWN}
    clear = _render_zenith(world, **view)
    hidden = []
    for thickness_m in (1.0, 900.0):
        _clouds(world, (CloudLayer(kind, 9000.0, thickness_m, 0.3, 0.0, 0.0, 3),), "standard")
        middle = (_render_zenith(world, **view) / clear)[24:40, 24:40]  # within 25 degrees of the zenith
        hidden.append(1.0 - float(middle.mean()))
    assert hidden[0] > 0.05 and hidden[1] == pytest.approx(hidden[0], abs=0.06)


def _patch_height(world, thickness_m, elevation_deg):
    """Height, in pixels, of the unbroken vertical run of cloud an average cloud pixel is part of."""
    runs = []
    for seed in (3, 11):
        view = {"size": 96, "samples": 4, "fov_deg": 12.0, "sky": STARS_ONLY, "sun": DOWN, "elevation_deg": elevation_deg}
        clear = _render_zenith(world, **view)
        _clouds(world, (CloudLayer("cumulus", 1500.0, thickness_m, 0.16, 0.0, 0.0, seed),), "standard")
        hidden = _render_zenith(world, **view) < 0.5 * clear
        build_world(world, STATE, "draft")  # clear again
        for column in hidden.T:
            edges = np.flatnonzero(np.diff(np.concatenate(([0], column.astype(int), [0]))))
            runs.extend(edges[1::2] - edges[::2])
    runs = np.array(runs, dtype=float)
    return float((runs**2).sum() / runs.sum())


def test_clouds_have_height_low_in_the_sky(world):
    """Seen from the side a cloud stands up from its sheet: without depth it is only a streak."""
    assert _patch_height(world, 900.0, 12.0) > 1.4 * _patch_height(world, 1.0, 12.0)


def test_layer_distance_is_where_the_ray_meets_the_curved_layer():
    """Against the law of cosines: the point found lies on the sphere of the layer, from the ground and from a height."""
    radius = 6371000.0
    for height, altitude in ((0.0, 500.0), (0.0, 9000.0), (700.0, 1500.0)):
        for elevation in (0.0, 0.5, 3.0, 20.0, 90.0):
            sine = math.sin(math.radians(elevation))
            d = layer_distance_m(altitude - height, sine)
            r = radius + height
            assert math.sqrt(r * r + d * d + 2.0 * r * d * sine) - radius == pytest.approx(altitude, abs=1.5)
    assert layer_distance_m(1500.0, 0.0) == pytest.approx(138.3e3, rel=0.01)  # sqrt(2 R h): the textbook horizon distance


def test_a_higher_camera_is_nearer_to_the_layers_down_to_half_way():
    low, high = _layer(altitude=1500.0), _layer("altocumulus", altitude=4000.0)

    def rises(height):
        values = layers_runtime((low, high), "standard", 0.0, SUN, camera_height_m=height)
        return [values[f"cloud{i}_sheet"][0] for i in range(2)]

    assert rises(0.0) == [1500.0, 4000.0]
    assert rises(600.0) == [900.0, 3400.0]
    assert rises(1400.0) == [750.0, 2600.0]  # past half way to a layer its sheet keeps that distance
    assert rises(9000.0) == [750.0, 2000.0]


@pytest.mark.parametrize("coverage", [0.1, 0.3, 0.5, 0.8])
@pytest.mark.parametrize("quality", ["draft", "standard"])
@pytest.mark.parametrize("kind", ["cumulus", "altocumulus", "cirrus", "stratus"])
def test_a_layer_covers_the_share_of_the_sky_it_says(kind, quality, coverage):
    """Measured on the noise itself: the part of the pattern that is at least half dense."""
    values = layers_runtime((_layer(kind, coverage=coverage),), quality, 0.0, SUN)
    noise = cloudnoise.build_noise().reshape(-1, 4)[::5]
    density = noise[:, :2] @ np.array(values["cloud0_base"][:2]) + values["cloud0_base"][2]
    assert (density > 0.5).mean() == pytest.approx(coverage, abs=0.07)


@pytest.mark.parametrize("coverage", [0.1, 0.45, 0.85, 1.0])
@pytest.mark.parametrize("kind", ["cumulus", "altocumulus", "stratus"])
def test_far_cloud_has_the_mean_density_of_the_pattern(kind, coverage):
    """Measured on the noise itself (base octaves; Draft has the least fine detail the formula has to stand for)."""
    values = layers_runtime((_layer(kind, coverage=coverage),), "draft", 0.0, SUN)
    noise, (r, g, level) = cloudnoise.build_noise(), values["cloud0_base"]
    measured = np.clip(noise[..., 0] * r + noise[..., 1] * g + level, 0.0, 1.0).mean()
    mean, slant_depth, _scale = values["cloud0_far"]
    assert mean == pytest.approx(measured, abs=0.02)
    covers = [slant_cover(mean, slant_depth, math.sin(math.radians(e))) for e in (90.0, 10.0, 3.0, 1.2)]
    assert mean <= covers[0] and covers == sorted(covers) and covers[-1] <= 1.0  # seen edge-on, clouds hide their gaps


def test_the_driver_passes_the_cameras_height(ui_scene):
    from skyscape.sky import driver
    from skyscape.sky.scene_setup import find_owned

    ui_scene.skyscape.condition = 0.6
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    data = bpy.data.cameras.new("height cam")
    camera = bpy.data.objects.new("height cam", data)
    try:
        ui_scene.collection.objects.link(camera)
        ui_scene.camera = camera
        ui_scene.view_layers[0].update()
        driver.update_sky_time(handle, ui_scene.skyscape)
        ground = ui_scene["skyscape_rt_cloud0_sheet"][0]
        camera.location.z = 100.0
        ui_scene.view_layers[0].update()
        driver.update_sky_time(handle, ui_scene.skyscape)
        assert ui_scene["skyscape_rt_cloud0_sheet"][0] == pytest.approx(ground - 100.0, abs=0.01)
    finally:
        bpy.data.objects.remove(camera)
        bpy.data.cameras.remove(data)


def test_the_shadow_material_reads_one_texture_per_layer(ui_scene):
    """The shadow pass shades millions of texels: each read there costs as much as a sky full of them."""
    from skyscape.sky.scene_setup import find_owned

    bpy.ops.skyscape.create_sky()
    tree = find_owned(bpy.context).shadow_plane.data.materials[0].node_tree
    groups = {n.node_tree for n in tree.nodes if n.bl_idname == "ShaderNodeGroup"}
    assert {g.name for g in groups} == {owned_name("Cloud Shadow Density")}
    reads = [n for g in groups for n in g.nodes if n.bl_idname == "ShaderNodeTexImage"]
    assert len(reads) == 1 and reads[0].image.name == owned_name("Cloud Shadow Noise")


def test_evolution_alone_changes_the_pattern_without_wind(world):
    _clouds(world, (_layer(wind=0.0, coverage=0.5),), "draft")
    t0 = _render_zenith(world, size=32, fov_deg=100.0, seconds=0.0)
    later = _render_zenith(world, size=32, fov_deg=100.0, seconds=5400.0)
    assert np.abs(t0 - later).mean() > 0.02 * t0.mean()


def test_shaded_cloud_is_lit_by_the_whole_sky_and_the_ground():
    """Not by the piece of sky behind it: its underside is much greyer than the blue sky, and an overcast is grey."""
    values = [clouds_runtime(0.0, SUN, DRAFT_SKY, cover)["cloud_ambient_rgb"] for cover in (0.0, 0.5, 1.0)]
    sky = sky_mean(DRAFT_SKY, math.asin(SUN[2]))
    blue, clear, _half, overcast = (rgb[2] / rgb[0] for rgb in (sky, *values))
    assert blue > 1.6 and clear < 0.75 * blue and overcast < clear and 0.8 < overcast < 1.5
    assert values[0] > values[1] > values[2]  # more cloud, less light
    night = clouds_runtime(0.0, DOWN, DRAFT_SKY)["cloud_ambient_rgb"]
    assert 0.0 < max(night) < 1e-3 * max(values[0])


def test_the_shaded_colour_comes_from_the_scene_and_the_haze_turns_grey_under_an_overcast(world):
    build_clouds(sky_tree(world), "draft")
    nodes = sky_tree(world).nodes
    layer, air = nodes[owned_name("Cloud Layer 0")], nodes[owned_name("Cloud Air Colour")]
    assert _feeder(layer.inputs["Ambient Colour"]).attribute_name == "skyscape_rt_cloud_ambient_rgb"
    assert _feeder(layer.inputs["Sky Colour"]) == air
    assert _feeder(air.inputs[0]).attribute_name == "skyscape_rt_cloud_overcast"
    assert air.inputs[4].links[0].from_node.name == owned_name("Sky Colour")  # the table lookup: the sky without the disc


def test_as_much_light_comes_through_an_overcast_as_reaches_the_ground():
    """The base of an even overcast, taken as a white surface lit from behind, sends down the daylight ``lighting`` gives the scene."""
    elevation = math.degrees(math.asin(SUN[2]))
    clear, overcast = (sun_light(elevation, cover) for cover in (0.0, 1.0))
    through = np.array(clouds_runtime(0.0, SUN, DRAFT_SKY, 1.0)["cloud_through_rgb"])
    sky, white = np.array(sky_mean(DRAFT_SKY, math.asin(SUN[2]))), np.array(clear.rgb) * clear.irradiance_w_m2 * SUN_ENERGY_PER_W_M2 / math.pi
    assert through == pytest.approx(0.25 * (sky + white * SUN[2]), rel=1e-9)
    assert overcast.irradiance_w_m2 < 0.05 * clear.irradiance_w_m2  # no beam: what comes through is all there is
    assert max(clouds_runtime(0.0, DOWN, DRAFT_SKY)["cloud_through_rgb"]) < 1e-3 * through.max()


@pytest.mark.parametrize("kind", ["cumulus", "stratus"])
def test_heavy_cloud_is_darker_where_it_is_thicker(world, kind):
    """A deck that is solid everywhere still shows its pattern: brightness follows the noise under the clamped density."""
    layer = CloudLayer(kind, 4.0 * KIND_SHAPE[kind][0], 300.0, 0.97, 0.0, 0.0, 5)  # so high that the view holds many features
    _clouds(world, (layer,), "draft")
    image = _render_zenith(world, size=48, fov_deg=100.0)
    image = image.mean(axis=2) if image.ndim == 3 else image
    assert np.percentile(image, 90) > 1.4 * np.percentile(image, 10)


def test_sunlit_cloud_is_as_bright_as_the_sun_lamp_makes_a_white_surface():
    """The clouds and the scene under them get the same sun: a white surface facing it has the radiance E / pi."""
    values = clouds_runtime(1234.5, SUN, DRAFT_SKY)
    assert set(values) == {"cloud_clock_s", "cloud_sun_rgb", "cloud_ambient_rgb", "cloud_through_rgb", "cloud_overcast"}
    assert values["cloud_clock_s"] == 1234.5 and values["cloud_overcast"] == 0.0
    light = sun_light(math.degrees(math.asin(SUN[2])), 0.0)
    white = light.irradiance_w_m2 * SUN_ENERGY_PER_W_M2 / math.pi
    assert values["cloud_sun_rgb"] == pytest.approx(tuple(CLOUD_REFLECTANCE * white * c for c in light.rgb), rel=1e-9)
    assert max(values["cloud_sun_rgb"]) > 3.0 * max(sky_mean(DRAFT_SKY, math.radians(5.0)))  # far brighter than the blue sky
    assert max(clouds_runtime(0.0, SUN, DRAFT_SKY, 1.0)["cloud_sun_rgb"]) == 0.0  # no sun on the clouds under a full deck
    assert max(clouds_runtime(0.0, (0.0, 0.9, -0.43589), DRAFT_SKY)["cloud_sun_rgb"]) == 0.0


def _feeder(socket):
    links = socket.links
    assert len(links) == 1, socket.name
    return links[0].from_node


def test_layers_read_everything_from_the_scene(world):
    """Each slot's inputs come straight from its own runtime values; the sun is shared."""
    build_clouds(sky_tree(world), "draft")
    nodes = sky_tree(world).nodes
    for idx in range(MAX_LAYERS):
        layer = nodes[owned_name(f"Cloud Layer {idx}")]
        for field in LAYER_FIELDS:
            feed = _feeder(layer.inputs[field.capitalize()])
            assert feed.attribute_type == "VIEW_LAYER" and feed.attribute_name == f"skyscape_rt_cloud{idx}_{field}"
        assert _feeder(layer.inputs["Sun Direction"]).attribute_name == "skyscape_rt_sun_direction"
        assert _feeder(layer.inputs["Sun Colour"]).attribute_name == "skyscape_rt_cloud_sun_rgb"
    attrs = [n.attribute_name for n in nodes if n.bl_idname == "ShaderNodeAttribute"]
    assert len(attrs) == len(set(attrs))  # one attribute node per field: the world's sun_direction is shared


# ---------------------------------------------------------------- the per-frame path edits no node


def _simple_props(struct, skip=("rna_type",)):
    out = []
    for prop in struct.bl_rna.properties:
        name = prop.identifier
        if name in skip or name in ("inputs", "outputs", "internal_links", "dimensions", "select", "show_options"):
            continue
        try:
            value = getattr(struct, name)
        except AttributeError:
            continue
        if prop.type in ("BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"):
            out.append((name, tuple(value) if hasattr(value, "__len__") and not isinstance(value, str | set) else value))
        elif prop.type == "POINTER" and value is not None:
            if isinstance(value, bpy.types.ID):
                out.append((name, value.name))
            elif name not in ("parent", "bl_rna"):
                out.append((name, _simple_props(value)))  # sub-structs such as texture_mapping / color_mapping
    return tuple(out)


def _socket_state(socket):
    value = getattr(socket, "default_value", None)
    if value is not None and hasattr(value, "__len__") and not isinstance(value, str):
        value = tuple(value)
    return (socket.identifier, value, socket.hide, socket.enabled)


def _tree_snapshot(tree, seen=None):
    """Everything a per-frame write could change in a node tree (and the node groups it uses): nodes, their
    properties, custom properties, input and output socket values (Value / RGB nodes keep theirs on outputs), links."""
    seen = set() if seen is None else seen
    seen.add(tree.name)
    nodes = [
        (
            node.name, node.bl_idname, _simple_props(node), tuple(sorted((k, repr(v)) for k, v in node.items())),
            tuple(_socket_state(s) for s in node.inputs), tuple(_socket_state(s) for s in node.outputs),
        )
        for node in sorted(tree.nodes, key=lambda n: n.name)
    ]
    links = sorted((lk.from_node.name, lk.from_socket.identifier, lk.to_node.name, lk.to_socket.identifier) for lk in tree.links)
    groups = []
    for node in tree.nodes:
        sub = getattr(node, "node_tree", None)
        if sub is not None and sub.name not in seen:
            groups.append((sub.name, _tree_snapshot(sub, seen)))
    return (tuple(nodes), tuple(links), tuple(sorted(groups, key=lambda g: g[0])))


def test_cloud_time_edits_no_node_through_runtime_values(world):
    """Two clocks written as runtime values leave the world tree untouched (nodes, sockets, groups)."""
    _clouds(world, (_layer(), _layer("altocumulus", altitude=4000.0)), "draft")
    scene = bpy.data.scenes.new("no node edits")
    try:
        scene.world = world
        layers = _shown[world.name]
        write_runtime(scene, WORLD_VALUES | layers_runtime(*layers, 0.0, SUN) | clouds_runtime(0.0, SUN, DRAFT_SKY))
        before = _tree_snapshot(world.node_tree)
        write_runtime(scene, WORLD_VALUES | layers_runtime(*layers, 7200.0, (0.6, 0.0, 0.8)) | clouds_runtime(7200.0, (0.6, 0.0, 0.8), DRAFT_SKY))
        assert scene["skyscape_rt_cloud_clock_s"] == 7200.0
        assert _tree_snapshot(world.node_tree) == before
    finally:
        bpy.data.scenes.remove(scene)


def test_cloud_time_edits_no_node(ui_scene):
    """The whole per-frame path (driver.update_sky_time) at two different moments edits neither the world tree nor the
    shadow material; only the scene's runtime values, the lamp and the plane's location change."""
    from skyscape.sky import driver
    from skyscape.sky.scene_setup import find_owned

    s = ui_scene.skyscape
    s.condition = 0.6
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    assert any(n.name.startswith(owned_name("Cloud Layer ")) for n in sky_tree(handle.world).nodes)
    shadow = handle.shadow_plane.data.materials[0].node_tree
    assert any(n.name.startswith(owned_name("Shadow Layer ")) for n in shadow.nodes), "no shadow-casting layer: the check would be empty"

    s.hour12, s.meridiem = 1, "AM"
    driver.update_sky_time(handle, s)
    world_before, shadow_before = _tree_snapshot(handle.world.node_tree), _tree_snapshot(shadow)
    clock_before = ui_scene["skyscape_rt_cloud_clock_s"]
    plane_before = tuple(handle.shadow_plane.location)
    s.hour12, s.minute = 8, 30
    driver.update_sky_time(handle, s)
    assert ui_scene["skyscape_rt_cloud_clock_s"] != clock_before  # time did move
    assert tuple(handle.shadow_plane.location) != plane_before  # the plane follows the sun
    assert _tree_snapshot(handle.world.node_tree) == world_before
    assert _tree_snapshot(shadow) == shadow_before


def test_weather_edits_no_node(ui_scene):
    """Condition, seed, wind, visibility and elevation change scene values and the sky table's pixels, never a node: an edited
    node makes Blender regenerate and recompile the shader. (The table and its lookup group are renamed: their key.)"""
    import re

    from skyscape.sky.scene_setup import find_owned
    from skyscape.sky.world_nodes import world_table

    def state():
        handle = find_owned(bpy.context)
        trees = {"world": handle.world.node_tree} | {m.name: m.node_tree for m in bpy.data.materials if m.get(OWNED_PROP)}
        return {k: re.sub(r"(Sky Table (?:Lookup )?)[0-9a-f]+", r"\1KEY", repr(_tree_snapshot(t))) for k, t in trees.items()}

    s = ui_scene.skyscape
    s.condition = 0.3
    bpy.ops.skyscape.create_sky()
    before, table, key = state(), world_table(find_owned(bpy.context).world), world_table(find_owned(bpy.context).world).name
    uid = table.session_uid
    s.condition = 0.7
    s.seed = 5
    s.use_visibility_override, s.visibility_km = True, 12.0
    s.use_wind_override, s.wind_speed_ms = True, 9.0
    s.elevation_m = 900.0
    now = world_table(find_owned(bpy.context).world)
    assert now.session_uid == uid and now.name != key  # the same image, refilled for the new atmosphere
    after = state()  # the shadow material for another number of layers may have been added
    assert {k: after[k] for k in before} == before
    s.quality = "draft"  # negative control: a tier is a different shader
    assert state()["world"] != before["world"]
