"""Tests for skyscape.handlers: frame-driven sky, timelapse, keyframes, file round trip, undo, cost. Runs only under Blender."""

import os
import tempfile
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
from skyscape.sky import cloud_nodes, table_image, world_nodes  # isort: skip
from skyscape.sky.runtime import FIELDS, PREFIX  # isort: skip
from skyscape.sky.scene_setup import find_owned, remove_sky  # isort: skip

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


def _rt_keys(idblock):
    """The runtime keys on a datablock (an ID is not iterable; ``items`` gives its custom properties)."""
    return [k for k, _ in idblock.items() if k.startswith(PREFIX)]


def _owned_counts():
    return {name: sum(1 for d in getattr(bpy.data, name) if d.get(OWNED_PROP)) for name in ("scenes", "objects", "worlds", "lights", "materials", "node_groups", "images")}


def test_handler_registered_once_after_double_register(addon):
    handlers.register()
    handlers.register()
    assert len(_ours(bpy.app.handlers.frame_change_post)) == 1
    assert len(_ours(bpy.app.handlers.load_post)) == 1
    assert len(_ours(bpy.app.handlers.undo_post)) == 1 and len(_ours(bpy.app.handlers.redo_post)) == 1


def test_unregister_removes_the_handlers():
    skyscape.register()
    skyscape.unregister()
    assert _ours(bpy.app.handlers.frame_change_post) == [] and _ours(bpy.app.handlers.load_post) == []
    assert _ours(bpy.app.handlers.undo_post) == [] and _ours(bpy.app.handlers.redo_post) == []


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
    clocks = []
    for frame in (1, 51, 101):
        ui_scene.frame_set(frame)
        clocks.append(ui_scene["skyscape_rt_cloud_clock_s"])  # the shaders move each layer by its wind times this clock
    assert clocks[2] - clocks[0] > 3600.0  # hours of wind over the day
    assert clocks[1] - clocks[0] == pytest.approx(clocks[2] - clocks[1], rel=1e-4, abs=1e-3)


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
    probe = table.pixels[table["skyscape_table_probe_index"]]  # refilled on load, not the blank reloaded buffer
    assert probe != 0.0 and probe == pytest.approx(table["skyscape_table_probe"])
    assert _noise() > 0.0
    scene.frame_set(3)
    scene.skyscape.hour12 = 9
    assert not np.allclose(_sun_direction(scene), before, atol=1e-3)  # property updates still reach the sky
    bpy.ops.skyscape.remove_sky()
    bpy.ops.wm.read_factory_settings(use_empty=True)


def test_load_handler_forgets_filled_images(addon):
    """Review finding: a stale fill record could let a reloaded (blank) image pass as filled."""
    table_image._fills[-1] = table_image._Fill(None, "stale", None, set())
    cloud_nodes._noise_filled[-1] = 12345
    handlers.load_post_handler()
    assert -1 not in table_image._fills and -1 not in cloud_nodes._noise_filled


def test_playback_of_100_frames_stays_inside_the_realtime_budget_in_python(ui_scene):
    """Measured 1.6 ms an update on a filled sky table (the background fill completes it within seconds of a change), 5.5 ms
    with four more test processes running. The gate, 10 ms, is under the 15 ms the old path of node writes cost."""
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.tl_frame_start, s.tl_frame_end = 1, 100
    bpy.ops.skyscape.bake_timelapse()
    handlers.frame_change_handler(ui_scene)  # warm the caches
    table_image.complete_tables()
    start = time.perf_counter()
    for frame in range(1, 101):
        ui_scene.frame_current = frame  # no depsgraph evaluation: this times only our update
        handlers.frame_change_handler(ui_scene)
    per_update_ms = (time.perf_counter() - start) * 1000.0 / 100.0
    assert per_update_ms < 10.0, f"{per_update_ms:.2f} ms per update"


