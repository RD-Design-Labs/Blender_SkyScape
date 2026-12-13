"""Spike (background): does an EEVEE animation render follow an attribute-only sun change, lighting included?"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "..", "scratch", "spike_out")  # git-ignored; look_check.py bakes table.exr here
sys.path.insert(0, HERE)
import bpy
import numpy as np
import spike_sky as S

TAG = sys.argv[sys.argv.index("--") + 1]
sc = bpy.context.scene
for o in list(sc.objects):
    if o.type == "LIGHT":
        bpy.data.objects.remove(o)
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 8
sc.render.resolution_x, sc.render.resolution_y = 320, 180
sc.render.image_settings.color_mode = "RGB"
sc.view_settings.view_transform = "Standard"
sc.view_settings.exposure = -2.0
w = bpy.data.worlds.new("SkySpike")
sc.world = w
img = bpy.data.images.load(os.path.join(OUT_DIR, "table.exr"))
img.colorspace_settings.name = "Non-Color"
if TAG == "rna":
    class SkySpikeProps(bpy.types.PropertyGroup):
        sun: bpy.props.FloatVectorProperty(size=3, default=(0.0, 0.0, 1.0))
    bpy.utils.register_class(SkySpikeProps)
    bpy.types.Scene.skyspike = bpy.props.PointerProperty(type=SkySpikeProps)
    S.ATTR = "skyspike.sun"
    S.set_sun = lambda scene, d: setattr(scene.skyspike, "sun", tuple(d))
S.build_table_world(w, img)
cam = sc.camera
cam.location = (0.0, -6.0, 0.0)
cam.rotation_euler = (math.radians(90), 0, 0)  # cube fills the centre, sky only at the edges
ELS = {1: 60.0, 2: -4.0, 3: 60.0}

def handler(scene, _d=None):
    S.set_sun(scene, S.sun_dir(150.0, ELS.get(scene.frame_current, 60.0)))
    if TAG == "tag":
        scene.world.update_tag()
    if TAG == "scenetag":
        scene.update_tag()

bpy.app.handlers.frame_change_pre.append(handler)
OUT = os.path.join(OUT_DIR, f"anim_{TAG}_")
sc.frame_start, sc.frame_end = 1, 3
sc.render.filepath = OUT
bpy.ops.render.render(animation=True)
bpy.app.handlers.frame_change_pre.remove(handler)

def centre(path):
    im = bpy.data.images.load(path)
    w_, h_ = im.size
    px = np.empty(w_ * h_ * 4, np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    return round(float(px.reshape(h_, w_, 4)[int(h_*.4):int(h_*.6), int(w_*.4):int(w_*.6), :3].mean()), 4)

# reference: a fresh still render at each elevation
refs = {}
for el in (60.0, -4.0):
    S.set_sun(sc, S.sun_dir(150.0, el))
    w.update_tag()
    sc.update_tag()
    sc.render.filepath = os.path.join(OUT_DIR, f"still_{el}.png")
    bpy.ops.render.render(write_still=True)
    refs[el] = centre(sc.render.filepath)
frames = [centre(f"{OUT}{f:04d}.png") for f in (1, 2, 3)]
print(f"RENDER {TAG}: animation cube centre f1(60) {frames[0]} f2(-4) {frames[1]} f3(60) {frames[2]} | stills 60: {refs[60.0]} -4: {refs[-4.0]}")
