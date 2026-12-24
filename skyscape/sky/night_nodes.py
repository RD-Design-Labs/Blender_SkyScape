"""Night half of the World shader: stars, Milky Way, moon disc with phase, planets. Needs bpy.

Everything lives in the celestial frame or is computed from directions. Every per-frame value (sun, moon and planet
directions, planet strengths, the celestial axes) is read from the scene's runtime values (``runtime.runtime_socket``),
so moving through time never edits the node tree.

Star map convention (also the one of ``data/milkyway.exr``, checked in ``tests/test_world_nodes.py``): an
equirectangular map in J2000 celestial coordinates with RA 0 h in the middle and RA increasing to the left, which
is exactly what Blender's Environment Texture produces for the vector (cos dec cos ra, cos dec sin ra, sin dec).
"""

import math
import os
from collections.abc import Callable

import bpy
import numpy as np

from ..astro.stars import load_catalog
from ..constants import OWNED_PROP, Quality, owned_name
from .night_math import bv_to_rgb, star_peak, star_sigma_px
from .nodebuilder import NodeBuilder

MOON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "moon.jpg")
MILKYWAY_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "milkyway.exr")
STAR_MAP_SIZE: dict[str, tuple[int, int]] = {"draft": (2048, 1024), "standard": (4096, 2048), "high": (4096, 2048)}

MILKY_WAY_GAIN = 0.735  # the map's linear value times this is radiance in the world shader's scale
MOON_GAIN = 4.5  # the map's linear albedo averages about 0.4, so this keeps the earlier 1.5-ish full-moon radiance
MOON_ANGULAR_RADIUS_DEG = 0.2666  # mean apparent radius
PLANET_SIGMA_DEG = 0.06
PLANET_MAX_RADIANCE = 25.0
PLANET_COLORS = {"venus": (1.0, 0.97, 0.9), "mars": (1.0, 0.55, 0.35), "jupiter": (1.0, 0.92, 0.8), "saturn": (1.0, 0.88, 0.62)}

BAKE_COUNT = 0  # how many times the star map was baked in this session (tests read it)
_baked_ptr: dict[str, int] = {}


def forget_star_image() -> None:
    """Drop the cached star map (the next ``star_image`` call bakes again). For tests and size changes."""
    global _baked_ptr
    _baked_ptr = {}
    for image in [i for i in bpy.data.images if i.get(OWNED_PROP) and i.name.startswith(owned_name("Star Map"))]:
        bpy.data.images.remove(image)


def _bake_star_pixels(width: int, height: int) -> np.ndarray:
    """The star map as (height, width, 3) float32: each star a small Gaussian. Stars of the same stamp radius are drawn
    together, so 9,096 stars take a few array operations rather than a Python loop."""
    cat = load_catalog()
    img = np.zeros((height * width, 3), dtype=np.float64)
    peak = np.array([star_peak(m) for m in cat.magnitude])
    # the sigma helper is in pixels of a 4096-wide map
    sigma = np.maximum(np.array([star_sigma_px(m) for m in cat.magnitude]) * width / 4096.0, 0.6)
    rgb = np.array([bv_to_rgb(bv) for bv in cat.bv])
    cx = (0.5 - np.asarray(cat.ra_deg) / 360.0) * width - 0.5
    cy = (0.5 + np.asarray(cat.dec_deg) / 180.0) * height - 0.5
    radius = np.ceil(3.0 * sigma).astype(np.int64)
    for r in np.unique(radius):
        k = np.flatnonzero(radius == r)
        offsets = np.arange(-r, r + 1)
        ys = np.rint(cy[k]).astype(np.int64)[:, None] + offsets  # (stars, stamp)
        xs = np.rint(cx[k]).astype(np.int64)[:, None] + offsets
        two_s2 = 2.0 * sigma[k, None] ** 2
        gy = np.exp(-((ys - cy[k, None]) ** 2) / two_s2) * ((ys >= 0) & (ys < height))
        gx = np.exp(-((xs - cx[k, None]) ** 2) / two_s2)
        weight = peak[k, None, None] * gy[:, :, None] * gx[:, None, :]
        index = (np.clip(ys, 0, height - 1)[:, :, None] * width + (xs % width)[:, None, :]).ravel()
        for c in range(3):
            np.add.at(img[:, c], index, (weight * rgb[k, c][:, None, None]).ravel())
    return img.reshape(height, width, 3).astype(np.float32)


