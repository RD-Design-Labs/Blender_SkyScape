"""The World shader: the sky table (a precomputed Nishita sky) plus the night sky, built from a ``SkyState``. Needs bpy.

Node tree (every node tagged ``skyscape_owned``, named ``SkyScape <Name>``)::

    Texture Coordinate -> Sky Colour (group Sky Table Lookup <key>: Direction, Sun Direction -> Colour, no disc)
        -> Sky With Disc (camera rays add the sun disc, RT sun_disc_bottom_rgb to RT sun_disc_top_rgb)
        -> Night Mix (ADD, factor RT night_factor)
        -> Moon Add -> Background -> Output
    Texture Coordinate -> Celestial X/Y/Z (dot with RT celestial_x/y/z) -> Stars, Milky Way, planets -> Night Colour -/
    Texture Coordinate -> Moon (disc shaded by RT sun_direction and RT moon_direction) -/

``build_world`` (re)builds the owned nodes once per atmosphere; nothing is written to nodes per frame. Every per-frame
value comes from the user's scene through ``runtime.runtime_socket`` (View Layer attributes): ``world_runtime`` turns a
moment's sun, moon, star rotation and planets into those values, and ``runtime.write_runtime`` puts them on the scene
that renders. All directions are unit vectors in Blender world axes.

The sky table (``skytable``) is an owned float image per atmosphere (``SkyScape Sky Table <table_key>``), read by an
owned node group per table (``SkyScape Sky Table Lookup <table_key>``) that reproduces ``skytable.lookup`` node for
node: a shader node group cannot take an image as an input, so worlds with different atmospheres (two scenes at
different visibility) need a group each; worlds with the same atmosphere share one. The sun disc is seen by camera
rays only, drawn like Cycles' Nishita node (bottom-to-top colour ramp, limb darkening, cut at the Earth's limb); the Sun
light object lights the scene.

Colour: the node outputs radiance in the file's working colour space (``bpy.data.colorspace.working_space``, per file
in Blender 5), so the table and the disc colours are computed in it: ``working_space_xyz_to_rgb`` reads the D65 XYZ to
working-space matrix from Blender's bundled OpenColorIO, and ``atmosphere_params`` puts it in the atmosphere (and so in
the table key). A file whose working space changes gets the right table on the next build (Create Sky, any setting that
rebuilds the sky, or reopening the file); the disc colour follows on the next time update.
"""

import math
from collections.abc import Mapping

import bpy
import numpy as np

from ..constants import OWNED_PROP, Quality, owned_name
from .cloudmodel import SkyState
from .night_math import night_factor, star_peak, sun_elevation_deg
from .night_nodes import PLANET_COLORS, PLANET_MAX_RADIANCE, build_night
from .nodebuilder import NodeBuilder
from .runtime import runtime_socket
from .skymodel import (
    SUN_SIZE_RAD,
    XYZ_TO_REC709_ROWS,
    AtmosphereParams,
    Matrix3,
    earth_intersection_angle,
    sun_disc_edges,
)
from .skytable import (
    SUN_EL_MAX_DEG,
    SUN_EL_MIN_DEG,
    TILE_H,
    TILE_W,
    TILES_X,
    TILES_Y,
    below_fade_per_deg,
    build_table,
    table_key,
)

Vec3 = tuple[float, float, float]

REFERENCE_VISIBILITY_KM = 23.0  # Nishita aerosol density 1.0 is a typical clear day
AEROSOL_RANGE = (0.2, 12.0)


def aerosol_density(visibility_km: float) -> float:
    """Nishita ``aerosol_density`` for a meteorological visibility: proportional to extinction (Koschmieder, 3.9 / V)."""
    return min(max(REFERENCE_VISIBILITY_KM / max(visibility_km, 0.1), AEROSOL_RANGE[0]), AEROSOL_RANGE[1])


# EEVEE bakes the world shader into a light probe on every change; its resolution is the cost of animating the sky.
PROBE_RESOLUTION: dict[str, str] = {"draft": "128", "standard": "256", "high": "512"}

LIMB_DARKENING = 0.6  # Blender's Nishita disc: radiance x (1 - 0.6 (1 - sqrt(1 - r^2))), r = angle / disc radius
TABLE_KEY_PROP = "skyscape_table_key"
TABLE_PREFIX = owned_name("Sky Table ")
LOOKUP_PREFIX = owned_name("Sky Table Lookup ")
MAX_ALTITUDE_M = 60000.0  # the Nishita node's altitude range

