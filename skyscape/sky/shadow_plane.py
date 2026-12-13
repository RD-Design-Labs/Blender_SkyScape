"""Moving cloud shadows: a large invisible plane at cloud altitude whose material casts a partly transparent shadow. Needs bpy.

The material's alpha is built from the same ``SkyScape Cloud Density`` node group the sky shader uses, evaluated where a ray
from the ground toward the sun crosses each shadow-casting layer (the plane stands in for the lowest layer; the others are
reached by shifting along the sun direction), so shadows line up with the clouds overhead and drift with the same wind clock.
Thin high cloud (cirrus, cirrostratus, cirrocumulus) casts no shadow here: the Sun strength already carries its dimming.

The material reads the moment from the user scene's runtime values (``runtime``): the wind clock ``cloud_clock_s`` and
``sun_direction``. Each layer's wind vector and its rise above the plane (``rise_m``) are build-time constants; the shift
along the sun, ``(sx, sy, 0) * rise_m / max(sz, 0.1)``, is computed in nodes. The material is per user scene and the plane
is rendered by that scene, so the View Layer attributes read the right scene's values. Per frame only the plane object
moves (``update_shadow_plane``); no node is written.

The plane keeps its pattern in world coordinates and only its footprint follows the camera, so it never ends.
Units: metres, seconds, degrees at the cloud-model boundary, radians inside nodes.
"""

import math

import bpy

from ..constants import FOR_SCENE_PROP, OWNED_PROP, Quality, owned_name
from .cloud_nodes import EVOLUTION_SECONDS, KIND_SHAPE, NOISE_DETAIL, _wind_angle_rad, _wind_to_vector, density_group
from .cloudmodel import CloudLayer
from .nodebuilder import NodeBuilder
from .runtime import runtime_socket
from .scene_setup import SkyHandle

SHADOW_HALF_SIZE_M = 32000.0  # 64 km across: a low sun throws cloud shadows up to about 30 km
MAX_SUN_OFFSET_M = SHADOW_HALF_SIZE_M - 10000.0  # the camera stays at least 10 km inside the edge
NO_SHADOW_KINDS = ("cirrus", "cirrostratus", "cirrocumulus")
MATERIAL_NAME = owned_name("Cloud Shadow")
BASE_ALTITUDE_PROP = "skyscape_base_altitude_m"  # on the plane: the lowest shadow layer's altitude, metres
MIN_LIFT_SINE = 0.1  # the sun elevation sine below which the shift along the sun stops growing


def shadow_layers(layers: tuple[CloudLayer, ...]) -> list[CloudLayer]:
    """The layers that cast shadows, lowest first."""
    return sorted((layer for layer in layers if layer.kind not in NO_SHADOW_KINDS), key=lambda layer: layer.base_altitude_m)


