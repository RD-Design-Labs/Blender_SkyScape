"""Cloud layers for the World shader. Needs bpy.

Each layer is a sheet that follows the curved Earth at its cloud-base altitude (``layer_distance_m``), so it comes down to
the horizon, 80 to 340 km away. A camera above the ground is nearer to it, down to half way (``MIN_RISE_SHARE``).
Clouds have height: the ray also reads the pattern at a few heights inside the layer (``HEIGHT_SAMPLES``), where only the
denser cores reach, so a cloud has a flat base and a narrower, brighter top, and does not squash into a streak low in the sky.
Three things happen with distance: features too small to see settle to the pattern's mean density; its gaps close, because
clouds have depth and are seen edge-on; and the cloud takes on the colour of the sky in front of it. The last is colour
only: far cloud hides the stars and the Milky Way like near cloud.
The sheet's density is a domain-warped, time-evolving noise field thresholded by coverage, read from the precomputed
``cloudnoise`` texture (no noise is evaluated in the shader). Lit form comes from sampling the same field a few steps
toward the sun (cheap self-shadow), plus a silver edge where thin cloud sits toward the sun and a darker base where it is
thick. Layers composite from the highest down over the sky, by ``alpha``. The sun disc, moon and stars are dimmed apart
from that (``celestial_transmittance``): the sun is about 300,000 times brighter than the sky, so the 5% that a 95% opaque
overcast lets through would still outshine the cloud.

Node groups (all tagged ``skyscape_owned``), one set per quality tier, shared by every world and shadow material:

* ``SkyScape Cloud Density <quality>``: a noise coordinate and the layer's values -> Density. ``... Soft`` leaves out the fine
  octaves, for the samples toward the sun, where they cannot be seen.
* ``SkyScape Cloud Height Density``: the field at a coordinate already warped, in one read, for the heights inside a layer.
* ``SkyScape Cloud Shadow Density``: the same field without the fine octaves in a single texture read, for the shadow plane.
* ``SkyScape Cloud Layer <quality>``: one layer, with exactly the tier's number of samples toward the sun: the GPU
  evaluates every node it is given, so a sample that a tier does not use is not built.

The world always has ``MAX_LAYERS`` layer slots, whatever the weather. A slot takes everything about its layer (kind,
height, coverage, wind, pattern) from the user's scene (``layers_runtime``; see ``runtime``), as it does the moment
(``clouds_runtime``), so neither the weather sliders nor time edit a node or regenerate a shader. An unused slot has
coverage 0.

Units: metres, seconds, radians at the node boundary (wind direction in the layer data is degrees FROM, clockwise from north).
"""

import math
from collections.abc import Sequence
from statistics import NormalDist

import bpy
import numpy as np

from ..constants import OWNED_PROP, Quality, owned_name
from . import cloudnoise
from .cloudmodel import MAX_LAYERS, CloudLayer
from .lighting import sun_light
from .nodebuilder import NodeBuilder
from .runtime import FIELDS, LAYER_FIELDS, attribute_name, runtime_socket
from .skymodel import AtmosphereParams
from .skytable import sky_mean
from .sun_light import SUN_ENERGY_PER_W_M2

Vec3 = tuple[float, float, float]

SUN_SAMPLES: dict[str, int] = {"draft": 1, "standard": 3, "high": 6}
HEIGHT_SAMPLES: dict[str, int] = {"draft": 1, "standard": 4, "high": 6}  # reads above the base of a layer
TOP_TAPER = 0.18  # how much denser (stretched noise) the pattern must be at the top of a layer than at its base to be cloud
HEIGHT_SPAN = 0.95  # a cloud stands up at most about this many times its feature size, seen from the side
HEIGHT_STEP = 0.3  # and between two heights a ray moves at most this many features sideways: more, and they show as plates
NOISE_OCTAVES: dict[str, int] = {"draft": 4, "standard": 6, "high": 8}  # the octave count whose contrast each tier keeps
FINE_DETAIL: dict[str, bool] = {"draft": False, "standard": True, "high": True}
CLOUD_REFLECTANCE = 0.8  # radiance of the brightest sunlit cloud over that of a white surface facing the sun
EVOLUTION_SECONDS = 5400.0  # the pattern has become an unrelated one after this much simulated time
DRIFT_FOLD = cloudnoise.PERIOD  # noise units after which every read repeats
THIN_DEPTH, THICK_DEPTH, THICK_POWER = 1.3, 100.0, 6.0  # see ``celestial_transmittance``
SUN_WHITE_PER_W_M2 = SUN_ENERGY_PER_W_M2 / math.pi  # radiance, in the sky's scale, of a white surface per W/m2 of sun on it
CLOUD_TRANSMITTANCE = 0.25  # share of the daylight that comes out under cloud of average thickness: Kasten and Czeplak, as in ``lighting``
BODY_CONTRAST = 0.7  # and by how much (ln) it falls per standard deviation of the pattern that the cloud is thicker
GROUND_ALBEDO = 0.25  # grass, soil, dry vegetation: 0.15 to 0.3
EARTH_RADIUS_M = 6371000.0
MIN_RISE_SHARE = 0.5  # a camera above half a layer's altitude still sees it from half way: nearer, a sheet without depth looks flat
FAR_ANGLE_RAD = 0.0026  # a cloud feature that looks lower than this (0.15 degrees) is half way to the mean density
CLEAR_AIR_KM = 80.0  # visibility for the haze in front of far cloud; the sky colour it fades to is that of a clear day
AIR_SCALE_HEIGHT_M = 1200.0  # the haze thins with height by this scale, as in ``lighting``
MIN_LIFT_SINE = 0.1  # shadow geometry treats the sun as at least this high (sine of elevation)
FINE_EVOLUTION = 3.0  # small features evolve this much faster
_NORMAL = NormalDist()
NOISE_IMAGE = owned_name("Cloud Noise")
SHADOW_NOISE_IMAGE = owned_name("Cloud Shadow Noise")
DENSITY_GROUP = owned_name("Cloud Density")
HEIGHT_DENSITY_GROUP = owned_name("Cloud Height Density")
SHADOW_DENSITY_GROUP = owned_name("Cloud Shadow Density")
LAYER_GROUP = owned_name("Cloud Layer")
CLOUD_PREFIX = owned_name("Cloud ")
CLOUD_KINDS: tuple[str, ...] = (
    "cirrus", "cirrostratus", "cirrocumulus", "altocumulus", "altostratus", "stratocumulus", "stratus", "cumulus"
)
NO_SHADOW_KINDS = ("cirrus", "cirrostratus", "cirrocumulus")  # thin high cloud: the Sun strength already carries its dimming

