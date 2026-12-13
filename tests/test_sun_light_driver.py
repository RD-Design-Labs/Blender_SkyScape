"""Tests for skyscape.sky.sun_light: drive a Sun object from the derived light. Runs only under Blender."""

import math

import pytest

from skyscape.sky.lighting import sun_light

bpy = pytest.importorskip("bpy")

from mathutils import Vector  # isort: skip
from skyscape.sky.sun_light import SUN_ENERGY_PER_W_M2, SunOverrides, apply_sun_light  # isort: skip

pytestmark = pytest.mark.blender


@pytest.fixture
def sun():
    data = bpy.data.lights.new("test sun", "SUN")
    obj = bpy.data.objects.new("test sun", data)
    bpy.context.scene.collection.objects.link(obj)
    yield obj
    bpy.data.objects.remove(obj)
    bpy.data.lights.remove(data)


def _dir(az, el):
    a, e = math.radians(az), math.radians(el)
    return (math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e))


def test_strength_colour_angle_applied(sun):
    light = sun_light(12.0, 0.0)
    apply_sun_light(sun, light, _dir(250.0, 12.0), SunOverrides())
    assert sun.data.energy == pytest.approx(light.irradiance_w_m2 * SUN_ENERGY_PER_W_M2)
    assert tuple(sun.data.color) == pytest.approx(light.rgb)
    assert sun.data.angle == pytest.approx(math.radians(light.angular_diameter_deg))


def test_override_wins_and_clears(sun):
    light = sun_light(40.0, 0.0)
    over = SunOverrides(strength_w_m2=100.0, color_rgb=(0.2, 0.4, 0.6), angle_deg=5.0)
    apply_sun_light(sun, light, _dir(180.0, 40.0), over)
    assert sun.data.energy == pytest.approx(100.0 * SUN_ENERGY_PER_W_M2)
    assert tuple(sun.data.color) == pytest.approx((0.2, 0.4, 0.6))
    assert sun.data.angle == pytest.approx(math.radians(5.0))
    apply_sun_light(sun, light, _dir(180.0, 40.0), SunOverrides())  # clearing returns the derived values
    assert sun.data.energy == pytest.approx(light.irradiance_w_m2 * SUN_ENERGY_PER_W_M2)
    assert sun.data.angle == pytest.approx(math.radians(light.angular_diameter_deg))


def test_one_override_leaves_the_others_derived(sun):
    light = sun_light(40.0, 0.0)
    apply_sun_light(sun, light, _dir(180.0, 40.0), SunOverrides(angle_deg=3.0))
    assert sun.data.angle == pytest.approx(math.radians(3.0))
    assert sun.data.energy == pytest.approx(light.irradiance_w_m2 * SUN_ENERGY_PER_W_M2)


@pytest.mark.parametrize(("az", "el"), [(0.0, 30.0), (123.0, 5.0), (270.0, 80.0), (45.0, -10.0)])
def test_sun_aims_opposite_the_direction_vector(sun, az, el):
    d = _dir(az, el)
    apply_sun_light(sun, sun_light(max(el, 1.0), 0.0), d, SunOverrides())
    bpy.context.view_layer.update()
    travel = sun.matrix_world.to_quaternion() @ Vector((0.0, 0.0, -1.0))  # a Sun lamp emits along its local -Z
    assert travel.angle(-Vector(d)) == pytest.approx(0.0, abs=1e-4)


def _ground_luminance(world, extra=None):
    import os
    import tempfile

    import numpy as np

    scene = bpy.data.scenes.new("ground")
    scene.world = world
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = 16
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    mesh = bpy.data.meshes.new("ground")
    mesh.from_pydata([(-100, -100, 0), (100, -100, 0), (100, 100, 0), (-100, 100, 0)], [], [(0, 1, 2, 3)])
    plane = bpy.data.objects.new("ground", mesh)
    scene.collection.objects.link(plane)
    cam_data = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_data)
    cam.location = (0.0, 0.0, 50.0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    if extra is not None:
        scene.collection.objects.link(extra)
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_sun_"), "r.exr")
    scene.render.filepath = path
    try:
        bpy.ops.render.render(write_still=True, scene=scene.name)
        img = bpy.data.images.load(path)
        px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        os.remove(path)
    finally:
        if extra is not None:
            scene.collection.objects.unlink(extra)
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(plane)
        bpy.data.objects.remove(cam)
        bpy.data.meshes.remove(mesh)
        bpy.data.cameras.remove(cam_data)
    return float(px.reshape(-1, 4)[:, :3].mean())


def test_lamp_scale_matches_the_sky_sun_disc(sun):
    """1000 W/m2 on the lamp lights a white ground like the Nishita sun disc at intensity 1 does (the scale's definition)."""
    from skyscape.sky.cloudmodel import build_sky_state
    from skyscape.sky.world_nodes import build_world, update_world_time

    world = bpy.data.worlds.new("calibration world")
    try:
        build_world(world, build_sky_state(0.0, 1), "draft")
        d = _dir(0.0, 45.0)
        update_world_time(world, d, (0.0, 0.0, -1.0), ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), {})
        nodes = world.node_tree.nodes
        nodes["SkyScape Atmosphere"].sun_disc = False
        base = _ground_luminance(world)
        nodes["SkyScape Atmosphere"].sun_disc = True
        mask = nodes["SkyScape Sky No Disc"].inputs["Factor"]  # let the disc light the ground too
        world.node_tree.links.remove(mask.links[0])
        mask.default_value = 0.0
        with_disc = _ground_luminance(world) - base
        nodes["SkyScape Atmosphere"].sun_disc = False
        apply_sun_light(sun, sun_light(45.0, 0.0), d, SunOverrides(strength_w_m2=1000.0, color_rgb=(1.0, 1.0, 1.0), angle_deg=0.53))
        with_lamp = _ground_luminance(world, extra=sun) - base
    finally:
        bpy.data.worlds.remove(world)
    assert with_lamp == pytest.approx(with_disc, rel=0.1)
