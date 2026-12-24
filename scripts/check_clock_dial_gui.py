"""Dev-only: drive the clock dial and the calendar popup in a real window with simulated input, and take screenshots. Run:

blender --factory-startup --enable-event-simulate --python scripts/check_clock_dial_gui.py -- <output folder> [light|dark] [UI scale]

Prints DIAL_RESULT lines and exits at once, without writing Blender's shared quit.blend. Never run it on a file you care about.
"""

import functools
import math
import os
import sys

import bpy

sys.path.insert(0, ".")
import skyscape
from skyscape import clock_dial, clockface, milkyway_download
from skyscape.sky import driver, milkyway_map

args = sys.argv[sys.argv.index("--") + 1 :]
out, theme, scale = (*args, *("dark", "1.0")[len(args) - 1 :])
print = functools.partial(print, flush=True)
os.makedirs(out, exist_ok=True)
skyscape.register()
bpy.context.preferences.view.show_splash = False
bpy.context.preferences.view.ui_scale = float(scale)
if theme == "light":
    path = next(os.path.join(d, "Blender_Light.xml") for d in bpy.utils.preset_paths("interface_theme") if os.path.exists(os.path.join(d, "Blender_Light.xml")))
    bpy.ops.script.execute_preset(filepath=path, menu_idname="USERPREF_MT_interface_theme_presets")

window = bpy.context.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == "VIEW_3D")
region = next(r for r in area.regions if r.type == "WINDOW")
sidebar = next(r for r in area.regions if r.type == "UI")
area.spaces.active.show_region_ui = True


def event(kind, value, x, y, **mods):
    window.event_simulate(type=kind, value=value, x=int(x), y=int(y), **mods)


def shot(name):
    bpy.ops.screen.screenshot(filepath=os.path.join(out, f"{theme}_{scale}_{name}.png"))


def time_now():
    return driver.clock_text(driver.local_naive(bpy.context.scene.skyscape))


def layout():
    return clock_dial._layout(bpy.context, area, region)


def at(angle, length):
    dial = layout()
    a = math.radians(angle)
    return region.x + dial.cx + dial.radius * length * math.sin(a), region.y + dial.cy + dial.radius * length * math.cos(a)


def setup():
    sidebar.active_panel_category = "SkyScape"
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.skyscape.create_sky()
        area.spaces.active.shading.type = "MATERIAL"
        area.spaces.active.shading.use_scene_world = True
        area.spaces.active.shading.use_scene_lights = True
        bpy.ops.ed.undo_push(message="before the dial")


def open_dial():
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.skyscape.clock_dial("INVOKE_DEFAULT")


def press_minute_hand():
    x, y = at(clockface.hand_angles_deg(clock_dial._minutes(bpy.context.scene.skyscape))[1], 0.75)
    event("MOUSEMOVE", "NOTHING", x, y)
    event("LEFTMOUSE", "PRESS", x, y)


def move(angle):
    return lambda: event("MOUSEMOVE", "NOTHING", *at(angle, 0.75))


def release():
    event("LEFTMOUSE", "RELEASE", *at(180, 0.75))


def key(kind):
    def send():
        where = at(0, 0.3) if clock_dial.is_open() else (region.x + region.width * 0.4, region.y + region.height * 0.6)
        event(kind, "PRESS", *where)
        event(kind, "RELEASE", *where)

    return send


def report(label):
    return lambda: print("DIAL_RESULT", label, time_now(), "open" if clock_dial.is_open() else "closed")


def undo():
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.ed.undo()


def calendar_popup():
    with bpy.context.temp_override(window=window, area=area, region=region):
        event("MOUSEMOVE", "NOTHING", region.x + region.width * 0.4, region.y + region.height * 0.5)
        bpy.ops.wm.call_panel(name="SKYSCAPE_PT_calendar", keep_open=True)


def timelapse():
    s = bpy.context.scene.skyscape
    s.hour12, s.minute, s.meridiem, s.tl_end_minutes, s.tl_pacing = 4, 36, "AM", 1320, "linear_time"  # frame 1 is before sunrise
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.skyscape.bake_timelapse()
    bpy.context.scene.frame_set(1)


def change_during_timelapse():
    s = bpy.context.scene.skyscape
    s.lock_wind = True
    s.condition = 0.7


def open_end_dial():
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.skyscape.clock_dial("INVOKE_DEFAULT", target="END")


def report_end(label):
    return lambda: print("DIAL_RESULT", label, driver.minutes_text(bpy.context.scene.skyscape.tl_end_minutes), "start", time_now())


def night_popup(state):
    """The Moon & Night panel as it looks before, during and after the Milky Way download (nothing is downloaded)."""

    def show():
        milkyway_map.has_source = lambda: state == "after"
        milkyway_download.running = lambda: state == "during"
        milkyway_download.progress = lambda: 0.42
        with bpy.context.temp_override(window=window, area=area, region=region):
            event("MOUSEMOVE", "NOTHING", region.x + region.width * 0.4, region.y + region.height * 0.6)
            bpy.ops.wm.call_panel(name="SKYSCAPE_PT_moon_night", keep_open=True)

    return show


STEPS = [
    setup, lambda: None, lambda: shot("sidebar"), open_dial, lambda: shot("dial_noon"),
    press_minute_hand, move(90), move(180), move(270), report("dragged to 12:45"), release, lambda: shot("dial_dragged"),
    key("RET"), report("kept 12:45 closed"), undo, report("undone once to 12:00"),
    open_dial, press_minute_hand, move(300), release, key("ESC"), report("cancelled to 12:00 closed"),
    calendar_popup, lambda: shot("calendar"), timelapse, lambda: shot("timelapse"), change_during_timelapse, lambda: shot("timelapse_changed"),
    open_end_dial, lambda: shot("dial_end"), press_minute_hand, move(90), release, key("RET"), report_end("end moved to 10:15"),
    night_popup("before"), lambda: shot("night_before"), key("ESC"), night_popup("during"), lambda: shot("night_during"), key("ESC"),
    night_popup("after"), lambda: shot("night_after"), key("ESC"),
    lambda: (sys.stdout.flush(), os._exit(0)),
]
_steps = iter(STEPS)


def tick():
    step = next(_steps)
    try:
        step()
    except Exception as exc:
        print("DIAL_RESULT ERROR", getattr(step, "__name__", step), repr(exc))
    return 0.5


bpy.app.timers.register(tick, first_interval=2.0)