# kind: (feature size m, streak stretch, warp, softness, opacity, sun-reach fraction of thickness)
KIND_SHAPE: dict[str, tuple[float, float, float, float, float, float]] = {
    "cirrus": (5000.0, 6.0, 0.9, 0.3, 0.55, 0.3),
    "cirrostratus": (20000.0, 1.5, 0.4, 0.9, 0.45, 0.2),
    "cirrocumulus": (600.0, 1.2, 0.5, 0.17, 0.6, 0.3),
    "altocumulus": (1400.0, 1.3, 0.6, 0.17, 0.85, 0.6),
    "altostratus": (15000.0, 1.3, 0.5, 0.9, 0.9, 0.4),
    "stratocumulus": (2500.0, 1.2, 0.6, 0.15, 0.95, 0.6),
    "stratus": (18000.0, 1.2, 0.4, 0.8, 0.95, 0.3),
    "cumulus": (1100.0, 1.0, 0.7, 0.12, 1.0, 1.0),
}


def _new_group(name: str, inputs: Sequence[tuple[str, str, object]], outputs: Sequence[tuple[str, str]]):
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    group[OWNED_PROP] = True
    for sock, kind, default in inputs:
        item = group.interface.new_socket(name=sock, in_out="INPUT", socket_type=kind)
        item.default_value = default
    for sock, kind in outputs:
        group.interface.new_socket(name=sock, in_out="OUTPUT", socket_type=kind)
    return group


_noise_filled: dict[int, int] = {}  # session_uid of the noise image -> as_pointer() when this session filled it


def forget_noise() -> None:
    """Forget the filled noise image (call after a file load: a generated image comes back blank)."""
    _noise_filled.clear()


def noise_is_filled(image: "bpy.types.Image") -> bool:
    """True when the image still holds the noise: a filled generated image is dirty, one that came back blank is not."""
    return bool(image.is_dirty) and image.session_uid in _noise_filled


def noise_image(name: str = NOISE_IMAGE) -> "bpy.types.Image":
    """The tileable cloud noise (``NOISE_IMAGE``: ``cloudnoise.build_noise``; ``SHADOW_NOISE_IMAGE``: ``build_shadow_noise``)
    as an owned float image, filled once per session."""
    size = cloudnoise.SIZE
    image = bpy.data.images.get(name)
    if image is not None and image.get(OWNED_PROP) and tuple(image.size) == (size, size):
        if noise_is_filled(image):
            return image
    else:
        image = bpy.data.images.new(name, size, size, alpha=True, float_buffer=True, is_data=True)
        image[OWNED_PROP] = True
    # before the pixels: changing these afterwards regenerates (blanks) the image
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"  # alpha is a fourth noise field, never opacity
    image.generated_color = (0.0, 0.0, 0.0, 0.0)
    if name == SHADOW_NOISE_IMAGE:
        noise = np.empty(size * size * 4, dtype=np.float32)
        noise_image().pixels.foreach_get(noise)
        pixels = cloudnoise.build_shadow_noise(noise.reshape(size, size, 4))
    else:
        pixels = cloudnoise.build_noise()
    image.pixels.foreach_set(pixels.ravel())
    image.update()
    _noise_filled[image.session_uid] = image.as_pointer()
    return image


def refill_noise() -> bool:
    """Refill the noise images that lost their pixels (an undo can bring a generated image back blank). True if any had."""
    blank = [
        name for name in (NOISE_IMAGE, SHADOW_NOISE_IMAGE)
        if (image := bpy.data.images.get(name)) is not None and image.get(OWNED_PROP) and not noise_is_filled(image)
    ]
    for name in blank:
        noise_image(name)
    return bool(blank)


_V3 = "NodeSocketVector"
def _label(field: str) -> str:
    return field.capitalize()


def _inputs(fields: Sequence[str]) -> list:
    return [(_label(name), _V3, (0.0, 0.0, 0.0)) for name in fields]


def _read(b: NodeBuilder, tag: str, image: "bpy.types.Image", uv, col: int):
    """Outputs of an image read at ``uv`` (repeats)."""
    tex = b.add("ShaderNodeTexImage", f"{tag} Noise", col, image=image, interpolation="Linear", extension="REPEAT")
    b.link(uv, tex.inputs["Vector"])
    return tex.outputs


def _field(b: NodeBuilder, tag: str, image: "bpy.types.Image", uv, weights, col: int):
    """R and G of the noise at ``uv`` times the first two ``weights``, plus the third."""
    rgb = b.add("ShaderNodeSeparateColor", f"{tag} Channels", col + 1)
    b.link(_read(b, tag, image, uv, col)["Color"], rgb.inputs[0])
    rg1 = b.add("ShaderNodeCombineXYZ", f"{tag} Fields", col + 1)
    b.link(rgb.outputs["Red"], rg1.inputs["X"])
    b.link(rgb.outputs["Green"], rg1.inputs["Y"])
    rg1.inputs["Z"].default_value = 1.0
    return b.vmath(f"{tag} Density", "DOT_PRODUCT", rg1.outputs[0], weights, col=col + 2).outputs["Value"]


def shadow_density_group() -> "bpy.types.ShaderNodeTree":
    """The density field for the shadow plane: one read of the noise that is already warped. The shadow pass runs it for
    every shadow-map texel the plane covers, so nothing that is the same for a whole layer may be computed here."""
    return _single_read_group(SHADOW_DENSITY_GROUP, SHADOW_NOISE_IMAGE)


def height_density_group() -> "bpy.types.ShaderNodeTree":
    """The density field at a coordinate that is already warped, one read: for the heights inside a layer, which share the
    warp of its base (it hardly changes over a cloud's height, and reading it again doubled their cost)."""
    return _single_read_group(HEIGHT_DENSITY_GROUP, NOISE_IMAGE)