def star_image(quality: Quality) -> "bpy.types.Image":
    """The baked celestial star map (float, Non-Color), made once per session and reused by every world."""
    global BAKE_COUNT
    width, height = STAR_MAP_SIZE[quality]
    name = owned_name(f"Star Map {width}")  # one per size: scenes on different qualities must not rebuild each other's
    image = bpy.data.images.get(name)
    if image is not None and image.get(OWNED_PROP) and tuple(image.size) == (width, height):
        if _baked_ptr.get(name) == image.as_pointer():
            return image
    else:
        if image is not None and image.get(OWNED_PROP):
            bpy.data.images.remove(image)
        image = bpy.data.images.new(name, width, height, alpha=False, float_buffer=True, is_data=True)
        image[OWNED_PROP] = True
    image.colorspace_settings.name = "Non-Color"  # before the pixels: changing it afterwards regenerates (blanks) the image
    rgb = _bake_star_pixels(width, height)
    rgba = np.ones((height, width, 4), dtype=np.float32)
    rgba[:, :, :3] = rgb
    image.pixels.foreach_set(rgba.ravel())
    image.update()
    BAKE_COUNT += 1
    _baked_ptr[name] = image.as_pointer()
    return image


def milky_way_image() -> "bpy.types.Image":
    """The bundled Milky Way map, loaded once and packed so a saved .blend does not depend on the add-on's path."""
    name = owned_name("Milky Way Bundled")  # not "Milky Way Map": files up to 0.1.1 hold a brighter picture by that name
    image = bpy.data.images.get(name)
    if image is not None and image.get(OWNED_PROP):
        return image
    image = bpy.data.images.load(MILKYWAY_PATH)
    image.name = name
    image[OWNED_PROP] = True
    image.pack()
    return image


def moon_image() -> "bpy.types.Image":
    """The bundled lunar colour map (NASA SVS 4720, equirectangular, near side centred), loaded once and packed."""
    name = owned_name("Moon Map")
    image = bpy.data.images.get(name)
    if image is not None and image.get(OWNED_PROP):
        return image
    image = bpy.data.images.load(MOON_PATH)
    image.name = name
    image[OWNED_PROP] = True
    image.pack()
    return image


RuntimeSockets = Callable[[str], "bpy.types.NodeSocket"]


def build_night(b: NodeBuilder, direction, quality: Quality, rt: RuntimeSockets):
    """Add the night nodes; ``direction`` is the socket carrying the world-space view direction, ``rt(field)`` returns
    the (shared) runtime socket of a ``runtime.FIELDS`` field.

    Returns the socket of the night radiance (stars, Milky Way, planets) and the socket of the moon radiance.
    Per-frame inputs: ``celestial_x/y/z`` (the celestial axes in world space), ``sun_direction``, ``moon_direction``,
    ``celestial_pole``, and per planet ``planet_<name>_direction`` and ``planet_<name>_strength``.
    """
    # World direction -> celestial (J2000) direction: dot products with the celestial axes in world space.
    cel = [
        b.vmath(f"Celestial {axis}", "DOT_PRODUCT", direction, rt(f"celestial_{axis.lower()}"), col=2)
        for axis in "XYZ"
    ]
    cvec = b.add("ShaderNodeCombineXYZ", "Celestial Vector", 3)
    for axis, node in zip("XYZ", cel, strict=True):
        b.link(node.outputs["Value"], cvec.inputs[axis])

    interp = "Linear" if quality == "draft" else "Cubic"
    stars = b.add("ShaderNodeTexEnvironment", "Stars", 4, image=star_image(quality), interpolation=interp)
    b.link(cvec.outputs[0], stars.inputs["Vector"])
    mw = b.add("ShaderNodeTexEnvironment", "Milky Way", 4, image=milky_way_image(), interpolation="Linear")
    b.link(cvec.outputs[0], mw.inputs["Vector"])
    mw_gain = b.vmath("Milky Way Gain", "SCALE", mw.outputs["Color"], col=5, scale=MILKY_WAY_GAIN)
    total = b.vmath("Stars Plus Milky Way", "ADD", stars.outputs["Color"], mw_gain.outputs[0], col=6)

    for name in PLANET_COLORS:
        total = _add_planet(b, direction, name, total, rt)

    mask = _horizon_mask(b, direction)
    night = b.vmath("Night Colour", "SCALE", total.outputs[0], col=8, scale=None)
    b.link(mask, night.inputs["Scale"])
    moon = _build_moon(b, direction, mask, rt)
    return night.outputs[0], moon


