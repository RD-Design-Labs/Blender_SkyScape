"""Tests for skyscape.properties and registration. Runs only under Blender."""

import pytest

bpy = pytest.importorskip("bpy")

import skyscape  # isort: skip
from skyscape import properties  # isort: skip
from skyscape.geo.cities import City  # isort: skip
from skyscape.sky.scene_setup import find_owned  # isort: skip

pytestmark = pytest.mark.blender


def _leftovers():
    names = [n for n in dir(bpy.types) if n.startswith(("SKYSCAPE_", "SkyScape"))]
    return names + (["Scene.skyscape"] if hasattr(bpy.types.Scene, "skyscape") else [])


def test_register_unregister_twice_leaves_no_leftovers():
    for _ in range(2):
        skyscape.register()
        assert "SKYSCAPE_PT_main" in dir(bpy.types) and hasattr(bpy.types.Scene, "skyscape")
        skyscape.unregister()
        assert _leftovers() == []


def test_settings_default_to_a_valid_place_and_time(ui_scene):
    s = ui_scene.skyscape
    assert (s.latitude_deg, s.timezone, s.quality) == (pytest.approx(47.6062), "America/Los_Angeles", "standard")
    assert 0.0 <= s.condition <= 1.0


def test_choosing_a_search_result_applies_the_place(ui_scene):
    s = ui_scene.skyscape
    properties.found_places[:] = [
        City("Oslo", "", "NO", 59.9139, 10.7522, 23.0, "Europe/Oslo", 600000),
        City("Cairo", "", "EG", 30.0444, 31.2357, 23.0, "Africa/Cairo", 9000000),
    ]
    s.city_results = "1"
    assert (s.place_name, s.timezone) == ("Cairo, EG", "Africa/Cairo")
    assert s.latitude_deg == pytest.approx(30.0444)
    properties.found_places.clear()


def test_quiet_blocks_updates_until_the_end(ui_scene):
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    handle = find_owned(bpy.context)
    before = handle.sun.rotation_quaternion.copy()
    with properties.quiet():
        s.hour12, s.meridiem = 6, "AM"
    assert tuple(handle.sun.rotation_quaternion) == tuple(before)  # nothing moved while quiet
    s.minute = 1  # a normal write updates
    assert tuple(handle.sun.rotation_quaternion) != tuple(before)


def test_updates_without_a_sky_do_nothing_and_do_not_fail(ui_scene):
    s = ui_scene.skyscape
    s.hour12 = 3
    s.condition = 0.9
    s.quality = "high"
    assert find_owned(bpy.context) is None


def test_changing_condition_redraws_the_cloud_layers(ui_scene):
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.condition = 0.0
    clear = s.sky_state_json
    s.condition = 1.0
    assert s.sky_state_json != clear