def _single_read_group(name: str, image_name: str) -> "bpy.types.ShaderNodeTree":
    image = noise_image(image_name)
    existing = bpy.data.node_groups.get(name)
    if existing is not None and existing.get(OWNED_PROP):
        return existing
    group = _new_group(name, [("Coordinate", _V3, (0.0, 0.0, 0.0)), *_inputs(("base",))], [("Density", "NodeSocketFloat")])
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 5)
    total = _field(b, "Base", image, gi.outputs["Coordinate"], gi.outputs["Base"], 1)
    out = b.math("Density", "MULTIPLY", total, 1.0, col=4, clamp=True)
    b.link(out.outputs[0], go.inputs["Density"])
    return group


def density_group(quality: Quality, soft: bool = False) -> "bpy.types.ShaderNodeTree":
    """The density field at a noise coordinate in image repeats (see module docstring); built once per tier. ``soft`` leaves out the fine octaves."""
    fine = FINE_DETAIL[quality] and not soft
    name = f"{DENSITY_GROUP} {quality}{'' if fine or not FINE_DETAIL[quality] else ' Soft'}"
    image = noise_image()
    existing = bpy.data.node_groups.get(name)
    if existing is not None and existing.get(OWNED_PROP):
        if "Body" in existing.interface.items_tree:
            return existing
        bpy.data.node_groups.remove(existing)  # from a file saved by an older version, like the layer group
    group = _new_group(name, [("Coordinate", _V3, (0.0, 0.0, 0.0)), ("Warp", "NodeSocketFloat", 0.0), *_inputs(("base", "fine"))], [("Density", "NodeSocketFloat"), ("Warped", _V3), ("Body", "NodeSocketFloat")])
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 9)
    i = gi.outputs

    uv = i["Coordinate"]
    warp = _read(b, "Warp", image, uv, 3)
    warp_rgb = b.add("ShaderNodeSeparateColor", "Warp Channels", 4)
    b.link(warp["Color"], warp_rgb.inputs[0])
    warp_xy = b.add("ShaderNodeCombineXYZ", "Warp Vector", 4)
    b.link(warp_rgb.outputs["Blue"], warp_xy.inputs["X"])
    b.link(warp["Alpha"], warp_xy.inputs["Y"])
    centred = b.vmath("Warp Centred", "SUBTRACT", warp_xy.outputs[0], (0.5, 0.5, 0.0), col=4)
    moved = b.vmath("Warp Offset", "SCALE", centred.outputs[0], col=5, scale=i["Warp"])
    warped = b.vmath("Warped Coordinate", "ADD", uv, moved.outputs[0], col=5)
    b.link(warped.outputs[0], go.inputs["Warped"])

    total = _field(b, "Base", image, warped.outputs[0], i["Base"], 6)
    if fine:
        fine_uv = b.vmath("Fine Coordinate", "SCALE", warped.outputs[0], col=5, scale=float(cloudnoise.FINE_SCALE))
        total = b.math("Base And Fine", "ADD", total, _field(b, "Fine", image, fine_uv.outputs[0], i["Fine"], 6), col=9).outputs[0]
    b.link(total, go.inputs["Body"])  # how thick the cloud is: goes on rising where the density has reached 1
    out = b.math("Density", "MULTIPLY", total, 1.0, col=9, clamp=True)
    b.link(out.outputs[0], go.inputs["Density"])
    return group


def add_density(b: NodeBuilder, tag: str, group, coordinate, warp, base, fine, col: int):
    """A ``density_group`` node fed with sockets (``fine`` may be None for a soft group); its Density output."""
    node = b.add("ShaderNodeGroup", tag, col)
    node.node_tree = group
    for name, socket in (("Coordinate", coordinate), ("Warp", warp), ("Base", base), ("Fine", fine)):
        if socket is not None:
            b.link(socket, node.inputs[name])
    return node.outputs["Density"]