TABLE_PROBE_PROP = "skyscape_table_probe"  # the stored value of one texel, to tell a filled table from a blank one
# index of the probe in image.pixels: red of the top-left texel of the top-right tile (sun 90 degrees, view at the zenith)
_PROBE_INDEX = ((TILES_Y * TILE_H - 1) * TILES_X * TILE_W + (TILES_X - 1) * TILE_W) * 4

_filled: dict[str, int] = {}  # table image name -> as_pointer() of the image whose pixels this session filled


def forget_tables() -> None:
    """Forget which table images this session filled (call after a file load: reloaded images come back blank)."""
    _filled.clear()


def _table_pixels_present(image: "bpy.types.Image") -> bool:
    """True when the image holds the pixels it was filled with: its probe texel equals the stored probe value. A
    generated image reloaded from a file is blank (or the generated colour) there. Reads the pixel buffer once, so it
    is for builds only, never the per-frame path."""
    stored = image.get(TABLE_PROBE_PROP)
    if stored is None:
        return False
    return abs(float(image.pixels[_PROBE_INDEX]) - float(stored)) <= 1e-6 * max(1.0, abs(float(stored)))


def table_is_filled(image: "bpy.types.Image") -> bool:
    """True when a table image still holds its pixels. Cheap first: a filled generated image is dirty, and one that
    came back blank (from an undo step or a file) is not; only a clean image (a packed one, say) pays the probe read."""
    return bool(image.is_dirty) or _table_pixels_present(image)


def world_table(world: "bpy.types.World") -> "bpy.types.Image | None":
    """The owned sky table image the owned lookup group of ``world`` reads, or ``None``."""
    if world.node_tree is None:
        return None
    for node in world.node_tree.nodes:
        group = node.node_tree if node.bl_idname == "ShaderNodeGroup" and node.get(OWNED_PROP) else None
        if group is None or not group.get(OWNED_PROP) or not group.name.startswith(LOOKUP_PREFIX):
            continue
        for inner in group.nodes:
            if inner.bl_idname == "ShaderNodeTexImage" and inner.image is not None and inner.image.get(OWNED_PROP):
                return inner.image
    return None


# D65 XYZ to each working space Blender 5.1 offers (rows), read from its config.ocio: the fallback when OpenColorIO cannot
# be imported. The Rec.709 one is skymodel's.
_KNOWN_XYZ_TO_RGB: dict[str, Matrix3] = {
    "Linear Rec.709": XYZ_TO_REC709_ROWS,
    "Linear Rec.2020": (
        (1.7166512, -0.3556708, -0.2533663),
        (-0.6666844, 1.6164812, 0.0157685),
        (0.0176399, -0.0427706, 0.9421031),
    ),
    "ACEScg": (
        (1.6605853, -0.3152955, -0.2415093),
        (-0.6599261, 1.6083915, 0.0172986),
        (0.0090026, -0.0035669, 0.9136433),
    ),
}
_xyz_to_rgb_cache: dict[str, Matrix3] = {}


def _ocio_xyz_to_rgb(space: str) -> Matrix3 | None:
    """D65 XYZ to ``space`` from Blender's bundled OpenColorIO (its ``cie_xyz_d65_interchange`` role), or ``None``."""
    try:
        import PyOpenColorIO as OCIO  # bundled with Blender

        config = OCIO.GetCurrentConfig()
        cpu = config.getProcessor(OCIO.ROLE_INTERCHANGE_DISPLAY, space).getDefaultCPUProcessor()
        columns = [cpu.applyRGB([1.0, 0.0, 0.0]), cpu.applyRGB([0.0, 1.0, 0.0]), cpu.applyRGB([0.0, 0.0, 1.0])]
    except Exception:  # no OCIO module, no such role or colour space: the caller falls back
        return None
    return tuple(tuple(float(columns[j][i]) for j in range(3)) for i in range(3))  # type: ignore[return-value]


