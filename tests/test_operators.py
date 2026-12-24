"""Tests for skyscape.operators. Runs only under Blender; no test touches the network."""

import pytest

bpy = pytest.importorskip("bpy")

from skyscape import operators, properties  # isort: skip
from skyscape.sky import driver  # isort: skip
from skyscape.sky.scene_setup import find_owned  # isort: skip

pytestmark = pytest.mark.blender


def _blocked(url):
    raise OSError("network blocked in tests")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(operators, "transport", _blocked)
    monkeypatch.setattr(operators.webbrowser, "open", lambda url: True)
    properties.found_places.clear()


def _set_place(s, lat, lon, tz, name="Place"):
    with properties.quiet():
        s.place_name, s.latitude_deg, s.longitude_deg, s.timezone = name, lat, lon, tz


def test_create_and_remove_sky(ui_scene):
    assert bpy.ops.skyscape.create_sky() == {"FINISHED"}
    assert find_owned(bpy.context) is not None
    assert bpy.ops.skyscape.remove_sky() == {"FINISHED"}
    assert find_owned(bpy.context) is None


def test_create_twice_does_not_duplicate_the_sky(ui_scene):
    bpy.ops.skyscape.create_sky()
    count = len([o for o in bpy.data.objects if o.get("skyscape_owned")])
    bpy.ops.skyscape.create_sky()
    assert len([o for o in bpy.data.objects if o.get("skyscape_owned")]) == count


def test_apply_event_sets_expected_time(ui_scene):
    s = ui_scene.skyscape
    assert bpy.ops.skyscape.apply_event(event="golden_hour_evening") == {"FINISHED"}
    expected = driver.solar_events_for(s).golden_hour_evening_start
    got = driver.local_naive(s)
    assert abs((got - expected.replace(tzinfo=None)).total_seconds()) <= 60  # the fields hold whole minutes
    assert s.time_mode == "clock"


def test_apply_event_moves_the_sun_when_a_sky_exists(ui_scene):
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    before = tuple(handle.sun.rotation_quaternion)
    bpy.ops.skyscape.apply_event(event="sunrise")
    assert tuple(handle.sun.rotation_quaternion) != before


def test_event_with_no_occurrence_reports_instead_of_raising(ui_scene):
    s = ui_scene.skyscape
    _set_place(s, 78.2232, 15.6267, "Arctic/Longyearbyen", "Longyearbyen")
    s.month, s.day = 6, 21
    hour_before = (s.hour12, s.minute, s.meridiem)
    assert bpy.ops.skyscape.apply_event(event="sunset") == {"CANCELLED"}
    assert (s.hour12, s.minute, s.meridiem) == hour_before  # nothing was changed


def test_randomize_respects_locks(ui_scene):
    s = ui_scene.skyscape
    s.condition = 0.7
    driver.regenerate_state(s)
    layers = driver.current_state(s).layers
    s.lock_layers = True
    old_seed = s.seed
    bpy.ops.skyscape.randomize()
    assert s.seed != old_seed
    assert driver.current_state(s).layers == layers
    s.lock_layers = False
    bpy.ops.skyscape.randomize()
    assert driver.current_state(s).layers != layers


def test_randomize_picks_a_new_condition_unless_it_is_held(ui_scene, monkeypatch):
    """The Layers lock holds the condition too, or the slider would disagree with the clouds on screen."""
    monkeypatch.setattr(operators.random, "random", lambda: 0.914)
    s = ui_scene.skyscape
    for lock in ("lock_condition", "lock_layers"):
        setattr(s, lock, True)
        bpy.ops.skyscape.randomize()
        assert s.condition == pytest.approx(0.35), lock
        setattr(s, lock, False)
    bpy.ops.skyscape.randomize()
    assert s.condition == pytest.approx(0.91)
    assert driver.current_state(s).condition == pytest.approx(0.91)


def _shown(s):
    return (s.wind_speed_ms, s.wind_direction_deg, s.visibility_km, s.haze)