def layer_group(quality: Quality) -> "bpy.types.ShaderNodeTree":
    """The group of one cloud layer at a quality tier (built on first use, then shared by every slot of every world)."""
    here, toward_sun = density_group(quality), density_group(quality, soft=True)
    name = f"{LAYER_GROUP} {quality}"
    existing = bpy.data.node_groups.get(name)
    if existing is not None and existing.get(OWNED_PROP):
        if _label("body") in existing.interface.items_tree:
            return existing
        bpy.data.node_groups.remove(existing)  # from a file saved by an older version; every sky is rebuilt on load
    F, V, C = "NodeSocketFloat", _V3, "NodeSocketColor"
    group = _new_group(
        name,
        [
            ("Direction", V, (0.0, 0.0, 1.0)), ("Sun Direction", V, (0.0, 0.0, 1.0)), ("Sun Colour", C, (1.0, 1.0, 1.0, 1.0)),
            ("Ambient Colour", C, (0.3, 0.4, 0.5, 1.0)), ("Through Colour", C, (0.0, 0.0, 0.0, 1.0)), ("Sky Colour", C, (0.3, 0.4, 0.5, 1.0)), *_inputs(LAYER_FIELDS),
        ],
        [("Colour", C), ("Alpha", F), ("Celestial Depth", F)],
    )
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 20)
    i = gi.outputs
    layer = {field: i[_label(field)] for field in LAYER_FIELDS}
    sheet = b.add("ShaderNodeSeparateXYZ", "Sheet Values", 1)
    b.link(i["Sheet"], sheet.inputs[0])
    rise, opacity, warp = sheet.outputs
    far = b.add("ShaderNodeSeparateXYZ", "Far Values", 1)
    b.link(i["Far"], far.inputs[0])
    mean_density, slant_depth, far_scale = far.outputs
    air_values = b.add("ShaderNodeSeparateXYZ", "Air Values", 1)
    b.link(i["Air"], air_values.inputs[0])
    haze_per_m, mean_celestial, slant_celestial = air_values.outputs

    sep = b.add("ShaderNodeSeparateXYZ", "View Components", 1)
    b.link(i["Direction"], sep.inputs[0])
    dz = sep.outputs["Z"]
    # ``layer_distance_m`` in nodes: rise (2 R + rise) / (R z + sqrt((R z)^2 + rise (2 R + rise)))
    drop = b.math("Radius Along View", "MULTIPLY", b.math("Elevation Floor", "MAXIMUM", dz, 0.0, col=1).outputs[0], EARTH_RADIUS_M, col=1)
    chord = b.math("Layer Chord", "MULTIPLY", rise, b.math("Layer Diameter", "ADD", rise, 2.0 * EARTH_RADIUS_M, col=1).outputs[0], col=1)
    under_root = b.math("Layer Root Squared", "MULTIPLY_ADD", drop.outputs[0], drop.outputs[0], col=2)
    b.link(chord.outputs[0], under_root.inputs[2])
    root = b.math("Layer Root", "SQRT", under_root.outputs[0], col=2)
    dist = b.math("Distance To Layer", "DIVIDE", chord.outputs[0], b.math("Layer Denominator", "ADD", drop.outputs[0], root.outputs[0], col=2).outputs[0], col=2)
    # share of the mean density: q^2 / (1 + q^2), q = distance^2 * far scale
    q = b.math("Far Ratio", "MULTIPLY", b.math("Distance Squared", "MULTIPLY", dist.outputs[0], dist.outputs[0], col=3).outputs[0], far_scale, col=3)
    q2 = b.math("Far Ratio Squared", "MULTIPLY", q.outputs[0], q.outputs[0], col=3)
    far_share = b.math("Far Share", "DIVIDE", q2.outputs[0], b.math("Far Ratio Plus One", "ADD", q2.outputs[0], 1.0, col=3).outputs[0], col=4).outputs[0]
    near_share = b.math("Near Share", "SUBTRACT", 1.0, far_share, col=4).outputs[0]

    def settle(name: str, near, distant, col: int):
        """``near`` close by, ``distant`` far away."""
        part = b.math(f"{name} Far", "MULTIPLY", distant, far_share, col=col)
        node = b.math(name, "MULTIPLY_ADD", near, near_share, col=col)
        b.link(part.outputs[0], node.inputs[2])
        return node.outputs[0]

    hit = b.add("ShaderNodeCombineXYZ", "Layer Position", 3)  # (east m, north m, 1)
    hit.inputs["Z"].default_value = 1.0
    for axis in ("X", "Y"):
        b.link(b.math(f"Layer Position {axis}", "MULTIPLY", sep.outputs[axis], dist.outputs[0], col=2).outputs[0], hit.inputs[axis])
    uv = b.add("ShaderNodeCombineXYZ", "Noise Coordinate", 4)
    for field, axis in (("u", "X"), ("v", "Y")):
        b.link(b.vmath(f"Coordinate {field}", "DOT_PRODUCT", hit.outputs[0], layer[field], col=3).outputs["Value"], uv.inputs[axis])
    seen = add_density(b, "Density Here", here, uv.outputs[0], warp, layer["base"], layer["fine"], 5)

    # The heights: sideways along the view by thickness / (samples * sine of the angle to the sheet), but no more than the
    # step at which they would come apart. From the base up, the densest
    # read is what is seen (stacking them would build faint edges up to solid cloud), and what each adds tells how high it is.
    height = b.add("ShaderNodeSeparateXYZ", "Height Values", 1)
    b.link(i["Height"], height.inputs[0])
    thickness_r, max_step, taper = height.outputs
    n = HEIGHT_SAMPLES[quality]
    warped = b.tree.nodes[owned_name("Density Here")].outputs["Warped"]
    across = b.math("Height Step", "MINIMUM", b.math("Height Step Free", "DIVIDE", thickness_r, b.math("Height Root", "MULTIPLY", root.outputs[0], float(n), col=3).outputs[0], col=4).outputs[0], max_step, col=4)
    flat_view = b.vmath("View Along Ground", "MULTIPLY", i["Direction"], (1.0, 1.0, 0.0), col=3)
    along_uv = b.add("ShaderNodeCombineXYZ", "View In Noise", 4)
    for field, axis in (("u", "X"), ("v", "Y")):
        b.link(b.vmath(f"View {field}", "DOT_PRODUCT", flat_view.outputs[0], layer[field], col=3).outputs["Value"], along_uv.inputs[axis])
    uv_step = b.vmath("Height Step In Noise", "SCALE", along_uv.outputs[0], col=5, scale=across.outputs[0])
    taper_vector = b.add("ShaderNodeCombineXYZ", "Taper Vector", 2)
    b.link(b.math("Taper Down", "MULTIPLY", taper, -1.0, col=2).outputs[0], taper_vector.inputs["Z"])
    lifted = 0.0  # sum of what is seen at each height times that height
    for k in range(1, n + 1):
        at = b.vmath(f"Height {k} Position", "MULTIPLY_ADD", uv_step.outputs[0], (float(k),) * 3, col=6)
        b.link(warped, at.inputs[2])
        base_k = b.vmath(f"Height {k} Base", "MULTIPLY_ADD", taper_vector.outputs[0], ((k / n) ** 2,) * 3, col=6)  # squared: a dome, not a cone
        b.link(layer["base"], base_k.inputs[2])
        d = add_density(b, f"Density Height {k}", height_density_group(), at.outputs[0], None, base_k.outputs[0], None, 7)
        densest = b.math(f"Height {k} Densest", "MAXIMUM", seen, d, col=8).outputs[0]
        shown = b.math(f"Height {k} Seen", "SUBTRACT", densest, seen, col=8).outputs[0]
        lift = b.math(f"Height {k} Lift", "MULTIPLY_ADD", shown, k / n, col=9)
        b._feed(lift.inputs[2], lifted)
        lifted = lift.outputs[0]
        seen = densest
    top = b.math("Height Seen", "DIVIDE", lifted, b.math("Density Seen Floor", "MAXIMUM", seen, 0.001, col=10).outputs[0], col=11, clamp=True)
    low = b.math("Lowness", "SUBTRACT", 1.0, top.outputs[0], col=11).outputs[0]
    d0 = settle("Density Lit", seen, mean_density, 6)
    # the gaps left at this slant, ``slant_cover`` in nodes ("Layer Root" is the Earth's radius times the sine of the angle)
    slant = b.math("Slant Depth", "DIVIDE", b.math("Slant Depth Minus", "MULTIPLY", slant_depth, -1.0, col=4).outputs[0], root.outputs[0], col=5)
    gaps = b.math("Slant Gaps", "MULTIPLY", b.math("Mean Gaps", "SUBTRACT", 1.0, mean_density, col=5).outputs[0], b.math("Slant Clear", "EXPONENT", slant.outputs[0], col=5).outputs[0], col=5)
    cover = settle("Density Cover", seen, b.math("Slant Cover", "SUBTRACT", 1.0, gaps.outputs[0], col=5).outputs[0], 6)

    samples = SUN_SAMPLES[quality]
    total = None
    for k in range(samples):
        pos = b.vmath(f"Sample {k} Offset", "MULTIPLY_ADD", i["Step"], ((k + 0.5) / samples,) * 3, col=6)
        b.link(uv.outputs[0], pos.inputs[2])
        dk = add_density(b, f"Density Sun {k}", toward_sun, pos.outputs[0], warp, layer["base"], None, 8)
        total = dk if total is None else b.math(f"Sample {k} Sum", "ADD", total, dk, col=10).outputs[0]
    mean = settle("Toward Sun Settled", b.math("Toward Sun Density", "DIVIDE", total, float(samples), col=11).outputs[0], mean_density, 11)

    # Lighting: shade falls off with the cloud between here and the sun, and with own thickness (powder / dark base).
    tau_a = b.math("Optical Depth Sun", "MULTIPLY", mean, 3.0, col=12)
    tau_b = b.math("Optical Depth Own", "MULTIPLY", d0, 0.6, col=12)
    tau_all = b.math("Optical Depth Base", "ADD", tau_a.outputs[0], tau_b.outputs[0], col=13)
    open_top = b.math("Top Openness", "MULTIPLY_ADD", low, 0.85, col=12)  # less cloud lies between a top and the sun
    open_top.inputs[2].default_value = 0.15
    tau = b.math("Optical Depth", "MULTIPLY", tau_all.outputs[0], open_top.outputs[0], col=13)
    neg = b.math("Negative Depth", "MULTIPLY", tau.outputs[0], -1.0, col=14)
    shade = b.math("Sun Shade", "EXPONENT", neg.outputs[0], col=15)
    thin = b.math("Thinness", "SUBTRACT", 1.0, d0, col=12)
    thin3 = b.math("Thinness Cubed", "POWER", thin.outputs[0], 3.0, col=13)
    sundot = b.vmath("Sun Alignment", "DOT_PRODUCT", i["Direction"], i["Sun Direction"], col=12)
    sun_clamp = b.math("Sun Alignment Clamp", "MAXIMUM", sundot.outputs["Value"], 0.0, col=13)
    sun_pow = b.math("Sun Alignment Sharp", "POWER", sun_clamp.outputs[0], 6.0, col=14)
    silver0 = b.math("Silver", "MULTIPLY", thin3.outputs[0], sun_pow.outputs[0], col=15)
    silver = b.math("Silver Strength", "MULTIPLY", silver0.outputs[0], 1.6, col=16)
    lit = b.math("Sun Lit", "ADD", shade.outputs[0], silver.outputs[0], col=16)
    own2 = b.math("Own Density Squared", "MULTIPLY", d0, d0, col=13)
    own_dark = b.math("Base Darkening", "MULTIPLY_ADD", b.math("Base Seen", "MULTIPLY", own2.outputs[0], low, col=13).outputs[0], -0.45, col=14)
    own_dark.inputs[2].default_value = 1.0
    sun_part = b.vmath("Sun Part", "SCALE", i["Sun Colour"], col=17)
    b.link(lit.outputs[0], sun_part.inputs["Scale"])
    both = b.vmath("Sun Plus Ambient", "ADD", sun_part.outputs[0], i["Ambient Colour"], col=18)
    dark = b.vmath("Cloud Colour", "SCALE", both.outputs[0], col=19)
    b.link(own_dark.outputs[0], dark.inputs["Scale"])
    # Daylight that comes through the cloud, seen from below: more where it is thin. Far away: that of the average cloud.
    body = b.add("ShaderNodeSeparateXYZ", "Body Values", 1)
    b.link(i["Body"], body.inputs[0])
    excess = b.math("Body Excess", "SUBTRACT", body.outputs[0], b.tree.nodes[owned_name("Density Here")].outputs["Body"], col=12)
    thin_body = b.math("Body Depth", "MULTIPLY", b.math("Body Contrast", "MULTIPLY", excess.outputs[0], body.outputs[1], col=13).outputs[0], near_share, col=14)
    through = b.math("Light Through", "MULTIPLY", b.math("Body Transmittance", "EXPONENT", thin_body.outputs[0], col=15).outputs[0], low, col=16)
    under = b.vmath("Through Part", "SCALE", i["Through Colour"], col=18, scale=through.outputs[0])
    cloud = b.vmath("Cloud Light", "ADD", dark.outputs[0], under.outputs[0], col=19)
    air = b.math("Air Depth", "MULTIPLY", dist.outputs[0], b.math("Air Depth Rate", "MULTIPLY", haze_per_m, -1.0, col=17).outputs[0], col=18)
    haze = b.add("ShaderNodeMix", "Colour", 19, data_type="VECTOR", clamp_factor=True)
    b.link(b.math("Air Transmittance", "EXPONENT", air.outputs[0], col=18).outputs[0], haze.inputs[0])
    b.link(i["Sky Colour"], haze.inputs[4])
    b.link(cloud.outputs[0], haze.inputs[5])
    b.link(haze.outputs[1], go.inputs["Colour"])

    above = b.math("Above Horizon", "GREATER_THAN", dz, 0.0, col=2)  # the sky draws the ground below
    a0 = b.math("Alpha Raw", "MULTIPLY", cover, opacity, col=17, clamp=True)
    a1 = b.math("Alpha", "MULTIPLY", a0.outputs[0], above.outputs[0], col=19, clamp=True)
    b.link(a1.outputs[0], go.inputs["Alpha"])

    # ln of ``celestial_transmittance`` near by; far away, ln of its mean over the pattern, at the slant of the ray. The mean
    # of the light through many patches, not the light through their mean: stars shine between scattered far clouds.
    a = b.math("Celestial Alpha", "MULTIPLY", seen, opacity, col=17, clamp=True).outputs[0]
    kind = b.math("Celestial Kind", "POWER", opacity, THICK_POWER, col=17)
    rate = b.math("Celestial Rate", "MULTIPLY_ADD", b.math("Celestial Thickness", "MULTIPLY", kind.outputs[0], a, col=17).outputs[0], -THICK_DEPTH, col=18)
    rate.inputs[2].default_value = -THIN_DEPTH
    near_depth = b.math("Celestial Depth Near", "MULTIPLY", rate.outputs[0], a, col=18).outputs[0]
    far_depth = b.math("Celestial Depth Slant", "ADD", mean_celestial, b.math("Celestial Slant", "DIVIDE", slant_celestial, root.outputs[0], col=17).outputs[0], col=18).outputs[0]
    depth = b.math("Celestial Depth", "MULTIPLY", settle("Celestial Settled", near_depth, far_depth, 19), above.outputs[0], col=19)
    b.link(depth.outputs[0], go.inputs["Celestial Depth"])
    return group


