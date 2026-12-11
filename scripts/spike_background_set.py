"""THROWAWAY SPIKE (plan Task 1): do Background Set lights and shadows work?

Run headless, so the owner's live Blender session is never touched:

    blender --factory-startup --background --python scripts/spike_background_set.py

Scene A (the "user's" scene) has a ground plane, a cube, a camera and a BLUE world.
Scene B (the "Sky scene") has a Sun, a camera-invisible half-transparent plane at 10 m,
and a RED world. A.background_set = B. We render A in EEVEE and Cycles and measure
patches of the ground in linear EXR output.

Criteria, per engine (plan Task 1, step 3):
  a  the Sun in B lights objects in A (vs. a control render with no background set)
  b  a cube in A is shadowed by that Sun: shadow patch < 0.5 x lit patch
  c  the transparent plane in B casts a PARTIAL shadow: 0.15 < ratio < 0.85
  d  the world used is A's: the shadow patch is blue-dominant, not red
  e  the plane in B is invisible to the camera (ground under it matches a lit patch)

Results are written to scratch/ (git-ignored). Not product code; kept only for the record.
"""

import json
import math
import os

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "scratch")
RES = 144  # pixels
ORTHO = 24.0  # metres across the frame -> 6 px per metre
PX_PER_M = RES / ORTHO
SUN_TILT_DEG = 30.0


def _world(name: str, rgb: tuple[float, float, float]) -> bpy.types.World:
    world = bpy.data.worlds.new(name)
    if getattr(world, "node_tree", None) is None:
        world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (*rgb, 1.0)
    bg.inputs["Strength"].default_value = 1.0
    return world


def _material(name: str, alpha: float = 1.0) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.8, 0.8, 0.8, 1.0)
    bsdf.inputs["Roughness"].default_value = 1.0
    bsdf.inputs["Alpha"].default_value = alpha
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _mesh_object(name, verts, faces, location, material):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    obj.data.materials.append(material)
    return obj


