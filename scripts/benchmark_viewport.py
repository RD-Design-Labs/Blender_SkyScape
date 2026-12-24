"""Dev-only: EEVEE frame time at 1920x1080 for each quality tier, with clouds, shadow plane and night sky built.
Run on a COPY of a test scene (it edits the scene, never saves):
  blender --factory-startup <copy.blend> --python scripts/benchmark_viewport.py -- [frames] [draft,standard,high]
  blender --factory-startup <copy.blend> --python scripts/benchmark_viewport.py -- 8 breakdown
Tier names: draft, standard, high (full sky, the cloud clock advances each frame), ``none`` (the scene alone),
``<tier>-world`` / ``<tier>-clouds`` (partial skies), ``timelapse-<tier>`` (the real add-on: Create Sky with the timelapse
on, then ``frame_set`` each frame, so the frame handler moves sun, clouds, shadows and light exactly as in playback), and
``breakdown``: a table that separates per-pixel shading (the view turns a hair each frame, the sky is unchanged) from
the cost of a sky change (sun move, cloud clock, shadow plane), per component and tier.
Without --background it times real Rendered-viewport redraws of the first 3D view (the number that matters) and
quits Blender when done. With --background it times a 1-sample EEVEE render instead, which includes a large fixed
per-render cost on small GPUs (measured 1.6 s with no sky at all), so treat it as a regression check only.
Each frame advances the cloud clock, then redraws. Prints GPU name, the sky table build time per tier (``TABLE`` lines,
seconds), then median and 95th-percentile ms per frame and fps.
"""

import contextlib
import statistics
import sys
import time

sys.path.insert(0, ".")
import bpy
import gpu

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.sky.cloud_nodes import build_clouds, clouds_runtime, layers_runtime
from skyscape.sky.cloudmodel import build_sky_state, effective_cloud_cover
from skyscape.sky.runtime import write_runtime
from skyscape.sky.scene_setup import create_sky
from skyscape.sky.shadow_plane import build_shadow_plane, update_shadow_plane
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
FRAMES = int(args[0]) if args else 200
TIERS = args[1].split(",") if len(args) > 1 else ["draft", "standard", "high"]


def gpu_name() -> str:
    try:
        return f"{gpu.platform.vendor_get()} {gpu.platform.renderer_get()}"
    except Exception:  # no GL context in background mode: ask Windows instead
        import subprocess

        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name -join '; '"],
                capture_output=True, text=True, timeout=20, check=False,
            ).stdout.strip()
            return out or "unknown"
        except Exception:
            return "unknown"


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100.0 * (len(ordered) - 1)))]


def move_clouds(handle, state, tier: str, clock_s: float, sun_dir, shadow: bool = True) -> None:
    """One cloud step: the values the sky reads, the shadow plane's pattern, and the scene tag. Without the tag Blender does not
    notice the custom properties and the redraw shows (and times) the old sky."""
    write_runtime(handle.user_scene, layers_runtime(state.layers, tier, clock_s, sun_dir) | clouds_runtime(clock_s, sun_dir, atmosphere_params(state, tier, 0.0), effective_cloud_cover(state)))
    if shadow:
        update_shadow_plane(handle, state.layers, tier, clock_s, sun_dir)
    handle.user_scene.update_tag()


def redraw() -> None:
    if bpy.app.background:
        bpy.ops.render.render(write_still=False)
        return
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    area.spaces[0].shading.type = "RENDERED"
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)


def orbit(n: int) -> None:
    """Turn the view a hair (alternating), so every pixel is shaded again while the sky stays unchanged."""
    from mathutils import Quaternion

    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    r3d = area.spaces[0].region_3d
    r3d.view_rotation = Quaternion((0.0, 0.0, 1.0), 0.002 * (1 if n % 2 else -1)) @ r3d.view_rotation


def run_timelapse(tier: str) -> list[float]:
    """The real add-on path: register, Create Sky (this scene) with the timelapse on, then step frames."""
    import skyscape

    with contextlib.suppress(ValueError):  # already registered by an earlier timelapse tier
        skyscape.register()
    sc = bpy.context.scene
    settings = sc.skyscape
    settings.scene_mode = "current_scene"
    settings.quality = tier
    settings.condition = 0.5
    settings.tl_frame_start, settings.tl_frame_end = 1, 250
    bpy.ops.skyscape.apply_span(span="sunrise_to_sunset")
    bpy.ops.skyscape.create_sky()
    settings.tl_enabled = True
    times = _time_steps(lambda n: sc.frame_set(60 + n))
    bpy.ops.skyscape.remove_sky()
    settings.tl_enabled = False
    return times


