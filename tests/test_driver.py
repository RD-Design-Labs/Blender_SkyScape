"""Tests for skyscape.sky.driver: settings to sky moment, events, timelapse span, readouts. Runs only under Blender."""

import types
from datetime import UTC, date, datetime, timedelta

import pytest

bpy = pytest.importorskip("bpy")

from skyscape.astro.events import solar_events  # isort: skip
from skyscape.astro.sun import sun_position  # isort: skip
from skyscape.astro.timeutil import julian_day  # isort: skip
from skyscape.geo.tz import get_tz  # isort: skip
from skyscape.sky import driver  # isort: skip

pytestmark = pytest.mark.blender


def make_settings(**over):
    """A stand-in with the property group's attributes: Seattle, 21 June 2026, noon."""
    values = {
        "place_name": "Seattle", "latitude_deg": 47.6062, "longitude_deg": -122.3321, "elevation_m": 56.0, "timezone": "America/Los_Angeles",
        "year": 2026, "month": 6, "day": 21, "hour12": 12, "minute": 0, "meridiem": "PM", "time_mode": "clock",
        "condition": 0.35, "seed": 1, "lock_condition": False, "lock_wind": False, "lock_layers": False, "lock_haze": False, "sky_state_json": "",
        "use_wind_override": False, "wind_speed_ms": 8.0, "wind_direction_deg": 270.0,
        "use_visibility_override": False, "visibility_km": 40.0, "use_haze_override": False, "haze": 0.2,
        "use_sun_strength": False, "sun_strength_w_m2": 900.0, "use_sun_color": False, "sun_color_k": 5800.0, "use_sun_angle": False, "sun_angle_deg": 0.53,
        "north_offset_deg": 0.0, "show_compass": True, "quality": "draft",
        "tl_enabled": False, "tl_frame_start": 1, "tl_frame_end": 101, "tl_end_minutes": 1200, "time_layout": 1, "tl_preset": "sunrise_to_sunset", "tl_start_hour": 6.0, "tl_end_hour": 20.0, "tl_pacing": "linear_time",
    }
    values.update(over)
    return types.SimpleNamespace(**values)


def test_clock_time_converts_with_daylight_saving():
    summer = driver.moment_utc(make_settings())
    winter = driver.moment_utc(make_settings(month=12))
    assert summer == datetime(2026, 6, 21, 19, 0, tzinfo=UTC)  # PDT, UTC-7
    assert winter == datetime(2026, 12, 21, 20, 0, tzinfo=UTC)  # PST, UTC-8


def test_twelve_hour_fields_midnight_and_noon():
    assert driver.clock_hours(make_settings(hour12=12, meridiem="AM")) == 0.0
    assert driver.clock_hours(make_settings(hour12=12, meridiem="PM")) == 12.0
    assert driver.clock_hours(make_settings(hour12=1, minute=30, meridiem="PM")) == 13.5


def test_day_past_month_end_is_clamped_not_an_error():
    assert driver.settings_date(make_settings(month=2, day=31)) == date(2026, 2, 28)


def test_set_local_time_round_trips_the_fields():
    s = make_settings()
    driver.set_local_time(s, datetime(2026, 3, 4, 7, 5, 31))
    assert (s.year, s.month, s.day, s.hour12, s.minute, s.meridiem) == (2026, 3, 4, 7, 6, "AM")  # rounded to the minute
    driver.set_local_time(s, datetime(2026, 3, 4, 0, 10))
    assert (s.hour12, s.meridiem) == (12, "AM")


def test_event_time_matches_the_solar_events_table():
    s = make_settings()
    expected = solar_events(date(2026, 6, 21), s.latitude_deg, s.longitude_deg, get_tz(s.timezone))
    assert driver.event_time(s, "sunset") == expected.sunset
    assert driver.event_time(s, "golden_hour_evening") == expected.golden_hour_evening_start
    assert driver.event_time(s, "civil_dawn") == expected.civil_dawn


def test_every_listed_event_resolves_without_raising():
    s = make_settings()
    for ident, _label, _desc in driver.EVENT_ITEMS:
        driver.event_time(s, ident)  # None is allowed (does not occur), an exception is not


def test_event_that_does_not_occur_is_none_with_a_reason():
    s = make_settings(place_name="Longyearbyen", latitude_deg=78.2232, longitude_deg=15.6267, timezone="Arctic/Longyearbyen")
    assert driver.event_time(s, "sunset") is None
    assert "polar day" in driver.no_event_message(s, "sunset")


def test_yearly_events_look_forward_from_the_chosen_moment():
    s = make_settings()
    solstice = driver.event_time(s, "december_solstice")
    assert solstice.month == 12 and solstice.day in (21, 22)
    assert driver.event_time(s, "full_moon") > driver.moment_utc(s)


def _local(moment):
    return moment.astimezone(get_tz("America/Los_Angeles")).replace(tzinfo=None)


