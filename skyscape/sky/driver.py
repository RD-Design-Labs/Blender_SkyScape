"""Turns the user's SkyScape settings into the sky: place and time to sun, moon, stars, light, clouds and shadows.

``settings`` is any object with the attributes of ``properties.SkyScapeSettings`` (the real property group, or a
stand-in in tests). Units: degrees, metres, W/m2, kelvin, seconds; radians only inside the node and light modules.

Four levels of work, from cheap to costly:

* ``update_sky_time``: moves the sun, moon, stars, clouds, shadow and lamp for a moment: writes runtime values on the
  user's scene, moves objects, never edits a node tree.
* ``refresh_sky``: shows new weather, atmosphere or elevation: rewrites sky table tiles and runtime values. Builds nodes
  only when there is something to build (a new sky, another quality tier, a damaged tree).
* ``build_sky``: rebuilds the world nodes, clouds and shadow plane whatever is there (Create or Update Sky, a file load).
* ``regenerate_state``: redraws the stored cloud layers from the seed, honouring the locks.
"""

import calendar
import dataclasses
import json
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo

from ..astro.coords import horizontal_to_direction
from ..astro.events import SolarEvents, solar_events
from ..astro.milkyway import core_elevation_deg, milky_way_core_window
from ..astro.moon import MoonEvents, is_supermoon, moon_events, moon_position, next_phase
from ..astro.planets import planet_positions
from ..astro.seasons import SEASONS, next_season
from ..astro.solartime import solar_to_utc
from ..astro.stars import sky_rotation_matrix
from ..astro.sun import sun_position
from ..astro.timeutil import julian_day
from ..geo.tz import get_tz, local_to_utc
from ..timeline import TimelapseSpec, simulated_seconds_at_frame, time_at_frame
from .cloud_nodes import build_clouds, clouds_runtime, layers_runtime, refill_noise
from .cloudmodel import VISIBILITY_RANGE_KM, CloudLayer, Locks, SkyState, build_sky_state, effective_cloud_cover
from .lighting import SunLight, kelvin_to_rgb, sun_light
from .milkyway_map import apply_map
from .probe_refresh import note_change, note_sun
from .runtime import write_runtime
from .scene_setup import SkyHandle
from .shadow_plane import build_shadow_plane, set_shadow_layers, shadow_plane_is_current, update_shadow_plane
from .skytable import table_key
from .sun_light import SunOverrides, apply_sun_light
from .table_image import TABLE_KEY_PROP, ensure_tiles, table_image, table_is_filled
from .world_nodes import (
    atmosphere_params,
    build_world,
    finish_build,
    set_atmosphere,
    sky_tree,
    world_is_current,
    world_runtime,
    world_table,
)

# (identifier, label, description) for the Event preset menu; ``event_time`` resolves each.
EVENT_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("astro_dawn", "Astronomical dawn", "Sun at -18 degrees, rising"),
    ("nautical_dawn", "Nautical dawn", "Sun at -12 degrees, rising"),
    ("blue_hour_morning", "Blue hour (morning)", "Sun at -8 degrees, rising"),
    ("civil_dawn", "Civil dawn", "Sun at -6 degrees, rising"),
    ("golden_hour_morning", "Golden hour (morning)", "Sun at -4 degrees, rising: the start of golden light"),
    ("sunrise", "Sunrise", "Upper limb on the horizon"),
    ("solar_noon", "Solar noon", "Sun highest in the sky"),
    ("golden_hour_evening", "Golden hour (evening)", "Sun at +6 degrees, setting: the start of golden light"),
    ("sunset", "Sunset", "Upper limb on the horizon"),
    ("civil_dusk", "Civil dusk", "Sun at -6 degrees, setting"),
    ("blue_hour_evening", "Blue hour (evening)", "Sun at -4 degrees, setting: the start of blue light"),
    ("nautical_dusk", "Nautical dusk", "Sun at -12 degrees, setting"),
    ("astro_dusk", "Astronomical dusk", "Sun at -18 degrees, setting"),
    ("solar_midnight", "Solar midnight", "Sun lowest below the horizon"),
    ("moonrise", "Moonrise", "Moon rising on this date"),
    ("moon_transit", "Moon transit", "Moon highest on this date"),
    ("moonset", "Moonset", "Moon setting on this date"),
    ("milky_way_core", "Milky Way core (best time)", "Peak of the galactic centre's darkest-sky window this night"),
    ("march_equinox", "March equinox", "Next one after the current date"),
    ("june_solstice", "June solstice", "Next one after the current date"),
    ("september_equinox", "September equinox", "Next one after the current date"),
    ("december_solstice", "December solstice", "Next one after the current date"),
    ("full_moon", "Next full moon", "Next full moon after the current date"),
    ("new_moon", "Next new moon", "Next new moon after the current date"),
    ("supermoon", "Next supermoon", "Next full moon closer than 360,000 km"),
)