def _horizon_mask(b: NodeBuilder, direction):
    sep = b.add("ShaderNodeSeparateXYZ", "View Components", 2)
    b.link(direction, sep.inputs[0])
    m = b.math("Horizon Mask", "MULTIPLY", sep.outputs["Z"], 80.0, col=3, clamp=True)
    return m.outputs[0]


def _add_planet(b: NodeBuilder, direction, name: str, total, rt: RuntimeSockets):
    title = name.capitalize()
    pdir = rt(f"planet_{name}_direction")
    strength = rt(f"planet_{name}_strength")
    diff = b.vmath(f"{title} Offset", "SUBTRACT", direction, pdir, col=6)
    dist = b.vmath(f"{title} Distance", "LENGTH", diff.outputs[0], col=6)
    sig = math.radians(PLANET_SIGMA_DEG)
    sq = b.math(f"{title} Distance Squared", "MULTIPLY", dist.outputs["Value"], dist.outputs["Value"], col=6)
    expo = b.math(f"{title} Falloff Exponent", "MULTIPLY", sq.outputs[0], -1.0 / (2.0 * sig * sig), col=6)
    glow = b.math(f"{title} Glow", "EXPONENT", expo.outputs[0], col=6)
    amp = b.math(f"{title} Amplitude", "MULTIPLY", glow.outputs[0], strength, col=7)
    col = b.vmath(f"{title} Colour", "SCALE", PLANET_COLORS[name], col=7)
    b.link(amp.outputs[0], col.inputs["Scale"])
    return b.vmath(f"With {title}", "ADD", total.outputs[0], col.outputs[0], col=7)


