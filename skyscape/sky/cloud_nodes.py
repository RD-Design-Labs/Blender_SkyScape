"""Cloud layers for the World shader. Needs bpy.

Each layer is a flat sheet at a cloud-base altitude; a view ray meets it at ``P = direction * altitude / direction.z``.
The sheet's density is a domain-warped, time-evolving noise field thresholded by coverage, read from the precomputed
``cloudnoise`` texture (no noise is evaluated in the shader). Lit form comes from sampling the same field a few steps
toward the sun (cheap self-shadow), plus a silver edge where thin cloud sits toward the sun and a darker base where it is
thick. Layers composite from the highest down, over the sky, stars and moon (so thick cloud hides the moon), by ``alpha``.

Node groups (all tagged ``skyscape_owned``), one set per quality tier, shared by every world and shadow material:

* ``SkyScape Cloud Density <quality>``: Position and the layer's values -> Density. ``... Soft`` leaves out the fine
  octaves, for the samples toward the sun and for shadows on the ground, where they cannot be seen.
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

import bpy

from ..constants import OWNED_PROP, Quality, owned_name
from . import cloudnoise
from .cloudmodel import MAX_LAYERS, CloudLayer
from .lighting import sun_light
from .nodebuilder import NodeBuilder
from .runtime import FIELDS, LAYER_FIELDS, attribute_name, runtime_socket

Vec3 = tuple[float, float, float]

SUN_SAMPLES: dict[str, int] = {"draft": 1, "standard": 3, "high": 6}
NOISE_OCTAVES: dict[str, int] = {"draft": 4, "standard": 6, "high": 8}  # the octave count whose contrast each tier keeps
FINE_DETAIL: dict[str, bool] = {"draft": False, "standard": True, "high": True}
SUN_GAIN = 5.0  # sunlit cloud radiance added to the shaded colour, in the Nishita node's scale (zenith sky about 2 per channel)
EVOLUTION_SECONDS = 5400.0  # the pattern has become an unrelated one after this much simulated time
FINE_EVOLUTION = 3.0  # small features evolve this much faster
WARP_SCALE = 0.6  # noise units of the warp field per unit of the cloud field
NOISE_IMAGE = owned_name("Cloud Noise")
DENSITY_GROUP = owned_name("Cloud Density")
LAYER_GROUP = owned_name("Cloud Layer")
CLOUD_PREFIX = owned_name("Cloud ")
CLOUD_KINDS: tuple[str, ...] = (
    "cirrus", "cirrostratus", "cirrocumulus", "altocumulus", "altostratus", "stratocumulus", "stratus", "cumulus"
)
NO_SHADOW_KINDS = ("cirrus", "cirrostratus", "cirrocumulus")  # thin high cloud: the Sun strength already carries its dimming

# kind: (feature size m, streak stretch, warp, softness, opacity, sun-reach fraction of thickness)
KIND_SHAPE: dict[str, tuple[float, float, float, float, float, float]] = {
    "cirrus": (5000.0, 6.0, 0.9, 0.45, 0.55, 0.3),
    "cirrostratus": (20000.0, 1.5, 0.4, 0.9, 0.45, 0.2),
    "cirrocumulus": (600.0, 1.2, 0.5, 0.3, 0.6, 0.3),
    "altocumulus": (1400.0, 1.3, 0.6, 0.3, 0.85, 0.6),
    "altostratus": (15000.0, 1.3, 0.5, 0.9, 0.9, 0.4),
    "stratocumulus": (2500.0, 1.2, 0.6, 0.28, 0.95, 0.6),
    "stratus": (18000.0, 1.2, 0.4, 0.8, 0.95, 0.3),
    "cumulus": (1100.0, 1.0, 0.7, 0.22, 1.0, 1.0),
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


def noise_image() -> "bpy.types.Image":
    """The tileable cloud noise (``cloudnoise.build_noise``) as an owned float image, filled once per session."""
    size = cloudnoise.SIZE
    image = bpy.data.images.get(NOISE_IMAGE)
    if image is not None and image.get(OWNED_PROP) and tuple(image.size) == (size, size):
        if noise_is_filled(image):
            return image
    else:
        image = bpy.data.images.new(NOISE_IMAGE, size, size, alpha=True, float_buffer=True, is_data=True)
        image[OWNED_PROP] = True
    # before the pixels: changing these afterwards regenerates (blanks) the image
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"  # alpha is a fourth noise field, never opacity
    image.generated_color = (0.0, 0.0, 0.0, 0.0)
    image.pixels.foreach_set(cloudnoise.build_noise().ravel())
    image.update()
    _noise_filled[image.session_uid] = image.as_pointer()
    return image


_V3 = "NodeSocketVector"
_LAYER_INPUTS = [(name.capitalize(), _V3, (0.0, 0.0, 0.0)) for name in LAYER_FIELDS]


def density_group(quality: Quality, soft: bool = False) -> "bpy.types.ShaderNodeTree":
    """The density field at a position (see module docstring); built once per tier. ``soft`` leaves out the fine octaves."""
    fine = FINE_DETAIL[quality] and not soft
    name = f"{DENSITY_GROUP} {quality}{'' if fine or not FINE_DETAIL[quality] else ' Soft'}"
    image = noise_image()
    existing = bpy.data.node_groups.get(name)
    if existing is not None and existing.get(OWNED_PROP):
        return existing
    group = _new_group(name, [("Position", _V3, (0.0, 0.0, 0.0)), ("Clock", "NodeSocketFloat", 0.0), *_LAYER_INPUTS], [("Density", "NodeSocketFloat")])
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 14)
    i = gi.outputs

    def split(tag: str, col: int = 1):
        node = b.add("ShaderNodeSeparateXYZ", f"{tag} Values", col)
        b.link(i[tag], node.inputs[0])
        return node.outputs

    size, stretch, warp = split("Pattern")
    _altitude, coverage, softness = split("Sheet")
    _wx, _wy, angle = split("Wind")
    offset_x, offset_y, _rise = split("Offset")

    # Position in noise units, x along the wind. z is unused from here on (the wind value's z is its angle).
    drift = b.vmath("Wind Drift", "SCALE", i["Wind"], col=1, scale=i["Clock"])
    moved = b.vmath("Relative Position", "SUBTRACT", i["Position"], drift.outputs[0], col=2)
    rot = b.add("ShaderNodeVectorRotate", "Align With Wind", 3, rotation_type="Z_AXIS", invert=True)
    b.link(moved.outputs[0], rot.inputs["Vector"])
    b.link(angle, rot.inputs["Angle"])
    sep = b.add("ShaderNodeSeparateXYZ", "Separate", 4)
    b.link(rot.outputs["Vector"], sep.inputs[0])
    size_safe = b.math("Feature Size Floor", "MAXIMUM", size, 1.0, col=2)
    streak = b.math("Streak Size", "MULTIPLY", size_safe.outputs[0], b.math("Stretch Floor", "MAXIMUM", stretch, 1.0, col=2).outputs[0], col=3)
    p = b.add("ShaderNodeCombineXYZ", "Pattern Space", 6)
    for axis, along, start in (("X", streak, offset_x), ("Y", size_safe, offset_y)):
        scaled = b.math(f"Scaled {axis}", "DIVIDE", sep.outputs[axis], along.outputs[0], col=5)
        b.link(b.math(f"Shifted {axis}", "ADD", scaled.outputs[0], start, col=5).outputs[0], p.inputs[axis])

    def read(tag: str, position, scale: float, col: int):
        """The noise image at ``position`` (noise units) x ``scale``; it repeats by itself."""
        uv = b.vmath(f"{tag} Coordinate", "SCALE", position, col=col, scale=scale / cloudnoise.PERIOD)
        tex = b.add("ShaderNodeTexImage", f"{tag} Noise", col + 1, image=image, interpolation="Linear", extension="REPEAT")
        b.link(uv.outputs[0], tex.inputs["Vector"])
        return tex

    warp_tex = read("Warp", p.outputs[0], WARP_SCALE, 6)
    warp_rgb = b.add("ShaderNodeSeparateColor", "Warp Channels", 8)
    b.link(warp_tex.outputs["Color"], warp_rgb.inputs[0])
    warp_xy = b.add("ShaderNodeCombineXYZ", "Warp Vector", 8)
    b.link(warp_rgb.outputs["Blue"], warp_xy.inputs["X"])
    b.link(warp_tex.outputs["Alpha"], warp_xy.inputs["Y"])
    centred = b.vmath("Warp Centred", "SUBTRACT", warp_xy.outputs[0], (0.5, 0.5, 0.0), col=8)
    amount = b.math("Warp Amount", "MULTIPLY", warp, 2.0, col=8)
    warped = b.vmath("Warped Position", "ADD", p.outputs[0], b.vmath("Warp Scaled", "SCALE", centred.outputs[0], col=9, scale=amount.outputs[0]).outputs[0], col=9)

    def evolving(tag: str, scale: float, speed: float):
        """R cos(angle) + G sin(angle) of the centred fields: one pattern turning into another at constant contrast."""
        turn = b.math(f"{tag} Evolution", "MULTIPLY", i["Clock"], speed * 0.5 * math.pi / EVOLUTION_SECONDS, col=9)
        way = b.add("ShaderNodeCombineXYZ", f"{tag} Evolution Direction", 10)
        b.link(b.math(f"{tag} Evolution Cosine", "COSINE", turn.outputs[0], col=9).outputs[0], way.inputs["X"])
        b.link(b.math(f"{tag} Evolution Sine", "SINE", turn.outputs[0], col=9).outputs[0], way.inputs["Y"])
        field = b.vmath(f"{tag} Centred", "SUBTRACT", read(tag, warped.outputs[0], scale, 10).outputs["Color"], (0.5, 0.5, 0.0), col=11)
        return b.vmath(f"{tag} Field", "DOT_PRODUCT", field.outputs[0], way.outputs[0], col=12).outputs["Value"]

    base_weight, fine_weight = cloudnoise.octave_weights(NOISE_OCTAVES[quality])
    noise = b.math("Base Weighted", "MULTIPLY_ADD", evolving("Base", 1.0, 1.0), base_weight, col=12)
    noise.inputs[2].default_value = 0.5
    if fine:
        coarse = noise
        noise = b.math("Fine Weighted", "MULTIPLY_ADD", evolving("Fine", float(cloudnoise.FINE_SCALE), FINE_EVOLUTION), fine_weight, col=12)
        b.link(coarse.outputs[0], noise.inputs[2])

    # The noise is roughly 0.5 +- 0.1: stretch it to +-0.22, then threshold so that about ``Coverage`` of the sky is above
    # it (a normal curve: slope -0.7 per unit of coverage around 0.5); fully covered near 1.
    stretched = b.math("Contrast", "MULTIPLY_ADD", noise.outputs[0], 2.2, col=12)
    stretched.inputs[2].default_value = -0.6
    thr0 = b.math("Threshold Base", "MULTIPLY_ADD", coverage, -0.7, col=8)
    thr0.inputs[2].default_value = 0.85
    over = b.math("Overcast Ramp", "MULTIPLY_ADD", coverage, 6.0, col=8, clamp=True)
    over.inputs[2].default_value = -4.8
    drop = b.math("Overcast Drop", "MULTIPLY", over.outputs[0], 0.35, col=9)
    thr = b.math("Threshold", "SUBTRACT", thr0.outputs[0], drop.outputs[0], col=10)
    diff = b.math("Above Threshold", "SUBTRACT", stretched.outputs[0], thr.outputs[0], col=12)
    edge = b.math("Softness Floor", "MAXIMUM", softness, 0.02, col=12)
    ramp = b.math("Edge Ramp", "DIVIDE", diff.outputs[0], edge.outputs[0], col=13, clamp=True)
    guard = b.math("Clear Guard", "MULTIPLY", coverage, 20.0, col=13, clamp=True)
    out = b.math("Density", "MULTIPLY", ramp.outputs[0], guard.outputs[0], col=14, clamp=True)
    b.link(out.outputs[0], go.inputs["Density"])
    return group


def add_density(b: NodeBuilder, tag: str, group, position, clock, layer: Sequence, col: int):
    """A ``density_group`` node reading ``layer`` (sockets in ``LAYER_FIELDS`` order) at ``position``; its Density output."""
    node = b.add("ShaderNodeGroup", tag, col)
    node.node_tree = group
    b.link(position, node.inputs["Position"])
    b.link(clock, node.inputs["Clock"])
    for field, socket in zip(LAYER_FIELDS, layer, strict=True):
        b.link(socket, node.inputs[field.capitalize()])
    return node.outputs["Density"]


def layer_group(quality: Quality) -> "bpy.types.ShaderNodeTree":
    """The group of one cloud layer at a quality tier (built on first use, then shared by every slot of every world)."""
    here, toward_sun = density_group(quality), density_group(quality, soft=True)
    name = f"{LAYER_GROUP} {quality}"
    existing = bpy.data.node_groups.get(name)
    if existing is not None and existing.get(OWNED_PROP):
        return existing
    F, V, C = "NodeSocketFloat", _V3, "NodeSocketColor"
    group = _new_group(
        name,
        [
            ("Direction", V, (0.0, 0.0, 1.0)), ("Sun Direction", V, (0.0, 0.0, 1.0)), ("Sun Colour", C, (1.0, 1.0, 1.0, 1.0)),
            ("Ambient Colour", C, (0.3, 0.4, 0.5, 1.0)), ("Clock", F, 0.0), *_LAYER_INPUTS,
        ],
        [("Colour", C), ("Alpha", F)],
    )
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 20)
    i = gi.outputs
    layer = [i[field.capitalize()] for field in LAYER_FIELDS]
    sheet = b.add("ShaderNodeSeparateXYZ", "Sheet Values", 1)
    b.link(i["Sheet"], sheet.inputs[0])
    light = b.add("ShaderNodeSeparateXYZ", "Light Values", 1)
    b.link(i["Light"], light.inputs[0])
    altitude, (reach_m, opacity, _shadow) = sheet.outputs[0], light.outputs

    sep = b.add("ShaderNodeSeparateXYZ", "View Components", 1)
    b.link(i["Direction"], sep.inputs[0])
    dz = sep.outputs["Z"]
    dz_safe = b.math("Elevation Floor", "MAXIMUM", dz, 0.02, col=1)
    dist = b.math("Distance To Layer", "DIVIDE", altitude, dz_safe.outputs[0], col=2)
    hit = b.vmath("Layer Position", "SCALE", i["Direction"], col=3, scale=dist.outputs[0])
    d0 = add_density(b, "Density Here", here, hit.outputs[0], i["Clock"], layer, 4)

    # Step toward the sun across the sheet: the horizontal part of the sun direction over its elevation, times the reach.
    ssep = b.add("ShaderNodeSeparateXYZ", "Sun Components", 1)
    b.link(i["Sun Direction"], ssep.inputs[0])
    sz = b.math("Sun Elevation Floor", "MAXIMUM", ssep.outputs["Z"], 0.15, col=2)
    per_height = b.math("Reach Over Elevation", "DIVIDE", reach_m, sz.outputs[0], col=2)
    step = b.vmath("Sun Step", "SCALE", i["Sun Direction"], col=3, scale=per_height.outputs[0])  # its z is unused by the density

    samples = SUN_SAMPLES[quality]
    total = None
    for k in range(samples):
        pos = b.vmath(f"Sample {k} Offset", "MULTIPLY_ADD", step.outputs[0], ((k + 0.5) / samples,) * 3, col=6)
        b.link(hit.outputs[0], pos.inputs[2])
        dk = add_density(b, f"Density Sun {k}", toward_sun, pos.outputs[0], i["Clock"], layer, 8)
        total = dk if total is None else b.math(f"Sample {k} Sum", "ADD", total, dk, col=10).outputs[0]
    mean = b.math("Toward Sun Density", "DIVIDE", total, float(samples), col=11)

    # Lighting: shade falls off with the cloud between here and the sun, and with own thickness (powder / dark base).
    tau_a = b.math("Optical Depth Sun", "MULTIPLY", mean.outputs[0], 3.0, col=12)
    tau_b = b.math("Optical Depth Own", "MULTIPLY", d0, 0.6, col=12)
    tau = b.math("Optical Depth", "ADD", tau_a.outputs[0], tau_b.outputs[0], col=13)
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
    own_dark = b.math("Base Darkening", "MULTIPLY_ADD", own2.outputs[0], -0.45, col=14)
    own_dark.inputs[2].default_value = 1.0
    sun_part = b.vmath("Sun Part", "SCALE", i["Sun Colour"], col=17)
    b.link(lit.outputs[0], sun_part.inputs["Scale"])
    both = b.vmath("Sun Plus Ambient", "ADD", sun_part.outputs[0], i["Ambient Colour"], col=18)
    dark = b.vmath("Colour", "SCALE", both.outputs[0], col=19)
    b.link(own_dark.outputs[0], dark.inputs["Scale"])
    b.link(dark.outputs[0], go.inputs["Colour"])

    fade = b.math("Horizon Fade", "MULTIPLY_ADD", dz, 1.0 / 0.13, col=2, clamp=True)
    fade.inputs[2].default_value = -0.02 / 0.13
    a0 = b.math("Alpha Raw", "MULTIPLY", d0, opacity, col=17, clamp=True)
    a1 = b.math("Alpha", "MULTIPLY", a0.outputs[0], fade.outputs[0], col=19, clamp=True)
    b.link(a1.outputs[0], go.inputs["Alpha"])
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


def layer_sockets(b: NodeBuilder, slot: int, col: int) -> list:
    """The runtime sockets of layer slot ``slot``, in ``LAYER_FIELDS`` order."""
    return [runtime_input(b, f"cloud{slot}_{field}", col) for field in LAYER_FIELDS]


def build_clouds(tree: "bpy.types.NodeTree", quality: Quality) -> None:
    """Add (or replace) the cloud layer slots of a sky tree made by ``world_nodes.build_world`` (call it after that
    function: rebuilding the world drops the cloud nodes). Nodes are named ``SkyScape Cloud ...``; the slots composite over
    the ``Moon Add`` output, highest layer first, and feed the tree's ``Colour`` output. The layers and the moment are read
    from the runtime values (``layers_runtime``, ``clouds_runtime``), so nothing here depends on the weather."""
    for node in list(tree.nodes):
        if node.get(OWNED_PROP) and node.name.startswith(CLOUD_PREFIX):
            tree.nodes.remove(node)
    current = tree.nodes[owned_name("Moon Add")].outputs[2]
    result = tree.nodes[owned_name("Outputs")].inputs["Colour"]
    view = tree.nodes[owned_name("View Direction")].outputs["Generated"]
    b = NodeBuilder(tree)
    b._rows = dict.fromkeys(range(30), 20)  # lay cloud nodes out below the sky nodes

    sun = runtime_input(b, "sun_direction", 0)
    sun_col = runtime_input(b, "cloud_sun_rgb", 0)
    clock = runtime_input(b, "cloud_clock_s", 0)
    amb_tint = b.add("ShaderNodeRGB", "Cloud Ambient Colour", 0)
    amb_tint.outputs[0].default_value = (0.8, 0.85, 0.95, 1.0)
    # Shaded cloud takes the sky's own colour in that direction (so twilight glow and night darkness come for free).
    amb = b.vmath("Cloud Ambient From Sky", "MULTIPLY", tree.nodes[owned_name("Sky Colour")].outputs["Colour"], amb_tint.outputs[0], col=1)

    group = layer_group(quality)
    for slot in reversed(range(MAX_LAYERS)):  # slots hold the layers lowest first: composite the highest first
        node = b.add("ShaderNodeGroup", f"Cloud Layer {slot}", 2)
        node.node_tree = group
        for name, socket in (("Direction", view), ("Sun Direction", sun), ("Sun Colour", sun_col), ("Ambient Colour", amb.outputs[0]), ("Clock", clock)):
            b.link(socket, node.inputs[name])
        for field, socket in zip(LAYER_FIELDS, layer_sockets(b, slot, 0), strict=True):
            b.link(socket, node.inputs[field.capitalize()])
        mix = b.add("ShaderNodeMix", f"Cloud Layer {slot} Mix", 3, data_type="RGBA", blend_type="MIX")
        b.link(node.outputs["Alpha"], mix.inputs["Factor"])
        b.link(current, mix.inputs[6])
        b.link(node.outputs["Colour"], mix.inputs[7])
        current = mix.outputs[2]
    b.link(current, result)  # an input takes one link: this replaces the world's own


def shadow_base_m(layers: Sequence[CloudLayer]) -> float | None:
    """Altitude (metres) of the lowest layer that casts a shadow, where the shadow plane sits; ``None`` when none does."""
    return min((layer.base_altitude_m for layer in layers if layer.kind not in NO_SHADOW_KINDS), default=None)


def layers_runtime(layers: Sequence[CloudLayer]) -> dict[str, tuple]:
    """The runtime values of every layer slot for a set of layers (pure; see ``runtime`` for the fields and units). Slots
    hold the layers lowest first; the slots left over have coverage 0."""
    if len(layers) > MAX_LAYERS:
        raise ValueError(f"at most {MAX_LAYERS} cloud layers, got {len(layers)}")
    base = shadow_base_m(layers)
    values: dict[str, tuple] = {}
    ordered = sorted(layers, key=lambda layer: layer.base_altitude_m)
    for slot in range(MAX_LAYERS):
        if slot >= len(ordered):
            fields = ((1000.0, 1.0, 0.0), (1000.0, 0.0, 1.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        else:
            layer = ordered[slot]
            size, stretch, warp, softness, opacity, reach = KIND_SHAPE[layer.kind]
            casts = layer.kind not in NO_SHADOW_KINDS
            to_x, to_y = _wind_to_vector(layer.wind_speed_ms, layer.wind_direction_deg)
            fields = (
                (size, stretch, warp),
                (layer.base_altitude_m, layer.coverage, softness),
                (layer.thickness_m * reach, opacity, opacity if casts else 0.0),
                (to_x, to_y, _wind_angle_rad(layer.wind_direction_deg)),
                (*cloudnoise.seed_offset(layer.seed), layer.base_altitude_m - base if casts else 0.0),
            )
        values |= {f"cloud{slot}_{name}": value for name, value in zip(LAYER_FIELDS, fields, strict=True)}
    return values


def clouds_runtime(simulated_seconds: float, sun_direction: Vec3) -> dict[str, float | tuple]:
    """The clouds' runtime values for a moment (pure: no node or scene is touched; ``runtime.write_runtime`` stores them).

    ``cloud_clock_s`` is the wind and evolution clock in seconds; ``cloud_sun_rgb`` the sunlit cloud colour (linear,
    in the sky's radiance scale): the beam (W/m2 / 1000, capped at 1.2) times ``SUN_GAIN`` times the sun's colour at
    its elevation, from the unit ``sun_direction`` (world axes). The shaded colour follows the sky itself.
    """
    elevation_deg = math.degrees(math.asin(min(max(sun_direction[2], -1.0), 1.0)))
    light = sun_light(elevation_deg, 0.0)
    beam = min(light.irradiance_w_m2 / 1000.0, 1.2) * SUN_GAIN
    r, g, bl = light.rgb
    return {"cloud_clock_s": float(simulated_seconds), "cloud_sun_rgb": (r * beam, g * beam, bl * beam)}