# (identifier, label, description) for the Span Presets menu; ``span_times`` resolves each.
SPAN_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("sunrise_to_sunset", "Sunrise to sunset", "The whole day of light"),
    ("dusk_to_dawn", "Dusk to dawn", "From sunset to the next sunrise"),
    ("full_day", "Full day", "Midnight to midnight"),
    ("golden_hour_morning", "Golden hour (morning)", "Sun from -4 to +6 degrees, rising"),
    ("golden_to_blue_evening", "Golden hour into blue hour (evening)", "Sun from +6 to -8 degrees, setting"),
    ("sunset_to_dark", "Sunset to full dark", "From sunset to the end of astronomical twilight"),
    ("milky_way_night", "Milky Way night", "While the galactic centre stands in a dark sky"),
)

# Spans between two fields of the same day's SolarEvents.
_SOLAR_SPANS = {
    "sunrise_to_sunset": ("sunrise", "sunset"),
    "golden_hour_morning": ("golden_hour_morning_start", "golden_hour_morning_end"),
    "golden_to_blue_evening": ("golden_hour_evening_start", "blue_hour_evening_end"),
    "sunset_to_dark": ("sunset", "astro_dusk"),
}

# Events that come straight from a field of SolarEvents.
_SOLAR_FIELDS = {
    "astro_dawn": "astro_dawn", "nautical_dawn": "nautical_dawn", "blue_hour_morning": "blue_hour_morning_start",
    "civil_dawn": "civil_dawn", "golden_hour_morning": "golden_hour_morning_start", "sunrise": "sunrise",
    "solar_noon": "solar_noon", "golden_hour_evening": "golden_hour_evening_start", "sunset": "sunset",
    "civil_dusk": "civil_dusk", "blue_hour_evening": "golden_hour_evening_end", "nautical_dusk": "nautical_dusk",
    "astro_dusk": "astro_dusk", "solar_midnight": "solar_midnight",
}
_MOON_FIELDS = {"moonrise": "moonrise", "moonset": "moonset", "moon_transit": "transit"}


@dataclass(frozen=True)
class SkyFrame:
    """Everything the sky needs for one moment."""

    utc: datetime
    sun_direction: tuple[float, float, float]
    moon_direction: tuple[float, float, float]
    sky_rotation: tuple[tuple[float, float, float], ...]
    planets: dict
    sun_elevation_deg: float  # true (no refraction)
    light: SunLight
    simulated_seconds: float  # the cloud wind and evolution clock


@dataclass(frozen=True)
class Moment:
    """The moment the sky stands for right now."""

    utc: datetime
    simulated_seconds: float  # the cloud wind and evolution clock
    timelapse: bool  # True when the frame range sets the time, False for the manual time


# ---------------------------------------------------------------- place and time


def zone(settings) -> tzinfo:
    """The place's time zone; an unknown name falls back to UTC (the panel flags it)."""
    try:
        return get_tz(settings.timezone)
    except KeyError:
        return UTC


def zone_is_known(settings) -> bool:
    try:
        get_tz(settings.timezone)
    except KeyError:
        return False
    return True


def settings_date(settings) -> date:
    """The chosen calendar date; a day past the end of the month is clamped to its last day."""
    year = min(max(int(settings.year), 1), 9998)
    month = min(max(int(settings.month), 1), 12)
    day = min(max(int(settings.day), 1), calendar.monthrange(year, month)[1])
    return date(year, month, day)


def clock_hours(settings) -> float:
    """The chosen time of day in decimal hours, 0 to 24, from the 12-hour fields."""
    hour = int(settings.hour12) % 12 + (12 if settings.meridiem == "PM" else 0)
    return hour + int(settings.minute) / 60.0


