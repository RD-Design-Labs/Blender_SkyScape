"""Dev-only: render the same sky at each quality tier (EEVEE, 960x540) for a side-by-side look. Run on a COPY of a scene:
blender --background --factory-startup <copy.blend> --python scripts/render_tier_compare.py
Output: Docs/renders/task20/tier_<quality>.png. Never saves the .blend.
"""

import os
import sys

sys.path.insert(0, ".")
import bpy
from mathutils import Vector

from skyscape.astro.coords import horizontal_to_direction as hd
from skyscape.sky.cloud_nodes import build_clouds, clouds_runtime, layers_runtime
from skyscape.sky.cloudmodel import build_sky_state, effective_cloud_cover
from skyscape.sky.runtime import write_runtime
from skyscape.sky.scene_setup import create_sky, remove_sky
from skyscape.sky.world_nodes import atmosphere_params, build_world, sky_tree, world_runtime

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
sc = bpy.context.scene
for o in sc.objects:
    o.hide_render = True
cam = sc.camera
cam.location = (0.0, 0.0, 1.6)
cam.rotation_mode = "QUATERNION"
cam.rotation_quaternion = Vector((0.6, 0.8, 0.5)).to_track_quat("-Z", "Y")
cam.data.lens = 18.0
sc.render.engine = "BLENDER_EEVEE"
sc.render.resolution_x, sc.render.resolution_y = 960, 540
sc.eevee.taa_render_samples = 16
sc.view_settings.view_transform = "AgX"
for tier in ("draft", "standard", "high"):
    handle = create_sky(bpy.context, "current_scene")
    state = build_sky_state(0.5, 5)
    build_world(handle.world, state, tier)
    build_clouds(sky_tree(handle.world), tier)
    sun = hd(235.0, 40.0)
    write_runtime(handle.user_scene, world_runtime(sun, (0.0, 0.0, -1.0), IDENTITY, {}, atmosphere_params(state, tier, 0.0)))
    write_runtime(handle.user_scene, layers_runtime(state.layers, tier, 0.0, sun) | clouds_runtime(0.0, sun, atmosphere_params(state, tier, 0.0), effective_cloud_cover(state)))
    sc.render.filepath = os.path.abspath(f"Docs/renders/task20/tier_{tier}.png")
    bpy.ops.render.render(write_still=True)
    remove_sky(bpy.context)
    print("RENDERED", tier)
