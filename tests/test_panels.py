"""Tests for skyscape.panels: layout of the sidebar and a draw smoke test. Runs only under Blender."""

import types

import pytest

bpy = pytest.importorskip("bpy")

from skyscape import panels  # isort: skip

pytestmark = pytest.mark.blender

ADVANCED_CHILDREN = {"SKYSCAPE_PT_clouds", "SKYSCAPE_PT_atmosphere", "SKYSCAPE_PT_sun_light", "SKYSCAPE_PT_moon_night", "SKYSCAPE_PT_north_scene"}


def _children(parent_id):
    return {c.bl_idname for c in panels.CLASSES if getattr(c, "bl_parent_id", None) == parent_id}


def test_advanced_panel_is_closed_by_default():
    assert "DEFAULT_CLOSED" in panels.SKYSCAPE_PT_advanced.bl_options
    assert _children("SKYSCAPE_PT_advanced") == ADVANCED_CHILDREN


def test_main_panel_shows_only_place_time_sky():
    assert _children("SKYSCAPE_PT_main") == {"SKYSCAPE_PT_place", "SKYSCAPE_PT_time", "SKYSCAPE_PT_sky", "SKYSCAPE_PT_advanced"}
    assert {c.bl_idname for c in panels.CLASSES if not hasattr(c, "bl_parent_id")} == {"SKYSCAPE_PT_main"}


def test_timelapse_is_a_collapsed_sub_panel_of_time():
    assert panels.SKYSCAPE_PT_timelapse.bl_parent_id == "SKYSCAPE_PT_time"
    assert "DEFAULT_CLOSED" in panels.SKYSCAPE_PT_timelapse.bl_options


def test_every_panel_lives_in_the_skyscape_sidebar_tab():
    for cls in panels.CLASSES:
        assert (cls.bl_space_type, cls.bl_region_type, cls.bl_category) == ("VIEW_3D", "UI", "SkyScape")


class FakeLayout:
    """Accepts any layout call and any nesting, recording property names so a draw can be checked."""

    def __init__(self, props=None):
        self.props = props if props is not None else []

    def prop(self, _data, name, **_kw):
        self.props.append(name)

    def __getattr__(self, _name):
        return lambda *a, **k: FakeLayout(self.props)

    active = enabled = True


@pytest.mark.parametrize("with_sky", [False, True])
def test_every_panel_draws_without_error(ui_scene, with_sky):
    if with_sky:
        bpy.ops.skyscape.create_sky()
    for cls in panels.CLASSES:
        cls.draw(types.SimpleNamespace(layout=FakeLayout()), bpy.context)


def test_sun_and_light_panel_offers_the_three_overrides(ui_scene):
    panel = types.SimpleNamespace(layout=FakeLayout())
    panels.SKYSCAPE_PT_sun_light.draw(panel, bpy.context)
    assert {"use_sun_strength", "use_sun_color", "use_sun_angle"} <= set(panel.layout.props)