def local_naive(settings) -> datetime:
    day = settings_date(settings)
    hour = int(clock_hours(settings))
    return datetime(day.year, day.month, day.day, hour, int(settings.minute))


def moment_utc(settings) -> datetime:
    """The chosen moment as UTC, from clock time in the place's zone."""
    return local_to_utc(local_naive(settings), zone(settings))


def manual_simulated_seconds(settings) -> float:
    """Cloud clock for a manually chosen time: seconds since local midnight of the chosen date (keeps shader floats small)."""
    return clock_hours(settings) * 3600.0


YEAR_RANGE = (1900, 2200)


def shift_month(day: date, months: int) -> date:
    """``day`` moved by whole months, kept inside ``YEAR_RANGE``; a day past the new month's end becomes its last day."""
    first, last = YEAR_RANGE[0] * 12, YEAR_RANGE[1] * 12 + 11
    year, month0 = divmod(min(max(day.year * 12 + day.month - 1 + months, first), last), 12)
    return date(year, month0 + 1, min(day.day, calendar.monthrange(year, month0 + 1)[1]))


def set_clock_minutes(settings, minutes: int) -> None:
    """Write a time of day (whole minutes after midnight, 0 to 1439) into the 12-hour fields."""
    hour, settings.minute = divmod(int(minutes), 60)
    settings.hour12 = hour % 12 or 12
    settings.meridiem = "PM" if hour >= 12 else "AM"


def current_moment(settings) -> Moment:
    """The moment to show: the timelapse at the scene's current frame, or the manual time when no timelapse is active.

    Everything that draws or describes the sky asks this function, so a settings change never shows another time."""
    spec = active_timelapse(settings)
    if spec is None:
        return Moment(moment_utc(settings), manual_simulated_seconds(settings), False)
    frame = settings.id_data.frame_current
    utc = time_at_frame(spec, frame, float(settings.latitude_deg), float(settings.longitude_deg))
    return Moment(utc, simulated_seconds_at_frame(spec, frame), True)


def _to_minute(local: datetime) -> datetime:
    return (local + timedelta(seconds=30)).replace(second=0, microsecond=0)


def set_local_time(settings, local: datetime) -> None:
    """Write an aware or naive local datetime into the date and 12-hour time fields (rounded to the minute)."""
    local = _to_minute(local)
    settings.year, settings.month, settings.day = local.year, local.month, local.day
    set_clock_minutes(settings, local.hour * 60 + local.minute)


# ---------------------------------------------------------------- sky state (clouds, haze, locks)


def _layer_dict(layer: CloudLayer) -> dict:
    return dataclasses.asdict(layer)


def state_to_json(state: SkyState) -> str:
    return json.dumps(
        {"condition": state.condition, "visibility_km": state.visibility_km, "haze": state.haze,
         "layers": [_layer_dict(layer) for layer in state.layers]}
    )


def state_from_json(text: str) -> SkyState | None:
    """The stored state, or ``None`` if the text is empty or unreadable."""
    try:
        data = json.loads(text)
        return SkyState(
            condition=float(data["condition"]),
            layers=tuple(CloudLayer(**layer) for layer in data["layers"]),
            visibility_km=float(data["visibility_km"]),
            haze=float(data["haze"]),
        )
    except (ValueError, TypeError, KeyError):
        return None


def locks_of(settings, randomizing: bool) -> Locks:
    """The locks that apply. Wind and haze always hold; the cloud layers hold only against Randomize, so the Sky Condition
    slider and the seed work by hand. The condition needs none: Randomize leaves a locked slider alone."""
    return Locks(wind=settings.lock_wind, layers=settings.lock_layers and randomizing, haze=settings.lock_haze)


def current_state(settings) -> SkyState:
    """The stored cloud state, or the one the condition and seed give when none is stored yet."""
    stored = state_from_json(settings.sky_state_json)
    return stored if stored is not None else build_sky_state(float(settings.condition), int(settings.seed))


def regenerate_state(settings, randomizing: bool = False) -> SkyState:
    """Redraw the cloud state from condition and seed, keeping whatever the locks hold (``locks_of``) from the previous state."""
    previous = current_state(settings)
    state = build_sky_state(float(settings.condition), int(settings.seed), locks_of(settings, randomizing), previous)
    settings.sky_state_json = state_to_json(state)
    return state


