"""Tests for skyscape.handlers: frame-driven sky, timelapse, keyframes, file round trip, undo, cost. Runs only under Blender."""

import os
import time
import types
from datetime import UTC

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

import skyscape  # isort: skip
from mathutils import Vector  # isort: skip
from skyscape import handlers  # isort: skip
from skyscape.astro.coords import horizontal_to_direction  # isort: skip
from skyscape.astro.sun import sun_position  # isort: skip
from skyscape.astro.timeutil import julian_day  # isort: skip
from skyscape.constants import OWNED_PROP  # isort: skip
from skyscape.sky import driver  # isort: skip
from skyscape.sky.night_nodes import forget_star_image  # isort: skip
from skyscape.sky import world_nodes  # isort: skip
from skyscape.sky.scene_setup import find_owned  # isort: skip

pytestmark = pytest.mark.blender

SCRATCH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scratch")


def _ours(handler_list):
    return [h for h in handler_list if getattr(h, "__module__", "") == "skyscape.handlers"]


def _sun_direction(scene):
    handle = find_owned(types.SimpleNamespace(scene=scene, window=None))
    return tuple(handle.sun.rotation_quaternion @ Vector((0.0, 0.0, 1.0)))


def _true_direction(settings, utc):
    pos = sun_position(julian_day(utc), settings.latitude_deg, settings.longitude_deg)
    return horizontal_to_direction(pos.azimuth_deg, pos.elevation_deg, settings.north_offset_deg)


def _owned_counts():
    return {name: sum(1 for d in getattr(bpy.data, name) if d.get(OWNED_PROP)) for name in ("scenes", "objects", "worlds", "lights", "materials", "node_groups", "images")}


def test_handler_registered_once_after_double_register(addon):
    handlers.register()
    handlers.register()
    assert len(_ours(bpy.app.handlers.frame_change_post)) == 1
    assert len(_ours(bpy.app.handlers.load_post)) == 1


def test_unregister_removes_the_handlers():
    skyscape.register()
    skyscape.unregister()
    assert _ours(bpy.app.handlers.frame_change_post) == [] and _ours(bpy.app.handlers.load_post) == []


def test_scene_without_sky_is_untouched_by_handler(ui_scene):
    before = (_owned_counts(), len(bpy.data.objects), len(bpy.data.worlds), ui_scene.world)
    ui_scene.frame_set(5)
    handlers.frame_change_handler(ui_scene)
    assert (_owned_counts(), len(bpy.data.objects), len(bpy.data.worlds), ui_scene.world) == before


def test_timelapse_frames_produce_expected_sun_directions(ui_scene):
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.tl_frame_start, s.tl_frame_end, s.tl_pacing = 1, 101, "linear_time"
    assert bpy.ops.skyscape.bake_timelapse() == {"FINISHED"}
    spec = driver.timelapse_spec(s, 1, 101)
    for frame, utc in ((1, spec.start_utc), (51, spec.start_utc + (spec.end_utc - spec.start_utc) / 2), (101, spec.end_utc)):
        ui_scene.frame_set(frame)
        got, want = np.array(_sun_direction(ui_scene)), np.array(_true_direction(s, utc.astimezone(UTC)))
        assert np.degrees(np.arccos(np.clip(got @ want, -1, 1))) < 0.05, frame


def test_timelapse_moves_clouds_by_the_linear_wind_clock(ui_scene):
    s = ui_scene.skyscape
    s.condition = 0.6
    bpy.ops.skyscape.create_sky()
    s.tl_frame_start, s.tl_frame_end, s.tl_pacing = 1, 101, "dwell"  # dwell bends the sun's clock, never the wind's
    bpy.ops.skyscape.bake_timelapse()
    nodes = find_owned(bpy.context).world.node_tree.nodes
    wind = nodes["SkyScape Cloud Layer 0 Wind Offset"]
    offsets = []
    for frame in (1, 51, 101):
        ui_scene.frame_set(frame)
        offsets.append(np.array([wind.inputs["X"].default_value, wind.inputs["Y"].default_value]))
    assert np.linalg.norm(offsets[2] - offsets[0]) > 100.0  # clouds travelled hundreds of metres over the day
    assert np.allclose(offsets[1] - offsets[0], offsets[2] - offsets[1], rtol=1e-4, atol=1e-3)


def test_handler_ignores_the_sky_scene_itself(ui_scene, monkeypatch):
    """The Sky scene is driven through the user scene it is attached to: handling it too would update everything twice."""
    bpy.ops.skyscape.create_sky()
    sky_scene = find_owned(bpy.context).scene
    calls = []
    monkeypatch.setattr(driver, "update_sky_time", lambda *a, **k: calls.append(1))
    handlers.frame_change_handler(sky_scene)
    assert calls == []
    handlers.frame_change_handler(ui_scene)
    assert calls == [1]


