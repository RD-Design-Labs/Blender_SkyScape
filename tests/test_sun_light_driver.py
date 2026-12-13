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


def test_lamp_scale_matches_the_sky_sun_disc():
    """1000 W/m2 on the lamp lights like the sky's sun disc at intensity 1 (the scale's definition): the disc's
    irradiance at the zenith, centre radiance x solid angle x the mean of Blender's limb darkening over the disc
    (1 - 0.6 / 3, the world shader draws the same darkening), equals ``SUN_ENERGY_PER_W_M2 x 1000`` within 10%."""
    from skyscape.sky.cloudmodel import build_sky_state
    from skyscape.sky.skymodel import SUN_SIZE_RAD, sun_disc_radiance
    from skyscape.sky.world_nodes import LIMB_DARKENING, atmosphere_params

    params = atmosphere_params(build_sky_state(0.0, 1), "draft", 0.0)
    radiance = sun_disc_radiance(params, math.pi / 2.0)
    solid_angle = 2.0 * math.pi * (1.0 - math.cos(float(SUN_SIZE_RAD) / 2.0))
    irradiance = sum(radiance) / 3.0 * solid_angle * (1.0 - LIMB_DARKENING / 3.0)
    assert irradiance == pytest.approx(SUN_ENERGY_PER_W_M2 * 1000.0, rel=0.1)