def effective_state(settings) -> SkyState:
    """The stored state with the Advanced overrides (wind, visibility, haze) applied on top."""
    state = current_state(settings)
    layers = state.layers
    if settings.use_wind_override:
        layers = tuple(
            dataclasses.replace(layer, wind_speed_ms=float(settings.wind_speed_ms), wind_direction_deg=float(settings.wind_direction_deg))
            for layer in layers
        )
    visibility, haze = state.visibility_km, state.haze
    if settings.use_haze_override:
        haze = float(settings.haze)
        low, high = VISIBILITY_RANGE_KM  # the sky is drawn from visibility alone, so haze is turned into it (the inverse of the model's own mapping)
        visibility = low * (high / low) ** (1.0 - haze)
    if settings.use_visibility_override:
        visibility = float(settings.visibility_km)
    return dataclasses.replace(state, layers=layers, visibility_km=visibility, haze=haze)


def sun_overrides(settings) -> SunOverrides:
    return SunOverrides(
        strength_w_m2=float(settings.sun_strength_w_m2) if settings.use_sun_strength else None,
        color_rgb=kelvin_to_rgb(float(settings.sun_color_k)) if settings.use_sun_color else None,
        angle_deg=float(settings.sun_angle_deg) if settings.use_sun_angle else None,
    )


# ---------------------------------------------------------------- one moment of sky


def compute_frame(settings, utc: datetime, simulated_seconds: float | None = None, state: SkyState | None = None) -> SkyFrame:
    """Sun, moon, stars, planets and light for ``utc`` at the settings' place."""
    lat, lon, north = float(settings.latitude_deg), float(settings.longitude_deg), float(settings.north_offset_deg)
    jd = julian_day(utc)
    sun = sun_position(jd, lat, lon)
    true_sun_elevation = sun_position(jd, lat, lon, refraction=False).elevation_deg
    moon = moon_position(jd, lat, lon)
    planets = {
        name: (horizontal_to_direction(p.azimuth_deg, p.elevation_deg, north), p.magnitude)
        for name, p in planet_positions(jd, lat, lon).items()
        if p.elevation_deg > -2.0
    }
    state = state if state is not None else effective_state(settings)
    light = sun_light(true_sun_elevation, effective_cloud_cover(state), float(settings.elevation_m), state.visibility_km)
    return SkyFrame(
        utc=utc,
        sun_direction=horizontal_to_direction(sun.azimuth_deg, sun.elevation_deg, north),
        moon_direction=horizontal_to_direction(moon.azimuth_deg, moon.elevation_deg, north),
        sky_rotation=sky_rotation_matrix(jd, lat, lon, north),
        planets=planets,
        sun_elevation_deg=true_sun_elevation,
        light=light,
        simulated_seconds=manual_simulated_seconds(settings) if simulated_seconds is None else simulated_seconds,
    )


def update_sky_time(
    handle: SkyHandle,
    settings,
    refresh_probe: bool = True,
) -> SkyFrame | None:
    """Move everything the sky draws to the current moment (``current_moment``). No node is added or removed.

    Writes the moment's runtime values to the user's scene once, then moves the lamp and compass, lets
    ``probe_refresh.note_sun`` decide whether the world light probe re-bakes, then moves the shadow plane.
    ``refresh_probe=False`` skips ``note_sun``: the frame handler passes it during a render, where its scene tag
    already re-bakes the probe and a world tag would only regenerate the world shader (and register a timer from
    the render thread)."""
    if handle.world is None:
        return None
    state = effective_state(settings)
    moment = current_moment(settings)
    frame = compute_frame(settings, moment.utc, moment.simulated_seconds, state)
    params = atmosphere_params(state, settings.quality, float(settings.elevation_m))
    world_values = world_runtime(frame.sun_direction, frame.moon_direction, frame.sky_rotation, frame.planets, params)
    image = world_table(handle.world)
    if image is not None:
        ensure_tiles(image, _elevation_rad(frame.sun_direction))  # nothing to do on a full table
    camera = handle.user_scene.camera
    height_m = float(camera.matrix_world.translation.z) if camera is not None else 0.0
    clouds = layers_runtime(state.layers, settings.quality, frame.simulated_seconds, frame.sun_direction, height_m)
    clouds |= clouds_runtime(frame.simulated_seconds, frame.sun_direction, params, effective_cloud_cover(state))
    write_runtime(handle.user_scene, world_values | clouds)
    if handle.sun is not None:  # the lamp and compass first: a broken shadow plane must never stop the light following the sun
        apply_sun_light(handle.sun, frame.light, frame.sun_direction, sun_overrides(settings))
    if handle.compass is not None:
        handle.compass.rotation_euler = (0.0, 0.0, -math.radians(float(settings.north_offset_deg)))
        handle.compass.hide_viewport = not settings.show_compass
    if refresh_probe:
        note_sun(handle.world, frame.sun_direction)  # re-bakes the world light probe, throttled; before the plane, which can fail
    if handle.shadow_plane is not None:
        update_shadow_plane(handle, state.layers, settings.quality, frame.simulated_seconds, frame.sun_direction)
    return frame