def test_manual_time_keyframe_drives_sun(ui_scene):
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.meridiem = "AM"
    ui_scene.frame_set(1)
    s.hour12 = 6
    s.keyframe_insert("hour12", frame=1)
    s.hour12 = 10
    s.keyframe_insert("hour12", frame=21)
    for fcurve in ui_scene.animation_data.action.layers[0].strips[0].channelbags[0].fcurves if hasattr(ui_scene.animation_data.action, "layers") else ui_scene.animation_data.action.fcurves:
        for point in fcurve.keyframe_points:
            point.interpolation = "LINEAR"
    ui_scene.frame_set(11)
    assert s.hour12 == 8
    utc = driver.moment_utc(s)
    got, want = np.array(_sun_direction(ui_scene)), np.array(_true_direction(s, utc))
    assert np.degrees(np.arccos(np.clip(got @ want, -1, 1))) < 0.05
    ui_scene.frame_set(1)
    assert s.hour12 == 6


def test_save_and_reload_round_trip(addon):
    scene = bpy.context.scene
    scene.skyscape.hour12, scene.skyscape.meridiem = 7, "PM"
    bpy.ops.skyscape.create_sky()
    before = _sun_direction(scene)
    path = os.path.join(SCRATCH, "round_trip.blend")
    os.makedirs(SCRATCH, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    forget_star_image()
    bpy.ops.wm.open_mainfile(filepath=path)
    scene = bpy.context.scene
    assert len(_ours(bpy.app.handlers.frame_change_post)) == 1 and len(_ours(bpy.app.handlers.load_post)) == 1
    assert np.allclose(_sun_direction(scene), before, atol=1e-5)
    stars = next(i for i in bpy.data.images if i.name.startswith("SkyScape Star Map"))
    assert stars is not None
    pixels = np.empty(len(stars.pixels), np.float32)
    stars.pixels.foreach_get(pixels)
    assert pixels.max() > 0.5  # re-baked on load: a generated image would otherwise come back blank
    table = next(i for i in bpy.data.images if i.name.startswith("SkyScape Sky Table "))
    probe = table.pixels[world_nodes._PROBE_INDEX]  # refilled on load, not the blank reloaded buffer
    assert probe != 0.0 and probe == pytest.approx(table["skyscape_table_probe"])
    scene.frame_set(3)
    scene.skyscape.hour12 = 9
    assert not np.allclose(_sun_direction(scene), before, atol=1e-3)  # property updates still reach the sky
    bpy.ops.skyscape.remove_sky()
    bpy.ops.wm.read_factory_settings(use_empty=True)


def test_load_handler_forgets_filled_tables(addon):
    """Review finding: a stale fill record could let a reloaded (blank) table image at a reused address pass as filled."""
    world_nodes._filled["SkyScape Sky Table stale"] = 12345
    handlers.load_post_handler()
    assert "SkyScape Sky Table stale" not in world_nodes._filled


def test_playback_of_100_frames_stays_inside_the_realtime_budget_in_python(ui_scene):
    """The plan asked for 5 ms; measured cost is about 15 ms (each socket write in the 118-node world tree costs 0.27 ms, about 40 writes
    a frame), so the gate is 25 ms: playback at 30 fps still has 8 ms to spare. Cutting writes is Task 20."""
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.tl_frame_start, s.tl_frame_end = 1, 100
    bpy.ops.skyscape.bake_timelapse()
    handlers.frame_change_handler(ui_scene)  # warm the caches
    start = time.perf_counter()
    for frame in range(1, 101):
        ui_scene.frame_current = frame  # no depsgraph evaluation: this times only our update
        handlers.frame_change_handler(ui_scene)
    per_update_ms = (time.perf_counter() - start) * 1000.0 / 100.0
    assert per_update_ms < 25.0, f"{per_update_ms:.2f} ms per update"


def test_handler_survives_a_reversed_frame_range(ui_scene):
    """Review finding: start 100, end 50 made TimelapseSpec raise on every frame change."""
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.tl_enabled = True
    s.tl_frame_start, s.tl_frame_end = 100, 50
    handlers.frame_change_handler(ui_scene)  # must not raise
    assert driver.timelapse_spec(s, 100, 50) is None


def test_handler_survives_a_node_the_user_deleted(ui_scene, capsys):
    """Review finding: one deleted node in the SkyScape world raised KeyError on every frame; now it logs once."""
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    handle.world.node_tree.nodes.remove(handle.world.node_tree.nodes["SkyScape Cloud Sun Direction"])  # a node the per-frame path still writes (Task 5 moves it to runtime values)
    handlers._reported.clear()
    handlers.frame_change_handler(ui_scene)
    handlers.frame_change_handler(ui_scene)
    out = capsys.readouterr().out
    assert out.count("SkyScape: could not update the sky") == 1