def working_space_xyz_to_rgb() -> Matrix3:
    """The D65 XYZ to scene-linear matrix (rows) of the open file's working colour space: the matrix Cycles' Nishita
    node uses (checked against the node in an ACEScg file, 0.05%). Read from Blender's OpenColorIO, cached per space;
    falls back to the known Blender 5.1 matrices, then to Rec.709."""
    space = str(bpy.data.colorspace.working_space)
    matrix = _xyz_to_rgb_cache.get(space)
    if matrix is None:
        matrix = _ocio_xyz_to_rgb(space)
        if matrix is None:  # printed once per space (the result is cached)
            matrix = _KNOWN_XYZ_TO_RGB.get(space)
            if matrix is not None:
                print(f"SkyScape: OpenColorIO gave no matrix for working space {space!r}; using SkyScape's copy of Blender 5.1's.")
            else:
                matrix = XYZ_TO_REC709_ROWS
                print(f"SkyScape: unknown working space {space!r} and no OpenColorIO matrix for it; the sky is computed in "
                      "Linear Rec.709, so its colours will be off.")
        _xyz_to_rgb_cache[space] = matrix
    return matrix


def atmosphere_params(state: SkyState, quality: Quality, altitude_m: float) -> AtmosphereParams:
    """The atmosphere of a sky: aerosol from the visibility, observer altitude (metres, clamped to 0..60 km), multiple
    scattering except on Draft, colours in the open file's working colour space."""
    return AtmosphereParams(
        altitude_m=min(max(float(altitude_m), 0.0), MAX_ALTITUDE_M),
        air_density=1.0,
        aerosol_density=aerosol_density(state.visibility_km),
        ozone_density=1.0,
        multiple_scattering=quality != "draft",
        xyz_to_rgb=working_space_xyz_to_rgb(),
    )


def table_image(params: AtmosphereParams) -> "bpy.types.Image":
    """The sky table image of an atmosphere (float, Non-Color, owned, ``["skyscape_table_key"]``), filled from
    ``skytable.build_table`` once per session (a generated image loses its pixels on save; the load handler rebuilds)."""
    key = table_key(params)
    name = TABLE_PREFIX + key
    width, height = TILES_X * TILE_W, TILES_Y * TILE_H
    image = bpy.data.images.get(name)
    if image is not None and image.get(OWNED_PROP) and tuple(image.size) == (width, height):
        # the pointer alone is not proof: a reloaded image can land at the freed address of the one we filled
        if _filled.get(name) == image.as_pointer() and _table_pixels_present(image):
            return image
    else:
        if image is not None and image.get(OWNED_PROP):
            bpy.data.images.remove(image)
        image = bpy.data.images.new(name, width, height, alpha=True, float_buffer=True, is_data=True)
        image[OWNED_PROP] = True
    image[TABLE_KEY_PROP] = key
    # Before the pixels (changing these afterwards regenerates the image). A blank table (reopened without SkyScape,
    # or back from an undo step) regenerates in the generated colour, alpha 0, and the lookup multiplies by alpha:
    # it draws black, not the radiance exp(0) = 1 of a zero log. Filled texels have alpha 1. Channel packed: the colour
    # is never premultiplied or divided by the alpha.
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    image.generated_color = (0.0, 0.0, 0.0, 0.0)
    table = build_table(params)
    flat = np.ascontiguousarray(table, dtype=np.float32).ravel()
    image.pixels.foreach_set(flat)
    image.update()
    image[TABLE_PROBE_PROP] = float(flat[_PROBE_INDEX])
    _filled[name] = image.as_pointer()
    return image


def _lookup_group(image: "bpy.types.Image", key: str, fade_per_deg: float) -> "bpy.types.ShaderNodeTree":
    """The node group reproducing ``skytable.lookup`` on ``image``: inputs ``Direction`` and ``Sun Direction`` (unit,
    world axes), output ``Colour`` (linear radiance, no disc). ``fade_per_deg`` is the table's fade below its lowest
    tile (``skytable.below_fade_per_deg``). Rebuilt on every call so an older layout never survives."""
    name = LOOKUP_PREFIX + key
    group = bpy.data.node_groups.get(name)
    if group is None or not group.get(OWNED_PROP):
        group = bpy.data.node_groups.new(name, "ShaderNodeTree")
        group[OWNED_PROP] = True
        group.interface.new_socket(name="Direction", in_out="INPUT", socket_type="NodeSocketVector")
        group.interface.new_socket(name="Sun Direction", in_out="INPUT", socket_type="NodeSocketVector")
        group.interface.new_socket(name="Colour", in_out="OUTPUT", socket_type="NodeSocketColor")
    group[TABLE_KEY_PROP] = key
    group.nodes.clear()
    _build_lookup(NodeBuilder(group), image, fade_per_deg)
    return group