def _elevation_rad(direction: tuple[float, float, float]) -> float:
    return math.asin(min(max(direction[2], -1.0), 1.0))


def _current_sun_elevation_rad(settings) -> float:
    return _elevation_rad(compute_frame(settings, current_moment(settings).utc).sun_direction)


def build_sky(handle: SkyHandle, settings) -> bool:
    """(Re)build the world, clouds and shadow plane from the settings, then place everything for the current moment."""
    if handle.world is None:
        return False
    state, quality = effective_state(settings), settings.quality
    build_world(handle.world, state, quality, float(settings.elevation_m), _current_sun_elevation_rad(settings))
    build_clouds(sky_tree(handle.world), quality)
    apply_map(sky_tree(handle.world), settings.milky_way_size, settings.milky_way_compression)
    finish_build(handle.world, quality)
    if handle.shadow_plane is not None:
        build_shadow_plane(handle, state.layers, quality)
    update_sky_time(handle, settings)
    return True


def refresh_sky(handle: SkyHandle, settings) -> bool:
    """Show the settings' weather, atmosphere and elevation. No node is edited unless something has to be built."""
    if handle.world is None:
        return False
    state, quality = effective_state(settings), settings.quality
    plane_ok = handle.shadow_plane is None or shadow_plane_is_current(handle, quality)
    if not plane_ok or not world_is_current(handle.world, quality):
        return build_sky(handle, settings)
    params = atmosphere_params(state, quality, float(settings.elevation_m))
    set_atmosphere(handle.world, params, _current_sun_elevation_rad(settings))
    set_shadow_layers(handle, state.layers, quality)
    update_sky_time(handle, settings)
    note_change(handle.world)  # the clouds and haze light the scene too
    return True


def show_milky_way(handle: SkyHandle, settings, may_convert: bool = True) -> None:
    """Show the Milky Way map the settings ask for (``milkyway_map.apply_map``)."""
    tree = sky_tree(handle.world)
    if tree is not None and apply_map(tree, settings.milky_way_size, settings.milky_way_compression, may_convert):
        note_change(handle.world)


def refill_blank_table(handle: SkyHandle, settings) -> bool:
    """Refill the generated images of ``handle``'s world whose pixels are gone or belong to another moment of the undo
    history: the sky table and the cloud noise. The table is refilled in place when it is the one the settings give,
    otherwise the sky is refreshed. Returns True when it did something."""
    tree = sky_tree(handle.world)
    if tree is None:
        return False
    did = refill_noise()
    show_milky_way(handle, settings, may_convert=False)  # an undo can go back to before the download
    image = world_table(handle.world)
    if image is None or table_is_filled(image):
        return did
    params = atmosphere_params(effective_state(settings), settings.quality, float(settings.elevation_m))
    if image.get(TABLE_KEY_PROP) == table_key(params):
        table_image(params, _current_sun_elevation_rad(settings))
    else:
        refresh_sky(handle, settings)
    return True


# ---------------------------------------------------------------- events


def solar_events_for(settings) -> SolarEvents:
    return solar_events(settings_date(settings), float(settings.latitude_deg), float(settings.longitude_deg), zone(settings))


def moon_events_for(settings) -> MoonEvents:
    return moon_events(settings_date(settings), float(settings.latitude_deg), float(settings.longitude_deg), zone(settings))


