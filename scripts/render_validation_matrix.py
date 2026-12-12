"""Dev-only: the Task 21 render matrix for the owner's sign-off, through the add-on's real path (operators and settings).
Run on a COPY of a scene (hides its objects, never saves):
  blender --background --factory-startup <copy.blend> --python scripts/render_validation_matrix.py
Output: Docs/renders/task21/*.png contact sheets (day timelapse, night timelapse, five conditions, golden and blue hour).
Each frame is Cycles CPU 384x216, 32 samples, denoised, camera facing south (azimuth 180) at 25 degrees up, 16 mm. Exposures differ per set (stated on the sheet names):
the add-on emits physical light and does no exposure, so night frames are brightened by view exposure only.
"""

import os
import sys
import types
from datetime import timedelta

sys.path.insert(0, ".")
import bpy
import numpy as np
from mathutils import Vector

import skyscape
from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.sky import driver
from skyscape.sky.scene_setup import find_owned

OUT = os.path.abspath("Docs/renders/task21")
os.makedirs(OUT, exist_ok=True)
W, H = 384, 216

skyscape.register()
sc = bpy.context.scene
for o in sc.objects:
    o.hide_render = True
cam = sc.camera
cam.location = (0.0, 0.0, 1.6)
cam.rotation_mode = "QUATERNION"
cam.rotation_quaternion = Vector(hd(180.0, 25.0)).to_track_quat("-Z", "Y")
cam.data.lens = 16.0
cam.data.clip_end = 1e5
sc.render.engine = "CYCLES"
sc.cycles.samples = 32
sc.cycles.device = "CPU"
sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, H, 100
sc.view_settings.view_transform = "AgX"
bpy.ops.skyscape.create_sky()
ctx = types.SimpleNamespace(scene=sc, window=None)
handle = find_owned(ctx)
s = sc.skyscape


def render(path: str) -> np.ndarray:
    sc.render.filepath = os.path.join(OUT, "_f.png")
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(sc.render.filepath)
    px = np.array(img.pixels[:], dtype=np.float32).reshape(img.size[1], img.size[0], 4)
    bpy.data.images.remove(img)
    return px


def at(local, condition=None):
    if condition is not None:
        s.condition = condition
    driver.set_local_time(s, local)
    driver.update_sky_time(handle, s)


def sheet(name: str, frames: list[np.ndarray], cols: int) -> None:
    rows = -(-len(frames) // cols)
    canvas = np.zeros((rows * H, cols * W, 4), dtype=np.float32)
    canvas[..., 3] = 1.0
    for i, f in enumerate(frames):
        r, c = divmod(i, cols)
        canvas[(rows - 1 - r) * H : (rows - r) * H, c * W : (c + 1) * W] = f  # image rows run bottom to top
    img = bpy.data.images.new(name, cols * W, rows * H, alpha=True)
    img.pixels = canvas.ravel().tolist()
    img.filepath_raw = os.path.join(OUT, name + ".png")
    img.file_format = "PNG"
    img.save()
    print("SHEET", name, len(frames))


# Seattle, summer solstice, scattered cloud.
s.year, s.month, s.day = 2026, 6, 21
s.condition = 0.35
s.seed = 7
driver.update_sky_time(handle, s)
ev = driver.solar_events_for(s)

sc.view_settings.exposure = -1.0
frames = []
span = ev.sunset - ev.sunrise
for i in range(24):
    at(ev.sunrise + span * (i / 23.0))
    frames.append(render(""))
sheet("day_timelapse_exposure-1", frames, 6)

# Golden and blue hour, morning and evening.
sc.view_settings.exposure = 0.0
pairs = [ev.golden_hour_morning_start, ev.blue_hour_morning_start, ev.golden_hour_evening_start, ev.blue_hour_evening_end]
frames = []
for t in pairs:
    at(t - timedelta(minutes=0))
    frames.append(render(""))
sheet("golden_and_blue_hour_exposure0", frames, 4)

# The five Sky Conditions at local noon.
sc.view_settings.exposure = -1.0
frames = []
for cond in (0.0, 0.25, 0.5, 0.75, 1.0):
    at(ev.solar_noon, cond)
    frames.append(render(""))
sheet("conditions_0_25_50_75_100_exposure-1", frames, 5)

# A moonlit night: the night after the next full moon from this date (Seattle), civil dusk to civil dawn.
s.condition = 0.2
full = driver.event_time(s, "full_moon")
s.year, s.month, s.day = full.year, full.month, full.day
driver.update_sky_time(handle, s)
ev2 = driver.solar_events_for(s)
sc.view_settings.exposure = 5.0
night_start = ev2.civil_dusk
night_end = ev2.civil_dawn + timedelta(days=1) if ev2.civil_dawn < night_start else ev2.civil_dawn
frames = []
for i in range(24):
    at(night_start + (night_end - night_start) * (i / 23.0))
    frames.append(render(""))
sheet("night_timelapse_exposure+5", frames, 6)
print("FULLMOON", full.isoformat())
print("DONE")
