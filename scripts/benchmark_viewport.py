"""Dev-only: EEVEE frame time at 1920x1080 for each quality tier, with clouds, shadow plane and night sky built.
Run on a COPY of a test scene (it edits the scene, never saves):
  blender --factory-startup <copy.blend> --python scripts/benchmark_viewport.py -- [frames] [draft,standard,high]
Without --background it times real Rendered-viewport redraws of the first 3D view (the number that matters) and
quits Blender when done. With --background it times a 1-sample EEVEE render instead, which includes a large fixed
per-render cost on small GPUs (measured 1.6 s with no sky at all), so treat it as a regression check only.
Each frame advances the cloud clock, then redraws. Prints GPU name, median and 95th-percentile ms per frame and fps.
"""

import statistics
import sys
import time

sys.path.insert(0, ".")
import bpy
import gpu

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.sky.cloud_nodes import build_clouds, update_clouds_time
from skyscape.sky.cloudmodel import build_sky_state
from skyscape.sky.scene_setup import create_sky
from skyscape.sky.shadow_plane import build_shadow_plane, update_shadow_plane
from skyscape.sky.world_nodes import build_world, update_world_time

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


def run(tier: str) -> list[float]:
    """``tier`` is draft, standard, high (optionally ``-world`` or ``-clouds`` for a partial sky), or ``none``
    (no SkyScape sky: the scene's own cost, for comparison)."""
    if tier == "none":
        return _time_frames(None, None)
    tier, _, part = tier.partition("-")  # "draft-world" builds only the world, "draft-clouds" world + clouds
    handle = create_sky(bpy.context, "current_scene")
    state = build_sky_state(0.5, 5)
    build_world(handle.world, state, tier)
    if part != "world":
        build_clouds(handle.world, state.layers, tier)
    if part == "":
        build_shadow_plane(handle, state.layers, tier)
    sun_dir = hd(235.0, 40.0)
    update_world_time(handle.world, sun_dir, (0.0, 0.0, -1.0), IDENTITY, {})
    return _time_frames(handle, sun_dir)


def _has_clouds(handle) -> bool:
    return any(node.name.endswith("Cloud Sun Direction") for node in handle.world.node_tree.nodes)


def _time_frames(handle, sun_dir) -> list[float]:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1920, 1080, 100
    sc.eevee.taa_render_samples = 1  # a viewport redraw accumulates about one sample per frame
    sc.render.filepath = "//bench_discard.png"
    times = []
    for n in range(FRAMES + 3):
        t0 = time.perf_counter()
        if handle is not None:
            if _has_clouds(handle):
                update_clouds_time(handle.world, 5.0 * n, sun_dir)
            update_shadow_plane(handle, 5.0 * n, sun_dir)
        redraw()
        if n >= 3:  # the first frames compile shaders
            times.append((time.perf_counter() - t0) * 1000.0)
    return times


def main() -> None:
    print("GPU:", gpu_name(), "| Blender", bpy.app.version_string, "| frames", FRAMES)
    for tier in TIERS:
        ms = run(tier)
        med = statistics.median(ms)
        print(f"TIER {tier:9s} median {med:8.1f} ms ({1000.0 / med:5.1f} fps)  p95 {percentile(ms, 95):8.1f} ms")
        # remove the sky between tiers so each starts clean
        from skyscape.sky.scene_setup import remove_sky

        if tier != "none":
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