def _build_moon(b: NodeBuilder, w, mask, rt: RuntimeSockets):
    """Moon disc: a sphere shaded by the real sun direction (Lommel-Seeliger), so phase and limb come from geometry."""
    sin_r = math.sin(math.radians(MOON_ANGULAR_RADIUS_DEG))
    moon_dir = rt("moon_direction")
    sun_dir = rt("sun_direction")

    cos_t = b.vmath("Moon Cosine", "DOT_PRODUCT", w, moon_dir, col=3)
    along = b.vmath("Moon Along", "SCALE", moon_dir, col=3)
    b.link(cos_t.outputs["Value"], along.inputs["Scale"])
    off = b.vmath("Moon Offset", "SUBTRACT", w, along.outputs[0], col=4)
    off_len = b.vmath("Moon Offset Length", "LENGTH", off.outputs[0], col=4)
    r = b.math("Moon Radius Fraction", "DIVIDE", off_len.outputs["Value"], sin_r, col=5)
    front = b.math("Moon In Front", "GREATER_THAN", cos_t.outputs["Value"], 0.0, col=5)
    edge = b.add("ShaderNodeMapRange", "Moon Edge", 6, clamp=True)
    edge.inputs["From Min"].default_value = 1.0
    edge.inputs["From Max"].default_value = 0.8
    b.link(r.outputs[0], edge.inputs["Value"])
    disc = b.math("Moon Disc", "MULTIPLY", edge.outputs["Result"], front.outputs[0], col=7)

    r2 = b.math("Moon R Squared", "MULTIPLY", r.outputs[0], r.outputs[0], col=6)
    rest = b.math("Moon Depth Squared", "SUBTRACT", 1.0, r2.outputs[0], col=6, clamp=True)
    mu = b.math("Moon Viewing Cosine", "SQRT", rest.outputs[0], col=7)
    side = b.vmath("Moon Surface Sideways", "SCALE", off.outputs[0], col=6, scale=1.0 / sin_r)
    back = b.vmath("Moon Surface Toward Us", "SCALE", moon_dir, col=8)
    neg_mu = b.math("Moon Minus Mu", "MULTIPLY", mu.outputs[0], -1.0, col=8)
    b.link(neg_mu.outputs[0], back.inputs["Scale"])
    normal = b.vmath("Moon Normal", "ADD", side.outputs[0], back.outputs[0], col=9)

    mu0_raw = b.vmath("Moon Sun Cosine", "DOT_PRODUCT", normal.outputs[0], sun_dir, col=10)
    mu0 = b.math("Moon Lit", "MAXIMUM", mu0_raw.outputs["Value"], 0.0, col=10)
    denom = b.math("Moon Reflectance Denominator", "ADD", mu0.outputs[0], mu.outputs[0], col=11)
    denom_safe = b.math("Moon Denominator Safe", "MAXIMUM", denom.outputs[0], 1e-4, col=11)
    refl = b.math("Moon Reflectance", "DIVIDE", mu0.outputs[0], denom_safe.outputs[0], col=12)

    # Selenographic position of each disc point: up = celestial north seen from here, right = celestial west (lunar east).
    pole = rt("celestial_pole")
    pole_along = b.vmath("Moon Pole Along", "SCALE", moon_dir, col=4)
    pole_dot = b.vmath("Moon Pole Cosine", "DOT_PRODUCT", pole, moon_dir, col=3)
    b.link(pole_dot.outputs["Value"], pole_along.inputs["Scale"])
    up_raw = b.vmath("Moon Up Raw", "SUBTRACT", pole, pole_along.outputs[0], col=5)
    up = b.vmath("Moon Up", "NORMALIZE", up_raw.outputs[0], col=6)
    right = b.vmath("Moon Right", "CROSS_PRODUCT", moon_dir, up.outputs[0], col=7)
    nx = b.vmath("Moon Normal X", "DOT_PRODUCT", normal.outputs[0], right.outputs[0], col=10)
    ny = b.vmath("Moon Normal Y", "DOT_PRODUCT", normal.outputs[0], up.outputs[0], col=10)
    lon = b.math("Moon Longitude", "ARCTAN2", nx.outputs["Value"], mu.outputs[0], col=11)
    lat = b.math("Moon Latitude", "ARCSINE", ny.outputs["Value"], col=11)
    tex_u = b.math("Moon Map U", "MULTIPLY_ADD", lon.outputs[0], 1.0 / (2.0 * math.pi), col=12)
    tex_u.inputs[2].default_value = 0.5
    tex_v = b.math("Moon Map V", "MULTIPLY_ADD", lat.outputs[0], 1.0 / math.pi, col=12)
    tex_v.inputs[2].default_value = 0.5
    uv = b.add("ShaderNodeCombineXYZ", "Moon Map Coordinate", 13)
    b.link(tex_u.outputs[0], uv.inputs["X"])
    b.link(tex_v.outputs[0], uv.inputs["Y"])
    tex = b.add("ShaderNodeTexImage", "Moon Texture", 14, image=moon_image(), interpolation="Linear", extension="EXTEND")
    b.link(uv.outputs[0], tex.inputs["Vector"])
    with_shine = b.math("Moon With Earthshine", "ADD", refl.outputs[0], 0.01, col=15)
    amp = b.math("Moon Amplitude", "MULTIPLY", with_shine.outputs[0], disc.outputs[0], col=16)
    amp_g = b.math("Moon Gain", "MULTIPLY", amp.outputs[0], MOON_GAIN, col=16)
    visible = b.math("Moon Above Horizon", "MULTIPLY", amp_g.outputs[0], mask, col=17)
    return b.vmath("Moon Colour", "SCALE", tex.outputs["Color"], col=17, scale=visible.outputs[0]).outputs[0]
