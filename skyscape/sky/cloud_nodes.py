"""Procedural cloud layers for the World shader. Needs bpy.

Each layer is a flat sheet at a cloud-base altitude; a view ray meets it at ``P = direction * altitude / direction.z``.
The sheet's density is a domain-warped, 4D (time-evolving) noise field thresholded by coverage. Lit form comes from
sampling the same field a few steps toward the sun (cheap self-shadow), plus a silver edge where thin cloud sits
toward the sun and a darker base where it is thick. Layers composite from the highest down, over the sky, stars and moon
(so thick cloud hides the moon), by ``alpha``.

Node groups (all tagged ``skyscape_owned``):

* ``SkyScape Cloud Density``: Position, Evolution, Wind Offset, Seed, Coverage, Feature Size, Stretch, Wind Angle, Warp,
  Detail, Softness -> Density. One datablock shared by every layer and by the shadow plane of Task 17.
* ``SkyScape Cloud Layer <kind>``: one per cloud kind. Kind-specific shaping is baked in; altitude, thickness, coverage,
  wind, seed, sun and sample count are inputs. Six toward-sun samples always exist; ``Sun Samples`` (1, 3 or 6 by quality)
  weights them, so a tier changes values, never topology.

Per-frame values come from the user's scene, never from node writes (see ``runtime``): each layer's wind offset is its
build-time wind vector (metres per second toward which the pattern moves) times ``cloud_clock_s``, evolution is
``cloud_clock_s / EVOLUTION_SECONDS``, the sun is ``sun_direction`` and the sunlit colour ``cloud_sun_rgb``.
``clouds_runtime`` computes those two cloud values for a moment.

Units: metres, seconds, radians at the node boundary (wind direction in the layer data is degrees FROM, clockwise from north).
"""

import math
from collections.abc import Sequence

import bpy

from ..constants import OWNED_PROP, Quality, owned_name
from .cloudmodel import CloudLayer
from .lighting import sun_light
from .nodebuilder import NodeBuilder
from .runtime import FIELDS, attribute_name, runtime_socket

Vec3 = tuple[float, float, float]

MAX_SUN_SAMPLES = 6
SUN_SAMPLES: dict[str, int] = {"draft": 1, "standard": 3, "high": 6}
NOISE_DETAIL: dict[str, float] = {"draft": 3.0, "standard": 5.0, "high": 7.0}
SUN_GAIN = 5.0  # sunlit cloud radiance added to the shaded colour, in the Nishita node's scale (zenith sky about 2 per channel)
EVOLUTION_SECONDS = 5400.0  # noise W advances by 1 over this much simulated time
DENSITY_GROUP = owned_name("Cloud Density")
CLOUD_PREFIX = owned_name("Cloud ")
CLOUD_KINDS: tuple[str, ...] = (
    "cirrus", "cirrostratus", "cirrocumulus", "altocumulus", "altostratus", "stratocumulus", "stratus", "cumulus"
)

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


def _tagged(group_node) -> None:
    group_node[OWNED_PROP] = True