def _build_lookup(b: NodeBuilder, image: "bpy.types.Image", fade_per_deg: float) -> None:
    """The nodes of ``skytable.lookup``: half-texel clamp in the tile, bilinear from four Closest + Extend texel reads
    per tile (no mipmaps in EEVEE), log-space blend of the two tiles around the sun elevation, the fade below the
    lowest tile, exp, times the alpha of the first tap (black for a blank table)."""
    k = TILES_X * TILES_Y
    x_min = -math.sqrt(-SUN_EL_MIN_DEG / 90.0)
    dx = (math.sqrt(SUN_EL_MAX_DEG / 90.0) - x_min) / (k - 1)
    half_pi = math.pi / 2.0
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 14)

    view = b.add("ShaderNodeSeparateXYZ", "View XYZ", 1)
    b.link(gi.outputs["Direction"], view.inputs[0])
    sun = b.add("ShaderNodeSeparateXYZ", "Sun XYZ", 1)
    b.link(gi.outputs["Sun Direction"], sun.inputs[0])
    vx, vy, vz = view.outputs
    sx, sy, sz = sun.outputs

    def sqrt_map(name: str, z, col: int):
        """sign(e) * sqrt(|e| / (pi / 2)) of the elevation e = asin(z)."""
        clamped = b.math(f"{name} Clamp", "MINIMUM", b.math(f"{name} Floor", "MAXIMUM", z, -1.0, col=col).outputs[0], 1.0, col=col)
        elev = b.math(f"{name} Elevation", "ARCSINE", clamped.outputs[0], col=col + 1)
        mag = b.math(f"{name} Fraction", "DIVIDE", b.math(f"{name} Abs", "ABSOLUTE", elev.outputs[0], col=col + 1).outputs[0], half_pi, col=col + 1)
        root = b.math(f"{name} Root", "SQRT", mag.outputs[0], col=col + 2)
        sign = b.math(f"{name} Sign", "SIGN", elev.outputs[0], col=col + 2)
        return b.math(f"{name} Mapped", "MULTIPLY", sign.outputs[0], root.outputs[0], col=col + 3).outputs[0]

    # in-tile v: 0.5 + 0.5 * mapped view elevation, clamped half a texel inside
    v_local = b.math("V Local", "MULTIPLY_ADD", sqrt_map("View", vz, 2), 0.5, col=6)
    v_local.inputs[2].default_value = 0.5
    vc = b.math("V Clamp Low", "MAXIMUM", v_local.outputs[0], 0.5 / TILE_H, col=7)
    vc = b.math("V Clamped", "MINIMUM", vc.outputs[0], 1.0 - 0.5 / TILE_H, col=7)
    # in-tile u: azimuth from the sun / pi (0..pi, mirror-symmetric), clamped half a texel inside
    cross = b.math("Cross Z", "SUBTRACT", b.math("Cross A", "MULTIPLY", vx, sy, col=2).outputs[0],
                   b.math("Cross B", "MULTIPLY", vy, sx, col=2).outputs[0], col=3)
    cross_abs = b.math("Cross Abs", "ABSOLUTE", cross.outputs[0], col=4)
    dot = b.math("Dot XY", "MULTIPLY_ADD", vx, sx, col=3)
    b.link(b.math("Dot B", "MULTIPLY", vy, sy, col=2).outputs[0], dot.inputs[2])
    az = b.math("Azimuth From Sun", "ARCTAN2", cross_abs.outputs[0], dot.outputs[0], col=5)
    u_local = b.math("U Local", "DIVIDE", az.outputs[0], math.pi, col=6)
    uc = b.math("U Clamp Low", "MAXIMUM", u_local.outputs[0], 0.5 / TILE_W, col=7)
    uc = b.math("U Clamped", "MINIMUM", uc.outputs[0], 1.0 - 0.5 / TILE_W, col=7)
    # tile position of the sun elevation, the two tiles and the blend
    tf = b.math("Tile Offset", "SUBTRACT", sqrt_map("Sun", sz, 2), x_min, col=6)
    tf = b.math("Tile Scaled", "DIVIDE", tf.outputs[0], dx, col=7)
    tf = b.math("Tile Low", "MAXIMUM", tf.outputs[0], 0.0, col=8)
    tf = b.math("Tile Position", "MINIMUM", tf.outputs[0], k - 1 - 1e-4, col=8)
    i0 = b.math("Tile A", "FLOOR", tf.outputs[0], col=9)
    frac = b.math("Tile Blend", "SUBTRACT", tf.outputs[0], i0.outputs[0], col=9)
    i1 = b.math("Tile B", "MINIMUM", b.math("Tile Next", "ADD", i0.outputs[0], 1.0, col=9).outputs[0], k - 1, col=10)

    # Bilinear by hand from four Closest reads at texel centres: Blender's Linear filter in EEVEE also mipmaps, and the
    # in-tile coordinates jump (the azimuth at the zenith, the fold at the sun's vertical), so EEVEE picked coarse mips
    # that mix neighbouring tiles (a dark spot at the zenith). Closest at exact texel centres reads one texel, no mips,
    # in both engines. Texel coordinates inside a tile: px = uc * TILE_W - 0.5, x0 = floor(px), fx = px - x0 (same for y).
    def texel_axis(label: str, coord, size: int, col: int):
        px = b.math(f"{label} Pixel", "MULTIPLY_ADD", coord, float(size), col=col)
        px.inputs[2].default_value = -0.5
        p0 = b.math(f"{label} Pixel Floor", "FLOOR", px.outputs[0], col=col)
        frac_ = b.math(f"{label} Pixel Frac", "SUBTRACT", px.outputs[0], p0.outputs[0], col=col)
        return p0.outputs[0], frac_.outputs[0]

    x0_local, fx = texel_axis("U", uc.outputs[0], TILE_W, 8)
    y0_local, fy = texel_axis("V", vc.outputs[0], TILE_H, 8)
    width, height = float(TILES_X * TILE_W), float(TILES_Y * TILE_H)

    def lerp(name: str, factor, a_, b_, col: int):
        node = b.add("ShaderNodeMix", name, col, data_type="VECTOR", clamp_factor=True)
        b.link(factor, node.inputs[0])
        b.link(a_, node.inputs[4])
        b.link(b_, node.inputs[5])
        return node.outputs[1]

    def sample(label: str, index):
        """Bilinear read of tile ``index`` at (uc, vc), like ``skytable._sample_tile``: log radiance, a vector."""
        tile_col = b.math(f"{label} Column", "FLOORED_MODULO", index, float(TILES_X), col=10)
        tile_row = b.math(f"{label} Row", "FLOOR", b.math(f"{label} Row Raw", "DIVIDE", index, float(TILES_X), col=10).outputs[0], col=10)
        x0 = b.math(f"{label} X0", "MULTIPLY_ADD", tile_col.outputs[0], float(TILE_W), col=11)
        b.link(x0_local, x0.inputs[2])
        y0 = b.math(f"{label} Y0", "MULTIPLY_ADD", tile_row.outputs[0], float(TILE_H), col=11)
        b.link(y0_local, y0.inputs[2])
        taps = {}
        for dx in (0, 1):
            u = b.math(f"{label} U{dx}", "DIVIDE", b.math(f"{label} X{dx} Centre", "ADD", x0.outputs[0], dx + 0.5, col=11).outputs[0], width, col=11)
            for dy in (0, 1):
                v = b.math(f"{label} V{dy} {dx}", "DIVIDE", b.math(f"{label} Y{dy} Centre {dx}", "ADD", y0.outputs[0], dy + 0.5, col=11).outputs[0], height, col=11)
                uv = b.add("ShaderNodeCombineXYZ", f"{label} UV {dx}{dy}", 12)
                b.link(u.outputs[0], uv.inputs["X"])
                b.link(v.outputs[0], uv.inputs["Y"])
                name = f"{label} Texture" if (dx, dy) == (0, 0) else f"{label} Texture {dx}{dy}"
                tex = b.add("ShaderNodeTexImage", name, 12, image=image, interpolation="Closest", extension="EXTEND")
                b.link(uv.outputs[0], tex.inputs["Vector"])
                taps[dx, dy] = tex.outputs["Color"]
        bottom = lerp(f"{label} Bottom", fx, taps[0, 0], taps[1, 0], 13)
        top = lerp(f"{label} Top", fx, taps[0, 1], taps[1, 1], 13)
        return lerp(f"{label} Bilinear", fy, bottom, top, 13)

    blend = b.add("ShaderNodeMix", "Log Blend", 14, data_type="VECTOR", clamp_factor=True)
    b.link(frac.outputs[0], blend.inputs[0])
    b.link(sample("Tile A", i0.outputs[0]), blend.inputs[4])
    b.link(sample("Tile B", i1.outputs[0]), blend.inputs[5])
    logs = b.add("ShaderNodeSeparateXYZ", "Log Channels", 13)
    b.link(blend.outputs[1], logs.inputs[0])
    # below the lowest tile: fade_per_deg * min(sun elevation - lowest tile, 0) added to every log channel
    sun_clamped = b.math("Sun Z Clamp", "MINIMUM", b.math("Sun Z Floor", "MAXIMUM", sz, -1.0, col=9).outputs[0], 1.0, col=9)
    sun_elev = b.math("Sun Elevation Below", "ARCSINE", sun_clamped.outputs[0], col=10)
    under = b.math("Sun Under Table", "SUBTRACT", sun_elev.outputs[0], math.radians(SUN_EL_MIN_DEG), col=10)
    under = b.math("Sun Under Table Clamp", "MINIMUM", under.outputs[0], 0.0, col=11)
    fade = b.math("Night Fade", "MULTIPLY", under.outputs[0], fade_per_deg * 180.0 / math.pi, col=11)
    rgb = b.add("ShaderNodeCombineColor", "Radiance", 14)
    for axis, channel in zip("XYZ", ("Red", "Green", "Blue"), strict=True):
        faded = b.math(f"Faded {channel}", "ADD", logs.outputs[axis], fade.outputs[0], col=13)
        e = b.math(f"Exp {channel}", "EXPONENT", faded.outputs[0], col=13)
        b.link(e.outputs[0], rgb.inputs[channel])
    # times the alpha of one tap: 1 in a filled table (no change), 0 in a blank one (black instead of a flat white sky)
    alpha = b.tree.nodes[owned_name("Tile A Texture")].outputs["Alpha"]
    filled = b.vmath("Table Filled", "SCALE", rgb.outputs[0], col=14, scale=alpha)
    b.link(filled.outputs[0], go.inputs["Colour"])