def _in_the_sky(s):
    state = driver.current_state(s)
    return pytest.approx((state.layers[0].wind_speed_ms, state.layers[0].wind_direction_deg, state.visibility_km, state.haze), rel=1e-5)


def test_the_fields_show_the_randomized_values(ui_scene):
    s = ui_scene.skyscape
    bpy.ops.skyscape.create_sky()
    assert _shown(s) == _in_the_sky(s)
    bpy.ops.skyscape.randomize()
    assert _shown(s) == _in_the_sky(s)
    s.condition = 0.8
    assert _shown(s) == _in_the_sky(s)


def test_an_override_keeps_its_value_and_gives_the_skys_back_when_turned_off(ui_scene):
    s = ui_scene.skyscape
    s.use_wind_override = s.use_haze_override = s.use_visibility_override = True
    s.wind_speed_ms, s.wind_direction_deg, s.haze, s.visibility_km = 21.0, 45.0, 0.77, 123.0
    bpy.ops.skyscape.randomize()
    assert _shown(s) == pytest.approx((21.0, 45.0, 123.0, 0.77))
    s.use_wind_override = s.use_haze_override = s.use_visibility_override = False
    assert _shown(s) == _in_the_sky(s)


def test_randomize_never_changes_the_astronomy(ui_scene):
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    before = tuple(handle.sun.rotation_quaternion)
    bpy.ops.skyscape.randomize()
    assert tuple(handle.sun.rotation_quaternion) == before


def test_search_city_with_network_blocked_still_works(ui_scene):
    s = ui_scene.skyscape
    s.search_query = "Tokyo"
    assert bpy.ops.skyscape.search_city() == {"FINISHED"}
    assert properties.found_places and "Tokyo" in properties.found_places[0].label
    if len(properties.found_places) == 1:
        assert s.timezone == "Asia/Tokyo"
    else:
        s.city_results = "0"
        assert s.place_name == properties.found_places[0].label


def test_search_with_no_match_reports(ui_scene):
    ui_scene.skyscape.search_query = "Zzzzqqq Nowhere"
    assert bpy.ops.skyscape.search_city() == {"CANCELLED"}


def test_online_error_is_reported_not_raised(ui_scene):
    ui_scene.skyscape.search_query = "Tokyo"
    assert bpy.ops.skyscape.lookup_online() == {"CANCELLED"}  # the blocked transport raises OnlineError inside


def test_online_success_applies_a_single_match(ui_scene, monkeypatch):
    canned = b'{"results":[{"name":"Testville","latitude":10.5,"longitude":-20.25,"elevation":100,"timezone":"Atlantic/Azores","country_code":"PT","admin1":"X","population":1000}]}'
    monkeypatch.setattr(operators, "transport", lambda url: canned)
    s = ui_scene.skyscape
    s.search_query = "Testville"
    assert bpy.ops.skyscape.lookup_online() == {"FINISHED"}
    assert (s.timezone, s.latitude_deg) == ("Atlantic/Azores", pytest.approx(10.5))


def test_paste_coordinates_fills_place_and_looks_up_tz_from_nearest_city(ui_scene):
    s = ui_scene.skyscape
    s.coordinates_text = "35.68, 139.69"  # central Tokyo
    assert bpy.ops.skyscape.paste_coordinates() == {"FINISHED"}
    assert (s.latitude_deg, s.longitude_deg) == (pytest.approx(35.68), pytest.approx(139.69))
    assert s.timezone == "Asia/Tokyo"


def test_paste_unreadable_coordinates_reports(ui_scene):
    ui_scene.skyscape.coordinates_text = "not a place"
    assert bpy.ops.skyscape.paste_coordinates() == {"CANCELLED"}


def test_open_map_opens_a_browser_with_the_place(ui_scene, monkeypatch):
    seen = []
    monkeypatch.setattr(operators.webbrowser, "open", lambda url: seen.append(url) or True)
    assert bpy.ops.skyscape.open_map() == {"FINISHED"}
    assert seen and seen[0].startswith("https://www.openstreetmap.org/") and "47.6062" in seen[0]


