"""Tests for skyscape.sky.world_nodes and night_nodes: the World shader. Runs only under Blender."""

import math

import numpy as np
import pytest

from skyscape.constants import OWNED_PROP, owned_name
from skyscape.sky.cloudmodel import build_sky_state

bpy = pytest.importorskip("bpy")

from mathutils import Vector  # isort: skip
from skyscape.sky import night_nodes  # isort: skip
from skyscape.sky.world_nodes import build_world, update_world_time  # isort: skip

pytestmark = pytest.mark.blender

STATE = build_sky_state(0.2, 7)
GC_RA_DEG, GC_DEC_DEG = 266.417, -28.936  # galactic centre, J2000 (Reid and Brunthaler 2004)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _dir(az_deg: float, el_deg: float):
    az, el = math.radians(az_deg), math.radians(el_deg)
    return (math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el))


@pytest.fixture
def world():
    w = bpy.data.worlds.new("test world")
    yield w
    bpy.data.worlds.remove(w)


def _time(world, sun_el=40.0, moon=None, planets=None, rotation=IDENTITY):
    moon = moon or _dir(200.0, -30.0)
    update_world_time(world, _dir(160.0, sun_el), moon, rotation, planets or {})


def _node(world, name):
    return world.node_tree.nodes[owned_name(name)]


def _fac_source_value(world):
    """Value feeding the Night Mix factor; raises if the mix is not driven by a node."""
    link = _node(world, "Night Mix").inputs["Factor"].links
    assert link, "Night Mix factor is not linked"
    return link[0].from_node.outputs[0].default_value


def test_world_has_expected_tagged_nodes(world):
    world[OWNED_PROP] = True  # a world SkyScape made: Blender's default nodes go too
    build_world(world, STATE, "standard")
    nodes = world.node_tree.nodes
    for name in ("Atmosphere", "Night Mix", "Night Factor", "Stars", "Milky Way", "Moon Direction", "Sun Direction", "Output"):
        assert owned_name(name) in nodes, name
    assert all(n.get(OWNED_PROP) for n in nodes)
    assert _node(world, "Output").is_active_output
    assert _node(world, "Atmosphere").bl_idname == "ShaderNodeTexSky"


def test_build_leaves_user_nodes_alone(world):
    build_world(world, STATE, "standard")
    mine = world.node_tree.nodes.new("ShaderNodeValue")
    mine.name = "user value"
    build_world(world, STATE, "high")
    assert "user value" in world.node_tree.nodes
    untagged = sorted(n.name for n in world.node_tree.nodes if not n.get(OWNED_PROP))
    assert untagged == ["Background", "World Output", "user value"]  # a world that is not SkyScape's keeps all of these


def test_update_changes_only_input_values_not_topology(world):
    build_world(world, STATE, "standard")
    _time(world, sun_el=40.0)
    tree = world.node_tree
    before = (len(tree.nodes), len(tree.links))
    elevation_before = _node(world, "Atmosphere").sun_elevation
    moon_z_before = _node(world, "Moon Direction").inputs["Z"].default_value
    _time(world, sun_el=-5.0, moon=_dir(10.0, 50.0), planets={"venus": (_dir(80.0, 20.0), -4.0)})
    assert (len(tree.nodes), len(tree.links)) == before
    assert _node(world, "Atmosphere").sun_elevation != elevation_before
    assert _node(world, "Moon Direction").inputs["Z"].default_value != moon_z_before


def test_nishita_sun_sits_in_the_requested_direction(world):
    """The sun disc is where update_world_time says: bright toward the direction, dim 90 degrees away."""
    build_world(world, STATE, "draft")
    for az, el in ((160.0, 40.0), (20.0, 15.0), (300.0, 8.0), (75.0, 25.0)):
        update_world_time(world, _dir(az, el), _dir(0, -60), IDENTITY, {})
        toward, _ = _render_scene(world, _dir(az, el), "CYCLES", lens=60.0)
        away, _ = _render_scene(world, _dir(az + 90.0, el), "CYCLES", lens=60.0)
        assert _luminance(toward) > 5.0 * _luminance(away), (az, el)


def test_sun_azimuth_turns_the_texture_mapping_not_sun_rotation(world):
    """EEVEE bakes ``sun_rotation`` into the shader source as a constant, so writing it every frame compiles a new
    half-megabyte world shader every frame. The azimuth goes into the node's texture mapping (a uniform) instead."""
    build_world(world, STATE, "standard")
    for az in (160.0, 20.0, 300.0):
        update_world_time(world, _dir(az, 30.0), _dir(0, -60), IDENTITY, {})
        sky = _node(world, "Atmosphere")
        assert sky.sun_rotation == 0.0, az
        assert sky.texture_mapping.rotation[2] == pytest.approx(math.atan2(*_dir(az, 30.0)[:2]), abs=1e-6), az