@pytest.mark.parametrize(("end_minutes", "end"), [(1200, datetime(2026, 6, 21, 20)), (360, datetime(2026, 6, 22, 6)), (720, datetime(2026, 6, 22, 12))])
def test_timelapse_runs_from_the_time_to_the_end_time(end_minutes, end):
    """From noon: an earlier end is on the next day, an equal one is 24 hours later."""
    spec = driver.timelapse_spec(make_settings(tl_end_minutes=end_minutes), 1, 250)
    assert (_local(spec.start_utc), _local(spec.end_utc)) == (datetime(2026, 6, 21, 12), end)
    assert (spec.frame_start, spec.frame_end, spec.pacing) == (1, 250, "linear_time")


def test_timelapse_over_a_daylight_saving_change_keeps_the_clock_times():
    spec = driver.timelapse_spec(make_settings(month=3, day=7, hour12=8, tl_end_minutes=480), 1, 100)  # 8 PM to 8 AM, clocks go forward
    assert spec.end_utc - spec.start_utc == timedelta(hours=11)
    assert _local(spec.end_utc) == datetime(2026, 3, 8, 8)


@pytest.mark.parametrize("name", [i[0] for i in driver.SPAN_ITEMS])
def test_every_span_gives_plain_times_that_run_forward(name):
    s = make_settings()
    start, end = driver.span_times(s, name)
    assert timedelta(minutes=10) < end - start <= timedelta(hours=24)
    driver.set_span(s, start, end)
    spec = driver.timelapse_spec(s, 1, 100)
    assert abs(spec.start_utc - start) <= timedelta(seconds=30) and abs(spec.end_utc - end) <= timedelta(seconds=30)


def test_spans_match_the_events_they_name():
    s = make_settings()
    events = driver.solar_events_for(s)
    assert driver.span_times(s, "sunrise_to_sunset") == (events.sunrise, events.sunset)
    assert driver.span_times(s, "sunset_to_dark") == (events.sunset, events.astro_dusk)
    start, end = driver.span_times(s, "dusk_to_dawn")
    assert start == events.sunset and (end.date() - start.date()).days == 1


@pytest.mark.parametrize("month", [3, 4, 5, 6, 7, 8, 9])
def test_choosing_a_span_twice_does_not_move_the_date_on(month):
    """The Milky Way window can start after midnight, so on the next date."""
    s = make_settings(month=month, day=10, latitude_deg=34.05, longitude_deg=-118.24)  # Los Angeles: a window in every one of these months
    driver.set_span(s, *driver.span_times(s, "milky_way_night"))
    first = (driver.local_naive(s), s.tl_end_minutes)
    driver.set_span(s, *driver.span_times(s, "milky_way_night"))
    assert (driver.local_naive(s), s.tl_end_minutes) == first


def test_a_span_that_does_not_occur_is_none():
    s = make_settings(latitude_deg=78.2232, longitude_deg=15.6267, timezone="Arctic/Longyearbyen")
    assert driver.span_times(s, "sunrise_to_sunset") is None
    assert driver.span_times(s, "full_day") is not None


def test_a_solar_time_from_an_older_file_becomes_the_same_moment_on_the_clock():
    s = make_settings(time_mode="solar", time_layout=0)
    driver.migrate_time(s)
    assert s.time_mode == "clock"
    pos = sun_position(julian_day(driver.moment_utc(s)), s.latitude_deg, s.longitude_deg)
    assert abs(pos.azimuth_deg - 180.0) < 0.5


def test_an_older_files_timelapse_keeps_its_span():
    s = make_settings(tl_enabled=True, time_layout=0, tl_preset="custom", tl_start_hour=5.5, tl_end_hour=27.0)
    driver.migrate_time(s)
    spec = driver.timelapse_spec(s, 1, 100)
    assert (_local(spec.start_utc), _local(spec.end_utc)) == (datetime(2026, 6, 21, 5, 30), datetime(2026, 6, 22, 3))
    s.minute = 45
    driver.migrate_time(s)  # once only
    assert s.minute == 45
    sunrise = make_settings(tl_enabled=True, time_layout=0)
    driver.migrate_time(sunrise)
    assert abs(driver.timelapse_spec(sunrise, 1, 100).start_utc - driver.solar_events_for(sunrise).sunrise) <= timedelta(seconds=30)


def test_migration_leaves_settings_nobody_used_alone():
    s = make_settings(time_layout=0)
    before = dict(vars(s))
    driver.migrate_time(s)
    assert vars(s) == before


def test_state_json_round_trips_and_bad_text_is_none():
    s = make_settings(condition=0.7)
    state = driver.current_state(s)
    assert driver.state_from_json(driver.state_to_json(state)) == state
    assert driver.state_from_json("not json") is None
    assert driver.state_from_json("") is None


def test_overrides_apply_on_top_of_the_stored_state():
    s = make_settings(condition=0.7, use_wind_override=True, wind_speed_ms=3.0, wind_direction_deg=90.0, use_visibility_override=True, visibility_km=12.0)
    state = driver.effective_state(s)
    assert state.visibility_km == 12.0
    assert state.layers and all(layer.wind_speed_ms == 3.0 and layer.wind_direction_deg == 90.0 for layer in state.layers)
    assert driver.current_state(s).visibility_km != 12.0  # the stored state is untouched


