"""Tests for skyscape.clock_dial: events to time, undoable cancel, and a dial that never gets stuck. Runs only under Blender.

The viewport is a stand-in (background Blender has no window to draw in); scripts/check_clock_dial_gui.py drives the real one.
"""

import math
import types

import pytest

bpy = pytest.importorskip("bpy")

import skyscape  # isort: skip
from skyscape import clock_dial, handlers  # isort: skip
from skyscape.sky import driver  # isort: skip

pytestmark = pytest.mark.blender


def _region(kind, x, width, pointer):
    return types.SimpleNamespace(type=kind, x=x, y=20, width=width, height=800, as_pointer=lambda: pointer)


@pytest.fixture
def view(ui_scene):
    """An open dial at 12:00 PM in a stand-in viewport."""
    area = types.SimpleNamespace(type="VIEW_3D", regions=[_region("UI", 1100, 300, 2), _region("WINDOW", 100, 1300, 1)], tag_redraw=lambda: None)
    context = types.SimpleNamespace(
        area=area, scene=ui_scene, window=types.SimpleNamespace(screen=types.SimpleNamespace(areas=[area]), scene=ui_scene),
        preferences=types.SimpleNamespace(system=types.SimpleNamespace(ui_scale=1.0, use_region_overlap=True)),  # background Blender has a UI scale of 0
    )
    assert clock_dial.open_dial(context, 420)
    yield context
    clock_dial.close_dial()


def _layout(view):
    return clock_dial._layout(view, view.area, view.area.regions[1])


def _send(view, kind, value="PRESS", at=(0, 0), ctrl=False):
    return clock_dial.handle_event(view, types.SimpleNamespace(type=kind, value=value, mouse_x=at[0] + 100, mouse_y=at[1] + 20, ctrl=ctrl))


def _point(view, angle_deg, length=0.7):
    dial = _layout(view)
    a = math.radians(angle_deg)
    return dial.cx + dial.radius * length * math.sin(a), dial.cy + dial.radius * length * math.cos(a)


def _drag(view, *angles, length=0.7, ctrl=False):
    assert _send(view, "LEFTMOUSE", at=_point(view, angles[0], length)) == "running"
    for angle in angles[1:]:
        assert _send(view, "MOUSEMOVE", "NOTHING", _point(view, angle, length), ctrl) == "running"
    _send(view, "LEFTMOUSE", "RELEASE", _point(view, angles[-1], length))


def _time(view):
    return driver.clock_text(driver.local_naive(view.scene.skyscape))


def test_dragging_the_minute_hand_moves_the_time_and_the_sky(view):
    bpy.ops.skyscape.create_sky()
    before = tuple(view.scene["skyscape_rt_sun_direction"])
    _drag(view, 0, 90, 180)
    assert _time(view) == "12:30 PM"
    assert tuple(view.scene["skyscape_rt_sun_direction"]) != before


def test_dragging_back_across_twelve_flips_to_am_and_keeps_the_date(view):
    s = view.scene.skyscape
    day = driver.settings_date(s)
    _drag(view, 0, 330)
    assert _time(view) == "11:55 AM"
    driver.set_clock_minutes(s, 1435)
    _drag(view, 330, 30)
    assert _time(view) == "12:05 AM" and driver.settings_date(s) == day


def test_the_hour_hand_and_the_ctrl_steps(view):
    driver.set_clock_minutes(view.scene.skyscape, 15 * 60)
    _drag(view, 90, 121, length=0.4)
    assert _time(view) == "4:02 PM"
    _drag(view, 12, 25, ctrl=True)
    assert _time(view) == "4:05 PM"


def test_moving_after_the_release_changes_nothing(view):
    _drag(view, 0, 90)
    assert _send(view, "MOUSEMOVE", "NOTHING", _point(view, 200)) == "pass"
    assert _time(view) == "12:15 PM"


def test_am_pm_buttons(view):
    x0, y0, x1, y1 = _layout(view).button("am")
    assert _send(view, "LEFTMOUSE", at=((x0 + x1) / 2, (y0 + y1) / 2)) == "running"
    assert _time(view) == "12:00 AM"


@pytest.mark.parametrize("key", ["ESC", "RIGHTMOUSE"])
def test_cancel_restores_the_time(view, key):
    _drag(view, 0, 90, 180)
    assert _send(view, key) == "cancel"
    assert _time(view) == "12:00 PM"


def test_enter_and_a_click_outside_keep_the_time(view):
    _drag(view, 0, 90)
    assert _send(view, "RET") == "keep" and _send(view, "LEFTMOUSE", at=(5, 5)) == "keep"
    assert _time(view) == "12:15 PM"


def test_navigation_passes_through_and_shortcuts_do_not(view):
    for kind in ("MIDDLEMOUSE", "WHEELUPMOUSE", "TRACKPADPAN", "NDOF_MOTION", "TIMER"):
        assert _send(view, kind) == "pass", kind
    assert _send(view, "X") == "running" and _send(view, "Z") == "running"  # no delete or undo behind the dial


def test_a_closed_viewport_ends_the_dial(view):
    view.window.screen.areas.clear()
    assert _send(view, "MOUSEMOVE", "NOTHING") == "keep"


def test_loading_a_file_closes_the_dial(view):
    assert handlers.close_dial_handler in bpy.app.handlers.load_pre
    handlers.close_dial_handler()
    assert not clock_dial.is_open()
    clock_dial.close_dial()  # twice is fine
    assert _send(view, "MOUSEMOVE", "NOTHING") == "cancel"


def test_disabling_the_addon_closes_the_dial(view):
    skyscape.unregister()
    assert not clock_dial.is_open()
    skyscape.register()  # the fixture unregisters it


def test_dial_stays_clear_of_an_overlapping_sidebar(view):
    assert 900 < _layout(view).bounds[2] <= 1000  # the 300 px sidebar covers the right of the 1300 px region
    view.preferences.system.use_region_overlap = False
    assert 1200 < _layout(view).bounds[2] <= 1300


def test_the_end_time_dial_moves_only_the_end_time(view):
    s = view.scene.skyscape
    s.tl_enabled = True
    clock_dial.close_dial()
    assert clock_dial.open_dial(view, 420, "END")
    _drag(view, 0, 90)  # the minute hand, from 8:00 PM
    assert (s.tl_end_minutes, _time(view)) == (1215, "12:00 PM")
    assert _send(view, "ESC") == "cancel"
    assert s.tl_end_minutes == 1200