def _box(half: float, height: float):
    h = half
    verts = [(-h, -h, 0), (h, -h, 0), (h, h, 0), (-h, h, 0), (-h, -h, height), (h, -h, height), (h, h, height), (-h, h, height)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return verts, faces


def build() -> tuple[bpy.types.Scene, bpy.types.Scene]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene_a = bpy.data.scenes.new("SpikeA")
    scene_b = bpy.data.scenes.new("SpikeB")
    for sc in (scene_a, scene_b):
        sc.render.resolution_x = sc.render.resolution_y = RES
        sc.render.resolution_percentage = 100
        sc.render.image_settings.file_format = "OPEN_EXR"
        sc.render.image_settings.color_depth = "32"
        sc.view_settings.view_transform = "Standard"
    scene_a.world = _world("SpikeWorldA_blue", (0.0, 0.0, 1.0))
    scene_b.world = _world("SpikeWorldB_red", (1.0, 0.0, 0.0))

    # Scene A: 30 m ground, a 2 m cube at (3, 0), top-down orthographic camera.
    white = _material("SpikeWhite")
    ground = _mesh_object("SpikeGround", [(-15, -15, 0), (15, -15, 0), (15, 15, 0), (-15, 15, 0)], [(0, 1, 2, 3)], (0, 0, 0), white)
    cv, cf = _box(1.0, 2.0)
    cube = _mesh_object("SpikeCube", cv, cf, (3.0, 0.0, 0.0), white)
    cam_data = bpy.data.cameras.new("SpikeCam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = ORTHO
    cam_data.clip_end = 200.0
    cam = bpy.data.objects.new("SpikeCam", cam_data)
    cam.location = (0.0, 0.0, 60.0)
    for obj in (ground, cube, cam):
        scene_a.collection.objects.link(obj)
    scene_a.camera = cam

    # Scene B: the sun, and a half-transparent shadow-casting plane the camera must not see.
    sun_data = bpy.data.lights.new("SpikeSun", "SUN")
    sun_data.energy = 3.0
    sun = bpy.data.objects.new("SpikeSun", sun_data)
    sun.rotation_euler = (0.0, math.radians(SUN_TILT_DEG), 0.0)
    pv = [(-1.5, -1.5, 0), (1.5, -1.5, 0), (1.5, 1.5, 0), (-1.5, 1.5, 0)]
    plane = _mesh_object("SpikePlane", pv, [(0, 1, 2, 3)], (-4.0, 0.0, 10.0), _material("SpikeHalf", alpha=0.5))
    plane.visible_camera = False
    scene_b.collection.objects.link(sun)
    scene_b.collection.objects.link(plane)
    return scene_a, scene_b


def _patch(pixels, width, x_m, y_m, half_px=3):
    cx, cy = round((x_m + ORTHO / 2) * PX_PER_M), round((y_m + ORTHO / 2) * PX_PER_M)
    acc = [0.0, 0.0, 0.0]
    n = 0
    for py in range(cy - half_px, cy + half_px + 1):
        for px in range(cx - half_px, cx + half_px + 1):
            i = (py * width + px) * 4
            acc[0] += pixels[i]
            acc[1] += pixels[i + 1]
            acc[2] += pixels[i + 2]
            n += 1
    return tuple(c / n for c in acc)


def _lum(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def render(scene: bpy.types.Scene, engine: str, tag: str) -> dict:
    scene.render.engine = engine
    if engine == "CYCLES":
        scene.cycles.device = "CPU"
        scene.cycles.samples = 64
        scene.cycles.use_denoising = False
    else:
        scene.eevee.taa_render_samples = 64
    exr = os.path.join(OUT, f"spike_{tag}.exr")
    scene.render.filepath = exr
    bpy.ops.render.render(write_still=True, scene=scene.name)
    img = bpy.data.images.load(exr, check_existing=False)
    pixels = list(img.pixels)
    width = img.size[0]
    bpy.data.images.remove(img)
    # Positions in metres, from the geometry in build(): sun direction is (-sin30, 0, -cos30), so a point
    # at height h shadows at x - h*tan30. Cube top (z=2, x 2..4) shadows x 0.85..2.85; base covers x>=2.
    return {
        "lit": _patch(pixels, width, 6.0, 5.0),
        "cube_shadow": _patch(pixels, width, 1.4, 0.0),
        "plane_shadow": _patch(pixels, width, -4.0 - 10.0 * math.tan(math.radians(SUN_TILT_DEG)), 0.0),
        "under_plane": _patch(pixels, width, -4.0, 0.0),
    }


def judge(lit_run: dict, control: dict) -> dict:
    lit = _lum(lit_run["lit"])
    cube_ratio = _lum(lit_run["cube_shadow"]) / lit
    plane_ratio = _lum(lit_run["plane_shadow"]) / lit
    under_ratio = _lum(lit_run["under_plane"]) / lit
    sh = lit_run["cube_shadow"]
    return {
        "a_sun_from_B_lights_A": lit > 5.0 * _lum(control["lit"]),
        "b_cube_shadowed": cube_ratio < 0.5,
        "c_plane_partial_shadow": 0.15 < plane_ratio < 0.85,
        "d_world_is_A": sh[2] > 2.0 * sh[0],
        "e_plane_invisible": 0.9 < under_ratio < 1.1,
        "numbers": {"cube_ratio": cube_ratio, "plane_ratio": plane_ratio, "under_ratio": under_ratio, "lit_lum": lit},
    }


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    engines = {i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    eevee = next(e for e in sorted(engines) if "EEVEE" in e)
    results = {"blender": bpy.app.version_string, "engines": {}}
    for label, engine in (("eevee", eevee), ("cycles", "CYCLES")):
        scene_a, scene_b = build()
        scene_b.render.engine = engine
        try:
            scene_a.background_set = scene_b
            lit_run = render(scene_a, engine, f"{label}_bgset")
            scene_a.background_set = None
            control = render(scene_a, engine, f"{label}_control")
            results["engines"][label] = {"engine_id": engine, "verdict": judge(lit_run, control), "raw": lit_run, "control": control}
        except Exception as exc:  # the spike must report, never hide, a failure
            results["engines"][label] = {"engine_id": engine, "error": repr(exc)}
    path = os.path.join(OUT, "spike_background_set.json")
    with open(path, "w") as fh:
        json.dump(results, fh, indent=2)
    print("SPIKE_RESULT " + json.dumps(results))


main()
