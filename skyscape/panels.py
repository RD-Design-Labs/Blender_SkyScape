"""The SkyScape sidebar (3D Viewport, N panel, "SkyScape" tab), spec S5.9.

Main panel: Create Sky, then Place, Time (with the timelapse settings once Timelapse is on) and Sky. Everything else lives under one
collapsed Advanced panel with five sub-panels: Clouds, Atmosphere, Sun & Light, Moon & Night, North & Scene.
"""

import calendar

import bpy
from bpy.types import Panel

from . import milkyway_download, properties
from .astro.moon import moon_position
from .astro.timeutil import julian_day
from .sky import driver, milkyway_map
from .sky.cloudmodel import okta_label
from .sky.scene_setup import find_owned, resolve_user_scene

_CATEGORY = "SkyScape"


class _Base:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = _CATEGORY


def _settings(context):
    """The settings of the user's scene, even when the Sky scene is the active one."""
    return resolve_user_scene(context).skyscape


def _lines(layout, lines):
    col = layout.column(align=True)
    for line in lines:
        col.label(text=line)


def _popup(layout, panel: str, text: str, icon: str = "NONE"):
    """A button that opens a panel as a popup, which stays open between clicks."""
    button = layout.operator("wm.call_panel", text=text, icon=icon)
    button.name, button.keep_open = panel, True