def _used_by_worlds() -> set[str]:
    """Names of node groups used by a group node at the top of any world's node tree."""
    names = set()
    for world in bpy.data.worlds:
        if world.node_tree is None:
            continue
        for node in world.node_tree.nodes:
            if node.bl_idname == "ShaderNodeGroup" and node.node_tree is not None:
                names.add(node.node_tree.name)
    return names


def _drop_unused_tables() -> None:
    """Remove owned lookup groups no world uses, then owned table images no remaining owned lookup group reads."""
    used = _used_by_worlds()
    for group in [g for g in bpy.data.node_groups if g.get(OWNED_PROP) and g.name.startswith(LOOKUP_PREFIX)]:
        if group.name not in used:
            bpy.data.node_groups.remove(group)
    read = {
        node.image.name
        for g in bpy.data.node_groups
        if g.get(OWNED_PROP) and g.name.startswith(LOOKUP_PREFIX)
        for node in g.nodes
        if node.bl_idname == "ShaderNodeTexImage" and node.image is not None
    }
    for image in [i for i in bpy.data.images if i.get(OWNED_PROP) and i.name.startswith(TABLE_PREFIX)]:
        if image.name not in read:
            _filled.pop(image.name, None)
            bpy.data.images.remove(image)


class _Runtime:
    """One shared runtime Attribute node per field in a tree (``runtime_socket`` names nodes by field)."""

    def __init__(self, b: NodeBuilder, col: int) -> None:
        self._b, self._col, self._sockets = b, col, {}

    def __call__(self, field: str):
        if field not in self._sockets:
            self._sockets[field] = runtime_socket(self._b, field, self._col)
        return self._sockets[field]


