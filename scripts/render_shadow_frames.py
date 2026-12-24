"""Dev-only: render moving cloud shadows on a tree scene. Run:
blender --background --factory-startup <copy of the tree .blend> --python scripts/render_shadow_frames.py
Output: scratch/renders/shadows_<n>.png. Works on the copy only (hides its own Sun for the render, never saves).
"""

import os
import sys

sys.path.insert(0, ".")
import bpy
from mathutils import Vector

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.sky.cloud_nodes import build_clouds, clouds_runtime, layers_runtime
from skyscape.sky.cloudmodel import CloudLayer, build_sky_state
from skyscape.sky.lighting import sun_light
from skyscape.sky.runtime import write_runtime
from skyscape.sky.scene_setup import create_sky
from skyscape.sky.shadow_plane import build_shadow_plane, update_shadow_plane
from skyscape.sky.sun_light import SunOverrides, apply_sun_light
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
sc = bpy.context.scene
for o in sc.objects:
    if o.type == "LIGHT":
        o.hide_render = True  # the copy's own lamp
for name in ("Cube",):  # the test scene's stand-in block hides the trunk
    if name in sc.objects:
        sc.objects[name].hide_render = True
cam = sc.camera
cam.location = (3.2, -3.0, 1.6)
cam.rotation_mode = "QUATERNION"
cam.rotation_quaternion = (Vector((0.0, 0.0, 1.8)) - Vector(cam.location)).to_track_quat("-Z", "Y")
sc.render.engine = "CYCLES"
sc.cycles.samples = 48
sc.cycles.device = "CPU"
sc.cycles.use_denoising = True
sc.render.resolution_x = sc.render.resolution_y = 512
sc.view_settings.view_transform = "AgX"
sc.view_settings.exposure = float(os.environ.get("SKY_EXPOSURE", "-1.5"))
handle = create_sky(bpy.context, "current_scene")
state = build_sky_state(0.5, 5)
layers = (CloudLayer("cumulus", 1500.0, 600.0, 0.5, 15.0, 270.0, 3),)
build_world(handle.world, state, "standard")
build_clouds(sky_tree(handle.world), "standard")
build_shadow_plane(handle, layers, "standard")
sun_dir = hd(235.0, 52.0)
write_runtime(handle.user_scene, world_runtime(sun_dir, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(state, "standard", 0.0)))
apply_sun_light(handle.sun, sun_light(52.0, 0.0), sun_dir, SunOverrides())
for n in range(6):
    t = 15.0 * n
    write_runtime(handle.user_scene, layers_runtime(layers, "standard", t, sun_dir) | clouds_runtime(t, sun_dir, atmosphere_params(state, "standard", 0.0), 0.5))
    update_shadow_plane(handle, layers, "standard", t, sun_dir)
    sc.render.filepath = os.path.abspath(f"scratch/renders/shadows_{n}.png")
    bpy.ops.render.render(write_still=True)
    print("FRAME", n, t)