def density_group() -> "bpy.types.ShaderNodeTree":
    """The shared density field (see module docstring); built once, reused by every layer and the shadow plane."""
    existing = bpy.data.node_groups.get(DENSITY_GROUP)
    if existing is not None and existing.get(OWNED_PROP):
        return existing
    F, V = "NodeSocketFloat", "NodeSocketVector"
    group = _new_group(
        DENSITY_GROUP,
        [
            ("Position", V, (0.0, 0.0, 0.0)), ("Evolution", F, 0.0), ("Wind Offset", V, (0.0, 0.0, 0.0)), ("Seed", F, 0.0),
            ("Coverage", F, 0.5), ("Feature Size", F, 1000.0), ("Stretch", F, 1.0), ("Wind Angle", F, 0.0),
            ("Warp", F, 0.5), ("Detail", F, 4.0), ("Softness", F, 0.3),
        ],
        [("Density", F)],
    )
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 14)
    i = gi.outputs

    moved = b.vmath("Relative Position", "SUBTRACT", i["Position"], i["Wind Offset"], col=1)
    neg_angle = b.math("Negative Angle", "MULTIPLY", i["Wind Angle"], -1.0, col=1)
    rot = b.add("ShaderNodeVectorRotate", "Align With Wind", 2, rotation_type="Z_AXIS")
    b.link(moved.outputs[0], rot.inputs["Vector"])
    b.link(neg_angle.outputs[0], rot.inputs["Angle"])
    sep = b.add("ShaderNodeSeparateXYZ", "Separate", 3)
    b.link(rot.outputs["Vector"], sep.inputs[0])
    along = b.math("Streak Size", "MULTIPLY", i["Feature Size"], i["Stretch"], col=3)
    x_n = b.math("Scaled X", "DIVIDE", sep.outputs["X"], along.outputs[0], col=4)
    y_n = b.math("Scaled Y", "DIVIDE", sep.outputs["Y"], i["Feature Size"], col=4)
    seed_x = b.math("Seed X", "MULTIPLY", i["Seed"], 17.3, col=4)
    seed_y = b.math("Seed Y", "MULTIPLY", i["Seed"], 7.1, col=4)
    px = b.math("Shifted X", "ADD", x_n.outputs[0], seed_x.outputs[0], col=5)
    py = b.math("Shifted Y", "ADD", y_n.outputs[0], seed_y.outputs[0], col=5)
    p3 = b.add("ShaderNodeCombineXYZ", "Pattern Space", 6)
    b.link(px.outputs[0], p3.inputs["X"])
    b.link(py.outputs[0], p3.inputs["Y"])

    warp_noise = b.add("ShaderNodeTexNoise", "Warp Noise", 7, noise_dimensions="3D")
    warp_noise.inputs["Scale"].default_value = 0.6
    warp_detail = b.math("Warp Detail", "MINIMUM", i["Detail"], 2.0, col=6)  # a switched-off sample (Detail 0) skips the extra octaves
    b.link(warp_detail.outputs[0], warp_noise.inputs["Detail"])
    b.link(p3.outputs[0], warp_noise.inputs["Vector"])
    centred = b.vmath("Warp Centred", "SUBTRACT", warp_noise.outputs["Color"], (0.5, 0.5, 0.5), col=8)
    warp_amt = b.math("Warp Amount", "MULTIPLY", i["Warp"], 2.0, col=8)
    scaled = b.vmath("Warp Scaled", "SCALE", centred.outputs[0], col=9)
    b.link(warp_amt.outputs[0], scaled.inputs["Scale"])
    warped = b.vmath("Warped Position", "ADD", p3.outputs[0], scaled.outputs[0], col=10)

    fbm = b.add("ShaderNodeTexNoise", "Cloud Noise", 11, noise_dimensions="4D", noise_type="FBM", normalize=True)
    fbm.inputs["Scale"].default_value = 1.0
    fbm.inputs["Roughness"].default_value = 0.55
    b.link(warped.outputs[0], fbm.inputs["Vector"])
    b.link(i["Evolution"], fbm.inputs["W"])
    b.link(i["Detail"], fbm.inputs["Detail"])

    # The noise is roughly 0.5 +- 0.1: stretch it to +-0.22, then threshold so that about ``Coverage`` of the sky is above
    # it (a normal curve: slope -0.7 per unit of coverage around 0.5); fully covered near 1.
    stretched = b.math("Contrast", "MULTIPLY_ADD", fbm.outputs["Fac"], 2.2, col=12)
    stretched.inputs[2].default_value = -0.6
    thr0 = b.math("Threshold Base", "MULTIPLY_ADD", i["Coverage"], -0.7, col=8)
    thr0.inputs[2].default_value = 0.85
    over = b.math("Overcast Ramp", "MULTIPLY_ADD", i["Coverage"], 6.0, col=8, clamp=True)
    over.inputs[2].default_value = -4.8
    drop = b.math("Overcast Drop", "MULTIPLY", over.outputs[0], 0.35, col=9)
    thr = b.math("Threshold", "SUBTRACT", thr0.outputs[0], drop.outputs[0], col=10)
    diff = b.math("Above Threshold", "SUBTRACT", stretched.outputs[0], thr.outputs[0], col=12)
    soft = b.math("Softness Floor", "MAXIMUM", i["Softness"], 0.02, col=12)
    ramp = b.math("Edge Ramp", "DIVIDE", diff.outputs[0], soft.outputs[0], col=13, clamp=True)
    guard = b.math("Clear Guard", "MULTIPLY", i["Coverage"], 20.0, col=13, clamp=True)
    out = b.math("Density", "MULTIPLY", ramp.outputs[0], guard.outputs[0], col=14, clamp=True)
    b.link(out.outputs[0], go.inputs["Density"])
    return group