def build_world(world: "bpy.types.World", state: SkyState, quality: Quality, altitude_m: float = 0.0) -> None:
    """(Re)build the SkyScape nodes of ``world`` from ``state``. Nodes without the ``skyscape_owned`` tag are left alone,
    except in a world SkyScape owns itself, where Blender's untouched default nodes are dropped too.

    ``altitude_m`` is the observer's height above sea level (metres, 0 to 60 km).
    """
    tree = world.node_tree
    if tree is None:
        world.use_nodes = True
        tree = world.node_tree
    owned_world = bool(world.get(OWNED_PROP))
    if owned_world:
        world.probe_resolution = PROBE_RESOLUTION[quality]
    for node in list(tree.nodes):
        if node.get(OWNED_PROP) or (owned_world and node.bl_idname in ("ShaderNodeOutputWorld", "ShaderNodeBackground")):
            tree.nodes.remove(node)

    params = atmosphere_params(state, quality, altitude_m)
    group = _lookup_group(table_image(params), table_key(params), below_fade_per_deg(params))

    b = NodeBuilder(tree)
    rt = _Runtime(b, 0)
    coord = b.add("ShaderNodeTexCoord", "View Direction", 0)
    direction = coord.outputs["Generated"]  # in a world shader this is the unit view direction
    sun_dir = rt("sun_direction")

    sky = b.add("ShaderNodeGroup", "Sky Colour", 1)
    sky.node_tree = group
    b.link(direction, sky.inputs["Direction"])
    b.link(sun_dir, sky.inputs["Sun Direction"])
    night_colour, moon_colour = build_night(b, direction, quality, rt)

    # The sun disc, for camera rays only (the Sun light object lights the scene), drawn like Cycles' Nishita node: inside
    # the disc radius and above the Earth's limb, mix(bottom, top, y) with y = (view elevation - sun elevation) / size
    # + 0.5, times limb darkening, added to the sky. r = |view x sun| / sin(radius) is exact near the sun, unlike acos.
    half = 0.5 * float(SUN_SIZE_RAD)
    to_sun = b.vmath("Sun Alignment", "DOT_PRODUCT", direction, sun_dir, col=1)
    in_disc = b.math("Sun Disc Mask", "GREATER_THAN", to_sun.outputs["Value"], math.cos(half), col=2)
    off_axis = b.vmath("Sun Off Axis", "CROSS_PRODUCT", direction, sun_dir, col=1)
    off_len = b.vmath("Sun Off Axis Length", "LENGTH", off_axis.outputs[0], col=2)
    r = b.math("Sun Disc Radius Fraction", "DIVIDE", off_len.outputs["Value"], math.sin(half), col=2)
    r2 = b.math("Sun Disc R Squared", "MULTIPLY", r.outputs[0], r.outputs[0], col=3)
    depth = b.math("Sun Disc Depth", "SQRT", b.math("Sun Disc Depth Squared", "SUBTRACT", 1.0, r2.outputs[0], col=3, clamp=True).outputs[0], col=3)
    limb = b.math("Sun Limb Darkening", "MULTIPLY_ADD", depth.outputs[0], LIMB_DARKENING, col=4)
    limb.inputs[2].default_value = 1.0 - LIMB_DARKENING
    path = b.add("ShaderNodeLightPath", "Ray Type", 1)
    seen = b.math("Sun Disc Seen", "MULTIPLY", in_disc.outputs[0], path.outputs["Is Camera Ray"], col=4)
    dz = b.add("ShaderNodeSeparateXYZ", "Disc View XYZ", 1)
    b.link(direction, dz.inputs[0])
    sz = b.add("ShaderNodeSeparateXYZ", "Disc Sun XYZ", 1)
    b.link(sun_dir, sz.inputs[0])
    view_el = b.math("Disc View Elevation", "ARCSINE", b.math("Disc View Z", "MINIMUM", dz.outputs["Z"], 1.0, col=2).outputs[0], col=3)
    sun_el = b.math("Disc Sun Elevation", "ARCSINE", b.math("Disc Sun Z", "MINIMUM", sz.outputs["Z"], 1.0, col=2).outputs[0], col=3)
    above_limb = b.math("Disc Above Earth Limb", "GREATER_THAN", view_el.outputs[0], -earth_intersection_angle(params.altitude_m), col=4)
    rise = b.math("Disc Rise", "SUBTRACT", view_el.outputs[0], sun_el.outputs[0], col=4)
    ramp = b.math("Disc Ramp", "MULTIPLY_ADD", rise.outputs[0], 1.0 / float(SUN_SIZE_RAD), col=5)
    ramp.inputs[2].default_value = 0.5
    colour = b.add("ShaderNodeMix", "Sun Disc Colour", 5, data_type="VECTOR", clamp_factor=True)
    b.link(ramp.outputs[0], colour.inputs[0])
    b.link(rt("sun_disc_bottom_rgb"), colour.inputs[4])
    b.link(rt("sun_disc_top_rgb"), colour.inputs[5])
    visible = b.math("Sun Disc Visible", "MULTIPLY", seen.outputs[0], above_limb.outputs[0], col=5)
    weight = b.math("Sun Disc Weight", "MULTIPLY", visible.outputs[0], limb.outputs[0], col=5)
    disc = b.vmath("Sun Disc", "SCALE", colour.outputs[1], col=6, scale=weight.outputs[0])
    with_disc = b.vmath("Sky With Disc", "ADD", sky.outputs["Colour"], disc.outputs[0], col=6)

    mix = b.add("ShaderNodeMix", "Night Mix", 10, data_type="RGBA", blend_type="ADD")
    b.link(rt("night_factor"), mix.inputs["Factor"])
    b.link(with_disc.outputs[0], mix.inputs[6])
    b.link(night_colour, mix.inputs[7])
    moon = b.add("ShaderNodeMix", "Moon Add", 16, data_type="RGBA", blend_type="ADD")
    moon.inputs["Factor"].default_value = 1.0
    b.link(mix.outputs[2], moon.inputs[6])
    b.link(moon_colour, moon.inputs[7])

    bg = b.add("ShaderNodeBackground", "Background", 17)
    b.link(moon.outputs[2], bg.inputs["Color"])
    out = b.add("ShaderNodeOutputWorld", "Output", 18, is_active_output=True)
    b.link(bg.outputs[0], out.inputs["Surface"])
    _drop_unused_tables()


