import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import bpy
import numpy as np
import spike_sky as S

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scratch", "spike_out")  # git-ignored
os.makedirs(OUT, exist_ok=True)
t0 = time.perf_counter()
img = S.bake_table()
print(f"LOOK bake {time.perf_counter() - t0:.1f}s, {img.size[0]}x{img.size[1]}")
img.filepath_raw = os.path.join(OUT, "table.exr")
img.file_format = "OPEN_EXR"
img.save()

tw = bpy.data.worlds.new("SkySpike Table World")
S.build_table_world(tw, img)
nw, sky = S._nishita_world("MULTIPLE_SCATTERING", 0.0, 1.0)
sc = S._pano_scene(tw)
AZ = 37.0
for el in (-4.4, 0.8, 3.3, 9.7, 20.7, 47.1, 80.0):
    d = S.sun_dir(AZ, el)
    S.set_sun(sc, d)
    sc.world = tw
    a = S.render_pano(sc)
    sky.sun_elevation = math.radians(el)
    sky.texture_mapping.rotation[2] = math.atan2(d[0], d[1])
    sc.world = nw
    b = S.render_pano(sc)
    la, lb = a.sum(axis=2), b.sum(axis=2)
    up = slice(S.PANO_H // 2, None)
    rel = np.abs(la - lb)[up] / np.maximum(lb[up], 1e-4)
    band = slice(S.PANO_H // 2 - 6, S.PANO_H // 2 + 6)
    rel_band = np.abs(la - lb)[band] / np.maximum(lb[band], 1e-4)
    col = np.abs(a - b)[up].mean() / max(b[up].mean(), 1e-6)
    print(f"LOOK el {el:5.1f}: upper mean rel {rel.mean()*100:5.2f}% p99 {np.percentile(rel, 99)*100:5.2f}% max {rel.max()*100:6.1f}% | horizon band mean {rel_band.mean()*100:5.2f}% | colour {col*100:5.2f}% | lum {lb[up].mean():.3f}")
    if el in (0.8, 20.7):
        for tag, arr in (("table", a), ("nishita", b)):
            im = bpy.data.images.new(f"{tag}{el}", S.PANO_W, S.PANO_H, float_buffer=True)
            px = np.ones((S.PANO_H, S.PANO_W, 4), np.float32)
            px[..., :3] = arr
            im.pixels.foreach_set(px.ravel())
            im.filepath_raw = os.path.join(OUT, f"pano_{tag}_{el}.exr")
            im.file_format = "OPEN_EXR"
            im.save()