def layer_group(kind: str) -> "bpy.types.ShaderNodeTree":
    """The group for one cloud kind (built on first use, then shared by every layer of that kind)."""
    name = owned_name(f"Cloud Layer {kind}")
    existing = bpy.data.node_groups.get(name)
    if existing is not None and existing.get(OWNED_PROP):
        return existing
    size, stretch, warp, softness, opacity, reach = KIND_SHAPE[kind]
    F, V, C = "NodeSocketFloat", "NodeSocketVector", "NodeSocketColor"
    group = _new_group(
        name,
        [
            ("Direction", V, (0.0, 0.0, 1.0)), ("Sun Direction", V, (0.0, 0.0, 1.0)), ("Sun Colour", C, (1.0, 1.0, 1.0, 1.0)),
            ("Ambient Colour", C, (0.3, 0.4, 0.5, 1.0)), ("Altitude", F, 1500.0), ("Thickness", F, 500.0), ("Coverage", F, 0.5),
            ("Wind Offset", V, (0.0, 0.0, 0.0)), ("Wind Angle", F, 0.0), ("Evolution", F, 0.0), ("Seed", F, 0.0),
            ("Sun Samples", F, 3.0), ("Detail", F, 5.0),
        ],
        [("Colour", C), ("Alpha", F)],
    )
    b = NodeBuilder(group)
    gi = b.add("NodeGroupInput", "Inputs", 0)
    go = b.add("NodeGroupOutput", "Outputs", 20)
    i = gi.outputs
    dens = density_group()

    sep = b.add("ShaderNodeSeparateXYZ", "View Components", 1)
    b.link(i["Direction"], sep.inputs[0])
    dz = sep.outputs["Z"]
    dz_safe = b.math("Elevation Floor", "MAXIMUM", dz, 0.02, col=1)
    dist = b.math("Distance To Layer", "DIVIDE", i["Altitude"], dz_safe.outputs[0], col=2)
    hit = b.vmath("Layer Position", "SCALE", i["Direction"], col=3)
    b.link(dist.outputs[0], hit.inputs["Scale"])

    def density_at(tag: str, pos_socket, col: int, detail_socket=None):
        n = b.add("ShaderNodeGroup", f"Density {tag}", col)
        n.node_tree = dens
        _tagged(n)
        n.inputs["Feature Size"].default_value = size
        n.inputs["Stretch"].default_value = stretch
        n.inputs["Warp"].default_value = warp
        n.inputs["Softness"].default_value = softness
        b.link(pos_socket, n.inputs["Position"])
        for sock in ("Evolution", "Wind Offset", "Seed", "Coverage", "Wind Angle"):
            b.link(i[sock], n.inputs[sock])
        b.link(detail_socket if detail_socket is not None else i["Detail"], n.inputs["Detail"])
        return n.outputs["Density"]

    d0 = density_at("Here", hit.outputs[0], 4)

    # Step toward the sun across the sheet: the horizontal part of the sun direction over its elevation, times the reach.
    ssep = b.add("ShaderNodeSeparateXYZ", "Sun Components", 1)
    b.link(i["Sun Direction"], ssep.inputs[0])
    sz = b.math("Sun Elevation Floor", "MAXIMUM", ssep.outputs["Z"], 0.15, col=2)
    reach_m = b.math("Reach", "MULTIPLY", i["Thickness"], reach, col=2)
    sx = b.math("Sun Step X", "DIVIDE", ssep.outputs["X"], sz.outputs[0], col=3)
    sy = b.math("Sun Step Y", "DIVIDE", ssep.outputs["Y"], sz.outputs[0], col=3)
    sxm = b.math("Sun Step X Metres", "MULTIPLY", sx.outputs[0], reach_m.outputs[0], col=4)
    sym = b.math("Sun Step Y Metres", "MULTIPLY", sy.outputs[0], reach_m.outputs[0], col=4)
    step = b.add("ShaderNodeCombineXYZ", "Sun Step", 5)
    b.link(sxm.outputs[0], step.inputs["X"])
    b.link(sym.outputs[0], step.inputs["Y"])
    n_safe = b.math("Samples Floor", "MAXIMUM", i["Sun Samples"], 1.0, col=2)

    total = None
    for k in range(MAX_SUN_SAMPLES):
        frac = b.math(f"Sample {k} Fraction", "DIVIDE", k + 0.5, n_safe.outputs[0], col=5)
        enabled = b.math(f"Sample {k} Enabled", "LESS_THAN", float(k), i["Sun Samples"], col=5)
        off = b.vmath(f"Sample {k} Offset", "SCALE", step.outputs[0], col=6)
        b.link(frac.outputs[0], off.inputs["Scale"])
        pos = b.vmath(f"Sample {k} Position", "ADD", hit.outputs[0], off.outputs[0], col=7)
        # A switched-off sample costs a one-octave noise instead of the full one: the GPU evaluates every node either way.
        detail_k = b.math(f"Sample {k} Detail", "MULTIPLY", i["Detail"], enabled.outputs[0], col=6)
        dk = density_at(f"Sun {k}", pos.outputs[0], 8, detail_k.outputs[0])
        wk = b.math(f"Sample {k} Weighted", "MULTIPLY", dk, enabled.outputs[0], col=9)
        total = wk if total is None else b.math(f"Sample {k} Sum", "ADD", total.outputs[0], wk.outputs[0], col=10)
    mean = b.math("Toward Sun Density", "DIVIDE", total.outputs[0], n_safe.outputs[0], col=11)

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