def test_handler_survives_a_reversed_frame_range(ui_scene):
    """Review finding: start 100, end 50 made TimelapseSpec raise on every frame change."""
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.tl_enabled = True
    s.tl_frame_start, s.tl_frame_end = 100, 50
    handlers.frame_change_handler(ui_scene)  # must not raise
    assert driver.timelapse_spec(s, 100, 50) is None


def test_handler_survives_a_broken_sky(ui_scene, capsys):
    """Review finding: one broken piece of the sky (once a deleted node) raised KeyError on every frame; now it logs once.
    The per-frame path writes no node any more, so break what it still reads: the shadow plane's base altitude, made
    unreadable (a string). The lamp is moved before the plane, so a broken plane never stops it following the sun."""
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    handle.shadow_plane["skyscape_base_altitude_m"] = "not a number"
    handlers._reported.clear()
    s = ui_scene.skyscape
    s.hour12, s.meridiem = 9, "AM"  # the update callback raises too; the handler is what must not
    handlers.frame_change_handler(ui_scene)
    handlers.frame_change_handler(ui_scene)
    out = capsys.readouterr().out
    assert out.count("SkyScape: could not update the sky") == 1
    got, want = np.array(_sun_direction(ui_scene)), np.array(_true_direction(s, driver.moment_utc(s)))
    assert np.degrees(np.arccos(np.clip(got @ want, -1, 1))) < 0.05  # the lamp still follows the sun


def test_shadow_plane_without_base_altitude_does_not_stop_the_sky(ui_scene, capsys):
    """Ruling R11: a plane missing its base altitude is skipped (not shifted), never an error."""
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    del handle.shadow_plane["skyscape_base_altitude_m"]
    before = tuple(handle.shadow_plane.location)
    handlers._reported.clear()
    s = ui_scene.skyscape
    s.hour12, s.meridiem = 9, "AM"
    handlers.frame_change_handler(ui_scene)
    assert "SkyScape: could not update the sky" not in capsys.readouterr().out
    assert tuple(handle.shadow_plane.location) == before
    got, want = np.array(_sun_direction(ui_scene)), np.array(_true_direction(s, driver.moment_utc(s)))
    assert np.degrees(np.arccos(np.clip(got @ want, -1, 1))) < 0.05


# ---------------------------------------------------------------- renders (the values reach what Blender draws)


def _new_object(scene, name, data):
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return obj


def _remove_objects(objects):
    for obj in objects:
        data = obj.data
        bpy.data.objects.remove(obj)
        if isinstance(data, bpy.types.Camera):
            bpy.data.cameras.remove(data)
        elif isinstance(data, bpy.types.Mesh):
            bpy.data.meshes.remove(data)


def _camera(scene, location, rotation_euler, angle_deg=None, clip_end_m=100.0):
    data = bpy.data.cameras.new("test cam")
    data.clip_end = clip_end_m
    if angle_deg is not None:
        data.angle = np.radians(angle_deg)
    cam = _new_object(scene, "test cam", data)
    cam.location, cam.rotation_euler = location, rotation_euler
    scene.camera = cam
    return cam


