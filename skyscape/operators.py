"""SkyScape operators: create and remove the sky, find a place, set the time from an event, randomize, timelapse.

Every operator reports a problem (no match, event that does not occur, lookup failure) through ``self.report``
instead of raising. Network use is limited to ``lookup_online`` and ``open_map``, both explicit user actions.
"""

import random
import urllib.parse
import webbrowser
from datetime import UTC, date, datetime

import bpy
from bpy.props import EnumProperty, IntProperty
from bpy.types import Operator

from . import properties
from .geo import online
from .geo.cities import City, CityDB, distance_km
from .geo.coords_text import parse_coordinates
from .sky import driver
from .sky.scene_setup import create_sky, find_owned, remove_sky, resolve_user_scene

transport = online.default_transport  # replaced in tests so no operator ever touches the network there
_db: CityDB | None = None
MAP_URL = "https://www.openstreetmap.org/"


def city_db() -> CityDB:
    """The bundled offline city database, opened once."""
    global _db
    if _db is None:
        _db = CityDB.open()
    return _db


def _settings(context):
    """The settings of the user's scene, even when the Sky scene is the active one."""
    return resolve_user_scene(context).skyscape


def _show_results(settings, cities: list[City]) -> None:
    properties.found_places[:] = cities


class SKYSCAPE_OT_create_sky(Operator):
    bl_idname = "skyscape.create_sky"
    bl_label = "Create Sky"
    bl_description = "Create the sky for this scene from the settings (nothing of yours is changed; Remove Sky undoes it)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = _settings(context)
        handle = find_owned(context)
        if handle is None:
            handle = create_sky(context, settings.scene_mode)
        if not settings.sky_state_json:
            driver.regenerate_state(settings)
        properties.show_state_values(settings)
        driver.build_sky(handle, settings)
        return {"FINISHED"}


class SKYSCAPE_OT_remove_sky(Operator):
    bl_idname = "skyscape.remove_sky"
    bl_label = "Remove Sky"
    bl_description = "Remove everything SkyScape made and restore the previous world"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_owned(context) is not None

    def execute(self, context):
        remove_sky(context)
        return {"FINISHED"}


class SKYSCAPE_OT_search_city(Operator):
    bl_idname = "skyscape.search_city"
    bl_label = "Search"
    bl_description = "Search the built-in city list (works offline). A single match is applied at once"

    def execute(self, context):
        settings = _settings(context)
        query = settings.search_query.strip()
        if not query:
            self.report({"WARNING"}, "Type a city name first.")
            return {"CANCELLED"}
        found = city_db().search(query)
        if not found:
            _show_results(settings, [])
            self.report({"INFO"}, f"No city called '{query}' in the built-in list. Try Look Up Online.")
            return {"CANCELLED"}
        _show_results(settings, found)
        if len(found) == 1:
            properties.apply_city(settings, found[0])
        else:
            self.report({"INFO"}, f"{len(found)} matches: choose one from Results.")
        return {"FINISHED"}


class SKYSCAPE_OT_lookup_online(Operator):
    bl_idname = "skyscape.lookup_online"
    bl_label = "Look Up Online"
    bl_description = "Look the place up on the internet (sends only the text you typed). Needs a connection"

    def execute(self, context):
        settings = _settings(context)
        query = settings.search_query.strip()
        if not query:
            self.report({"WARNING"}, "Type a place name first.")
            return {"CANCELLED"}
        try:
            found = online.lookup_place(query, transport=transport)
        except online.OnlineError as exc:
            self.report({"WARNING"}, str(exc))  # a warning: an error report would raise in scripts that call the operator
            return {"CANCELLED"}
        if not found:
            self.report({"INFO"}, f"The online service found nothing for '{query}'.")
            return {"CANCELLED"}
        _show_results(settings, found)
        if len(found) == 1:
            properties.apply_city(settings, found[0])
        else:
            self.report({"INFO"}, f"{len(found)} matches: choose one from Results.")
        return {"FINISHED"}


class SKYSCAPE_OT_paste_coordinates(Operator):
    bl_idname = "skyscape.paste_coordinates"
    bl_label = "Paste Coordinates"
    bl_description = "Use latitude and longitude from the Coordinates field, or the clipboard if it is empty. The time zone and elevation come from the nearest city"

    def execute(self, context):
        settings = _settings(context)
        text = settings.coordinates_text.strip() or context.window_manager.clipboard
        parsed = parse_coordinates(text)
        if parsed is None:
            self.report({"WARNING"}, "Could not read coordinates. Try 47.6062, -122.3321 or 47 36 22 N 122 19 59 W.")
            return {"CANCELLED"}
        lat, lon = parsed
        nearest = city_db().nearest(lat, lon)
        km = distance_km(lat, lon, nearest.lat_deg, nearest.lon_deg)
        city = City(
            name=f"{lat:.4f}, {lon:.4f}", admin1="", country="", lat_deg=lat, lon_deg=lon,
            elevation_m=nearest.elevation_m, tz_name=nearest.tz_name, population=0,
        )
        properties.apply_city(settings, city)
        self.report({"INFO"}, f"Time zone and elevation taken from {nearest.label}, {km:.0f} km away: adjust them if needed.")
        return {"FINISHED"}