def test_one_nishita_node_serves_every_ray(world):
    """Blender recomputes a Nishita node's sky texture on every world update (about 200 ms each for Standard on an
    integrated GPU), so the world has one, with the disc; other rays get it through the disc mask."""
    build_world(world, STATE, "standard")
    skies = [n for n in world.node_tree.nodes if n.bl_idname == "ShaderNodeTexSky"]
    assert [n.name for n in skies] == [owned_name("Atmosphere")]
    assert skies[0].sun_disc


def test_update_clears_a_sun_rotation_left_by_an_older_version(world):
    build_world(world, STATE, "draft")
    _node(world, "Atmosphere").sun_rotation = 1.2  # what 0.1.0 wrote
    _time(world)
    assert _node(world, "Atmosphere").sun_rotation == 0.0


def test_night_layer_fades_with_sun_elevation(world):
    build_world(world, STATE, "standard")
    _time(world, sun_el=10.0)
    assert _fac_source_value(world) == pytest.approx(0.0)
    _time(world, sun_el=-18.0)
    assert _fac_source_value(world) == pytest.approx(1.0)
    _time(world, sun_el=-5.0)
    assert 0.0 < _fac_source_value(world) < 1.0


def test_star_texture_bakes_once_and_is_cached(world):
    night_nodes.forget_star_image()
    start = night_nodes.BAKE_COUNT
    first = night_nodes.star_image("draft")
    second = night_nodes.star_image("draft")
    build_world(world, STATE, "draft")
    assert first is second
    assert night_nodes.BAKE_COUNT - start == 1
    assert first.get(OWNED_PROP)
    assert first.colorspace_settings.name == "Non-Color"


def _pixels(image):
    a = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(image.size[1], image.size[0], 4)


def _equirect_pixel(image, ra_deg, dec_deg):
    """Value at a celestial position; the map has RA 0 in the middle and RA increasing to the left."""
    w, h = image.size
    x = int(((0.5 - ra_deg / 360.0) % 1.0) * w) % w
    y = min(h - 1, max(0, int((0.5 + dec_deg / 180.0) * h)))
    return float(_pixels(image)[y, x, :3].sum())


def test_star_map_puts_sirius_where_sirius_is(world):
    night_nodes.forget_star_image()
    image = night_nodes.star_image("draft")
    sirius = _equirect_pixel(image, 101.287, -16.716)
    empty = _equirect_pixel(image, 101.287 + 8.0, -16.716 + 8.0)
    assert sirius > 5.0 * max(empty, 1e-4)


def test_milky_way_map_has_its_core_where_the_galactic_centre_is(world):
    """The orientation check for data/milkyway.jpg: RA 0 in the middle, RA increasing to the left."""
    build_world(world, STATE, "standard")
    image = _node(world, "Milky Way").image
    core = _equirect_pixel(image, GC_RA_DEG, GC_DEC_DEG)
    pole = _equirect_pixel(image, 192.859, 27.128)  # north galactic pole: far from the plane
    assert core > 2.0 * pole


def _render_mean(scene, size=32):
    import os
    import tempfile

    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_test_"), "r.exr")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=scene.name)
    img = bpy.data.images.load(path)
    try:
        px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(px)  # (list(img.pixels) comes back empty here)
    finally:
        bpy.data.images.remove(img)
        os.remove(path)
    return px, size


def _luminance(px):
    rgba = px.reshape(-1, 4)
    return float((0.2126 * rgba[:, 0] + 0.7152 * rgba[:, 1] + 0.0722 * rgba[:, 2]).mean())


def _render_scene(world, look, engine, lens=18.0, samples=8):
    scene = bpy.data.scenes.new("test render")
    scene.world = world
    scene.render.engine = engine
    if engine == "CYCLES":
        scene.cycles.samples = samples
        scene.cycles.device = "CPU"
        scene.cycles.use_denoising = False
    cam_data = bpy.data.cameras.new("test cam")
    cam_data.lens = lens
    cam = bpy.data.objects.new("test cam", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 0.0)
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = Vector(look).to_track_quat("-Z", "Y")
    scene.camera = cam
    try:
        return _render_mean(scene)
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cam_data)


@pytest.mark.parametrize("engine", ["CYCLES", "BLENDER_EEVEE"])
def test_world_renders_without_error_in_eevee_and_cycles(world, engine):
    build_world(world, STATE, "draft")
    _time(world, sun_el=40.0)
    px, _ = _render_scene(world, _dir(160.0, 30.0), engine, lens=24.0)
    lum = _luminance(px)
    assert math.isfinite(lum) and lum > 0.01


def _moon_light(world, sun, moon):
    """Luminance the moon adds when the camera looks at it: the render with the moon there minus the same view without it."""
    update_world_time(world, sun, moon, IDENTITY, {})
    with_moon, _ = _render_scene(world, moon, "CYCLES", lens=2000.0)  # a 1 degree field
    update_world_time(world, sun, (0.0, 0.0, -1.0), IDENTITY, {})
    without, _ = _render_scene(world, moon, "CYCLES", lens=2000.0)
    return _luminance(with_moon) - _luminance(without)