def build_clouds(world: "bpy.types.World", layers: tuple[CloudLayer, ...], quality: Quality) -> None:
    """Add (or replace) the cloud layers of a world made by ``world_nodes.build_world`` (call it after that function:
    rebuilding the world drops the cloud nodes). Nodes are named ``SkyScape Cloud ...``; the layers composite over the
    ``Moon Add`` output, highest first, and feed the Background colour. Node groups are shared datablocks. Time, sun
    direction and sun colour are read from the runtime values (``clouds_runtime``), so nothing here changes per frame."""
    tree = world.node_tree
    for node in list(tree.nodes):
        if node.get(OWNED_PROP) and node.name.startswith(CLOUD_PREFIX):
            tree.nodes.remove(node)
    base = tree.nodes[owned_name("Moon Add")].outputs[2]
    bg = tree.nodes[owned_name("Background")]
    view = tree.nodes[owned_name("View Direction")].outputs["Generated"]
    b = NodeBuilder(tree)
    b._rows = dict.fromkeys(range(30), 20)  # lay cloud nodes out below the sky nodes

    sun = runtime_input(b, "sun_direction", 0)
    sun_col = runtime_input(b, "cloud_sun_rgb", 0)
    clock = runtime_input(b, "cloud_clock_s", 0)
    evo = b.math("Cloud Evolution", "DIVIDE", clock, EVOLUTION_SECONDS, col=1)
    amb_tint = b.add("ShaderNodeRGB", "Cloud Ambient Colour", 0)
    amb_tint.outputs[0].default_value = (0.8, 0.85, 0.95, 1.0)
    # Shaded cloud takes the sky's own colour in that direction (so twilight glow and night darkness come for free).
    amb = b.vmath("Cloud Ambient From Sky", "MULTIPLY", tree.nodes[owned_name("Sky Colour")].outputs["Colour"], amb_tint.outputs[0], col=1)

    current = base
    for idx in sorted(range(len(layers)), key=lambda k: -layers[k].base_altitude_m):  # highest first
        layer = layers[idx]
        gnode = b.add("ShaderNodeGroup", f"Cloud Layer {idx}", 2)
        gnode.node_tree = layer_group(layer.kind)
        _tagged(gnode)
        gnode.inputs["Altitude"].default_value = layer.base_altitude_m
        gnode.inputs["Thickness"].default_value = layer.thickness_m
        gnode.inputs["Coverage"].default_value = layer.coverage
        gnode.inputs["Seed"].default_value = (layer.seed % 997) * 1.37
        gnode.inputs["Wind Angle"].default_value = _wind_angle_rad(layer.wind_direction_deg)
        gnode.inputs["Sun Samples"].default_value = float(SUN_SAMPLES[quality])
        gnode.inputs["Detail"].default_value = NOISE_DETAIL[quality]
        to_x, to_y = _wind_to_vector(layer.wind_speed_ms, layer.wind_direction_deg)
        wind = b.vmath(f"Cloud Layer {idx} Wind Offset", "SCALE", (to_x, to_y, 0.0), col=1, scale=clock)  # metres moved so far
        b.link(view, gnode.inputs["Direction"])
        b.link(sun, gnode.inputs["Sun Direction"])
        b.link(sun_col, gnode.inputs["Sun Colour"])
        b.link(amb.outputs[0], gnode.inputs["Ambient Colour"])
        b.link(wind.outputs[0], gnode.inputs["Wind Offset"])
        b.link(evo.outputs[0], gnode.inputs["Evolution"])
        mix = b.add("ShaderNodeMix", f"Cloud Layer {idx} Mix", 3, data_type="RGBA", blend_type="MIX")
        b.link(gnode.outputs["Alpha"], mix.inputs["Factor"])
        b.link(current, mix.inputs[6])
        b.link(gnode.outputs["Colour"], mix.inputs[7])
        current = mix.outputs[2]
    for link in list(bg.inputs["Color"].links):
        tree.links.remove(link)
    b.link(current, bg.inputs["Color"])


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
