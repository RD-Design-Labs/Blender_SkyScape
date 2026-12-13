"""Spike: a sky table baked from Blender's own Nishita node, read by a world whose sun direction is a View Layer attribute.

Table: TILES_X x TILES_Y tiles, one per sun elevation (EL_MIN..EL_MAX degrees, uniform). Inside a tile, u = azimuth from the
sun (0..pi, the sky is mirror-symmetric about the sun's vertical plane) and v = view elevation, sqrt-mapped so the horizon gets
the rows (v = 0.5 + 0.5 * sign(e) * sqrt(|e| / 90 deg)). The sun direction comes from scene["skyspike_sun"] (world axes, unit).
No sun disc yet (the spike measures cost and lighting behaviour).
"""

import math
import os
import tempfile

import bpy
import numpy as np

TILES_X, TILES_Y = 8, 8
K = TILES_X * TILES_Y
TW, TH = 256, 128
EL_MIN, EL_MAX = -12.0, 90.0
# sun elevations are spaced on x = sign(el) * sqrt(|el| / 90): dense near the horizon where twilight changes fast
X_MIN, X_MAX = -math.sqrt(-EL_MIN / 90.0), 1.0
DX = (X_MAX - X_MIN) / (K - 1)


def tile_elevation(i: int) -> float:
    x = X_MIN + i * DX
    return math.copysign(x * x * 90.0, x)
PANO_W, PANO_H = 1024, 512
ATTR = "skyspike_sun"


def _nishita_world(sky_type: str, altitude_m: float, aerosol: float):
    w = bpy.data.worlds.new("SkySpike Nishita")
    w.use_nodes = True
    t = w.node_tree
    sky = t.nodes.new("ShaderNodeTexSky")
    sky.name = "Sky"
    sky.sky_type = sky_type
    sky.sun_disc = False
    sky.altitude = altitude_m
    sky.aerosol_density = aerosol
    t.links.new(sky.outputs[0], t.nodes["Background"].inputs[0])
    return w, sky