class SKYSCAPE_OT_open_map(Operator):
    bl_idname = "skyscape.open_map"
    bl_label = "Map..."
    bl_description = "Open a map in your browser. Right-click a spot, copy its coordinates, then press Paste Coordinates"

    def execute(self, context):
        settings = _settings(context)
        lat, lon = float(settings.latitude_deg), float(settings.longitude_deg)
        url = f"{MAP_URL}?{urllib.parse.urlencode({'mlat': f'{lat:.5f}', 'mlon': f'{lon:.5f}'})}#map=6/{lat:.4f}/{lon:.4f}"
        if not webbrowser.open(url):
            self.report({"WARNING"}, f"Could not open a browser. Open {MAP_URL} yourself and paste the coordinates here.")
            return {"CANCELLED"}
        self.report({"INFO"}, "Right-click the map, copy the coordinates, then press Paste Coordinates.")
        return {"FINISHED"}


class SKYSCAPE_OT_apply_event(Operator):
    bl_idname = "skyscape.apply_event"
    bl_label = "Set Time From Event"
    bl_description = "Set the date and time to an event at this place (golden hour, sunset, full moon...)"
    bl_options = {"REGISTER", "UNDO"}

    event: EnumProperty(name="Event", items=list(driver.EVENT_ITEMS))

    def execute(self, context):
        settings = _settings(context)
        when = driver.event_time(settings, self.event)
        if when is None:
            self.report({"WARNING"}, driver.no_event_message(settings, self.event))
            return {"CANCELLED"}
        with properties.quiet():
            driver.set_local_time(settings, when)
        properties.refresh_time(settings)
        return {"FINISHED"}


class SKYSCAPE_OT_apply_span(Operator):
    bl_idname = "skyscape.apply_span"
    bl_label = "Set Start and End Time"
    bl_description = "Set the Start Time and End Time of the timelapse for this date and place. Choose it again after changing either"
    bl_options = {"REGISTER", "UNDO"}

    span: EnumProperty(name="Span", items=list(driver.SPAN_ITEMS))

    def execute(self, context):
        settings = _settings(context)
        times = driver.span_times(settings, self.span)
        if times is None:
            label = next(item[1] for item in driver.SPAN_ITEMS if item[0] == self.span)
            self.report({"WARNING"}, f"{label} does not occur at this place on this date. Pick another span or date.")
            return {"CANCELLED"}
        with properties.quiet():
            driver.set_span(settings, *times)
        properties.refresh_time(settings)
        return {"FINISHED"}


def _apply_date(settings, day: date) -> None:
    """Write a date into the settings and move the sky once."""
    with properties.quiet():
        settings.year, settings.month, settings.day = day.year, day.month, day.day
    properties.refresh_time(settings)


class SKYSCAPE_OT_set_date(Operator):
    bl_idname = "skyscape.set_date"
    bl_label = "Set Date"
    bl_description = "Use this day"
    bl_options = {"UNDO", "INTERNAL"}

    year: IntProperty()
    month: IntProperty()
    day: IntProperty()

    def execute(self, context):
        _apply_date(_settings(context), date(self.year, self.month, self.day))
        return {"FINISHED"}


class SKYSCAPE_OT_shift_month(Operator):
    bl_idname = "skyscape.shift_month"
    bl_label = "Change Month"
    bl_description = "Move the date by whole months"
    bl_options = {"UNDO", "INTERNAL"}

    months: IntProperty(default=1)

    def execute(self, context):
        settings = _settings(context)
        _apply_date(settings, driver.shift_month(driver.settings_date(settings), self.months))
        return {"FINISHED"}


class SKYSCAPE_OT_set_today(Operator):
    bl_idname = "skyscape.set_today"
    bl_label = "Today"
    bl_description = "Use today's date at the chosen place"
    bl_options = {"UNDO", "INTERNAL"}

    def execute(self, context):
        settings = _settings(context)
        _apply_date(settings, datetime.now(UTC).astimezone(driver.zone(settings)).date())
        return {"FINISHED"}


class SKYSCAPE_OT_randomize(Operator):
    bl_idname = "skyscape.randomize"
    bl_label = "Randomize"
    bl_description = "New random sky: picks a Sky Condition and reshuffles clouds, wind and haze within realistic limits. Locked groups keep their values. Never changes the astronomy"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = _settings(context)
        with properties.quiet():
            settings.seed = random.randrange(2**31)
            if not (settings.lock_condition or settings.lock_layers):  # locked layers belong to the condition they were made for
                settings.condition = round(random.random(), 2)
            driver.regenerate_state(settings, randomizing=True)
        properties.refresh_structure(settings)
        return {"FINISHED"}


class SKYSCAPE_OT_bake_timelapse(Operator):
    bl_idname = "skyscape.bake_timelapse"
    bl_label = "Match Scene Range"
    bl_description = "Set the scene's start and end frame to the timelapse's first and last frame"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = _settings(context)
        spec = driver.timelapse_spec(settings, settings.tl_frame_start, settings.tl_frame_end)
        if spec is None:
            self.report({"WARNING"}, "The last frame must come after the first.")
            return {"CANCELLED"}
        scene = context.scene
        scene.frame_start, scene.frame_end = spec.frame_start, spec.frame_end
        with properties.quiet():
            settings.tl_enabled = True
        properties.refresh_time(settings)
        return {"FINISHED"}


CLASSES = (
    SKYSCAPE_OT_create_sky,
    SKYSCAPE_OT_remove_sky,
    SKYSCAPE_OT_search_city,
    SKYSCAPE_OT_lookup_online,
    SKYSCAPE_OT_paste_coordinates,
    SKYSCAPE_OT_open_map,
    SKYSCAPE_OT_apply_event,
    SKYSCAPE_OT_apply_span,
    SKYSCAPE_OT_set_date,
    SKYSCAPE_OT_shift_month,
    SKYSCAPE_OT_set_today,
    SKYSCAPE_OT_randomize,
    SKYSCAPE_OT_bake_timelapse,
)


def register() -> None:
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
