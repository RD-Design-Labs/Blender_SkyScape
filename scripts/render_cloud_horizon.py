"""Dev-only: render the horizon under clouds, at night (exposed for the Milky Way) and by day, from several camera heights.

Run: blender --background --factory-startup --python scripts/render_cloud_horizon.py -- TAG [night day] [conditions=0.5,0.8,1.0] [heights=0,700] [engine=CYCLES]
Heights are metres above the scene's zero. Writes scratch/renders/horizon_<TAG>_<time>_<condition>_<height>.png.
"""

import math
import os
import sys

sys.path.insert(0, ".")
import inspect
from datetime import UTC, datetime

import bpy
from mathutils import Vector

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.astro.stars import sky_rotation_matrix
from skyscape.astro.sun import sun_position
from skyscape.astro.timeutil import julian_day
from skyscape.constants import OWNED_PROP
from skyscape.sky.cloud_nodes import build_clouds, clouds_runtime, layers_runtime
from skyscape.sky.cloudmodel import build_sky_state, effective_cloud_cover
from skyscape.sky.runtime import write_runtime
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime

LAT, LON = 47.6062, -122.3321
TIMES = {  # name: (UTC, view azimuth, exposure in stops)
    "night": (datetime(2026, 8, 16, 7, 30, tzinfo=UTC), 200.0, 5.0),
    "day": (datetime(2026, 6, 21, 17, 0, tzinfo=UTC), 20.0, -2.0),
    "golden": (datetime(2026, 6, 22, 3, 40, tzinfo=UTC), 305.0, 0.0),
}
args = sys.argv[sys.argv.index("--") + 1 :]
options = dict(a.split("=") for a in args if "=" in a)
tag, *names = [a for a in args if "=" not in a]
conditions = [float(v) for v in options.get("conditions", "0.5,0.8,1.0").split(",")]
heights = [float(v) for v in options.get("heights", "0").split(",")]
quality = options.get("quality", "standard")

sc = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
engines = [e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items]
sc.render.engine = options.get("engine", "CYCLES")
sc.cycles.samples = 32
sc.cycles.device = "CPU"
sc.cycles.use_denoising = False
sc.render.resolution_x, sc.render.resolution_y = 960, 540
sc.view_settings.view_transform = "AgX"
cd = bpy.data.cameras.new("c")
cd.angle = math.radians(float(options.get("fov", "60")))
cam = bpy.data.objects.new("c", cd)
sc.collection.objects.link(cam)
sc.camera = cam
cam.rotation_mode = "QUATERNION"
for name in names or ["night", "day"]:
    when, azimuth, exposure = TIMES[name]
    jd = julian_day(when)
    at = sun_position(jd, LAT, LON)
    sun = hd(at.azimuth_deg, at.elevation_deg)
    sc.view_settings.exposure = exposure
    cam.rotation_quaternion = Vector(hd(azimuth, float(options.get("pitch", "12")))).to_track_quat("-Z", "Y")
    for condition in conditions:
        world = bpy.data.worlds.new("SkyScape World")
        world[OWNED_PROP] = True
        sc.world = world
        state = build_sky_state(condition, 5)
        build_world(world, state, quality)
        build_clouds(sky_tree(world), quality)
        write_runtime(sc, world_runtime(sun, (0.0, 0.0, -1.0), sky_rotation_matrix(jd, LAT, LON), {}, atmosphere_params(state, quality, 0.0)))
        for height in heights:
            cam.location = (0.0, 0.0, height)
            extra = {"camera_height_m": height} if "camera_height_m" in inspect.signature(layers_runtime).parameters else {}
            write_runtime(sc, layers_runtime(state.layers, quality, 1800.0, sun, **extra) | clouds_runtime(1800.0, sun, atmosphere_params(state, quality, 0.0), effective_cloud_cover(state)))
            sc.render.filepath = os.path.abspath(f"scratch/renders/horizon_{tag}_{name}_{condition:.2f}_{height:.0f}.png")
            print("FRAME", name, condition, height, [(y.kind, round(y.base_altitude_m), round(y.coverage, 2)) for y in state.layers], round(state.visibility_km))
            bpy.ops.render.render(write_still=True)
        bpy.data.worlds.remove(world)