def _wind_to_vector(speed_ms: float, from_deg: float) -> tuple[float, float]:
    """Metres per second toward which the cloud pattern moves (x east, y north) for wind blowing FROM ``from_deg``."""
    a = math.radians(from_deg)
    return -speed_ms * math.sin(a), -speed_ms * math.cos(a)


def _wind_angle_rad(from_deg: float) -> float:
    to_x, to_y = _wind_to_vector(1.0, from_deg)
    return math.atan2(to_y, to_x)


def runtime_input(b: NodeBuilder, field: str, col: int) -> "bpy.types.NodeSocket":
    """The output of the tree's runtime Attribute node for ``field``, made with ``runtime.runtime_socket`` only if the
    tree has none yet: the world and the clouds share one node per field, and rebuilding the clouds adds no duplicate."""
    node = b.tree.nodes.get(owned_name(f"RT {field}"))
    if node is None or not node.get(OWNED_PROP) or node.bl_idname != "ShaderNodeAttribute" or node.attribute_name != attribute_name(field):
        return runtime_socket(b, field, col)
    return node.outputs["Vector"] if FIELDS[field] == 3 else node.outputs["Fac"]


def layer_sockets(b: NodeBuilder, slot: int, col: int) -> dict:
    """The runtime sockets of layer slot ``slot``: field -> socket."""
    return {field: runtime_input(b, f"cloud{slot}_{field}", col) for field in LAYER_FIELDS}


