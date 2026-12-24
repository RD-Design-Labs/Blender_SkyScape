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
    assert {c.bl_idname for c in panels.CLASSES if not hasattr(c, "bl_parent_id")} == {"SKYSCAPE_PT_main", "SKYSCAPE_PT_calendar", "SKYSCAPE_PT_exact_time", "SKYSCAPE_PT_exact_end"}  # all but the first are popups


def test_every_panel_lives_in_the_skyscape_sidebar_tab():
    for cls in panels.CLASSES:
        assert (cls.bl_space_type, cls.bl_region_type, cls.bl_category) == ("VIEW_3D", "UI", "SkyScape")


class FakeLayout:
    """Accepts any layout call and any nesting, recording properties, operators and labels so a draw can be checked."""

    def __init__(self, parent=None):
        self.parent = parent
        self.props = parent.props if parent else []
        self.icons = parent.icons if parent else {}
        self.owners = parent.owners if parent else {}  # property or operator name to the layout it was drawn in
        self.operators = parent.operators if parent else []  # (idname, text, depress, properties)
        self.labels = parent.labels if parent else []
        self.menus = parent.menus if parent else []

    def prop(self, _data, name, **kw):
        self.props.append(name)
        self.icons[name] = kw.get("icon")
        self.owners[name] = self

    def operator(self, idname, text="", depress=False, **_kw):
        properties = types.SimpleNamespace()
        self.operators.append((idname, text, depress, properties))
        self.owners[idname] = self
        return properties

    def operator_menu_enum(self, idname, _prop, **_kw):
        self.menus.append(idname)
        self.owners[idname] = self

    def label(self, text="", **_kw):
        self.labels.append(text)

    def usable(self) -> bool:
        return self.enabled and (self.parent is None or self.parent.usable())

    def __getattr__(self, _name):
        return lambda *a, **k: FakeLayout(self)

    active = enabled = True


def _drawn(panel_class):
    layout = FakeLayout()
    panel_class.draw(types.SimpleNamespace(layout=layout), bpy.context)
    return layout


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


def test_each_lock_shows_its_own_state(ui_scene):
    s = ui_scene.skyscape
    locks = ("lock_condition", "lock_wind", "lock_layers", "lock_haze")
    for locked in locks:
        for name in locks:
            setattr(s, name, name == locked)
        layout = FakeLayout()
        panels.SKYSCAPE_PT_sky.draw(types.SimpleNamespace(layout=layout), bpy.context)
        assert {n: layout.icons[n] for n in locks} == {n: "LOCKED" if n == locked else "UNLOCKED" for n in locks}


def test_manual_place_fields_live_in_a_collapsed_sub_panel(ui_scene):
    manual = panels.SKYSCAPE_PT_manual
    assert manual.bl_parent_id == "SKYSCAPE_PT_place" and "DEFAULT_CLOSED" in manual.bl_options
    fields = {"latitude_deg", "longitude_deg", "elevation_m", "timezone"}
    place, inside = FakeLayout(), FakeLayout()
    panels.SKYSCAPE_PT_place.draw(types.SimpleNamespace(layout=place), bpy.context)
    manual.draw(types.SimpleNamespace(layout=inside), bpy.context)
    assert not fields & set(place.props) and set(inside.props) == fields


TIMELAPSE_ONLY = {"tl_pacing", "tl_frame_start", "tl_frame_end"}


def test_without_a_timelapse_there_is_one_time_button(ui_scene):
    layout = _drawn(panels.SKYSCAPE_PT_time)
    clocks = [(text, props.target) for idname, text, _d, props in layout.operators if idname == "skyscape.clock_dial"]
    assert clocks == [("Time: 12:00 PM", "START")]
    assert layout.menus == ["skyscape.apply_event"]
    assert "tl_enabled" in layout.props and not TIMELAPSE_ONLY & set(layout.props)


def test_a_timelapse_adds_the_end_time_and_its_settings(ui_scene):
    s = ui_scene.skyscape
    s.hour12, s.minute, s.meridiem, s.tl_pacing = 5, 30, "AM", "linear_time"
    s.tl_enabled = True
    ui_scene.frame_set(1)
    layout = _drawn(panels.SKYSCAPE_PT_time)
    clocks = [(text, props.target) for idname, text, _d, props in layout.operators if idname == "skyscape.clock_dial"]
    assert clocks == [("Start Time: 5:30 AM", "START"), ("End Time: 8:00 PM", "END")]
    assert layout.menus == ["skyscape.apply_span"]
    assert set(layout.props) >= TIMELAPSE_ONLY and "skyscape.bake_timelapse" in layout.owners
    assert "Frame 1: Jun 21, 2026, 5:30 AM" in layout.labels


def test_a_reversed_frame_range_is_explained(ui_scene):
    s = ui_scene.skyscape
    s.tl_enabled, s.tl_frame_start, s.tl_frame_end = True, 100, 50
    assert any("Last frame" in text for text in _drawn(panels.SKYSCAPE_PT_time).labels)


def test_the_date_is_one_button_that_opens_the_calendar(ui_scene):
    layout = _drawn(panels.SKYSCAPE_PT_time)
    opened = [(text, props.name, props.keep_open) for idname, text, _d, props in layout.operators if idname == "wm.call_panel"]
    assert ("Jun 21, 2026", "SKYSCAPE_PT_calendar", True) in opened
    assert not {"year", "month", "day", "hour12", "minute", "meridiem"} & set(layout.props)
    assert {"year", "month", "day"} <= set(_drawn(panels.SKYSCAPE_PT_calendar).props)  # still there to type or keyframe
    assert set(_drawn(panels.SKYSCAPE_PT_exact_time).props) == {"hour12", "minute", "meridiem"}
    assert set(_drawn(panels.SKYSCAPE_PT_exact_end).props) == {"end_hour12", "end_minute", "end_meridiem"}


def test_calendar_grid_lists_the_month_and_marks_the_day(ui_scene):
    s = ui_scene.skyscape
    s.year, s.month, s.day = 2028, 2, 29
    layout = _drawn(panels.SKYSCAPE_PT_calendar)
    days = [(text, depress) for idname, text, depress, _p in layout.operators if idname == "skyscape.set_date"]
    assert [d for d, _ in days] == [str(n) for n in range(1, 30)]
    assert [d for d, on in days if on] == ["29"]
    assert "February 2028" in layout.labels


def test_moon_and_night_offers_the_download_then_its_settings(ui_scene, monkeypatch):
    from skyscape.sky import milkyway_map

    before = _drawn(panels.SKYSCAPE_PT_moon_night)
    assert "skyscape.download_milky_way" in before.owners and "milky_way_size" not in before.props
    monkeypatch.setattr(milkyway_map, "has_source", lambda: True)
    after = _drawn(panels.SKYSCAPE_PT_moon_night)
    assert "skyscape.download_milky_way" not in after.owners
    assert {"milky_way_size", "milky_way_compression"} <= set(after.props) and "skyscape.remove_milky_way" in after.owners
