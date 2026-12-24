"""Dev-only: render the Sky Condition sweep (0, 0.25, 0.5, 0.75, 1.0) into scratch/renders/clouds_<quality>_<c>.png.

Run: blender --background --factory-startup --python scripts/render_cloud_sweep.py -- draft standard
"""

import math
import os
import sys

sys.path.insert(0, ".")
import bpy
from mathutils import Vector

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.constants import OWNED_PROP
from skyscape.sky.cloud_nodes import build_clouds, clouds_runtime, layers_runtime
from skyscape.sky.cloudmodel import build_sky_state, effective_cloud_cover
from skyscape.sky.runtime import write_runtime
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime

qualities = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else ["draft", "standard"]
SUN_EL = float(os.environ.get("SKY_SUN_EL", "45"))
SUN = hd(200.0, SUN_EL)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
sc = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
sc.render.engine = "CYCLES"
sc.cycles.samples = 32
sc.cycles.device = "CPU"
sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = 960, 540
sc.view_settings.view_transform = "AgX"
cd = bpy.data.cameras.new("c")
cd.angle = math.radians(80)
cam = bpy.data.objects.new("c", cd)
sc.collection.objects.link(cam)
sc.camera = cam
cam.rotation_mode = "QUATERNION"
cam.rotation_quaternion = Vector(hd(20.0, 28.0)).to_track_quat("-Z", "Y")  # away from the sun, up 28 degrees
for quality in qualities:
    for cond in (0.0, 0.25, 0.5, 0.75, 1.0):
        world = bpy.data.worlds.new("SkyScape World")
        world[OWNED_PROP] = True
        sc.world = world
        state = build_sky_state(cond, 5)
        build_world(world, state, quality)
        write_runtime(sc, world_runtime(SUN, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(state, quality, 0.0)))
        build_clouds(sky_tree(world), quality)
        write_runtime(sc, layers_runtime(state.layers, quality, 1800.0, SUN) | clouds_runtime(1800.0, SUN, atmosphere_params(state, quality, 0.0), effective_cloud_cover(state)))
        sc.render.filepath = os.path.abspath(f"scratch/renders/clouds_{quality}_{cond:.2f}.png")
        print("FRAME", quality, cond, [layer.kind for layer in state.layers])
        bpy.ops.render.render(write_still=True)
        bpy.data.worlds.remove(world)