def celestial_transmittance(alpha: float, opacity: float) -> float:
    """Share (0 to 1) of the sun disc's, moon's and stars' light that passes a layer where it covers ``alpha`` (0 to 1) of
    the sky behind it; ``opacity`` (0 to 1) is that of its kind (``KIND_SHAPE``), the ``alpha`` of its densest parts.

    exp(-(1.3 alpha + 100 alpha^2 opacity^6)): never more than ``1 - alpha``. Thin high cloud (opacity up to 0.6) veils the
    sun. Water cloud (0.85 and up) hides it, in the thinner patches of an overcast too, but not at a wispy edge.
    ``layer_group`` evaluates the same formula in nodes."""
    return math.exp(-(THIN_DEPTH * alpha + THICK_DEPTH * alpha**2 * opacity**THICK_POWER))


def build_clouds(tree: "bpy.types.NodeTree", quality: Quality) -> None:
    """Add (or replace) the cloud layer slots of a sky tree made by ``world_nodes.build_world`` (call it after that
    function: rebuilding the world drops the cloud nodes). Nodes are named ``SkyScape Cloud ...``; the slots composite over
    the ``Sky Colour`` output, highest layer first; the sun disc, stars and moon, dimmed by every layer
    (``celestial_transmittance``), are added last, and the sum feeds the tree's ``Colour`` output. The layers and the moment are read from the runtime values (``layers_runtime``, ``clouds_runtime``), so nothing here depends on the weather."""
    for node in list(tree.nodes):
        if node.get(OWNED_PROP) and node.name.startswith(CLOUD_PREFIX):
            tree.nodes.remove(node)
    current = tree.nodes[owned_name("Sky Colour")].outputs["Colour"]
    result = tree.nodes[owned_name("Outputs")].inputs["Colour"]
    view = tree.nodes[owned_name("View Direction")].outputs["Generated"]
    b = NodeBuilder(tree)
    b._rows = dict.fromkeys(range(30), 20)  # lay cloud nodes out below the sky nodes

    sun = runtime_input(b, "sun_direction", 0)
    sun_col = runtime_input(b, "cloud_sun_rgb", 0)
    ambient = runtime_input(b, "cloud_ambient_rgb", 0)
    # The air in front of far cloud has the sky's colour; under an overcast it lies in the shade and has the deck's.
    air = b.add("ShaderNodeMix", "Cloud Air Colour", 1, data_type="VECTOR", clamp_factor=True)
    b.link(runtime_input(b, "cloud_overcast", 0), air.inputs[0])
    b.link(tree.nodes[owned_name("Sky Colour")].outputs["Colour"], air.inputs[4])
    through = runtime_input(b, "cloud_through_rgb", 0)
    b.link(through, air.inputs[5])

    group = layer_group(quality)
    depth = 0.0  # minus the optical depth of the layers so far, for the light of the sun disc, moon and stars
    for slot in reversed(range(MAX_LAYERS)):  # slots hold the layers lowest first: composite the highest first
        node = b.add("ShaderNodeGroup", f"Cloud Layer {slot}", 2)
        node.node_tree = group
        for name, socket in (("Direction", view), ("Sun Direction", sun), ("Sun Colour", sun_col), ("Ambient Colour", ambient), ("Through Colour", through), ("Sky Colour", air.outputs[1])):
            b.link(socket, node.inputs[name])
        for field, socket in layer_sockets(b, slot, 0).items():
            b.link(socket, node.inputs[_label(field)])
        mix = b.add("ShaderNodeMix", f"Cloud Layer {slot} Mix", 3, data_type="RGBA", blend_type="MIX")
        b.link(node.outputs["Alpha"], mix.inputs["Factor"])
        b.link(current, mix.inputs[6])
        b.link(node.outputs["Colour"], mix.inputs[7])
        current = mix.outputs[2]
        depth = b.math(f"Cloud {slot} Depth", "ADD", node.outputs["Celestial Depth"], depth, col=7).outputs[0]

    passed = b.math("Cloud Celestial Transmittance", "EXPONENT", depth, col=8)
    stars = b.vmath("Cloud Night Light", "SCALE", tree.nodes[owned_name("Night Colour")].outputs[0], col=6, scale=runtime_input(b, "night_factor", 0))
    lights = b.vmath("Cloud Sun And Stars", "ADD", tree.nodes[owned_name("Sun Disc")].outputs[0], stars.outputs[0], col=7)
    lights = b.vmath("Cloud Celestial Light", "ADD", lights.outputs[0], tree.nodes[owned_name("Moon Colour")].outputs[0], col=8)
    dimmed = b.vmath("Cloud Celestial Dimmed", "SCALE", lights.outputs[0], col=9, scale=passed.outputs[0])
    current = b.vmath("Cloud Sky With Celestial", "ADD", current, dimmed.outputs[0], col=10).outputs[0]
    b.link(current, result)  # an input takes one link: this replaces the world's own


