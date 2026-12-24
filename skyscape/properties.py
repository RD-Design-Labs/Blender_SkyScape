"""``SkyScapeSettings``: everything the user sets, stored on ``Scene.skyscape``. Units are in each property's name or subtype.

Property update callbacks keep the sky in step with the settings. Time, place and north only move the sky; condition,
seed, overrides and elevation also rewrite part of the sky table; only a new quality tier rebuilds nodes. Operators that set several properties
wrap the writes in ``quiet()`` and update once.
"""

import contextlib
import types

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import PropertyGroup

from .geo import cities as geo_cities
from .sky import driver
from .sky.scene_setup import find_owned

_quiet_depth = 0
found_places: list[geo_cities.City] = []  # results of the last search, shown in the Results menu
_city_items: list[tuple[str, str, str]] = []  # kept referenced: Blender reads enum item strings lazily


@contextlib.contextmanager
def quiet():
    """Suppress property update callbacks while several properties are written; the caller updates once afterwards."""
    global _quiet_depth
    _quiet_depth += 1
    try:
        yield
    finally:
        _quiet_depth -= 1


def _handle_for(settings):
    scene = settings.id_data
    return find_owned(types.SimpleNamespace(scene=scene, window=None))


def refresh_time(settings, _context=None) -> None:
    """Update callback: move the sky to the chosen time and place. A no-op without a sky or while quiet."""
    if _quiet_depth:
        return
    handle = _handle_for(settings)
    if handle is not None:
        driver.update_sky_time(handle, settings)


def refresh_state(settings, _context=None) -> None:
    """Update callback for the sky condition and seed: redraw the cloud layers (wind and haze locks hold), then show them."""
    if _quiet_depth:
        return
    driver.regenerate_state(settings)
    refresh_structure(settings)


def show_state_values(settings) -> None:
    """Write the sky's own wind (lowest cloud layer), visibility and haze into the fields whose override is off, so the
    panel shows the current sky. A field the user overrides is never touched."""
    state = driver.current_state(settings)
    with quiet():
        if not settings.use_wind_override and state.layers:
            settings.wind_speed_ms = state.layers[0].wind_speed_ms
            settings.wind_direction_deg = state.layers[0].wind_direction_deg
        if not settings.use_visibility_override:
            settings.visibility_km = state.visibility_km
        if not settings.use_haze_override:
            settings.haze = state.haze


def refresh_structure(settings, _context=None) -> None:
    """Update callback for weather, atmosphere, elevation and quality: show them (nodes are only rebuilt for a new tier)."""
    if _quiet_depth:
        return
    show_state_values(settings)
    handle = _handle_for(settings)
    if handle is not None:
        driver.refresh_sky(handle, settings)


def refresh_milky_way(settings, _context=None) -> None:
    """Update callback of the Milky Way settings. Converts the downloaded map when this copy is new (about 3 seconds)."""
    handle = None if _quiet_depth else _handle_for(settings)
    if handle is not None:
        driver.show_milky_way(handle, settings)


def _city_enum_items(_self, _context):
    global _city_items
    if not found_places:
        _city_items = [("NONE", "No results yet", "Search first")]
    else:
        _city_items = [(str(i), c.label, f"{c.lat_deg:.3f}, {c.lon_deg:.3f}") for i, c in enumerate(found_places)]
    return _city_items


def apply_city(settings, city: geo_cities.City) -> None:
    """Write a place into the settings and update the sky once."""
    with quiet():
        settings.place_name = city.label
        settings.latitude_deg = city.lat_deg
        settings.longitude_deg = city.lon_deg
        settings.elevation_m = city.elevation_m
        settings.timezone = city.tz_name
    refresh_structure(settings)  # elevation changes the atmosphere altitude


def _on_city_chosen(self, _context):
    if _quiet_depth or not found_places:
        return
    try:
        city = found_places[int(self.city_results)]
    except (ValueError, IndexError):
        return
    apply_city(self, city)


def _on_timelapse_toggled(settings, _context) -> None:
    settings.time_layout = 1  # turned on in this version: there is no older span to convert (driver.migrate_time)
    refresh_time(settings)


def _set_end(settings, hour: int, minute: int) -> None:
    settings.tl_end_minutes = hour * 60 + minute


def _end_hour(settings) -> int:
    return settings.tl_end_minutes // 60


def _get_end_hour12(self) -> int:
    return _end_hour(self) % 12 or 12


