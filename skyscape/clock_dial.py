"""The clock dial: an analog clock drawn over the 3D Viewport, whose hands set the time while the sky follows.

``skyscape.clock_dial`` opens it. It is a modal operator plus one draw handler, and adds nothing to the file. State lives
in ``_dial`` as plain numbers, never as Blender references: an undo, a closed viewport or a file load would leave those
dangling. ``close_dial`` can be called at any time; the add-on's unregister and the load_pre handler use it.
Geometry is in ``clockface``. Positions are region pixels, y up; time is minutes after midnight.
"""

import math
from dataclasses import dataclass

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import EnumProperty
from bpy.types import Operator, SpaceView3D
from gpu_extras.batch import batch_for_shader

from . import properties
from .clockface import (
    DAY_MINUTES,
    HOUR_HAND_LENGTH,
    MINUTE_HAND_LENGTH,
    DialLayout,
    drag_minutes,
    hand_angles_deg,
    snap,
)
from .sky import driver
from .sky.scene_setup import resolve_user_scene

_FONT = 0
_NAVIGATION = ("MIDDLEMOUSE", "WHEEL", "TRACKPAD", "NDOF", "MOUSEROTATE", "MOUSESMARTZOOM")
_PASSIVE = ("MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "TIMER", "WINDOW_DEACTIVATE")


@dataclass
class _Dial:
    region: int  # as_pointer() of the viewport's window region
    y: float  # where it was opened
    original: int  # the time to go back to on Esc
    draw_handle: object
    target: str = "START"  # the time it sets: "START" (the time) or "END" (the timelapse's End Time)
    hand: str = ""  # the hand being dragged
    angle_deg: float = 0.0  # pointer angle at the last drag event
    minutes: float = 0.0  # unsnapped time while dragging


_dial: _Dial | None = None


def is_open() -> bool:
    return _dial is not None


def close_dial() -> None:
    """Take the dial off the screen. Safe to call when none is open."""
    global _dial
    dial, _dial = _dial, None
    if dial is not None:
        SpaceView3D.draw_handler_remove(dial.draw_handle, "WINDOW")


@persistent
def close_dial_handler(*_args) -> None:
    """load_pre: a dial must not outlive the file it was opened in."""
    close_dial()


def _settings(context):
    return resolve_user_scene(context).skyscape


def _read(settings, target: str) -> int:
    return settings.tl_end_minutes if target == "END" else round(driver.clock_hours(settings) * 60)


def _minutes(settings) -> int:
    return _read(settings, _dial.target if _dial is not None else "START")


def _write(settings, minutes: int) -> None:
    if minutes == _minutes(settings):
        return
    with properties.quiet():
        if _dial.target == "END":
            settings.tl_end_minutes = minutes
        else:
            driver.set_clock_minutes(settings, minutes)
    properties.refresh_time(settings)


def _window_region(area):
    return next((r for r in area.regions if r.type == "WINDOW"), None)


def _find(context):
    """(area, region) the dial is drawn in, or ``None`` when that viewport is gone."""
    for area in context.window.screen.areas:
        if area.type == "VIEW_3D":
            region = _window_region(area)
            if region is not None and region.as_pointer() == _dial.region:
                return area, region
    return None


def _layout(context, area, region) -> DialLayout:
    """Sized for the region as it is now. The sidebar covers part of the region only when regions overlap."""
    system = context.preferences.system
    sidebar = next((r.width for r in area.regions if r.type == "UI"), 0) if system.use_region_overlap else 0
    inset = sidebar if sidebar > 1 else 0
    return DialLayout.fit(region.width, region.height, inset, _dial.y, system.ui_scale)


def open_dial(context, mouse_y: float, target: str = "START") -> bool:
    """Show the dial for ``target`` in the context's viewport, level with ``mouse_y`` (window pixels). False without a
    viewport."""
    global _dial
    close_dial()
    area = context.area
    region = _window_region(area) if area is not None and area.type == "VIEW_3D" else None
    if region is None:
        return False
    handle = SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_PIXEL")
    _dial = _Dial(region.as_pointer(), mouse_y - region.y, _read(_settings(context), target), handle, target)
    area.tag_redraw()
    return True


def handle_event(context, event) -> str:
    """React to one event: "running" (used), "pass" (not ours), "keep" or "cancel" (the dial is done)."""
    if _dial is None:
        return "cancel"
    found = _find(context)
    if found is None:
        return "keep"
    area, region = found
    settings = _settings(context)  # looked up every time: an undo replaces the scene's data
    layout = _layout(context, area, region)
    x, y = event.mouse_x - region.x, event.mouse_y - region.y
    if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
        _write(settings, _dial.original)
        area.tag_redraw()
        return "cancel"
    if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
        return "keep"
    if event.type == "LEFTMOUSE" and event.value == "RELEASE":
        _dial.hand = ""
        area.tag_redraw()
        return "running"
    if event.type == "LEFTMOUSE":
        return _press(settings, layout, area, x, y)
    if event.type == "MOUSEMOVE" and _dial.hand:
        angle = layout.angle_deg(x, y)
        _dial.minutes = drag_minutes(_dial.minutes, _dial.hand, _dial.angle_deg, angle)
        _dial.angle_deg = angle
        _write(settings, snap(_dial.minutes, 5 if event.ctrl else 1))
        area.tag_redraw()
        return "running"
    if event.type in _PASSIVE or event.type.startswith(_NAVIGATION):
        return "pass"
    return "running"


def _press(settings, layout: DialLayout, area, x: float, y: float) -> str:
    minutes = _minutes(settings)
    part = layout.hit(x, y, minutes)
    if part in {"outside", "close"}:
        return "keep"
    if part in {"am", "pm"}:
        _write(settings, minutes % (DAY_MINUTES // 2) + (DAY_MINUTES // 2 if part == "pm" else 0))
    elif part in {"hour", "minute"}:
        _dial.hand, _dial.angle_deg, _dial.minutes = part, layout.angle_deg(x, y), float(minutes)
    area.tag_redraw()
    return "running"


class SKYSCAPE_OT_clock_dial(Operator):
    bl_idname = "skyscape.clock_dial"
    bl_label = "Clock"
    bl_description = "Set the time on a clock: drag a hand (Ctrl for 5-minute steps). Enter or a click outside keeps the time, Esc goes back"
    bl_options = {"UNDO"}

    target: EnumProperty(items=[("START", "Time", ""), ("END", "End Time", "")], options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        if not open_dial(context, event.mouse_y, self.target):
            self.report({"WARNING"}, "Open the clock from a 3D Viewport.")
            return {"CANCELLED"}
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        original = _dial.original if _dial is not None else None
        try:
            result = handle_event(context, event)
        except Exception:
            close_dial()  # never leave a dial on screen that no longer listens
            raise
        if result == "running":
            return {"RUNNING_MODAL"}
        if result == "pass":
            return {"PASS_THROUGH"}
        changed = result == "keep" and _read(_settings(context), self.target) != original
        close_dial()
        for area in context.window.screen.areas:
            area.tag_redraw()
        return {"FINISHED"} if changed else {"CANCELLED"}  # FINISHED adds the one undo step

    def cancel(self, _context):
        close_dial()


# ---------------------------------------------------------------- drawing


def _polar(layout: DialLayout, angle_deg: float, length: float) -> tuple[float, float]:
    a = math.radians(angle_deg)
    return layout.cx + layout.radius * length * math.sin(a), layout.cy + layout.radius * length * math.cos(a)


def _fill(points, color) -> None:
    """A filled convex shape."""
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": points}, indices=[(0, i, i + 1) for i in range(1, len(points) - 1)])
    shader.uniform_float("color", color)
    batch.draw(shader)


def _lines(points, color, width: float, kind: str = "LINES") -> None:
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    batch = batch_for_shader(shader, kind, {"pos": [(x, y, 0.0) for x, y in points]})
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _disc(cx: float, cy: float, radius: float, color, edge=None) -> None:
    ring = [(cx + radius * math.cos(math.tau * i / 96), cy + radius * math.sin(math.tau * i / 96)) for i in range(97)]
    _fill(ring[:-1], color)
    _lines(ring, edge or color, 1.5, "LINE_STRIP")  # the anti-aliased line also smooths the fill's edge


def _box(bounds, radius: float, color, edge=None) -> None:
    """A rounded rectangle."""
    x0, y0, x1, y1 = bounds
    points = []
    for cx, cy, start in ((x1 - radius, y1 - radius, 0), (x0 + radius, y1 - radius, 90), (x0 + radius, y0 + radius, 180), (x1 - radius, y0 + radius, 270)):
        points += [(cx + radius * math.cos(math.radians(start + 15 * i)), cy + radius * math.sin(math.radians(start + 15 * i))) for i in range(7)]
    _fill(points, color)
    _lines([*points, points[0]], edge or color, 1.5, "LINE_STRIP")


def _text(text: str, x: float, y: float, size: float, color) -> None:
    """Text centred on a point; every line of a size sits on the same baseline."""
    blf.size(_FONT, size)
    width = blf.dimensions(_FONT, text)[0]
    cap = blf.dimensions(_FONT, "0")[1]
    blf.color(_FONT, *color)
    blf.position(_FONT, round(x - width / 2), round(y - cap / 2), 0)
    blf.draw(_FONT, text)


def _draw() -> None:
    """Draw handler: runs for every 3D viewport, draws in the dial's own."""
    context = bpy.context
    if _dial is None or context.region is None or context.region.as_pointer() != _dial.region:
        return
    settings = _settings(context)
    layout = _layout(context, context.area, context.region)
    r = layout.radius
    ui = context.preferences.themes[0].user_interface
    panel, face, accent = tuple(ui.wcol_menu_back.inner), tuple(ui.wcol_text.inner), tuple(ui.wcol_radio.inner_sel)
    text, on_accent = (*ui.wcol_menu_back.text, 1.0), (*ui.wcol_radio.text_sel, 1.0)
    on_face = (*ui.wcol_text.text, 1.0)
    button, on_button = tuple(ui.wcol_radio.inner), (*ui.wcol_radio.text, 1.0)
    edge = (*(0.35 * t + 0.65 * p for t, p in zip(text, panel[:3], strict=False)), 1.0)  # opaque: nothing behind the dial shows through
    minutes = _minutes(settings)

    gpu.state.blend_set("ALPHA")
    try:
        _box(layout.bounds, 0.1 * r, (*panel[:3], 1.0), edge)
        x0, y0, x1, y1 = layout.button("close")
        _text(driver.minutes_text(minutes), layout.cx, (y0 + y1) / 2, 0.22 * r, text)
        inset = (x1 - x0) * 0.3
        _lines([(x0 + inset, y0 + inset), (x1 - inset, y1 - inset), (x0 + inset, y1 - inset), (x1 - inset, y0 + inset)], text, max(0.02 * r, 1.5))

        _disc(layout.cx, layout.cy, r, (*face[:3], 1.0), edge)
        ticks = [p for i in range(60) if i % 5 for p in (_polar(layout, i * 6, 0.93), _polar(layout, i * 6, 0.97))]
        marks = [p for i in range(12) for p in (_polar(layout, i * 30, 0.9), _polar(layout, i * 30, 0.97))]
        _lines(ticks, (*on_face[:3], 0.45), 1.0)
        _lines(marks, on_face, max(0.02 * r, 1.5))
        for hour in range(1, 13):
            _text(str(hour), *_polar(layout, hour * 30, 0.75), 0.16 * r, on_face)

        hour_deg, minute_deg = hand_angles_deg(minutes)
        for name, angle, length, width in (("hour", hour_deg, HOUR_HAND_LENGTH, 0.07), ("minute", minute_deg, MINUTE_HAND_LENGTH, 0.04)):
            color = accent if name == "minute" or _dial.hand == name else on_face
            _lines([_polar(layout, angle + 180, 0.1), _polar(layout, angle, length)], (*color[:3], 1.0), max(width * r, 2.0))
        _disc(layout.cx, layout.cy, 0.05 * r, (*accent[:3], 1.0))

        for name, selected in (("am", minutes < DAY_MINUTES // 2), ("pm", minutes >= DAY_MINUTES // 2)):
            box = layout.button(name)
            _box(box, 0.05 * r, (*(accent if selected else button)[:3], 1.0), edge)
            _text(name.upper(), (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 0.15 * r, on_accent if selected else on_button)
    finally:
        gpu.state.blend_set("NONE")


def register() -> None:
    bpy.utils.register_class(SKYSCAPE_OT_clock_dial)


def unregister() -> None:
    close_dial()
    bpy.utils.unregister_class(SKYSCAPE_OT_clock_dial)