def event_time(settings, name: str) -> datetime | None:
    """Aware local datetime of event ``name`` for the settings' place and date, or ``None`` when it does not occur.

    Daily events use the chosen date; yearly and lunar ones are the next after the chosen moment.
    """
    tz = zone(settings)
    if name in _SOLAR_FIELDS:
        return getattr(solar_events_for(settings), _SOLAR_FIELDS[name])
    if name in _MOON_FIELDS:
        return getattr(moon_events_for(settings), _MOON_FIELDS[name])
    if name == "milky_way_core":
        window = milky_way_core_window(settings_date(settings), float(settings.latitude_deg), float(settings.longitude_deg), tz)
        return None if window is None else _peak_core_time(settings, window)
    now = moment_utc(settings)
    if name in SEASONS:
        return next_season(now, name).astimezone(tz)
    if name in ("full_moon", "new_moon"):
        return next_phase(now, "full" if name == "full_moon" else "new").astimezone(tz)
    if name == "supermoon":
        after = now
        for _ in range(40):  # a supermoon turns up within about a year (13 full moons), allow generous slack
            full = next_phase(after, "full")
            if is_supermoon(full):
                return full.astimezone(tz)
            after = full
        return None
    raise KeyError(f"unknown event {name!r}")


def _peak_core_time(settings, window) -> datetime:
    """Moment of highest galactic-centre elevation inside the window."""
    lat, lon = float(settings.latitude_deg), float(settings.longitude_deg)
    best, best_t = -91.0, window.start
    t = window.start
    while t <= window.end:
        e = core_elevation_deg(julian_day(t), lat, lon)
        if e > best:
            best, best_t = e, t
        t += timedelta(minutes=5)
    return best_t.astimezone(zone(settings))


def no_event_message(settings, name: str) -> str:
    """A sentence for an event that does not occur, naming the likely reason."""
    label = next((lab for ident, lab, _ in EVENT_ITEMS if ident == name), name)
    status = solar_events_for(settings).status
    if status == "polar_day":
        reason = "the sun does not set on this date at this latitude (polar day)"
    elif status == "polar_night":
        reason = "the sun does not rise on this date at this latitude (polar night)"
    elif name in _MOON_FIELDS:
        reason = "the moon has no such event on this date"
    else:
        reason = "the sun does not reach that depth or height on this date at this latitude"
    return f"{label} does not occur: {reason}."


# ---------------------------------------------------------------- timelapse


def timelapse_spec(settings, frame_start: int, frame_end: int) -> TimelapseSpec | None:
    """The timelapse over the given frames, from the chosen date and time to the End Time: on the next day when that is
    earlier, 24 hours later when it is the same. ``None`` when the last frame is not after the first."""
    if int(frame_end) <= int(frame_start):
        return None
    tz = zone(settings)
    start = local_naive(settings)
    end = start.replace(hour=0, minute=0) + timedelta(minutes=int(settings.tl_end_minutes))
    if end <= start:
        end += timedelta(days=1)
    start_utc, end_utc = local_to_utc(start, tz).astimezone(UTC), local_to_utc(end, tz).astimezone(UTC)
    if end_utc <= start_utc:
        return None  # a few minutes across the hour that daylight saving skips
    return TimelapseSpec(start_utc, end_utc, int(frame_start), int(frame_end), settings.tl_pacing)


Span = tuple[datetime, datetime]


def _span_on(settings, name: str, day: date) -> Span | None:
    lat, lon, tz = float(settings.latitude_deg), float(settings.longitude_deg), zone(settings)
    if name == "full_day":
        midnight = datetime(day.year, day.month, day.day)
        start, end = (local_to_utc(m, tz).astimezone(tz) for m in (midnight, midnight + timedelta(days=1)))
    elif name == "milky_way_night":
        window = milky_way_core_window(day, lat, lon, tz)
        start, end = (None, None) if window is None else (window.start.astimezone(tz), window.end.astimezone(tz))
    elif name == "dusk_to_dawn":
        start, end = solar_events(day, lat, lon, tz).sunset, solar_events(day + timedelta(days=1), lat, lon, tz).sunrise
    else:
        first, last = _SOLAR_SPANS[name]
        events = solar_events(day, lat, lon, tz)
        start, end = getattr(events, first), getattr(events, last)
    if start is None or end is None or end - start < timedelta(minutes=1):
        return None
    return start, end