def _build_material(layers: list[CloudLayer], quality: Quality, user_scene_name: str) -> "bpy.types.Material":
    name = f"{MATERIAL_NAME} {user_scene_name}"  # one per user scene: another scene's sky must keep its own
    old = bpy.data.materials.get(name)
    if old is not None and old.get(OWNED_PROP):
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new(name)
    mat[OWNED_PROP] = True
    mat[FOR_SCENE_PROP] = user_scene_name
    tree = mat.node_tree
    tree.nodes.clear()
    b = NodeBuilder(tree)
    geo = b.add("ShaderNodeNewGeometry", "Position", 0)
    dens = density_group()
    clock = runtime_socket(b, "cloud_clock_s", 0)
    sun = b.add("ShaderNodeSeparateXYZ", "Sun Components", 0)
    b.link(runtime_socket(b, "sun_direction", 0), sun.inputs[0])
    sun_flat = b.add("ShaderNodeCombineXYZ", "Sun Horizontal", 1)  # (sx, sy, 0)
    b.link(sun.outputs["X"], sun_flat.inputs["X"])
    b.link(sun.outputs["Y"], sun_flat.inputs["Y"])
    sz = b.math("Sun Elevation Floor", "MAXIMUM", sun.outputs["Z"], MIN_LIFT_SINE, col=1)
    lift = b.math("Lift", "DIVIDE", 1.0, sz.outputs[0], col=1)  # horizontal metres per metre of height along the sun ray
    evo = b.math("Shadow Evolution", "DIVIDE", clock, EVOLUTION_SECONDS, col=1)
    base_m = layers[0].base_altitude_m if layers else 0.0
    one_minus_total = None
    for idx, layer in enumerate(layers):
        size, stretch, warp, softness, opacity, _reach = KIND_SHAPE[layer.kind]
        rise = b.math(f"Shadow Layer {idx} Rise", "MULTIPLY", lift.outputs[0], layer.base_altitude_m - base_m, col=1)  # rise_m
        shift = b.vmath(f"Shadow Layer {idx} Shift", "SCALE", sun_flat.outputs[0], col=2, scale=rise.outputs[0])
        to_x, to_y = _wind_to_vector(layer.wind_speed_ms, layer.wind_direction_deg)
        wind = b.vmath(f"Shadow Layer {idx} Wind Offset", "SCALE", (to_x, to_y, 0.0), col=2, scale=clock)
        pos = b.vmath(f"Shadow Layer {idx} Position", "ADD", geo.outputs["Position"], shift.outputs[0], col=2)
        node = b.add("ShaderNodeGroup", f"Shadow Layer {idx}", 3)
        node.node_tree = dens
        node[OWNED_PROP] = True
        node.inputs["Feature Size"].default_value = size
        node.inputs["Stretch"].default_value = stretch
        node.inputs["Warp"].default_value = warp
        node.inputs["Softness"].default_value = softness
        node.inputs["Coverage"].default_value = layer.coverage
        node.inputs["Seed"].default_value = (layer.seed % 997) * 1.37
        node.inputs["Wind Angle"].default_value = _wind_angle_rad(layer.wind_direction_deg)
        node.inputs["Detail"].default_value = NOISE_DETAIL[quality]
        b.link(pos.outputs[0], node.inputs["Position"])
        b.link(wind.outputs[0], node.inputs["Wind Offset"])
        b.link(evo.outputs[0], node.inputs["Evolution"])
        alpha = b.math(f"Shadow Layer {idx} Alpha", "MULTIPLY", node.outputs["Density"], opacity, col=4, clamp=True)
        clear = b.math(f"Shadow Layer {idx} Clear", "SUBTRACT", 1.0, alpha.outputs[0], col=5)
        one_minus_total = clear if one_minus_total is None else b.math(
            f"Shadow Layer {idx} Clear Product", "MULTIPLY", one_minus_total.outputs[0], clear.outputs[0], col=6
        )
    transparent = b.add("ShaderNodeBsdfTransparent", "Gap", 7)
    blocker = b.add("ShaderNodeBsdfDiffuse", "Cloud", 7)
    mix = b.add("ShaderNodeMixShader", "Shadow Mix", 8)
    if one_minus_total is None:
        mix.inputs["Fac"].default_value = 0.0
    else:
        total = b.math("Shadow Alpha", "SUBTRACT", 1.0, one_minus_total.outputs[0], col=7, clamp=True)
        b.link(total.outputs[0], mix.inputs["Fac"])
    b.link(transparent.outputs[0], mix.inputs[1])
    b.link(blocker.outputs[0], mix.inputs[2])
    out = b.add("ShaderNodeOutputMaterial", "Output", 9, is_active_output=True)
    b.link(mix.outputs[0], out.inputs["Surface"])
    mat.surface_render_method = "DITHERED"  # EEVEE: stochastic transparency, so the shadow follows the alpha too
    return mat


def build_shadow_plane(handle: SkyHandle, layers: tuple[CloudLayer, ...], quality: Quality = "standard") -> None:
    """Give the handle's shadow plane its material and visibility: camera, reflection and diffuse rays pass through it, shadow rays do not."""
    plane = handle.shadow_plane
    if plane is None:
        return
    casters = shadow_layers(layers)
    mat = _build_material(casters, quality, handle.user_scene.name)
    plane.data.materials.clear()
    plane.data.materials.append(mat)
    plane["skyscape_layer_count"] = len(casters)
    plane[BASE_ALTITUDE_PROP] = casters[0].base_altitude_m if casters else 0.0
    plane.visible_camera = False
    plane.visible_glossy = False
    plane.visible_diffuse = False
    plane.visible_transmission = False
    plane.visible_volume_scatter = False
    plane.visible_shadow = True
    scale = SHADOW_HALF_SIZE_M / 5000.0  # the stock mesh is 10 km square
    plane.scale = (scale, scale, 1.0)
    plane.hide_select = True
    update_shadow_plane(handle, 0.0, (0.0, 0.0, 1.0))


def update_shadow_plane(handle: SkyHandle, simulated_seconds: float, sun_direction: tuple[float, float, float]) -> None:
    """Per-frame: centre the plane under the camera, offset toward the sun by the height of the plane above the camera
    (so shadows reach the ground the camera sees). Moves the object only: the material reads the clock and the sun from
    the runtime values. ``simulated_seconds`` is unused (kept for the per-frame call shape)."""
    plane = handle.shadow_plane
    if plane is None or not plane.data.materials:
        return
    base = plane.get(BASE_ALTITUDE_PROP)  # a built plane has it; without it the plane is left where it is
    if base is None or not plane.get("skyscape_layer_count"):
        return
    base = float(base)
    sx, sy, sz = sun_direction
    lift = 1.0 / max(sz, MIN_LIFT_SINE)
    camera = handle.user_scene.camera
    cx, cy, cz = (camera.matrix_world.translation if camera is not None else (0.0, 0.0, 0.0))
    height = max(base - cz, 0.0)
    ox, oy = sx * lift * height, sy * lift * height
    length = math.hypot(ox, oy)
    if length > MAX_SUN_OFFSET_M:
        ox, oy = ox * MAX_SUN_OFFSET_M / length, oy * MAX_SUN_OFFSET_M / length
    plane.location.x = cx + ox
    plane.location.y = cy + oy
    plane.location.z = base