def test_bake_timelapse_sets_the_frame_range(ui_scene):
    s = ui_scene.skyscape
    s.tl_frame_start, s.tl_frame_end = 10, 130
    assert bpy.ops.skyscape.bake_timelapse() == {"FINISHED"}
    assert (ui_scene.frame_start, ui_scene.frame_end, s.tl_enabled) == (10, 130, True)


def test_bake_timelapse_reports_a_reversed_frame_range(ui_scene):
    s = ui_scene.skyscape
    s.tl_frame_start, s.tl_frame_end = 100, 50
    assert bpy.ops.skyscape.bake_timelapse() == {"CANCELLED"}
    assert s.tl_enabled is False


def test_changing_time_updates_sun_and_world_without_rebuilding_nodes(ui_scene):
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    tree = handle.world.node_tree
    nodes_before = {n.name: n.as_pointer() for n in tree.nodes}
    sun_before = tuple(handle.sun.rotation_quaternion)
    sky_before = tuple(ui_scene["skyscape_rt_sun_direction"])
    s = ui_scene.skyscape
    s.hour12, s.meridiem = 6, "PM"
    assert {n.name: n.as_pointer() for n in tree.nodes} == nodes_before
    assert tuple(handle.sun.rotation_quaternion) != sun_before
    assert tuple(ui_scene["skyscape_rt_sun_direction"]) != sky_before  # the world reads the sun from the scene


def test_operators_use_the_users_settings_when_the_sky_scene_is_active(ui_scene):
    """Review finding: with the Sky scene active, operators and panels read that scene's default settings."""
    from skyscape import panels

    ui_scene.skyscape.latitude_deg = -33.9
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    with bpy.context.temp_override(scene=handle.scene):
        assert operators._settings(bpy.context).latitude_deg == pytest.approx(-33.9)
        assert panels._settings(bpy.context).latitude_deg == pytest.approx(-33.9)


def test_set_date_moves_the_sun_once(ui_scene, monkeypatch):
    bpy.ops.skyscape.create_sky()
    calls, real = [], driver.update_sky_time
    monkeypatch.setattr(driver, "update_sky_time", lambda *a, **k: calls.append(1) or real(*a, **k))
    before = tuple(ui_scene["skyscape_rt_sun_direction"])
    assert bpy.ops.skyscape.set_date(year=2026, month=12, day=23) == {"FINISHED"}
    s = ui_scene.skyscape
    assert (s.year, s.month, s.day, calls) == (2026, 12, 23, [1])
    assert tuple(ui_scene["skyscape_rt_sun_direction"]) != before


def test_shift_month_and_today(ui_scene):
    from datetime import UTC, datetime

    s = ui_scene.skyscape
    s.month, s.day = 1, 31
    bpy.ops.skyscape.shift_month(months=1)
    assert (s.year, s.month, s.day) == (2026, 2, 28)
    bpy.ops.skyscape.set_today()
    assert abs((driver.settings_date(s) - datetime.now(UTC).date()).days) <= 1


def test_apply_span_sets_both_times_and_reports_a_missing_event(ui_scene):
    s = ui_scene.skyscape
    s.tl_enabled = True
    assert bpy.ops.skyscape.apply_span(span="sunrise_to_sunset") == {"FINISHED"}
    assert (s.hour12, s.meridiem) == (5, "AM") and 1260 < s.tl_end_minutes < 1280
    _set_place(s, 78.2232, 15.6267, "Arctic/Longyearbyen")
    before = (s.hour12, s.minute, s.tl_end_minutes)
    assert bpy.ops.skyscape.apply_span(span="sunrise_to_sunset") == {"CANCELLED"}
    assert (s.hour12, s.minute, s.tl_end_minutes) == before


def test_the_typed_end_time_fields_are_the_end_time(ui_scene):
    s = ui_scene.skyscape
    assert (s.end_hour12, s.end_minute, s.end_meridiem) == (8, 0, "PM")
    s.end_hour12, s.end_minute, s.end_meridiem = 12, 45, "AM"
    assert s.tl_end_minutes == 45