def test_moon_disc_shows_its_phase(world):
    """Full moon (sun on the far side of the sky) is lit; a new moon (sun almost behind it) adds next to nothing."""
    build_world(world, STATE, "draft")
    full = _moon_light(world, _dir(20.0, -30.0), _dir(200.0, 30.0))
    new = _moon_light(world, _dir(20.0, -3.0), _dir(20.0, 3.5))
    assert full > 0.02
    assert full > 20.0 * max(new, 1e-5)


def test_moon_texture_shows_the_near_side_with_north_up(world):
    """Full moon, camera up = lunar north: the render matches the map seen orthographically (north up, Crisium on the right).

    The expected disc is computed from the map pixels directly (lon = atan2(x, z), lat = asin(y)), independent of the nodes;
    a mirrored or flipped map correlates poorly.
    """
    build_world(world, STATE, "standard")
    sun = _dir(180.0, -45.0)
    moon = _dir(0.0, 45.0)
    update_world_time(world, sun, moon, IDENTITY, {})  # identity rotation: celestial north is world +Z (up)
    px, size = _render_scene(world, moon, "CYCLES", lens=3200.0, samples=16)
    render = px.reshape(size, size, 4)[:, :, :3].sum(axis=2)[::-1]  # row 0 at the top now
    mp = _pixels(_node(world, "Moon Texture").image)[:, :, :3].sum(axis=2)
    mh, mw = mp.shape
    half_fov = math.atan(18.0 / 3200.0)
    sin_r = math.sin(math.radians(0.2666))
    got, want = [], []
    for row in range(size):
        for col in range(size):
            x = (col + 0.5) / size * 2.0 - 1.0
            y = 1.0 - (row + 0.5) / size * 2.0
            dx, dy = x * math.tan(half_fov) / sin_r, y * math.tan(half_fov) / sin_r  # disc radii
            r2 = dx * dx + dy * dy
            if r2 > 0.7**2:
                continue
            lon = math.atan2(dx, math.sqrt(1.0 - r2))
            lat = math.asin(dy)
            mx = min(mw - 1, int((0.5 + lon / (2 * math.pi)) * mw))
            my = min(mh - 1, int((0.5 + lat / math.pi) * mh))
            got.append(render[row, col])
            want.append(mp[my, mx])
    assert len(got) > 150
    assert np.corrcoef(got, want)[0, 1] > 0.8


def test_moon_texture_is_the_bundled_map(world):
    build_world(world, STATE, "standard")
    image = _node(world, "Moon Texture").image
    assert image.size[0] == 1024
    assert image.get(OWNED_PROP)


def test_sun_disc_is_seen_by_the_camera_but_does_not_light_the_scene(world):
    """A white ground plane lit by the world alone gets sky light only: the Sun lamp is what lights it (no double lighting)."""
    build_world(world, STATE, "draft")
    update_world_time(world, _dir(0.0, 45.0), _dir(0, -60), IDENTITY, {})
    scene = bpy.data.scenes.new("ground test")
    scene.world = world
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    mesh = bpy.data.meshes.new("ground")
    mesh.from_pydata([(-100, -100, 0), (100, -100, 0), (100, 100, 0), (-100, 100, 0)], [], [(0, 1, 2, 3)])
    plane = bpy.data.objects.new("ground", mesh)
    scene.collection.objects.link(plane)
    cam_data = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_data)
    cam.location = (0.0, 0.0, 50.0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    try:
        lit = _luminance(_render_mean(scene)[0])
        _node(world, "Atmosphere").sun_disc = False
        dark = _luminance(_render_mean(scene)[0])
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(plane)
        bpy.data.objects.remove(cam)
        bpy.data.meshes.remove(mesh)
        bpy.data.cameras.remove(cam_data)
    assert lit == pytest.approx(dark, rel=0.05)


@pytest.mark.parametrize(("quality", "resolution"), [("draft", "128"), ("standard", "256"), ("high", "512")])
def test_quality_sets_the_world_light_probe_resolution(quality, resolution):
    w = bpy.data.worlds.new("SkyScape Probe Test")
    w[OWNED_PROP] = True
    try:
        build_world(w, build_sky_state(0.5, 5), quality)
        assert w.probe_resolution == resolution
    finally:
        bpy.data.worlds.remove(w)


def test_a_world_we_do_not_own_keeps_its_probe_resolution(world):
    world.probe_resolution = "2048"
    build_world(world, build_sky_state(0.5, 5), "draft")
    assert world.probe_resolution == "2048"


def test_star_maps_of_different_qualities_coexist():
    """Review finding: one global star map was removed and re-baked whenever another scene used another quality."""
    from skyscape.sky.night_nodes import forget_star_image, star_image

    forget_star_image()
    try:
        draft = star_image("draft")
        standard = star_image("standard")
        assert draft.name in bpy.data.images and tuple(draft.size) == (2048, 1024)
        assert tuple(standard.size) == (4096, 2048)
    finally:
        forget_star_image()