def shadow_base_m(layers: Sequence[CloudLayer]) -> float | None:
    """Altitude (metres) of the lowest layer that casts a shadow, where the shadow plane sits; ``None`` when none does."""
    return min((layer.base_altitude_m for layer in layers if layer.kind not in NO_SHADOW_KINDS), default=None)


def layer_distance_m(rise_m: float, sine_elevation: float) -> float:
    """Distance (metres) along a view ray, at ``sine_elevation`` (0 to 1) above the horizontal, to a layer ``rise_m`` metres
    above the viewer that follows the curved Earth. ``layer_group`` evaluates the same formula in nodes. (Taking the
    viewer's own height as 0 in the Earth's radius changes it by less than 0.1%.)"""
    chord = rise_m * (2.0 * EARTH_RADIUS_M + rise_m)
    along = EARTH_RADIUS_M * sine_elevation
    return chord / (along + math.sqrt(along * along + chord))


def slant_cover(mean: float, slant_depth_m: float, sine: float) -> float:
    """Share of a far layer's directions that meet cloud when a ray crosses it at ``sine`` of the angle to the sheet: straight
    through it is ``mean``; at a slant the ray passes more clouds, and their depth hides the gaps. ``slant_depth_m`` is the
    ``far`` runtime value (metres, scaled by the Earth's radius)."""
    return 1.0 - (1.0 - mean) * math.exp(-slant_depth_m / (EARTH_RADIUS_M * sine))


def _mean_density(centre: float, spread: float) -> float:
    """Mean of ``clamp(x, 0, 1)`` for x normally distributed around ``centre`` with standard deviation ``spread``."""

    def above_zero(a: float) -> float:  # mean of max(x, 0) for x around a
        z = a / spread
        return 0.5 * a * (1.0 + math.erf(z / math.sqrt(2.0))) + spread * math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)

    return min(max(above_zero(centre) - above_zero(centre - 1.0), 0.0), 1.0)


def _mean_celestial_transmittance(centre: float, spread: float, opacity: float) -> float:
    """Mean of ``celestial_transmittance`` over a pattern whose density is ``clamp(x, 0, 1)``, x as in ``_mean_density``."""
    total = weights = 0.0
    for k in range(-30, 31):  # +-3 standard deviations
        weight = math.exp(-0.5 * (k / 10.0) ** 2)
        density = min(max(centre + spread * k / 10.0, 0.0), 1.0)
        total += weight * celestial_transmittance(density * opacity, opacity)
        weights += weight
    return total / weights