def _mesh(scene, name, verts, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    return _new_object(scene, name, mesh)


def _cube(scene):
    v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return _mesh(scene, "test cube", v, faces)


def _ground(scene, half_m=20000.0):
    h = half_m
    return _mesh(scene, "test ground", [(-h, -h, 0.0), (h, -h, 0.0), (h, h, 0.0), (-h, h, 0.0)], [(0, 1, 2, 3)])


def _output_settings(scene, width, height):
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_mode = "RGB"  # an alpha-0 (black) background render must show as black, not pass
    scene.render.image_settings.color_depth = "32"


def _cycles(scene, samples=8):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False


def _read_exr(path):
    """(height, width, 3) linear RGB, row 0 at the bottom."""
    img = bpy.data.images.load(path)
    try:
        w, h = img.size
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    return px.reshape(h, w, 4)[:, :, :3].astype(np.float64)


def _render_still(scene, width, height):
    _output_settings(scene, width, height)
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_handlers_"), "still.exr")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=scene.name)
    return _read_exr(path)


def _luminance(rgb):
    return float((0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).mean())


def _centre(rgb):
    h, w, _ = rgb.shape
    return _luminance(rgb[int(h * 0.4):int(h * 0.6), int(w * 0.4):int(w * 0.6)])


def _zenith_luminance(scene):
    """Mean luminance of a 30 degree view straight up (Cycles, CPU)."""
    cam = _camera(scene, (0.0, 0.0, 2.0), (np.pi, 0.0, 0.0), angle_deg=30.0)  # a camera looks down its -Z: turned over, up
    _cycles(scene, samples=4)
    try:
        return _luminance(_render_still(scene, 16, 16))
    finally:
        _remove_objects([cam])


def _utc_for_elevation(settings, target_deg):
    """The UTC moment, at a whole minute of the afternoon or evening of the settings' date, whose (refracted) sun
    elevation is closest to the target."""
    stand_in = types.SimpleNamespace(**{k: getattr(settings, k) for k in ("year", "month", "day", "timezone", "longitude_deg")})
    best = None
    for hour in range(12, 24):
        for minute in range(60):
            stand_in.hour12, stand_in.minute, stand_in.meridiem = hour % 12 or 12, minute, "PM"
            utc = driver.moment_utc(stand_in)
            el = sun_position(julian_day(utc), settings.latitude_deg, settings.longitude_deg).elevation_deg
            if best is None or abs(el - target_deg) < best[0]:
                best = (abs(el - target_deg), utc)
    return best[1]


def _sides(rgb):
    """Mean luminance of the left and right 7.5% of the frame (sky only: the cube fills the middle)."""
    w = rgb.shape[1]
    n = max(int(w * 0.075), 1)
    return _luminance(np.concatenate([rgb[:, :n], rgb[:, -n:]], axis=1))


@pytest.mark.parametrize("isolated", [True, False], ids=["runtime_only", "whole_sky"])
def test_animation_render_follows_the_sun(ui_scene, monkeypatch, isolated):
    """The spike's render_probe as a test: an EEVEE animation render (background, so no render job) with the sun at 60,
    -4 and 60 degrees set by the frame handler alone (no keyframe: an animated property re-evaluates the scene by
    itself). Frame 2 must match a fresh still at -4 degrees.

    ``runtime_only`` takes out every other per-frame write that tags the depsgraph (the lamp, the shadow plane, the
    compass, the throttled world refresh): any of them also carries the runtime values into the render, which would
    hide a missing scene tag. ``whole_sky`` is the real handler with nothing taken out."""
    s = ui_scene.skyscape
    bpy.ops.skyscape.create_sky()
    moments = {1: _utc_for_elevation(s, 60.0), 2: _utc_for_elevation(s, -4.0), 3: _utc_for_elevation(s, 60.0)}
    monkeypatch.setattr(driver, "moment_utc", lambda settings: moments[settings.id_data.frame_current])  # the time a timelapse would give
    if isolated:
        for name in ("note_sun", "apply_sun_light", "update_shadow_plane"):
            monkeypatch.setattr(driver, name, lambda *a, **k: None)
        compass = find_owned(bpy.context).compass
        bpy.data.objects.remove(compass)
    objects = [_cube(ui_scene), _camera(ui_scene, (0.0, -6.0, 0.0), (np.pi / 2, 0.0, 0.0))]  # cube fills the centre, sky at the sides
    ui_scene.render.engine = "BLENDER_EEVEE"
    ui_scene.eevee.taa_render_samples = 8
    _output_settings(ui_scene, 160, 90)
    out = tempfile.mkdtemp(prefix="skyscape_anim_")
    ui_scene.render.filepath = os.path.join(out, "anim_")
    ui_scene.frame_start, ui_scene.frame_end = 1, 3
    try:
        ui_scene.frame_set(1)
        start = time.perf_counter()
        bpy.ops.render.render(animation=True, scene=ui_scene.name)
        print(f"animation render (3 frames): {time.perf_counter() - start:.1f} s")
        assert not handlers.rendering()  # the render-state count went back to zero
        frames = [_read_exr(os.path.join(out, f"anim_{f:04d}.exr")) for f in (1, 2, 3)]
        ui_scene.frame_set(2)
        find_owned(bpy.context).world.update_tag()
        ui_scene.update_tag()
        still = _render_still(ui_scene, 160, 90)
    finally:
        _remove_objects(objects)
    cube = [_centre(px) for px in (*frames, still)]
    sky = [_sides(px) for px in (*frames, still)]
    print("cube centre f1 {:.5f} f2 {:.5f} f3 {:.5f} still(-4) {:.5f}".format(*cube))
    print("sky sides   f1 {:.5f} f2 {:.5f} f3 {:.5f} still(-4) {:.5f}".format(*sky))
    assert min(px.max() for px in frames) > 0.0  # not a black (alpha 0) render
    assert sky[0] > 2.0 * sky[1] and sky[2] > 2.0 * sky[1] and cube[0] > 1.2 * cube[1]  # the sun really changed
    assert cube[1] == pytest.approx(cube[3], rel=0.02)
    assert sky[1] == pytest.approx(sky[3], rel=0.02)
    assert cube[2] == pytest.approx(cube[0], rel=0.02) and sky[2] == pytest.approx(sky[0], rel=0.02)


def test_two_scenes_keep_their_own_time(ui_scene):
    """Each user scene keeps its own runtime values: 09:00 and 19:00 (a December evening: night) render their own zenith."""
    other = bpy.data.scenes.new("UI test scene 2")
    try:
        for scene, hour, meridiem in ((ui_scene, 9, "AM"), (other, 7, "PM")):
            scene.skyscape.month = 12
            with bpy.context.temp_override(scene=scene):
                bpy.ops.skyscape.create_sky()
            scene.skyscape.meridiem, scene.skyscape.hour12 = meridiem, hour
        morning, evening = _zenith_luminance(ui_scene), _zenith_luminance(other)
        print(f"zenith 09:00 {morning:.5f} 19:00 {evening:.5f}")
        assert morning > 2.0 * evening
        assert ui_scene["skyscape_rt_sun_direction"][2] > 0.0 > other["skyscape_rt_sun_direction"][2]
    finally:
        context = types.SimpleNamespace(scene=other, window=None)
        if find_owned(context) is not None:
            remove_sky(context)
        bpy.data.scenes.remove(other)


def test_sky_scene_mode_writes_to_the_user_scene(ui_scene, monkeypatch):
    """Sky scene mode: the runtime values live on the user's scene only, and the world reads them from
    there. The cloud-shadow plane, an object of the Sky scene rendered as the user scene's Background Set, carries its own."""
    s = ui_scene.skyscape
    s.condition = 0.7
    bpy.ops.skyscape.create_sky()
    handle = find_owned(bpy.context)
    assert handle.mode == "sky_scene" and handle.scene is not ui_scene
    assert set(_rt_keys(ui_scene)) == {PREFIX + f for f in FIELDS}
    assert _rt_keys(handle.scene) == []

    # The world: two sun times written to the user scene give a different zenith.
    start = time.perf_counter()
    s.meridiem, s.hour12 = "AM", 6
    dawn = _zenith_luminance(ui_scene)
    s.meridiem, s.hour12 = "PM", 12
    noon = _zenith_luminance(ui_scene)
    print(f"sky scene mode zenith ({time.perf_counter() - start:.1f} s) 06:00 {dawn:.5f} 12:00 {noon:.5f}")
    assert noon > 1.5 * dawn

    # The shadow plane: only the cloud clock changes between two renders of the ground; the shadows move.
    assert handle.shadow_plane["skyscape_layer_count"] >= 1
    altitude = handle.shadow_plane["skyscape_base_altitude_m"]
    objects = [_ground(ui_scene), _camera(ui_scene, (0.0, 0.0, altitude * 0.5), (0.0, 0.0, 0.0), angle_deg=120.0, clip_end_m=altitude * 4.0)]
    _cycles(ui_scene, samples=8)
    start = time.perf_counter()
    try:
        renders = []
        for clock in (0.0, 3000.0):  # Cycles is deterministic: the same values render the same pixels (a repeat measured 0.0000)
            # the source of the clock, not one update: a render runs the frame handler, which moves the sky again
            monkeypatch.setattr(driver, "manual_simulated_seconds", lambda settings, clock=clock: clock)
            driver.update_sky_time(handle, s)  # same sun: only the clouds move
            renders.append(_render_still(ui_scene, 48, 48))
        handle.shadow_plane.hide_render = True
        bare = _luminance(_render_still(ui_scene, 48, 48))
        handle.shadow_plane.hide_render = False
    finally:
        _remove_objects(objects)
    lum = [0.2126 * px[..., 0] + 0.7152 * px[..., 1] + 0.0722 * px[..., 2] for px in renders]
    change = float(np.abs(lum[0] - lum[1]).mean()) / max(bare, 1e-9)
    print(f"ground renders {time.perf_counter() - start:.1f} s: clock 0 {_luminance(renders[0]):.4f} clock 3000 {_luminance(renders[1]):.4f} "
          f"no plane {bare:.4f} | mean pixel change {change:.4f}")
    assert bare > 1.1 * _luminance(renders[0])  # the plane casts cloud shadow
    assert change > 0.05  # and the shadows follow the clock
    assert _rt_keys(handle.scene) == []


def test_sky_survives_save_and_reload(addon):
    """Save, reopen, render: the sky table is back and the zenith looks as it did before saving."""
    scene = bpy.context.scene
    bpy.ops.skyscape.create_sky()
    before = _zenith_luminance(scene)
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_reload_"), "reload.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    forget_star_image()
    bpy.ops.wm.open_mainfile(filepath=path)
    try:
        scene = bpy.context.scene
        assert any(i.name.startswith("SkyScape Sky Table ") for i in bpy.data.images)
        after = _zenith_luminance(scene)
        print(f"zenith before save {before:.5f} after reload {after:.5f}")
        assert after > 1e-3  # not black
        assert after == pytest.approx(before, rel=0.05)
        bpy.ops.skyscape.remove_sky()
    finally:
        bpy.ops.wm.read_factory_settings(use_empty=True)


def _in_use_tables():
    """The owned table images the worlds' lookup groups read."""
    return [image for image in map(world_nodes.world_table, bpy.data.worlds) if image is not None]


def _noise():
    image = bpy.data.images[cloud_nodes.NOISE_IMAGE]
    return float(image.pixels[4 * 1000])


def test_undo_and_redo_of_an_atmosphere_change_keep_the_table_filled(addon):
    """Final review I1: an Elevation change refills the table for a new atmosphere; Ctrl+Z brings the image's old key back from
    the undo step without its old pixels (a generated image regenerates blank), which drew a flat sky. The undo/redo handlers
    refill it. Undo runs in background Blender 5.x (``bpy.ops.ed.undo`` returns FINISHED and restores the data)."""
    try:
        scene = bpy.context.scene
        bpy.ops.ed.undo_push(message="start")
        bpy.ops.skyscape.create_sky()
        bpy.ops.ed.undo_push(message="create sky")
        first = {i.name for i in _in_use_tables()}
        bpy.context.scene.skyscape.elevation_m = 2000.0  # a new atmosphere: another table
        bpy.ops.ed.undo_push(message="elevation")
        assert {i.name for i in _in_use_tables()}.isdisjoint(first)
        assert bpy.ops.ed.undo() == {"FINISHED"}
        scene = bpy.context.scene
        assert scene.skyscape.elevation_m != 2000.0
        tables = _in_use_tables()
        assert {i.name for i in tables} == first
        assert all(table_image.table_pixels_present(i) for i in tables), "undo brought back a blank sky table"
        assert _noise() > 0.0, "undo brought back a blank cloud noise"
        assert bpy.ops.ed.redo() == {"FINISHED"}
        tables = _in_use_tables()
        assert tables and {i.name for i in tables}.isdisjoint(first)
        assert all(table_image.table_pixels_present(i) for i in tables), "redo brought back a blank sky table"
        assert _noise() > 0.0, "redo brought back a blank cloud noise"
    finally:
        bpy.ops.wm.read_factory_settings(use_empty=True)


def test_undo_of_remove_sky_brings_the_cloud_noise_back(addon):
    """Remove Sky deletes the generated noise images and an undo brings them back blank: the undo handler refills them."""
    try:
        bpy.ops.ed.undo_push(message="start")
        bpy.ops.skyscape.create_sky()
        bpy.ops.ed.undo_push(message="create sky")
        names = (cloud_nodes.NOISE_IMAGE, cloud_nodes.SHADOW_NOISE_IMAGE)
        assert all(n in bpy.data.images for n in names)
        bpy.ops.skyscape.remove_sky()
        assert not any(n in bpy.data.images for n in names)  # otherwise this test would prove nothing
        bpy.ops.ed.undo_push(message="remove sky")
        assert bpy.ops.ed.undo() == {"FINISHED"}
        for name in names:
            image = bpy.data.images[name]
            pixels = np.empty(len(image.pixels), dtype=np.float32)
            image.pixels.foreach_get(pixels)
            assert pixels[::4].std() > 0.05, f"undo brought back a blank {name}"
    finally:
        bpy.ops.wm.read_factory_settings(use_empty=True)


def test_handler_skips_the_probe_refresh_during_a_render(ui_scene, monkeypatch):
    """Final review I2: in a render the scene tag already re-bakes the probe; ``note_sun`` would add a world update (about
    330 ms with clouds) per frame and register a timer from the render thread. Outside a render it still runs."""
    bpy.ops.skyscape.create_sky()
    calls = []
    monkeypatch.setattr(driver, "note_sun", lambda world, direction: calls.append(world.name))
    monkeypatch.setattr(handlers, "_render_depth", 1)  # what render_init leaves during a render
    handlers.frame_change_handler(ui_scene)
    assert calls == []
    monkeypatch.setattr(handlers, "_render_depth", 0)
    handlers.frame_change_handler(ui_scene)
    assert len(calls) == 1


def test_probe_refresh_runs_before_the_shadow_plane(ui_scene, monkeypatch):
    """Ledger T6: ``note_sun`` comes before the plane update, so a plane that fails cannot stop the probe following the sun."""
    bpy.ops.skyscape.create_sky()
    order = []
    monkeypatch.setattr(driver, "note_sun", lambda *a, **k: order.append("note_sun"))

    def broken_plane(*_a, **_k):
        order.append("plane")
        raise RuntimeError("plane broke")

    monkeypatch.setattr(driver, "update_shadow_plane", broken_plane)
    handle = find_owned(bpy.context)
    assert handle.shadow_plane is not None
    with pytest.raises(RuntimeError):
        driver.update_sky_time(handle, ui_scene.skyscape)
    assert order == ["note_sun", "plane"]


def test_file_opened_without_skyscape_renders_a_black_sky_not_a_white_one():
    """Final review I3: the table image is generated, so its pixels are not saved. Opened without SkyScape (a render
    farm, a collaborator) nothing refills it; it comes back blank. A blank table now draws black (obviously broken)
    instead of a flat white sky of radiance 1 (plausible-looking, and lighting the scene)."""
    skyscape.register()
    try:
        scene = bpy.context.scene
        scene.skyscape.hour12, scene.skyscape.meridiem = 12, "PM"
        scene.skyscape.condition = 0.0  # clear: clouds are lit by runtime values, not the table, and would hide the sky
        bpy.ops.skyscape.create_sky()
        before = _zenith_luminance(scene)
        path = os.path.join(tempfile.mkdtemp(prefix="skyscape_no_addon_"), "no_addon.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        skyscape.unregister()
        bpy.ops.wm.open_mainfile(filepath=path)
        scene = bpy.context.scene
        table = next(i for i in bpy.data.images if i.name.startswith("SkyScape Sky Table "))
        assert table.pixels[table["skyscape_table_probe_index"]] == 0.0  # really blank: nothing refilled it
        after = _zenith_luminance(scene)
        print(f"noon zenith with SkyScape {before:.4f}, reopened without it {after:.6f}")
        assert before > 0.05, (before, after)
        assert after < 1e-3, (before, after)
    finally:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if not hasattr(bpy.types.Scene, "skyscape"):
            skyscape.register()
        skyscape.unregister()


def _night_timelapse(scene):
    """A sky at noon, turned into a midnight-to-midnight timelapse standing at its first frame."""
    bpy.ops.skyscape.create_sky()
    s = scene.skyscape
    s.hour12, s.minute, s.meridiem, s.tl_end_minutes, s.tl_pacing = 12, 0, "AM", 0, "linear_time"
    s.tl_frame_start, s.tl_frame_end = 1, 101
    bpy.ops.skyscape.bake_timelapse()
    scene.frame_set(1)
    assert _sun_direction(scene)[2] < -0.1
    return s


@pytest.mark.parametrize("change", [
    lambda s: setattr(s, "condition", 0.8),
    lambda s: setattr(s, "seed", 77),
    lambda s: setattr(s, "quality", "draft"),
    lambda s: setattr(s, "elevation_m", 900.0),
    lambda s: setattr(s, "use_haze_override", True),
    lambda s: bpy.ops.skyscape.create_sky(),
    lambda s: bpy.ops.skyscape.randomize(),
], ids=["condition", "seed", "quality", "elevation", "haze", "update_sky", "randomize"])
def test_a_change_during_a_timelapse_keeps_the_frames_time(ui_scene, change):
    """Owner report: any change at a night frame showed the manual mid-day sky until the next frame change."""
    s = _night_timelapse(ui_scene)
    before = _sun_direction(ui_scene)
    change(s)
    assert np.allclose(_sun_direction(ui_scene), before, atol=1e-5)


@pytest.mark.parametrize(("name", "value"), [("meridiem", "PM"), ("tl_frame_start", 0), ("tl_frame_end", 60), ("tl_end_minutes", 720), ("tl_pacing", "dwell")])
def test_timelapse_settings_show_without_a_frame_change(ui_scene, name, value):
    s = _night_timelapse(ui_scene)
    ui_scene.frame_set(30)
    before = _sun_direction(ui_scene)
    setattr(s, name, value)
    shown = np.array(_sun_direction(ui_scene))
    assert not np.allclose(shown, before, atol=1e-4)
    handlers.frame_change_handler(ui_scene)
    assert np.allclose(shown, _sun_direction(ui_scene), atol=1e-5)


def test_reload_during_a_timelapse_keeps_the_frames_time(ui_scene):
    _night_timelapse(ui_scene)
    before = _sun_direction(ui_scene)
    handlers.load_post_handler()
    assert np.allclose(_sun_direction(ui_scene), before, atol=1e-5)


def test_loading_an_older_file_converts_its_time_settings(ui_scene):
    bpy.ops.skyscape.create_sky()
    s = ui_scene.skyscape
    s.time_mode = "solar"
    handlers.load_post_handler()
    assert s.time_mode == "clock" and driver.clock_hours(s) == pytest.approx(13.2, abs=0.1)  # solar noon in Seattle in June