def breakdown() -> None:
    """Per-component rows: ORBIT = per-pixel shading with an unchanged sky, SUN = the sun moves (Nishita and Sun lamp),
    CLOUD = the cloud clock advances, SHADOW = only the shadow plane changes."""
    from skyscape.sky.scene_setup import remove_sky

    state = build_sky_state(0.5, 5)
    rows = [
        ("scene alone", "draft", (), "orbit"),
        ("world", "draft", ("world",), "orbit"), ("world", "draft", ("world",), "sun"), ("world", "standard", ("world",), "sun"),
        ("world+clouds", "draft", ("world", "clouds"), "orbit"), ("world+clouds", "standard", ("world", "clouds"), "orbit"),
        ("world+clouds", "draft", ("world", "clouds"), "cloud"), ("world+clouds", "standard", ("world", "clouds"), "cloud"),
        ("world+shadow", "draft", ("world", "shadow"), "shadow"), ("world+shadow", "draft", ("world", "shadow"), "sunlamp"),
        ("full", "draft", ("world", "clouds", "shadow"), "cloud"), ("full", "standard", ("world", "clouds", "shadow"), "cloud"),
    ]
    for label, tier, parts, mode in rows:
        handle = None
        if parts:
            handle = create_sky(bpy.context, "current_scene")
            build_world(handle.world, state, tier)
            if "clouds" in parts:
                build_clouds(sky_tree(handle.world), tier)
            if "shadow" in parts:
                build_shadow_plane(handle, state.layers, tier)
            write_runtime(handle.user_scene, world_runtime(hd(235.0, 40.0), (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(state, tier, 0.0)))

        def step(n, handle=handle, parts=parts, mode=mode, tier=tier):
            sun_dir = hd(235.0, 40.0 + 0.01 * n)
            if mode == "orbit" or handle is None:
                orbit(n)
            elif mode == "sun":
                write_runtime(handle.user_scene, world_runtime(sun_dir, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(state, tier, 0.0)))
                handle.user_scene.update_tag()  # or the redraw times the old sky
            elif mode == "sunlamp":  # the Sun lamp turns: every shadow map is drawn again, the shadow plane included
                from mathutils import Vector

                handle.sun.rotation_mode = "QUATERNION"
                handle.sun.rotation_quaternion = Vector(sun_dir).to_track_quat("Z", "Y")
            elif mode == "cloud":
                move_clouds(handle, state, tier, 5.0 * n, hd(235.0, 40.0), "shadow" in parts)
            elif mode == "shadow":  # the clock moves the shadow material; without cloud layers nothing else reads it
                move_clouds(handle, state, tier, 5.0 * n, hd(235.0, 40.0))

        ms = statistics.median(_time_steps(step))
        print(f"ROW {label:13s} {tier:8s} {mode:7s} median {ms:8.1f} ms ({1000.0 / ms:5.1f} fps)")
        if handle is not None:
            remove_sky(bpy.context)


def _time_steps(step) -> list[float]:
    times = []
    for n in range(FRAMES + 3):
        t0 = time.perf_counter()
        step(n)
        redraw()
        if n >= 3:  # the first frames compile shaders
            times.append((time.perf_counter() - t0) * 1000.0)
    return times


def run(tier: str) -> list[float]:
    """``tier`` is draft, standard, high (optionally ``-world`` or ``-clouds`` for a partial sky), or ``none``
    (no SkyScape sky: the scene's own cost, for comparison)."""
    if tier == "none":
        return _time_frames(None, None, None, tier)
    if tier.startswith("timelapse-"):
        return run_timelapse(tier.partition("-")[2])
    tier, _, part = tier.partition("-")  # "draft-world" builds only the world, "draft-clouds" world + clouds
    handle = create_sky(bpy.context, "current_scene")
    state = build_sky_state(0.5, 5)
    build_world(handle.world, state, tier)
    if part != "world":
        build_clouds(sky_tree(handle.world), tier)
    if part == "":
        build_shadow_plane(handle, state.layers, tier)
    sun_dir = hd(235.0, 40.0)
    write_runtime(handle.user_scene, world_runtime(sun_dir, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(state, tier, 0.0)))
    return _time_frames(handle, sun_dir, state, tier)


def _time_frames(handle, sun_dir, state, tier) -> list[float]:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1920, 1080, 100
    sc.eevee.taa_render_samples = 1  # a viewport redraw accumulates about one sample per frame
    sc.render.filepath = "//bench_discard.png"
    times = []
    for n in range(FRAMES + 3):
        t0 = time.perf_counter()
        if handle is not None:
            move_clouds(handle, state, tier, 5.0 * n, sun_dir)
        redraw()
        if n >= 3:  # the first frames compile shaders
            times.append((time.perf_counter() - t0) * 1000.0)
    return times


def table_build_times() -> None:
    """Time the sky table build inside Blender, per tier: ``build_table`` cold (first call for that atmosphere, so the
    model's per-atmosphere caches are filled too), then ``table_image`` (a warm build plus the copy into the image).
    Printed in seconds; a structure change (haze, altitude, quality) waits for this."""
    from skyscape.sky import skytable
    from skyscape.sky.table_image import table_image

    state = build_sky_state(0.5, 5)
    for tier in ("draft", "standard"):
        params = atmosphere_params(state, tier, 0.0)
        t0 = time.perf_counter()
        skytable.build_table(params)
        t1 = time.perf_counter()
        image = table_image(params)
        t2 = time.perf_counter()
        bpy.data.images.remove(image)
        print(f"TABLE {tier:8s} build_table cold {t1 - t0:6.2f} s  table_image warm {t2 - t1:6.2f} s  threads {skytable._workers()}")


def main() -> None:
    print("GPU:", gpu_name(), "| Blender", bpy.app.version_string, "| frames", FRAMES)
    table_build_times()
    if not bpy.app.background:
        win = bpy.context.window_manager.windows[0]
        area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
        region = next(r for r in area.regions if r.type == "WINDOW")
        print("Viewport:", region.width, "x", region.height, "px")
    if TIERS == ["breakdown"]:
        bpy.context.scene.render.engine = "BLENDER_EEVEE"
        breakdown()
        return
    for tier in TIERS:
        ms = run(tier)
        med = statistics.median(ms)
        print(f"TIER {tier:9s} median {med:8.1f} ms ({1000.0 / med:5.1f} fps)  p95 {percentile(ms, 95):8.1f} ms")
        # remove the sky between tiers so each starts clean
        from skyscape.sky.scene_setup import remove_sky

        if tier != "none" and not tier.startswith("timelapse-"):
            remove_sky(bpy.context)


if bpy.app.background:
    main()
else:

    def _gui_run():
        try:
            main()
        finally:
            bpy.ops.wm.quit_blender()

    bpy.app.timers.register(_gui_run, first_interval=3.0)
