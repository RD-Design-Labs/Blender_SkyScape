"""Dev-only: render day / golden / blue / night frames of the SkyScape world shader into scratch/renders (Cycles). Run: blender --background --factory-startup --python scripts/render_world_frames.py [-- frame names]"""
import math
import os
import sys
from datetime import UTC, datetime, timedelta, timezone

sys.path.insert(0, ".")
import bpy
from mathutils import Vector

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.astro.moon import moon_position
from skyscape.astro.planets import planet_positions
from skyscape.astro.stars import sky_rotation_matrix
from skyscape.astro.sun import sun_position
from skyscape.astro.timeutil import julian_day
from skyscape.constants import OWNED_PROP
from skyscape.sky.cloudmodel import build_sky_state
from skyscape.sky.runtime import write_runtime
from skyscape.sky.world_nodes import atmosphere_params, build_world, world_runtime

LAT, LON = 47.6062, -122.3321
PDT = timezone(timedelta(hours=-7))
FRAMES = {  # name: (local time, view azimuth, view elevation, fov_deg or None=aim at moon)
    "day":    (datetime(2026, 6, 21, 12, 0, tzinfo=PDT), 200, 25, 75),
    "golden": (datetime(2026, 6, 21, 20, 40, tzinfo=PDT), 305, 12, 75),
    "blue":   (datetime(2026, 6, 21, 21, 55, tzinfo=PDT), 330, 12, 75),
    "night_milkyway": (datetime(2026, 8, 16, 0, 30, tzinfo=PDT), 170, 40, 90),
    "night_moon": (datetime(2026, 8, 28, 22, 30, tzinfo=PDT), None, None, 60),
    "moon_full_zoom": (datetime(2026, 8, 28, 22, 30, tzinfo=PDT), None, None, 2.5),
    "moon_crescent_zoom": (datetime(2026, 8, 18, 20, 15, tzinfo=PDT), None, None, 2.5),
}
only = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else list(FRAMES)
sc = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
sc.render.engine = "CYCLES"
sc.cycles.samples = 48
sc.cycles.device = "CPU"
sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = 960, 540
sc.view_settings.view_transform = "AgX"
world = bpy.data.worlds.new("SkyScape World")
world[OWNED_PROP] = True
sc.world = world
WORLD_STATE = build_sky_state(0.1, 3)
build_world(world, WORLD_STATE, "standard")
cd = bpy.data.cameras.new("c")
cam = bpy.data.objects.new("c", cd)
sc.collection.objects.link(cam)
sc.camera = cam
cam.rotation_mode = "QUATERNION"
for name in only:
    when, az, el, fov = FRAMES[name]
    jd = julian_day(when.astimezone(UTC))
    sun = sun_position(jd, LAT, LON)
    moon = moon_position(jd, LAT, LON)
    pl = {k: (hd(v.azimuth_deg, v.elevation_deg), v.magnitude) for k, v in planet_positions(jd, LAT, LON).items() if v.elevation_deg > -2}
    mdir = hd(moon.azimuth_deg, moon.elevation_deg)
    write_runtime(sc, world_runtime(hd(sun.azimuth_deg, sun.elevation_deg), mdir, sky_rotation_matrix(jd, LAT, LON), pl, atmosphere_params(WORLD_STATE, "standard", 0.0)))
    look = mdir if az is None else hd(az, el)
    cd.angle = math.radians(fov)
    cam.rotation_quaternion = Vector(look).to_track_quat("-Z", "Y")
    sc.render.filepath = os.path.abspath(f"scratch/renders/{name}.png")
    print("FRAME", name, "sun el", round(sun.elevation_deg, 1), "moon", round(moon.azimuth_deg), round(moon.elevation_deg), "illum", round(moon.illuminated_fraction, 2))
    bpy.ops.render.render(write_still=True)
