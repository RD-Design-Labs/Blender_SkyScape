"""Moving cloud shadows: a large invisible plane at cloud altitude whose material casts a partly transparent shadow. Needs bpy.

The material's alpha is built from the same cloud density field the sky shader shows (``cloud_nodes``), evaluated where a ray from the ground toward the sun crosses each shadow-casting layer (the plane
stands in for the lowest layer; the others are reached by shifting along the sun direction), so shadows line up with the
clouds overhead and drift with the same wind clock.
Thin high cloud (cirrus, cirrostratus, cirrocumulus) casts no shadow here: the Sun strength already carries its dimming.

The shader must stay as cheap as it can be: whenever the sun or a cloud moves, EEVEE shades every shadow-map texel the plane
covers. Evaluating noise there hung the GPU driver, and reading the values as View Layer attributes, as the sky does, cost
more than the texture reads. So everything the shader needs sits on the plane's own corners as mesh attributes, written per
frame (``update_shadow_plane``): a layer's noise coordinate is linear across the plane, so interpolating the corners gives it
exactly. Neither time nor weather edits a node.

The plane keeps its pattern in world coordinates and only its footprint follows the camera, so it never ends.
Units: metres, seconds, degrees at the cloud-model boundary, radians inside nodes.
"""

import math

import bpy
import numpy as np

from ..constants import FOR_SCENE_PROP, OWNED_PROP, Quality, owned_name
from .cloud_nodes import MIN_LIFT_SINE, shadow_base_m, shadow_density_group, shadow_layers, shadow_values
from .cloudmodel import CloudLayer
from .nodebuilder import NodeBuilder
from .scene_setup import SkyHandle

SHADOW_HALF_SIZE_M = 32000.0  # 64 km across: a low sun throws cloud shadows up to about 30 km
MAX_SUN_OFFSET_M = SHADOW_HALF_SIZE_M - 10000.0  # the camera stays at least 10 km inside the edge
MATERIAL_NAME = owned_name("Cloud Shadow")
QUALITY_PROP = "skyscape_quality"  # on the material: the tier it was built for
BASE_ALTITUDE_PROP = "skyscape_base_altitude_m"  # on the plane: the lowest shadow layer's altitude, metres


def corner_attribute(slot: int, field: str) -> str:
    """Name of the plane's mesh attribute holding ``field`` of the ``slot``-th shadow-casting layer."""
    return f"skyscape_shadow{slot}_{field}"


def _write_corners(mesh: "bpy.types.Mesh", slot: int, field: str, values) -> None:
    kind, member = ("FLOAT", "value") if field == "opacity" else ("FLOAT_VECTOR", "vector")
    name = corner_attribute(slot, field)
    attribute = mesh.attributes.get(name)
    if attribute is None:
        attribute = mesh.attributes.new(name, kind, "POINT")
    attribute.data.foreach_set(member, np.asarray(values, dtype=np.float32).ravel())


def _material(quality: Quality, slots: int, user_scene_name: str) -> "bpy.types.Material":
    """The shadow material of a user scene for a tier and a number of layer slots, built on first use. One per slot count,
    kept: a layer that casts nothing would cost as much as one that does, and going back to a count compiles nothing."""
    name = f"{MATERIAL_NAME} {user_scene_name} {slots}"  # one set per user scene: another scene's sky must keep its own
    old = bpy.data.materials.get(name)
    if old is not None and old.get(OWNED_PROP):
        if old.get(QUALITY_PROP) == quality:
            return old
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new(name)
    mat[OWNED_PROP] = True
    mat[FOR_SCENE_PROP] = user_scene_name
    mat[QUALITY_PROP] = quality
    tree = mat.node_tree
    tree.nodes.clear()
    b = NodeBuilder(tree)
    group = shadow_density_group()

    def corner(slot: int, field: str) -> "bpy.types.Node":
        return b.add("ShaderNodeAttribute", f"Shadow Layer {slot} {field}", 0, attribute_type="GEOMETRY", attribute_name=corner_attribute(slot, field))

    clear_total = None
    for slot in range(slots):
        node = b.add("ShaderNodeGroup", f"Shadow Layer {slot}", 3)
        node.node_tree = group
        b.link(corner(slot, "coordinate").outputs["Vector"], node.inputs["Coordinate"])
        b.link(corner(slot, "base").outputs["Vector"], node.inputs["Base"])
        opacity = corner(slot, "opacity").outputs["Fac"]
        alpha = b.math(f"Shadow Layer {slot} Alpha", "MULTIPLY", node.outputs["Density"], opacity, col=4)
        clear = b.math(f"Shadow Layer {slot} Clear", "SUBTRACT", 1.0, alpha.outputs[0], col=5)
        clear_total = clear if clear_total is None else b.math(
            f"Shadow Layer {slot} Clear Product", "MULTIPLY", clear_total.outputs[0], clear.outputs[0], col=6
        )
    transparent = b.add("ShaderNodeBsdfTransparent", "Gap", 7)
    blocker = b.add("ShaderNodeBsdfDiffuse", "Cloud", 7)
    mix = b.add("ShaderNodeMixShader", "Shadow Mix", 8)
    total = b.math("Shadow Alpha", "SUBTRACT", 1.0, clear_total.outputs[0], col=7, clamp=True)
    b.link(total.outputs[0], mix.inputs["Fac"])
    b.link(transparent.outputs[0], mix.inputs[1])
    b.link(blocker.outputs[0], mix.inputs[2])
    out = b.add("ShaderNodeOutputMaterial", "Output", 9, is_active_output=True)
    b.link(mix.outputs[0], out.inputs["Surface"])
    mat.surface_render_method = "DITHERED"  # EEVEE: stochastic transparency, so the shadow follows the alpha too
    return mat