def test_layers_lock_holds_only_while_randomizing():
    s = make_settings(condition=0.7)
    driver.regenerate_state(s)
    before = driver.current_state(s)
    s.seed, s.lock_layers = 999, True
    driver.regenerate_state(s, randomizing=True)
    assert driver.current_state(s).layers == before.layers
    driver.regenerate_state(s)
    assert driver.current_state(s).layers != before.layers


def test_a_locked_condition_or_layer_set_never_blocks_the_slider():
    """Owner report: with Sky Condition locked, dragging the slider changed nothing."""
    s = make_settings(condition=0.2, lock_condition=True, lock_layers=True)
    driver.regenerate_state(s)
    s.condition = 1.0
    state = driver.regenerate_state(s)
    assert state.condition == 1.0 and {layer.kind for layer in state.layers} & {"stratus", "altostratus"}


def test_wind_and_haze_locks_hold_when_the_slider_moves():
    s = make_settings(condition=0.7, lock_wind=True, lock_haze=True)
    before = driver.regenerate_state(s)
    s.condition, s.seed = 0.95, 5
    after = driver.regenerate_state(s)
    assert (after.visibility_km, after.haze) == (before.visibility_km, before.haze)
    assert after.layers[0].wind_speed_ms == before.layers[0].wind_speed_ms
    assert after.layers[0].wind_direction_deg == before.layers[0].wind_direction_deg


def test_place_readout_is_the_name_and_a_warning_only_when_needed():
    assert driver.place_readout(make_settings()) == ["Seattle"]
    assert driver.place_readout(make_settings(timezone="Nowhere/Land")) == ["Seattle", "Unknown time zone 'Nowhere/Land': using UTC"]


def test_day_readout_normal_and_polar():
    assert "Day length" in " ".join(driver.day_readout(make_settings()))
    polar = make_settings(latitude_deg=78.2232, longitude_deg=15.6267, timezone="Arctic/Longyearbyen")
    assert driver.day_readout(polar) == ["Polar day: the sun does not set"]
    night = make_settings(latitude_deg=78.2232, longitude_deg=15.6267, timezone="Arctic/Longyearbyen", month=12)
    assert driver.day_readout(night) == ["Polar night: the sun does not rise"]


def test_haze_override_changes_the_visibility_the_sky_is_built_with(ui_scene):
    """Review finding: the Haze override wrote state.haze, which nothing rendered, so dragging it did nothing visible."""
    s = ui_scene.skyscape
    s.use_haze_override = True
    s.haze = 0.1
    clear = driver.effective_state(s).visibility_km
    s.haze = 0.9
    hazy = driver.effective_state(s).visibility_km
    assert hazy < clear
    s.use_visibility_override, s.visibility_km = True, 33.0
    assert driver.effective_state(s).visibility_km == pytest.approx(33.0)  # an explicit visibility still wins


def _at_frame(frame, **over):
    """Settings whose scene stands at ``frame`` with the timelapse on."""
    return make_settings(tl_enabled=True, id_data=types.SimpleNamespace(frame_current=frame), **over)


def test_current_moment_is_the_frames_time_while_the_timelapse_is_on():
    s = _at_frame(1, hour12=2, meridiem="AM", tl_end_minutes=1320)
    moment = driver.current_moment(s)
    assert moment.timelapse and moment.utc == datetime(2026, 6, 21, 9, 0, tzinfo=UTC)  # 2 AM PDT
    s.id_data.frame_current = 101
    assert driver.current_moment(s).utc == datetime(2026, 6, 22, 5, 0, tzinfo=UTC)


def test_current_moment_is_the_manual_time_without_a_usable_timelapse():
    off = make_settings()
    reversed_range = _at_frame(1, tl_frame_start=100, tl_frame_end=50)
    for s in (off, reversed_range):
        moment = driver.current_moment(s)
        assert (moment.timelapse, moment.utc, moment.simulated_seconds) == (False, driver.moment_utc(s), 43200.0)


def test_shift_month_clamps_the_day_and_the_year():
    assert driver.shift_month(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert driver.shift_month(date(2026, 1, 15), -1) == date(2025, 12, 15)
    assert driver.shift_month(date(2028, 2, 29), 12) == date(2029, 2, 28)
    assert driver.shift_month(date(1900, 1, 5), -1) == date(1900, 1, 5)
    assert driver.shift_month(date(2200, 6, 5), 12) == date(2200, 12, 5)


def test_set_clock_minutes_writes_the_fields():
    s = make_settings()
    for minutes, fields in ((0, (12, 0, "AM")), (750, (12, 30, "PM")), (1439, (11, 59, "PM"))):
        driver.set_clock_minutes(s, minutes)
        assert (s.hour12, s.minute, s.meridiem) == fields
        assert driver.clock_hours(s) * 60 == pytest.approx(minutes)
