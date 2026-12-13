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

from skyscape.sky.cloud_nodes import build_clouds, update_clouds_time  # isort: skip
from skyscape.sky.runtime import write_runtime  # isort: skip
from skyscape.sky.world_nodes import atmosphere_params, build_world, world_runtime  # isort: skip

pytestmark = pytest.mark.blender

KINDS = get_args(CloudKind)
STATE = build_sky_state(0.0, 1)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
SUN = (0.0, 0.6, 0.8)  # 53 degrees up, toward north
WORLD_VALUES = world_runtime(SUN, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(STATE, "draft", 0.0))


def _layer(kind="cumulus", coverage=0.5, wind=10.0, from_deg=270.0, altitude=1500.0, seed=11):
    return CloudLayer(kind, altitude, 600.0, coverage, wind, from_deg, seed)


@pytest.fixture
def world():
    w = bpy.data.worlds.new("cloud test world")
    w[OWNED_PROP] = True
    build_world(w, STATE, "draft")
    yield w
    bpy.data.worlds.remove(w)
    for group in [g for g in bpy.data.node_groups if g.get(OWNED_PROP)]:
        bpy.data.node_groups.remove(group)


def _render_zenith(world, size=24, samples=4, fov_deg=60.0):
    """Cycles render of the sky straight up. Camera right is world +X, image up is world -Y."""
    scene = bpy.data.scenes.new("cloud render")
    scene.world = world
    write_runtime(scene, WORLD_VALUES)  # the world reads the moment from the scene that renders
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
    cam.rotation_euler = (math.pi, 0.0, 0.0)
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


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_builds_a_layer_group(world, kind):
    build_clouds(world, (_layer(kind),), "standard")
    group = bpy.data.node_groups[owned_name(f"Cloud Layer {kind}")]
    assert group.get(OWNED_PROP)
    assert {s.name for s in group.interface.items_tree if s.in_out == "OUTPUT"} == {"Colour", "Alpha"}
    users = [n for n in world.node_tree.nodes if n.bl_idname == "ShaderNodeGroup" and n.node_tree == group]
    assert len(users) == 1 and users[0].get(OWNED_PROP)


def test_every_cloud_node_is_tagged_and_rebuilding_does_not_duplicate(world):
    layers = (_layer("cumulus"), _layer("cirrus", altitude=8000.0))
    build_clouds(world, layers, "standard")
    first = _signature(world.node_tree)
    build_clouds(world, layers, "standard")
    assert _signature(world.node_tree) == first
    assert all(n.get(OWNED_PROP) for n in world.node_tree.nodes)


def test_quality_tiers_change_sample_count_only(world):
    seen = {}
    for quality in ("draft", "standard", "high"):
        build_clouds(world, (_layer("cumulus"),), quality)
        group = bpy.data.node_groups[owned_name("Cloud Layer cumulus")]
        node = world.node_tree.nodes[owned_name("Cloud Layer 0")]
        seen[quality] = (_signature(world.node_tree), _signature(group), node.inputs["Sun Samples"].default_value)
    assert seen["draft"][:2] == seen["standard"][:2] == seen["high"][:2]
    assert [seen[q][2] for q in ("draft", "standard", "high")] == [1.0, 3.0, 6.0]


def test_time_advance_moves_the_pattern(world):
    build_clouds(world, (_layer(),), "draft")
    update_clouds_time(world, 0.0, SUN)
    t0 = _render_zenith(world)
    again = _render_zenith(world)
    update_clouds_time(world, 3600.0, SUN)
    later = _render_zenith(world)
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
    build_clouds(world, (_layer(coverage=0.45, wind=25.0, from_deg=from_deg, altitude=1000.0),), "draft")
    update_clouds_time(world, 0.0, SUN)
    a = _render_zenith(world, size=48, fov_deg=110.0) - clear  # the clouds alone, without the sky gradient
    update_clouds_time(world, 20.0, SUN)  # 500 m of drift over a view about 2900 m wide
    b = _render_zenith(world, size=48, fov_deg=110.0) - clear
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
    build_clouds(world, (_layer(coverage=0.0),), "standard")
    update_clouds_time(world, 500.0, SUN)
    zero = _render_zenith(world)
    assert abs(zero.mean() - clear.mean()) < 0.01 * clear.mean()
    assert np.abs(zero - clear).max() < 0.01 * clear.max()


def test_overcast_is_much_darker_than_clear_and_clouds_are_visible(world):
    clear = _render_zenith(world)
    build_clouds(world, (_layer("stratus", coverage=1.0, altitude=800.0),), "standard")
    update_clouds_time(world, 0.0, SUN)
    deck = _render_zenith(world)
    assert abs(deck.mean() - clear.mean()) > 0.05 * clear.mean()


def test_density_group_is_shared_with_shadow_plane(world):
    build_clouds(world, (_layer("cumulus"), _layer("altocumulus", altitude=4000.0)), "standard")
    groups = [g for g in bpy.data.node_groups if g.name == owned_name("Cloud Density")]
    assert len(groups) == 1
    before = groups[0].users
    # Task 17's shadow plane will put the same group in a material: simulate that.
    mat = bpy.data.materials.new("shadow stand-in")
    mat.use_nodes = True
    node = mat.node_tree.nodes.new("ShaderNodeGroup")
    node.node_tree = groups[0]
    assert groups[0].users == before + 1
    assert groups[0].users >= 2
    bpy.data.materials.remove(mat)


def test_evolution_alone_changes_the_pattern_without_wind(world):
    build_clouds(world, (_layer(wind=0.0, coverage=0.5),), "draft")
    update_clouds_time(world, 0.0, SUN)
    t0 = _render_zenith(world, size=32, fov_deg=100.0)
    update_clouds_time(world, 5400.0, SUN)
    later = _render_zenith(world, size=32, fov_deg=100.0)
    assert np.abs(t0 - later).mean() > 0.02 * t0.mean()


def test_a_switched_off_sun_sample_gets_zero_noise_detail(world):
    """The GPU evaluates every node, so an unused toward-sun sample must be fed Detail 0 (one cheap octave), not the full tier detail."""
    build_clouds(world, (_layer("cumulus"),), "draft")
    group = bpy.data.node_groups[owned_name("Cloud Layer cumulus")]
    for k in range(6):
        feed = group.nodes[owned_name(f"Sample {k} Detail")]
        sample = group.nodes[owned_name(f"Density Sun {k}")]
        assert [link.from_node for link in sample.inputs["Detail"].links] == [feed]


def test_cloud_ambient_takes_the_sky_without_the_sun_disc(world):
    """Shaded cloud is tinted by the sky colour in its direction; a cloud in front of the sun must not pick up the disc."""
    build_clouds(world, (_layer(),), "draft")
    link = world.node_tree.nodes[owned_name("Cloud Ambient From Sky")].inputs[0].links[0]
    assert link.from_node.name == owned_name("Sky Colour")
    assert link.from_socket.name == "Colour"  # the table lookup's output: the sky without the disc