def _drop_materials(user_scene_name: str) -> None:
    for mat in [m for m in bpy.data.materials if m.get(OWNED_PROP) and m.get(FOR_SCENE_PROP) == user_scene_name]:
        bpy.data.materials.remove(mat)


def build_shadow_plane(handle: SkyHandle, layers: tuple[CloudLayer, ...], quality: Quality = "standard") -> None:
    """Give the handle's shadow plane a fresh material and its visibility (camera, reflection and diffuse rays pass
    through it, shadow rays do not), then set it for ``layers``."""
    plane = handle.shadow_plane
    if plane is None:
        return
    _drop_materials(handle.user_scene.name)
    plane.data.materials.clear()
    plane.data.materials.append(_material(quality, max(len(shadow_layers(layers)), 1), handle.user_scene.name))
    plane.visible_camera = False
    plane.visible_glossy = False
    plane.visible_diffuse = False
    plane.visible_transmission = False
    plane.visible_volume_scatter = False
    scale = SHADOW_HALF_SIZE_M / 5000.0  # the stock mesh is 10 km square
    plane.scale = (scale, scale, 1.0)
    plane.hide_select = True
    set_shadow_layers(handle, layers, quality)
    update_shadow_plane(handle, layers, quality, 0.0, (0.0, 0.0, 1.0))


def shadow_plane_is_current(handle: SkyHandle, quality: Quality) -> bool:
    """True when the plane already has a material ``build_shadow_plane`` would make for ``quality``."""
    plane = handle.shadow_plane
    mat = plane.data.materials[0] if plane is not None and plane.data.materials else None
    return mat is not None and bool(mat.get(OWNED_PROP)) and mat.get(QUALITY_PROP) == quality


def set_shadow_layers(handle: SkyHandle, layers: tuple[CloudLayer, ...], quality: Quality) -> None:
    """Point a built plane at a set of layers: the altitude it sits at, the material with as many slots as they need, and no
    shadow at all (nothing for the shadow pass to draw) when none casts one. ``update_shadow_plane`` writes the layers themselves."""
    plane = handle.shadow_plane
    if plane is None:
        return
    base, count = shadow_base_m(layers), len(shadow_layers(layers))
    if count:
        mat = _material(quality, count, handle.user_scene.name)
        if plane.data.materials[0] != mat:
            plane.data.materials[0] = mat
    if plane.get("skyscape_layer_count") != count:
        plane["skyscape_layer_count"] = count
    if plane.get(BASE_ALTITUDE_PROP) != (base or 0.0):
        plane[BASE_ALTITUDE_PROP] = base or 0.0
    if plane.visible_shadow != (count > 0):
        plane.visible_shadow = count > 0


def update_shadow_plane(
    handle: SkyHandle,
    layers: tuple[CloudLayer, ...],
    quality: Quality,
    simulated_seconds: float,
    sun_direction: tuple[float, float, float],
) -> None:
    """Per-frame: centre the plane under the camera, offset toward the sun by the height of the plane above the camera
    (so shadows reach the ground the camera sees), and write the pattern of ``layers`` at the cloud clock
    ``simulated_seconds`` on its corners."""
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
    mesh, half = plane.data, 5000.0 * plane.scale.x
    corners = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", corners)
    points = [(plane.location.x + x / 5000.0 * half, plane.location.y + y / 5000.0 * half) for x, y in corners.reshape(-1, 3)[:, :2].tolist()]
    for slot, values in enumerate(shadow_values(layers, quality, simulated_seconds, sun_direction, points)):
        _write_corners(mesh, slot, "coordinate", values["coordinate"])
        _write_corners(mesh, slot, "base", [values["base"]] * len(points))
        _write_corners(mesh, slot, "opacity", [values["opacity"]] * len(points))
    mesh.update()