def _pano_scene(world):
    sc = bpy.data.scenes.new("SkySpike Pano")
    sc.world = world
    cd = bpy.data.cameras.new("SkySpike Pano")
    cd.type = "PANO"
    cd.panorama_type = "EQUIRECTANGULAR"
    cam = bpy.data.objects.new("SkySpike Pano", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.rotation_euler = (math.radians(90.0), 0.0, 0.0)  # centre column = +Y, the sun's azimuth with mapping rotation 0
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    sc.cycles.device = "CPU"
    sc.cycles.use_denoising = False
    sc.cycles.filter_width = 0.01
    sc.cycles.use_adaptive_sampling = False
    sc.render.resolution_x, sc.render.resolution_y = PANO_W, PANO_H
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "OPEN_EXR"
    sc.render.image_settings.color_depth = "32"
    sc.view_settings.view_transform = "Standard"
    return sc


def render_pano(sc) -> np.ndarray:
    """Equirect radiance, shape (H, W, 3), row 0 = bottom (elevation -90), centre column = +Y."""
    path = os.path.join(tempfile.mkdtemp(prefix="skyspike_"), "p.exr")
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=sc.name)
    img = bpy.data.images.load(path)
    px = np.empty(PANO_W * PANO_H * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    os.remove(path)
    return px.reshape(PANO_H, PANO_W, 4)[:, :, :3]


def _tile_from_pano(pano: np.ndarray) -> np.ndarray:
    """Resample a panorama into one tile (TH, TW, 3): u = azimuth from sun 0..pi, v = sqrt-mapped view elevation."""
    u = (np.arange(TW) + 0.5) / TW
    v = (np.arange(TH) + 0.5) / TH
    daz = u * math.pi  # radians from the sun's azimuth (sun at +Y = centre column)
    s = (v - 0.5) * 2.0
    elev = np.sign(s) * s * s * (math.pi / 2)
    col = PANO_W / 2 - 0.5 + daz / (2 * math.pi) * PANO_W  # either side is the same: take the +daz side
    row = (elev + math.pi / 2) / math.pi * PANO_H - 0.5
    cc, rr = np.meshgrid(col, row)
    c0 = np.clip(np.floor(cc).astype(int), 0, PANO_W - 1)
    r0 = np.clip(np.floor(rr).astype(int), 0, PANO_H - 1)
    c1, r1 = np.clip(c0 + 1, 0, PANO_W - 1), np.clip(r0 + 1, 0, PANO_H - 1)
    sky_side = (elev >= 0)[:, None] & np.ones_like(cc, dtype=bool)  # never blend sky with the dark ground across the horizon
    half = PANO_H // 2
    r0 = np.where(sky_side, np.maximum(r0, half), np.minimum(r0, half - 1))
    r1 = np.where(sky_side, np.maximum(r1, half), np.minimum(r1, half - 1))
    rr = np.where(sky_side, np.maximum(rr, half), np.minimum(rr, half - 1))
    fc, fr = (cc - c0)[..., None], (rr - r0)[..., None]
    top = pano[r0, c0] * (1 - fc) + pano[r0, c1] * fc
    bot = pano[r1, c0] * (1 - fc) + pano[r1, c1] * fc
    return top * (1 - fr) + bot * fr


def bake_table(sky_type="MULTIPLE_SCATTERING", altitude_m=0.0, aerosol=1.0) -> "bpy.types.Image":
    world, sky = _nishita_world(sky_type, altitude_m, aerosol)
    sc = _pano_scene(world)
    atlas = np.zeros((TILES_Y * TH, TILES_X * TW, 4), dtype=np.float32)
    atlas[..., 3] = 1.0
    for i in range(K):
        sky.sun_elevation = math.radians(tile_elevation(i))
        tile = _tile_from_pano(render_pano(sc))
        tx, ty = i % TILES_X, i // TILES_X
        atlas[ty * TH:(ty + 1) * TH, tx * TW:(tx + 1) * TW, :3] = tile
    cam = sc.camera
    bpy.data.scenes.remove(sc)
    bpy.data.objects.remove(cam)
    bpy.data.worlds.remove(world)
    img = bpy.data.images.new("SkySpike Table", TILES_X * TW, TILES_Y * TH, float_buffer=True, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(atlas.ravel())
    img.pack()
    return img


def build_table_world(world, image) -> None:
    """Nodes only; everything per frame comes from the scene attribute, so the shader never changes after this."""
    world.use_nodes = True
    world.node_tree.nodes.clear()
    colour = build_table_sampler(world.node_tree, image)
    t = world.node_tree
    bg = t.nodes.new("ShaderNodeBackground")
    t.links.new(colour, bg.inputs["Color"])
    out = t.nodes.new("ShaderNodeOutputWorld")
    t.links.new(bg.outputs[0], out.inputs["Surface"])


def build_table_sampler(t, image):
    """Add the table lookup to node tree ``t``; returns the sky colour socket."""
    N, L = t.nodes, t.links

    def math_(op, a, b=None, clamp=False):
        n = N.new("ShaderNodeMath")
        n.operation = op
        n.use_clamp = clamp
        for idx, val in ((0, a), (1, b)):
            if val is None:
                continue
            if isinstance(val, bpy.types.NodeSocket):
                L.new(val, n.inputs[idx])
            else:
                n.inputs[idx].default_value = val
        return n.outputs[0]

    coord = N.new("ShaderNodeTexCoord")
    d = N.new("ShaderNodeSeparateXYZ")
    L.new(coord.outputs["Generated"], d.inputs[0])
    attr = N.new("ShaderNodeAttribute")
    attr.attribute_type = "VIEW_LAYER"
    attr.attribute_name = ATTR
    s = N.new("ShaderNodeSeparateXYZ")
    L.new(attr.outputs["Vector"], s.inputs[0])
    dx, dy, dz = d.outputs
    sx, sy, sz = s.outputs

    # view elevation, sqrt-mapped
    ve = math_("ARCSINE", math_("MINIMUM", math_("MAXIMUM", dz, -1.0), 1.0))
    mag = math_("SQRT", math_("DIVIDE", math_("ABSOLUTE", ve), math.pi / 2))
    v_local = math_("ADD", math_("MULTIPLY", math_("MULTIPLY", math_("SIGN", ve), mag), 0.5), 0.5)
    # azimuth from the sun, 0..pi
    cross = math_("ABSOLUTE", math_("SUBTRACT", math_("MULTIPLY", dx, sy), math_("MULTIPLY", dy, sx)))
    dot = math_("ADD", math_("MULTIPLY", dx, sx), math_("MULTIPLY", dy, sy))
    u_local = math_("DIVIDE", math_("ARCTAN2", cross, dot), math.pi)
    # sun elevation -> tile pair and blend
    se = math_("ARCSINE", math_("MINIMUM", math_("MAXIMUM", sz, -1.0), 1.0))
    sx_ = math_("MULTIPLY", math_("SIGN", se), math_("SQRT", math_("DIVIDE", math_("ABSOLUTE", se), math.pi / 2)))
    tf = math_("MINIMUM", math_("MAXIMUM", math_("DIVIDE", math_("SUBTRACT", sx_, X_MIN), DX), 0.0), K - 1 - 1e-4)
    i0 = math_("FLOOR", tf)
    frac = math_("SUBTRACT", tf, i0)
    i1 = math_("MINIMUM", math_("ADD", i0, 1.0), K - 1)
    uc = math_("MINIMUM", math_("MAXIMUM", u_local, 0.5 / TW), 1 - 0.5 / TW)
    vc = math_("MINIMUM", math_("MAXIMUM", v_local, 0.5 / TH), 1 - 0.5 / TH)

    def sample(i):
        col = math_("FLOORED_MODULO", i, float(TILES_X))
        row = math_("FLOOR", math_("DIVIDE", i, float(TILES_X)))
        u = math_("DIVIDE", math_("ADD", col, uc), float(TILES_X))
        v = math_("DIVIDE", math_("ADD", row, vc), float(TILES_Y))
        uv = N.new("ShaderNodeCombineXYZ")
        L.new(u, uv.inputs["X"])
        L.new(v, uv.inputs["Y"])
        tex = N.new("ShaderNodeTexImage")
        tex.image = image
        tex.interpolation = "Linear"
        tex.extension = "EXTEND"
        L.new(uv.outputs[0], tex.inputs["Vector"])
        return tex.outputs["Color"]

    mix = N.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    L.new(frac, mix.inputs["Factor"])
    L.new(sample(i0), mix.inputs[6])
    L.new(sample(i1), mix.inputs[7])
    return mix.outputs[2]


def sun_dir(az_deg: float, el_deg: float):
    az, el = math.radians(az_deg), math.radians(el_deg)
    return (math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el))


def set_sun(scene, direction) -> None:
    scene[ATTR] = tuple(float(c) for c in direction)