def _set_end_hour12(self, value: int) -> None:
    _set_end(self, value % 12 + _end_hour(self) // 12 * 12, self.tl_end_minutes % 60)


def _get_end_minute(self) -> int:
    return self.tl_end_minutes % 60


def _set_end_minute(self, value: int) -> None:
    _set_end(self, _end_hour(self), value)


def _get_end_meridiem(self) -> int:
    return _end_hour(self) // 12


def _set_end_meridiem(self, value: int) -> None:
    _set_end(self, _end_hour(self) % 12 + 12 * value, self.tl_end_minutes % 60)


class SkyScapeSettings(PropertyGroup):
    # ---- place
    place_name: StringProperty(name="Place", default="Seattle, Washington, US")
    latitude_deg: FloatProperty(name="Latitude", description="Degrees north (negative is south)", default=47.6062, min=-90.0, max=90.0, precision=4, update=refresh_time)
    longitude_deg: FloatProperty(name="Longitude", description="Degrees east (negative is west)", default=-122.3321, min=-180.0, max=180.0, precision=4, update=refresh_time)
    elevation_m: FloatProperty(name="Elevation", description="Height above sea level", default=56.0, min=-500.0, max=9000.0, unit="LENGTH", update=refresh_structure)
    timezone: StringProperty(name="Time zone", description="IANA zone name, for example America/Los_Angeles; daylight saving is applied automatically", default="America/Los_Angeles", update=refresh_time)
    search_query: StringProperty(name="Search", description="City name to look up", default="")
    coordinates_text: StringProperty(name="Coordinates", description="Latitude and longitude as text, for example 47.6062, -122.3321 or 47 36 22 N 122 19 59 W", default="")
    city_results: EnumProperty(name="Results", description="Places found by the last search", items=_city_enum_items, update=_on_city_chosen)

    # ---- time
    year: IntProperty(name="Year", default=2026, min=driver.YEAR_RANGE[0], max=driver.YEAR_RANGE[1], update=refresh_time)
    month: IntProperty(name="Month", default=6, min=1, max=12, update=refresh_time)
    day: IntProperty(name="Day", default=21, min=1, max=31, update=refresh_time)
    hour12: IntProperty(name="Hour", default=12, min=1, max=12, update=refresh_time)
    minute: IntProperty(name="Minute", default=0, min=0, max=59, update=refresh_time)
    meridiem: EnumProperty(name="AM/PM", items=[("AM", "AM", ""), ("PM", "PM", "")], default="PM", update=refresh_time)
    # ---- sky
    condition: FloatProperty(name="Sky Condition", description="0 clear to 1 overcast", default=0.35, min=0.0, max=1.0, subtype="FACTOR", update=refresh_state)
    seed: IntProperty(name="Seed", description="Varies the weather-like details: cloud pattern, layers, wind and haze. Never the astronomy", default=1, min=0, max=2**31 - 1, update=refresh_state)
    lock_condition: BoolProperty(name="Lock Sky Condition", description="Keep the sky condition when randomizing", default=False)
    lock_wind: BoolProperty(name="Lock Wind", description="Keep the wind when randomizing", default=False)
    lock_layers: BoolProperty(name="Lock Cloud Layers", description="Keep the cloud layers (forms, heights, coverage, patterns) when randomizing", default=False)
    lock_haze: BoolProperty(name="Lock Haze", description="Keep visibility and haze when randomizing", default=False)
    quality: EnumProperty(
        name="Quality",
        items=[("draft", "Draft", "Fastest: for framing, and integrated GPUs"), ("standard", "Standard", "Realtime on a mid-range GPU"), ("high", "High", "For Cycles renders and HDRI bakes")],
        default="standard", update=refresh_structure,
    )
    sky_state_json: StringProperty(name="Cloud state", options={"HIDDEN"}, default="")

    # ---- advanced: clouds and atmosphere
    use_wind_override: BoolProperty(name="Override wind", default=False, update=refresh_structure)
    wind_speed_ms: FloatProperty(name="Wind speed", default=8.0, min=0.0, max=25.0, unit="VELOCITY", update=refresh_structure)
    wind_direction_deg: FloatProperty(name="Wind from", description="Direction the wind blows from, degrees clockwise from north", default=270.0, min=0.0, max=360.0, update=refresh_structure)
    use_visibility_override: BoolProperty(name="Override visibility", default=False, update=refresh_structure)
    visibility_km: FloatProperty(name="Visibility", default=40.0, min=1.0, max=200.0, precision=1, update=refresh_structure)
    use_haze_override: BoolProperty(name="Override haze", default=False, update=refresh_structure)
    haze: FloatProperty(name="Haze", description="0 clear air to 1 thick haze", default=0.2, min=0.0, max=1.0, subtype="FACTOR", update=refresh_structure)

    # ---- advanced: sun and light
    use_sun_strength: BoolProperty(name="Override strength", default=False, update=refresh_time)
    sun_strength_w_m2: FloatProperty(name="Strength", description="Direct sunlight, W/m2 facing the sun", default=900.0, min=0.0, max=1500.0, precision=0, update=refresh_time)
    use_sun_color: BoolProperty(name="Override colour", default=False, update=refresh_time)
    sun_color_k: FloatProperty(name="Colour temperature", description="Kelvin", default=5800.0, min=1000.0, max=12000.0, precision=0, update=refresh_time)
    use_sun_angle: BoolProperty(name="Override softness", default=False, update=refresh_time)
    sun_angle_deg: FloatProperty(name="Softness", description="Angular diameter of the sun in degrees: larger is softer shadows", default=0.53, min=0.0, max=60.0, precision=2, update=refresh_time)

    # ---- advanced: moon and night
    milky_way_size: EnumProperty(
        name="Size", description="Size of the downloaded Milky Way map in this sky. Smaller saves graphics memory",
        items=[("8K", "8K", "8192 x 4096: about 256 MB of graphics memory"), ("4K", "4K", "4096 x 2048: about 64 MB of graphics memory"), ("2K", "2K", "2048 x 1024: about 16 MB of graphics memory")],
        default="8K", update=refresh_milky_way,
    )
    milky_way_compression: EnumProperty(
        name="Compression", description="How strongly the Milky Way map is compressed in your .blend file. It does not change graphics memory",
        items=[("LIGHT", "Light", "Best quality: about 44 MB at 8K"), ("BALANCED", "Balanced", "About 20 MB at 8K"), ("STRONG", "Strong", "Smallest: about 14 MB at 8K")],
        default="BALANCED", update=refresh_milky_way,
    )

    # ---- advanced: north and scene
    north_offset_deg: FloatProperty(name="North offset", description="How far true north is turned clockwise (seen from above) from the scene's +Y axis", default=0.0, min=-360.0, max=360.0, update=refresh_time)
    show_compass: BoolProperty(name="Show compass", description="Show the north arrow in the viewport", default=True, update=refresh_time)
    scene_mode: EnumProperty(
        name="Sky lives in",
        items=[("sky_scene", "Separate Sky scene", "A separate scene attached as the Background Set (recommended)"), ("current_scene", "This scene", "A tagged collection in the current scene")],
        default="sky_scene",
    )

    # ---- timelapse
    tl_enabled: BoolProperty(name="Timelapse", description="Drive the time from the frame range instead of the manual time", default=False, update=_on_timelapse_toggled)
    tl_end_minutes: IntProperty(name="End Time", description="Minutes after midnight. Earlier than the start is the next day, the same is 24 hours", default=1200, min=0, max=1439, update=refresh_time)
    # The End Time as typed fields; ``tl_end_minutes`` is what is stored and keyframed.
    end_hour12: IntProperty(name="End hour", min=1, max=12, options=set(), get=_get_end_hour12, set=_set_end_hour12)
    end_minute: IntProperty(name="End minute", min=0, max=59, options=set(), get=_get_end_minute, set=_set_end_minute)
    end_meridiem: EnumProperty(name="End AM/PM", items=[("AM", "AM", ""), ("PM", "PM", "")], options=set(), get=_get_end_meridiem, set=_set_end_meridiem)
    tl_pacing: EnumProperty(
        name="Pacing",
        items=[
            ("linear_shadow_angle", "Linear shadow angle", "Shadows sweep at a steady rate (default)"),
            ("linear_time", "Linear time", "Frames evenly spaced in time"),
            ("dwell", "Dwell at highlights", "Slows near sunrise, noon and sunset"),
        ],
        default="linear_shadow_angle", update=refresh_time,
    )
    tl_frame_start: IntProperty(name="First frame", default=1, min=0, update=refresh_time)
    tl_frame_end: IntProperty(name="Last frame", default=250, min=1, update=refresh_time)

    # ---- settings of files saved before 2026-12-23, read once by ``driver.migrate_time``
    time_mode: EnumProperty(items=[("clock", "Clock", ""), ("solar", "Solar", "")], default="clock", options={"HIDDEN"})
    tl_preset: EnumProperty(
        items=[("sunrise_to_sunset", "Sunrise to sunset", ""), ("dusk_to_dawn", "Dusk to dawn", ""), ("custom", "Custom hours", "")],
        default="sunrise_to_sunset", options={"HIDDEN"},
    )
    tl_start_hour: FloatProperty(default=6.0, min=0.0, max=48.0, options={"HIDDEN"})
    tl_end_hour: FloatProperty(default=20.0, min=0.0, max=72.0, options={"HIDDEN"})
    time_layout: IntProperty(default=0, options={"HIDDEN"})  # 1: a timelapse runs from the time to ``tl_end_minutes``



CLASSES = (SkyScapeSettings,)


def register() -> None:
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.skyscape = PointerProperty(type=SkyScapeSettings)


def unregister() -> None:
    if hasattr(bpy.types.Scene, "skyscape"):
        del bpy.types.Scene.skyscape
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
