"""Spike (GUI): viewport cost per sun step, Nishita node edits vs table + attribute (+ optional world tag), test scene.

Historical: kept as the record of the own-sky-table spike. Its Nishita baseline imports ``update_world_time`` and
``update_clouds_time``, which the own-sky-table work removed, so that variant no longer runs on ``main``; the measurements
it produced are in ``own-sky-table.md`` (``Docs/Ideas``, later ``Docs/Done``). Current numbers come from ``scripts/benchmark_viewport.py``.
"""
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "..", "scratch", "spike_out")  # git-ignored; look_check.py bakes table.exr here
sys.path.insert(0, HERE)
import bpy
import numpy as np
import spike_sky as S

args = sys.argv[sys.argv.index("--") + 1:]
VARIANT = args[0]
N = 14

def view():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    return win, area, next(r for r in area.regions if r.type == "WINDOW")

def redraw():
    win, area, region = view()
    area.spaces[0].shading.type = "RENDERED"
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)

def centre_mean():
    win, area, region = view()
    path = os.path.join(OUT_DIR, f"shot_{VARIANT}.png")
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.screen.screenshot_area(filepath=path)
    im = bpy.data.images.load(path)
    w, h = im.size
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    a = px.reshape(h, w, 4)[int(h*0.35):int(h*0.65), int(w*0.35):int(w*0.65), :3]
    return round(float(a.mean()), 4)

def main():
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    for o in sc.objects:
        if o.type == "LIGHT":
            o.hide_viewport = True  # world light only: makes the probe behaviour visible
    w = bpy.data.worlds.new("SkySpike World")
    sc.world = w
    if VARIANT.startswith("clouds"):  # SkyScape's real world with clouds; "clouds-table*" swaps its Nishita node for the table
        sys.path.insert(0, "C:/ClaudeProjects/BlenderSkyScape")
        from skyscape.constants import OWNED_PROP
        from skyscape.sky.cloud_nodes import build_clouds, update_clouds_time
        from skyscape.sky.cloudmodel import build_sky_state
        from skyscape.sky.world_nodes import build_world, update_world_time
        w[OWNED_PROP] = True
        state = build_sky_state(0.5, 5)
        build_world(w, state, "standard")
        build_clouds(w, state.layers, "standard")
        I3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        update_world_time(w, S.sun_dir(150.0, 40.0), (0.0, 0.0, -1.0), I3, {})
        update_clouds_time(w, 0.0, S.sun_dir(150.0, 40.0))
        t = w.node_tree
        atm = t.nodes["SkyScape Atmosphere"]
        if "table" in VARIANT:
            img = bpy.data.images.load(os.path.join(OUT_DIR, "table.exr"))
            img.colorspace_settings.name = "Non-Color"
            colour = S.build_table_sampler(t, img)
            for link in [lk for lk in t.links if lk.from_node == atm]:
                to = link.to_socket
                t.links.remove(link)
                t.links.new(colour, to)
            t.nodes.remove(atm)
            def place(d):
                S.set_sun(sc, d)
                if "scenetag" in VARIANT:
                    sc.update_tag()
                elif "tag" in VARIANT:
                    w.update_tag()
        else:
            def place(d):
                atm.sun_elevation = math.asin(d[2])
                atm.texture_mapping.rotation[2] = math.atan2(d[0], d[1])
    elif VARIANT.startswith("nishita"):
        w.use_nodes = True
        sky = w.node_tree.nodes.new("ShaderNodeTexSky")
        sky.sky_type = "MULTIPLE_SCATTERING"
        sky.sun_disc = False
        w.node_tree.links.new(sky.outputs[0], w.node_tree.nodes["Background"].inputs[0])
        def place(d):
            sky.sun_elevation = math.asin(d[2])
            sky.texture_mapping.rotation[2] = math.atan2(d[0], d[1])
    else:
        img = bpy.data.images.load(os.path.join(OUT_DIR, "table.exr"))
        img.colorspace_settings.name = "Non-Color"
        S.build_table_world(w, img)
        def place(d):
            S.set_sun(sc, d)
            if "tag" in VARIANT:
                w.update_tag()
    for res in ("128", "512", "1024"):
        if f"p{res}" in VARIANT:
            w.probe_resolution = res
    print("PROBERES", w.probe_resolution, flush=True)
    place(S.sun_dir(150.0, 40.0))
    for _ in range(4):
        redraw()
    ts = []
    for n in range(N):
        place(S.sun_dir(150.0 + 0.5 * n, 40.0 - 0.5 * n))
        t0 = time.perf_counter()
        redraw()
        ts.append(round(1000 * (time.perf_counter() - t0)))
        if ts[-1] > 20000:
            break
    print(f"COST {VARIANT:16s} med={sorted(ts[2:])[len(ts[2:]) // 2]} {ts}", flush=True)
    # lighting probe: jump from a high sun to deep twilight and see whether the lit cube follows
    place(S.sun_dir(150.0, 60.0))
    for _ in range(8):
        redraw()
    hi = centre_mean()
    place(S.sun_dir(150.0, -4.0))
    for _ in range(8):
        redraw()
    lo = centre_mean()
    print(f"PROBE {VARIANT:16s} centre brightness sun 60 deg {hi} -> sun -4 deg {lo}", flush=True)

def _gui():
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
    finally:
        bpy.ops.wm.quit_blender()

bpy.app.timers.register(_gui, first_interval=3.0)