def span_times(settings, name: str) -> Span | None:
    """Aware local start and end of span ``name`` for the chosen date and place, or ``None`` when it does not occur.

    A span of the evening can start after midnight. One that starts on the chosen date is preferred, so that choosing the
    same span again does not move the date on by a day."""
    day = settings_date(settings)
    tonight = _span_on(settings, name, day)
    if tonight is not None and _to_minute(tonight[0]).date() == day:
        return tonight
    before = _span_on(settings, name, day - timedelta(days=1))
    return before if before is not None and _to_minute(before[0]).date() == day else tonight


def set_span(settings, start: datetime, end: datetime) -> None:
    """Write local datetimes into the date, the time and the End Time (rounded to the minute)."""
    set_local_time(settings, start)
    end = _to_minute(end)
    settings.tl_end_minutes = end.hour * 60 + end.minute


def migrate_time(settings) -> None:
    """Convert the time settings of a file saved before 2026-12-23, where the time could be solar time and a timelapse had
    a span of its own. Writes nothing when neither was in use."""
    tz = zone(settings)
    if settings.time_mode == "solar":
        utc = solar_to_utc(settings_date(settings), clock_hours(settings), float(settings.longitude_deg))
        settings.time_mode = "clock"
        set_local_time(settings, utc.astimezone(tz))
    if settings.tl_enabled and settings.time_layout < 1:
        if settings.tl_preset == "custom":
            day = settings_date(settings)
            midnight = datetime(day.year, day.month, day.day)
            span = tuple(midnight + timedelta(hours=float(h)) for h in (settings.tl_start_hour, settings.tl_end_hour))
            span = span if span[1] > span[0] else None
        else:
            span = _span_on(settings, settings.tl_preset, settings_date(settings))
        if span is None:
            settings.tl_enabled = False  # it showed the manual time
        else:
            set_span(settings, *span)
        settings.time_layout = 1


_timelapse_cache: dict[tuple, TimelapseSpec | None] = {}
_TIMELAPSE_CACHE_LIMIT = 16


def active_timelapse(settings) -> TimelapseSpec | None:
    """The timelapse that sets the time now, or ``None`` when it is off or its frame range is reversed (manual time)."""
    if not settings.tl_enabled:
        return None
    key = (
        settings.hour12, settings.minute, settings.meridiem, settings.tl_end_minutes, settings.tl_pacing, settings.tl_frame_start, settings.tl_frame_end,
        settings.year, settings.month, settings.day, settings.latitude_deg, settings.longitude_deg, settings.timezone,
    )
    if key not in _timelapse_cache:
        if len(_timelapse_cache) >= _TIMELAPSE_CACHE_LIMIT:
            _timelapse_cache.clear()
        _timelapse_cache[key] = timelapse_spec(settings, settings.tl_frame_start, settings.tl_frame_end)
    return _timelapse_cache[key]


def clear_timelapse_cache() -> None:
    _timelapse_cache.clear()


# ---------------------------------------------------------------- readouts for the panels


def place_readout(settings) -> list[str]:
    """Lines for the Place panel: the name, and a warning when the time zone is unknown."""
    lines = [settings.place_name or "Unnamed place"]
    if not zone_is_known(settings):
        lines.append(f"Unknown time zone '{settings.timezone}': using UTC")
    return lines


def clock_text(dt: datetime) -> str:
    """12-hour clock text such as ``6:05 AM``."""
    return dt.strftime("%I:%M %p").lstrip("0")


def minutes_text(minutes: int) -> str:
    """``clock_text`` for whole minutes after midnight."""
    return clock_text(datetime(2000, 1, 1) + timedelta(minutes=int(minutes)))


def date_text(day: date) -> str:
    """Date text such as ``Jun 5, 2026``."""
    return f"{day:%b} {day.day}, {day.year}"


def day_readout(settings) -> list[str]:
    """Lines for the Time panel: sunrise, sunset and day length, or Polar day / Polar night."""
    events = solar_events_for(settings)
    if events.status == "polar_day":
        return ["Polar day: the sun does not set"]
    if events.status == "polar_night":
        return ["Polar night: the sun does not rise"]
    lines = []
    if events.sunrise and events.sunset:
        lines.append(f"Sunrise {clock_text(events.sunrise)}   Sunset {clock_text(events.sunset)}")
    if events.day_length_hours is not None:
        hours, minutes = divmod(round(events.day_length_hours * 60), 60)
        lines.append(f"Day length {hours} h {minutes:02d} min")
    return lines