def _layer_values(layer: CloudLayer, quality: Quality, clock_s: float, sun: Vec3, camera_height_m: float = 0.0) -> dict[str, Vec3]:
    size, stretch, warp, softness, opacity, reach = KIND_SHAPE[layer.kind]
    # Position in the pattern, noise units: (position - wind * clock) turned so that x runs along the wind, over the feature
    # size (streaks: stretched along x), plus where the seed starts. As two rows of a matrix with (x, y, 1).
    angle = _wind_angle_rad(layer.wind_direction_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    size = max(size, 1.0)
    along, across = 1.0 / (size * max(stretch, 1.0)), 1.0 / size
    rows = ((cos_a * along, sin_a * along), (-sin_a * across, cos_a * across))
    to_x, to_y = _wind_to_vector(layer.wind_speed_ms, layer.wind_direction_deg)
    reach_m = layer.thickness_m * reach / max(sun[2], 0.15)
    values: dict[str, Vec3] = {}
    step = []
    for name, (x, y), start in zip(("u", "v"), rows, cloudnoise.seed_offset(layer.seed), strict=True):
        constant = math.fmod(start - (x * to_x + y * to_y) * clock_s, DRIFT_FOLD)  # small numbers keep 32-bit floats exact
        values[name] = (x / cloudnoise.PERIOD, y / cloudnoise.PERIOD, constant / cloudnoise.PERIOD)
        step.append((x * sun[0] + y * sun[1]) * reach_m / cloudnoise.PERIOD)
    altitude = layer.base_altitude_m
    rise = max(altitude - camera_height_m, altitude * MIN_RISE_SHARE)
    thinning = altitude / AIR_SCALE_HEIGHT_M
    haze_per_m = 3.912 / (CLEAR_AIR_KM * 1000.0) * (1.0 - math.exp(-thinning)) / thinning  # Koschmieder, mean over the path
    values["step"] = (step[0], step[1], 0.0)

    # Density = contrast * noise / softness + level, clamped. The noise is close to a normal curve, so the level that puts
    # ``coverage`` of the sky above half density follows from its spread; 3 deviations are all or nothing.
    # The noise is R cos + G sin of the two fields: one pattern turning into another.
    contrast, edge = 2.2, max(softness, 0.02)
    weights = cloudnoise.octave_weights(NOISE_OCTAVES[quality])
    spread = contrast * cloudnoise.SPREAD[4] * math.hypot(*weights) / edge
    centre = 0.5 + spread * _NORMAL.inv_cdf(min(max(layer.coverage, 0.00135), 0.99865))
    turn = clock_s * 0.5 * math.pi / EVOLUTION_SECONDS
    for name, weight, speed, level in (("base", weights[0], 1.0, centre), ("fine", weights[1], FINE_EVOLUTION, 0.0)):
        gain = contrast * weight / edge
        r, g = gain * math.cos(turn * speed), gain * math.sin(turn * speed)
        values[name] = (r, g, level - 0.5 * (r + g))  # the fields are centred on 0.5
    # Thickness: that of the average cloud (the mean of the pattern above half density), and how fast light fades with more.
    rank = _NORMAL.inv_cdf(min(max(layer.coverage, 0.00135), 0.99865))
    values["body"] = (0.5 + spread * (rank + _NORMAL.pdf(rank) / _NORMAL.cdf(rank)), BODY_CONTRAST / spread, 0.0)
    # Far away: the mean density, and how fast the gaps close at a slant: each feature size a ray moves sideways inside the
    # layer's depth is another chance, (1 - mean), to meet cloud (see ``slant_cover``).
    mean = _mean_density(centre, spread)
    slant_m = layer.thickness_m / size * EARTH_RADIUS_M
    slant_depth = -math.log(max(1.0 - mean, 1e-6)) * slant_m
    values["far"] = (mean, slant_depth, FAR_ANGLE_RAD / (size * rise))
    opacity *= min(20.0 * layer.coverage, 1.0)  # a coverage near 0 is a clear sky, whatever the noise
    values["height"] = (layer.thickness_m * EARTH_RADIUS_M, min(HEIGHT_SPAN / HEIGHT_SAMPLES[quality], HEIGHT_STEP) * size, TOP_TAPER / edge)
    celestial = math.log(max(_mean_celestial_transmittance(centre, spread, opacity), 1e-6))
    values["air"] = (haze_per_m, celestial, celestial * slant_m)
    values["sheet"] = (rise, opacity, 2.0 * warp / cloudnoise.PERIOD)
    return values


def layers_runtime(
    layers: Sequence[CloudLayer], quality: Quality, clock_s: float, sun_direction: Vec3, camera_height_m: float = 0.0
) -> dict[str, Vec3]:
    """The runtime values of every layer slot (pure; see ``runtime`` for the fields and units) at cloud clock ``clock_s``
    (seconds) under a sun toward ``sun_direction`` (unit, world axes), seen from ``camera_height_m`` above the scene's zero,
    which is where the layers' altitudes count from. Slots hold the layers lowest first; the slots left
    over are fully transparent."""
    if len(layers) > MAX_LAYERS:
        raise ValueError(f"at most {MAX_LAYERS} cloud layers, got {len(layers)}")
    ordered = sorted(layers, key=lambda layer: layer.base_altitude_m)
    values: dict[str, Vec3] = {}
    for slot in range(MAX_LAYERS):
        fields = _layer_values(ordered[slot], quality, clock_s, sun_direction, camera_height_m) if slot < len(ordered) else {}
        values |= {f"cloud{slot}_{name}": fields.get(name, (0.0, 0.0, 0.0)) for name in LAYER_FIELDS}
    return values


def shadow_layers(layers: Sequence[CloudLayer]) -> list[CloudLayer]:
    """The layers that cast a shadow, lowest first."""
    return sorted((layer for layer in layers if layer.kind not in NO_SHADOW_KINDS), key=lambda layer: layer.base_altitude_m)


def shadow_values(
    layers: Sequence[CloudLayer], quality: Quality, clock_s: float, sun_direction: Vec3, points_m: Sequence[tuple[float, float]]
) -> list[dict]:
    """What the shadow plane's material needs of each shadow-casting layer, lowest first: ``coordinate``, the noise
    coordinate (u, v in repeats) at each of ``points_m`` (east m, north m, on the plane), following the sun
    ray from the plane, at the lowest layer, up to the layer; ``base``, as in ``runtime``; ``opacity``."""
    casting = shadow_layers(layers)
    sun, out = sun_direction, []
    for layer in casting:
        values = _layer_values(layer, quality, clock_s, sun)
        climb = (layer.base_altitude_m - casting[0].base_altitude_m) / max(sun[2], MIN_LIFT_SINE)
        at = [(x + sun[0] * climb, y + sun[1] * climb) for x, y in points_m]
        coordinate = [(*(a * x + b * y + c for a, b, c in (values["u"], values["v"])), 0.0) for x, y in at]
        out.append({"coordinate": coordinate, "base": values["base"], "opacity": values["sheet"][1]})
    return out


def overcast_share(cloud_cover: float) -> float:
    """How much of an overcast's light a cloud cover (0 to 1) makes: near 0 up to half cover, since the sun still reaches the
    ground between the clouds, then rising fast to 1. The exponent is that of Kasten and Czeplak (1980) for sunlight at the ground."""
    return min(max(cloud_cover, 0.0), 1.0) ** 3.4


def clouds_runtime(
    simulated_seconds: float, sun_direction: Vec3, params: AtmosphereParams, cloud_cover: float = 0.0
) -> dict[str, float | tuple]:
    """The clouds' runtime values for a moment (pure: no node or scene is touched; ``runtime.write_runtime`` stores them).

    ``cloud_clock_s`` is the wind and evolution clock in seconds; ``cloud_sun_rgb`` the sunlit cloud colour (linear,
    in the sky's radiance scale): what the Sun lamp gives a white surface facing it, times ``CLOUD_REFLECTANCE``, in the
    sun's colour at its elevation, from the unit ``sun_direction`` (world axes); less under an overcast, whose layers shade each other. ``cloud_ambient_rgb`` is the colour of cloud in shade: lit
    by the whole sky of ``params``, not by the piece of it behind the cloud, and by the sunlit ground, whose light is what makes
    the underside of a cloud grey and not blue. Under an overcast (``cloud_cover``, 0 to 1) the open sky's part goes, and
    the ground is darker. ``cloud_through_rgb`` is the daylight that comes out under cloud of average thickness. ``cloud_overcast`` is ``overcast_share``.
    """
    elevation_rad = math.asin(min(max(sun_direction[2], -1.0), 1.0))
    light = sun_light(math.degrees(elevation_rad), 0.0)
    white = light.irradiance_w_m2 * SUN_WHITE_PER_W_M2
    overcast = overcast_share(cloud_cover)
    ground = white * max(sun_direction[2], 0.0)
    open_sky = sky_mean(params, elevation_rad)
    ambient = tuple(
        0.5 * (1.0 - overcast) * sky + 0.5 * GROUND_ALBEDO * (1.0 - (1.0 - CLOUD_TRANSMITTANCE) * overcast) * (sky + ground * sun)
        for sky, sun in zip(open_sky, light.rgb, strict=True)
    )
    through = tuple(CLOUD_TRANSMITTANCE * (sky + ground * sun) for sky, sun in zip(open_sky, light.rgb, strict=True))
    return {
        "cloud_clock_s": float(simulated_seconds),
        "cloud_sun_rgb": tuple(c * white * CLOUD_REFLECTANCE * (1.0 - overcast) for c in light.rgb),
        "cloud_ambient_rgb": ambient,
        "cloud_through_rgb": through,
        "cloud_overcast": overcast,
    }