class SKYSCAPE_PT_main(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_main"
    bl_label = "SkyScape"

    def draw(self, context):
        layout = self.layout
        if find_owned(context) is None:
            layout.operator("skyscape.create_sky", icon="LIGHT_SUN")
        else:
            row = layout.row(align=True)
            row.operator("skyscape.create_sky", text="Update Sky", icon="FILE_REFRESH")
            row.operator("skyscape.remove_sky", text="Remove", icon="X")


class SKYSCAPE_PT_place(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_place"
    bl_label = "Place"
    bl_parent_id = "SKYSCAPE_PT_main"

    def draw(self, context):
        s, layout = _settings(context), self.layout
        row = layout.row(align=True)
        row.prop(s, "search_query", text="", placeholder="Search city...")
        row.operator("skyscape.search_city", text="", icon="VIEWZOOM")
        row.operator("skyscape.open_map", text="Map...")
        if properties.found_places:
            layout.prop(s, "city_results", text="Results")
        row = layout.row(align=True)
        row.operator("skyscape.lookup_online", icon="URL")
        row.operator("skyscape.paste_coordinates", text="Paste Coords", icon="PASTEDOWN")
        layout.prop(s, "coordinates_text", text="", placeholder="Or paste latitude, longitude")
        box = layout.box()
        _lines(box, driver.place_readout(s))


class SKYSCAPE_PT_manual(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_manual"
    bl_label = "Manual"
    bl_parent_id = "SKYSCAPE_PT_place"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s, layout = _settings(context), self.layout
        col = layout.column(align=True)
        col.prop(s, "latitude_deg")
        col.prop(s, "longitude_deg")
        col.prop(s, "elevation_m")
        layout.prop(s, "timezone", text="Time zone")


def _time_row(layout, text: str, target: str, fields: str) -> None:
    """A button that opens the clock for one time, with an arrow that opens its typed fields."""
    row = layout.row(align=True)
    row.operator("skyscape.clock_dial", text=text).target = target
    _popup(row, fields, "", icon="DOWNARROW_HLT")


class SKYSCAPE_PT_time(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_time"
    bl_label = "Time"
    bl_parent_id = "SKYSCAPE_PT_main"

    def draw(self, context):
        s, layout = _settings(context), self.layout
        moment = driver.current_moment(s)
        _popup(layout.row(), "SKYSCAPE_PT_calendar", driver.date_text(driver.settings_date(s)))
        start = driver.clock_text(driver.local_naive(s))
        _time_row(layout, f"{'Start Time' if s.tl_enabled else 'Time'}: {start}", "START", "SKYSCAPE_PT_exact_time")
        if s.tl_enabled:
            _time_row(layout, f"End Time: {driver.minutes_text(s.tl_end_minutes)}", "END", "SKYSCAPE_PT_exact_end")
            layout.operator_menu_enum("skyscape.apply_span", "span", text="Span Presets")
        else:
            layout.operator_menu_enum("skyscape.apply_event", "event", text="Event Presets")
        layout.prop(s, "tl_enabled", toggle=True, icon="TIME")
        if s.tl_enabled:
            box = layout.box()
            box.prop(s, "tl_pacing", text="Pacing")
            row = box.row(align=True)
            row.prop(s, "tl_frame_start", text="Frames")
            row.prop(s, "tl_frame_end", text="to")
            box.operator("skyscape.bake_timelapse")
            if moment.timelapse:
                local = moment.utc.astimezone(driver.zone(s))
                box.label(text=f"Frame {s.id_data.frame_current}: {driver.date_text(local)}, {driver.clock_text(local)}")
            else:
                box.label(text="Last frame must come after the first", icon="ERROR")
        _lines(layout.box(), driver.day_readout(s))


class SKYSCAPE_PT_calendar(_Base, Panel):
    """The calendar popup of the date button. The arrows move the chosen date itself, so grid, fields and sky agree."""

    bl_idname = "SKYSCAPE_PT_calendar"
    bl_label = "Date"
    bl_options = {"INSTANCED"}  # only opened as a popup, never listed in the sidebar

    def draw(self, context):
        s, layout = _settings(context), self.layout
        chosen = driver.settings_date(s)
        row = layout.row(align=True)
        row.operator("skyscape.shift_month", text="", icon="REW").months = -12
        row.operator("skyscape.shift_month", text="", icon="TRIA_LEFT").months = -1
        title = row.row()
        title.alignment = "CENTER"
        title.label(text=f"{chosen:%B} {chosen.year}")
        row.operator("skyscape.shift_month", text="", icon="TRIA_RIGHT").months = 1
        row.operator("skyscape.shift_month", text="", icon="FF").months = 12
        grid = layout.grid_flow(row_major=True, columns=7, even_columns=True, even_rows=True, align=True)
        for name in ("Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"):
            grid.label(text=name)
        for day in calendar.Calendar(firstweekday=6).itermonthdays(chosen.year, chosen.month):
            if day == 0:
                grid.label(text="")
                continue
            button = grid.operator("skyscape.set_date", text=str(day), depress=day == chosen.day)
            button.year, button.month, button.day = chosen.year, chosen.month, day
        layout.operator("skyscape.set_today")
        row = layout.row(align=True)
        row.prop(s, "year", text="")
        row.prop(s, "month", text="")
        row.prop(s, "day", text="")


class SKYSCAPE_PT_exact_time(_Base, Panel):
    """The hour, minute and AM/PM fields, to type or keyframe."""

    bl_idname = "SKYSCAPE_PT_exact_time"
    bl_label = "Exact Time"
    bl_options = {"INSTANCED"}

    def draw(self, context):
        s, row = _settings(context), self.layout.row(align=True)
        row.prop(s, "hour12", text="")
        row.prop(s, "minute", text="")
        row.prop(s, "meridiem", text="")


class SKYSCAPE_PT_exact_end(_Base, Panel):
    """The same fields for the End Time of the timelapse."""

    bl_idname = "SKYSCAPE_PT_exact_end"
    bl_label = "Exact End Time"
    bl_options = {"INSTANCED"}

    def draw(self, context):
        s, row = _settings(context), self.layout.row(align=True)
        row.prop(s, "end_hour12", text="")
        row.prop(s, "end_minute", text="")
        row.prop(s, "end_meridiem", text="")


def _lock(row, s, name: str, text: str):
    row.prop(s, name, text=text, toggle=True, icon="LOCKED" if getattr(s, name) else "UNLOCKED")


class SKYSCAPE_PT_sky(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_sky"
    bl_label = "Sky"
    bl_parent_id = "SKYSCAPE_PT_main"

    def draw(self, context):
        s, layout = _settings(context), self.layout
        layout.prop(s, "condition", slider=True)
        layout.label(text=okta_label(s.condition))
        row = layout.row(align=True)
        row.prop(s, "seed")
        row.operator("skyscape.randomize", text="", icon="FILE_REFRESH")
        row = layout.row(align=True)
        _lock(row, s, "lock_condition", "Condition")
        _lock(row, s, "lock_wind", "Wind")
        row = layout.row(align=True)
        _lock(row, s, "lock_layers", "Layers")
        _lock(row, s, "lock_haze", "Haze")
        layout.prop(s, "quality")


class SKYSCAPE_PT_advanced(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_advanced"
    bl_label = "Advanced"
    bl_parent_id = "SKYSCAPE_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        self.layout.label(text="Clouds, atmosphere, light, night, north")


def _override_row(layout, s, toggle: str, value: str, text: str):
    row = layout.row(align=True)
    row.prop(s, toggle, text="")
    sub = row.row(align=True)
    sub.active = bool(getattr(s, toggle))
    sub.prop(s, value, text=text)


class SKYSCAPE_PT_clouds(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_clouds"
    bl_label = "Clouds"
    bl_parent_id = "SKYSCAPE_PT_advanced"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s, layout = _settings(context), self.layout
        state = driver.effective_state(s)
        box = layout.box()
        if not state.layers:
            box.label(text="No cloud layers (clear sky)")
        for layer in state.layers:
            box.label(text=f"{layer.kind.title()}: {layer.base_altitude_m:.0f} m, {layer.coverage:.0%} cover, {layer.wind_speed_ms:.0f} m/s")
        _override_row(layout, s, "use_wind_override", "wind_speed_ms", "Wind speed")
        sub = layout.row()
        sub.active = bool(s.use_wind_override)
        sub.prop(s, "wind_direction_deg")


class SKYSCAPE_PT_atmosphere(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_atmosphere"
    bl_label = "Atmosphere"
    bl_parent_id = "SKYSCAPE_PT_advanced"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s, layout = _settings(context), self.layout
        state = driver.effective_state(s)
        layout.label(text=f"Visibility {state.visibility_km:.0f} km, haze {state.haze:.0%}")
        _override_row(layout, s, "use_visibility_override", "visibility_km", "Visibility")
        _override_row(layout, s, "use_haze_override", "haze", "Haze")


class SKYSCAPE_PT_sun_light(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_sun_light"
    bl_label = "Sun & Light"
    bl_parent_id = "SKYSCAPE_PT_advanced"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s, layout = _settings(context), self.layout
        frame = driver.compute_frame(s, driver.current_moment(s).utc)
        light = frame.light
        box = layout.box()
        box.label(text=f"Sun elevation {frame.sun_elevation_deg:.1f}°")
        box.label(text=f"{light.irradiance_w_m2:.0f} W/m², {light.illuminance_lux:,.0f} lux")
        box.label(text=f"{light.color_temperature_k:.0f} K, softness {light.angular_diameter_deg:.2f}°")
        _override_row(layout, s, "use_sun_strength", "sun_strength_w_m2", "Strength W/m²")
        _override_row(layout, s, "use_sun_color", "sun_color_k", "Colour K")
        _override_row(layout, s, "use_sun_angle", "sun_angle_deg", "Softness °")


class SKYSCAPE_PT_moon_night(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_moon_night"
    bl_label = "Moon & Night"
    bl_parent_id = "SKYSCAPE_PT_advanced"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s, layout = _settings(context), self.layout
        jd = julian_day(driver.current_moment(s).utc)
        moon = moon_position(jd, float(s.latitude_deg), float(s.longitude_deg))
        box = layout.box()
        box.label(text=f"Moon {moon.illuminated_fraction:.0%} lit, age {moon.age_days:.1f} days")
        box.label(text=f"Moon elevation {moon.elevation_deg:.0f}°" + (" (below the horizon)" if moon.elevation_deg < 0 else ""))
        events = driver.moon_events_for(s)
        for label, when in (("Moonrise", events.moonrise), ("Moonset", events.moonset)):
            box.label(text=f"{label} {driver.clock_text(when)}" if when else f"{label}: none this date")
        row = layout.row()
        row.enabled = not s.tl_enabled
        row.operator_menu_enum("skyscape.apply_event", "event", text="Jump to Event...")
        _milky_way_box(layout.box(), s)


def _milky_way_box(box, s) -> None:
    if milkyway_download.running():
        row = box.row(align=True)
        done = milkyway_download.progress()
        row.progress(factor=done, text=f"Downloading Milky Way {done:.0%}")
        row.operator("skyscape.cancel_milky_way", text="", icon="X")
        return
    if milkyway_map.has_source():
        box.label(text="High-res Milky Way")
        for name, label in (("milky_way_size", "Size"), ("milky_way_compression", "Compression")):
            split = box.split(factor=0.48)
            split.label(text=label)
            split.prop(s, name, text="")
        box.operator("skyscape.remove_milky_way", icon="TRASH")
        return
    box.operator("skyscape.download_milky_way", icon="IMPORT")
    if milkyway_download.error():
        box.label(text=milkyway_download.error(), icon="ERROR")


class SKYSCAPE_PT_north_scene(_Base, Panel):
    bl_idname = "SKYSCAPE_PT_north_scene"
    bl_label = "North & Scene"
    bl_parent_id = "SKYSCAPE_PT_advanced"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        s, layout = _settings(context), self.layout
        layout.prop(s, "north_offset_deg")
        layout.prop(s, "show_compass")
        row = layout.row()
        row.enabled = find_owned(context) is None  # the mode is fixed once the sky exists
        row.prop(s, "scene_mode", text="Sky in")


CLASSES = (
    SKYSCAPE_PT_main,
    SKYSCAPE_PT_place,
    SKYSCAPE_PT_manual,
    SKYSCAPE_PT_calendar,
    SKYSCAPE_PT_exact_time,
    SKYSCAPE_PT_exact_end,
    SKYSCAPE_PT_time,
    SKYSCAPE_PT_sky,
    SKYSCAPE_PT_advanced,
    SKYSCAPE_PT_clouds,
    SKYSCAPE_PT_atmosphere,
    SKYSCAPE_PT_sun_light,
    SKYSCAPE_PT_moon_night,
    SKYSCAPE_PT_north_scene,
)


def register() -> None:
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
