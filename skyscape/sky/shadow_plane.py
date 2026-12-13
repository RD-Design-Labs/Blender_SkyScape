"""Moving cloud shadows: a large invisible plane at cloud altitude whose material casts a partly transparent shadow. Needs bpy.

The material's alpha is built from the same ``SkyScape Cloud Density`` node group the sky shader uses, evaluated where a ray
from the ground toward the sun crosses each shadow-casting layer (the plane stands in for the lowest layer; the others are
reached by shifting along the sun direction), so shadows line up with the clouds overhead and drift with the same wind clock.
Thin high cloud (cirrus, cirrostratus, cirrocumulus) casts no shadow here: the Sun strength already carries its dimming.

The plane keeps its pattern in world coordinates and only its footprint follows the camera, so it never ends.
Units: metres, seconds, degrees at the cloud-model boundary, radians inside nodes.
"""

import math

import bpy

from ..constants import FOR_SCENE_PROP, OWNED_PROP, Quality, owned_name
from .cloud_nodes import EVOLUTION_SECONDS, KIND_SHAPE, NOISE_DETAIL, _wind_angle_rad, _wind_to_vector, density_group
from .cloudmodel import CloudLayer
from .nodebuilder import NodeBuilder
from .scene_setup import SkyHandle

SHADOW_HALF_SIZE_M = 32000.0  # 64 km across: a low sun throws cloud shadows up to about 30 km
MAX_SUN_OFFSET_M = SHADOW_HALF_SIZE_M - 10000.0  # the camera stays at least 10 km inside the edge
NO_SHADOW_KINDS = ("cirrus", "cirrostratus", "cirrocumulus")
MATERIAL_NAME = owned_name("Cloud Shadow")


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
    one_minus_total = None
    for idx, layer in enumerate(layers):
        size, stretch, warp, softness, opacity, _reach = KIND_SHAPE[layer.kind]
        shift = b.add("ShaderNodeCombineXYZ", f"Shadow Layer {idx} Shift", 1)
        wind = b.add("ShaderNodeCombineXYZ", f"Shadow Layer {idx} Wind Offset", 1)
        evo = b.add("ShaderNodeValue", f"Shadow Layer {idx} Evolution", 1)
        pos = b.vmath(f"Shadow Layer {idx} Position", "ADD", geo.outputs["Position"], shift.outputs[0], col=2)
        node = b.add("ShaderNodeGroup", f"Shadow Layer {idx}", 3)
        node.node_tree = dens
        node[OWNED_PROP] = True
        node["skyscape_wind_speed_ms"] = layer.wind_speed_ms
        node["skyscape_wind_from_deg"] = layer.wind_direction_deg
        node["skyscape_altitude_m"] = layer.base_altitude_m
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
    """Per-frame: advance the wind clock and evolution, re-aim the layer shifts along the sun, and centre the plane under the camera
    (offset toward the sun by the height of the plane above the camera, so shadows reach the ground the camera sees)."""
    plane = handle.shadow_plane
    if plane is None or not plane.data.materials:
        return
    tree = plane.data.materials[0].node_tree
    sx, sy, sz = sun_direction
    lift = 1.0 / max(sz, 0.1)  # horizontal metres per metre of height along the sun ray
    layer_nodes = sorted(
        (n for n in tree.nodes if n.bl_idname == "ShaderNodeGroup" and n.name.startswith(owned_name("Shadow Layer "))),
        key=lambda n: n["skyscape_altitude_m"],
    )
    if not layer_nodes:
        return
    base = layer_nodes[0]["skyscape_altitude_m"]
    for idx, node in enumerate(layer_nodes):
        to_x, to_y = _wind_to_vector(node["skyscape_wind_speed_ms"], node["skyscape_wind_from_deg"])
        wind = tree.nodes[owned_name(f"Shadow Layer {idx} Wind Offset")]
        wind.inputs["X"].default_value = to_x * simulated_seconds
        wind.inputs["Y"].default_value = to_y * simulated_seconds
        tree.nodes[owned_name(f"Shadow Layer {idx} Evolution")].outputs[0].default_value = simulated_seconds / EVOLUTION_SECONDS
        shift = tree.nodes[owned_name(f"Shadow Layer {idx} Shift")]
        rise = node["skyscape_altitude_m"] - base  # the sun ray crosses this layer this much further along
        shift.inputs["X"].default_value = sx * lift * rise
        shift.inputs["Y"].default_value = sy * lift * rise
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