def world_runtime(
    sun_direction: Vec3,
    moon_direction: Vec3,
    sky_rotation: Matrix3,
    planets: Mapping[str, tuple[Vec3, float]],
    params: AtmosphereParams,
) -> dict[str, float | tuple]:
    """The world's runtime values for a moment (pure: no node or scene is touched; ``runtime.write_runtime`` stores them).

    ``sky_rotation`` is ``stars.sky_rotation_matrix`` (celestial to world axes), so its columns are the celestial axes
    in world space; ``planets`` maps names in ``PLANET_COLORS`` to (world direction, apparent magnitude), planets not
    given are hidden (direction straight down, strength 0). ``sun_disc_bottom_rgb`` and ``sun_disc_top_rgb`` are the
    disc's edge radiances of ``params`` at the sun's elevation (``skymodel.sun_disc_edges``, in the working colour space
    of ``params``). The moon's phase needs no input: the disc is shaded from
    the sun and moon directions.
    """
    z = sun_direction[2]
    disc_bottom, disc_top = sun_disc_edges(params, math.asin(min(max(z, -1.0), 1.0)))
    columns = [tuple(float(sky_rotation[i][j]) for i in range(3)) for j in range(3)]
    values: dict[str, float | tuple] = {
        "sun_direction": tuple(float(c) for c in sun_direction),
        "moon_direction": tuple(float(c) for c in moon_direction),
        "celestial_x": columns[0],
        "celestial_y": columns[1],
        "celestial_z": columns[2],
        "celestial_pole": columns[2],  # celestial north in world axes: orients the moon map
        "night_factor": night_factor(sun_elevation_deg(z)),
        "sun_disc_bottom_rgb": disc_bottom,
        "sun_disc_top_rgb": disc_top,
    }
    for name in PLANET_COLORS:
        direction, magnitude = planets.get(name, ((0.0, 0.0, -1.0), None))
        values[f"planet_{name}_direction"] = tuple(float(c) for c in direction)
        values[f"planet_{name}_strength"] = 0.0 if magnitude is None else min(star_peak(magnitude), PLANET_MAX_RADIANCE)
    return values
