"""Moving cloud shadows: a large invisible plane at cloud altitude whose material casts a partly transparent shadow. Needs bpy.

The material's alpha is built from the same cloud density groups the sky shader uses (``cloud_nodes``: reads of the
precomputed noise texture), evaluated where a ray from the ground toward the sun crosses each shadow-casting layer (the plane
stands in for the lowest layer; the others are reached by shifting along the sun direction), so shadows line up with the
clouds overhead and drift with the same wind clock. It must stay cheap: the shadow pass shades every shadow-map texel the
plane covers, and evaluating noise there hung the GPU driver.
Thin high cloud (cirrus, cirrostratus, cirrocumulus) casts no shadow here: the Sun strength already carries its dimming.

The material has a slot per cloud layer and reads everything from the user scene's runtime values (``runtime``): the wind
clock, the sun direction and each layer's values, among them its rise above the plane. The shift along the sun,
``(sx, sy, 0) * rise_m / max(sz, 0.1)``, is computed in nodes. The material is per user scene and the plane is rendered by
that scene, so the View Layer attributes read the right scene's values. Neither time nor weather writes a node; per frame
only the plane object moves (``update_shadow_plane``).

The plane keeps its pattern in world coordinates and only its footprint follows the camera, so it never ends.
Units: metres, seconds, degrees at the cloud-model boundary, radians inside nodes.
"""

import math

import bpy

from ..constants import FOR_SCENE_PROP, OWNED_PROP, Quality, owned_name
from .cloud_nodes import NO_SHADOW_KINDS, add_density, density_group, layer_sockets, layers_runtime, shadow_base_m
from .cloudmodel import MAX_LAYERS, CloudLayer
from .nodebuilder import NodeBuilder
from .runtime import LAYER_FIELDS, runtime_socket, write_runtime
from .scene_setup import SkyHandle

SHADOW_HALF_SIZE_M = 32000.0  # 64 km across: a low sun throws cloud shadows up to about 30 km
MAX_SUN_OFFSET_M = SHADOW_HALF_SIZE_M - 10000.0  # the camera stays at least 10 km inside the edge
MATERIAL_NAME = owned_name("Cloud Shadow")
QUALITY_PROP = "skyscape_quality"  # on the material: the tier it was built for
BASE_ALTITUDE_PROP = "skyscape_base_altitude_m"  # on the plane: the lowest shadow layer's altitude, metres
MIN_LIFT_SINE = 0.1  # the sun elevation sine below which the shift along the sun stops growing


def _build_material(quality: Quality, user_scene_name: str) -> "bpy.types.Material":
    name = f"{MATERIAL_NAME} {user_scene_name}"  # one per user scene: another scene's sky must keep its own
    old = bpy.data.materials.get(name)
    if old is not None and old.get(OWNED_PROP):
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new(name)
    mat[OWNED_PROP] = True
    mat[FOR_SCENE_PROP] = user_scene_name
    mat[QUALITY_PROP] = quality
    tree = mat.node_tree
    tree.nodes.clear()
    b = NodeBuilder(tree)
    geo = b.add("ShaderNodeNewGeometry", "Position", 0)
    group = density_group(quality, soft=True)  # fine detail is lost in a shadow's soft edge
    clock = runtime_socket(b, "cloud_clock_s", 0)
    sun = b.add("ShaderNodeSeparateXYZ", "Sun Components", 0)
    b.link(runtime_socket(b, "sun_direction", 0), sun.inputs[0])
    sun_flat = b.add("ShaderNodeCombineXYZ", "Sun Horizontal", 1)  # (sx, sy, 0)
    b.link(sun.outputs["X"], sun_flat.inputs["X"])
    b.link(sun.outputs["Y"], sun_flat.inputs["Y"])
    sz = b.math("Sun Elevation Floor", "MAXIMUM", sun.outputs["Z"], MIN_LIFT_SINE, col=1)
    lift = b.math("Lift", "DIVIDE", 1.0, sz.outputs[0], col=1)  # horizontal metres per metre of height along the sun ray
    clear_total = None
    for slot in range(MAX_LAYERS):
        layer = layer_sockets(b, slot, 0)
        offset = b.add("ShaderNodeSeparateXYZ", f"Shadow Layer {slot} Offset Values", 1)
        b.link(layer[LAYER_FIELDS.index("offset")], offset.inputs[0])
        light = b.add("ShaderNodeSeparateXYZ", f"Shadow Layer {slot} Light Values", 1)
        b.link(layer[LAYER_FIELDS.index("light")], light.inputs[0])
        rise = b.math(f"Shadow Layer {slot} Rise", "MULTIPLY", lift.outputs[0], offset.outputs["Z"], col=2)
        shift = b.vmath(f"Shadow Layer {slot} Shift", "SCALE", sun_flat.outputs[0], col=2, scale=rise.outputs[0])
        pos = b.vmath(f"Shadow Layer {slot} Position", "ADD", geo.outputs["Position"], shift.outputs[0], col=2)
        density = add_density(b, f"Shadow Layer {slot}", group, pos.outputs[0], clock, layer, 3)
        alpha = b.math(f"Shadow Layer {slot} Alpha", "MULTIPLY", density, light.outputs["Z"], col=4, clamp=True)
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


def build_shadow_plane(handle: SkyHandle, layers: tuple[CloudLayer, ...], quality: Quality = "standard") -> None:
    """Give the handle's shadow plane a fresh material and its visibility (camera, reflection and diffuse rays pass
    through it, shadow rays do not), then set it for ``layers``."""
    plane = handle.shadow_plane
    if plane is None:
        return
    mat = _build_material(quality, handle.user_scene.name)
    plane.data.materials.clear()
    plane.data.materials.append(mat)
    plane.visible_camera = False
    plane.visible_glossy = False
    plane.visible_diffuse = False
    plane.visible_transmission = False
    plane.visible_volume_scatter = False
    scale = SHADOW_HALF_SIZE_M / 5000.0  # the stock mesh is 10 km square
    plane.scale = (scale, scale, 1.0)
    plane.hide_select = True
    set_shadow_layers(handle, layers)
    update_shadow_plane(handle, 0.0, (0.0, 0.0, 1.0))


def shadow_plane_is_current(handle: SkyHandle, quality: Quality) -> bool:
    """True when the plane already has the material ``build_shadow_plane`` would make for ``quality``."""
    plane = handle.shadow_plane
    mat = plane.data.materials[0] if plane is not None and plane.data.materials else None
    return mat is not None and bool(mat.get(OWNED_PROP)) and mat.get(QUALITY_PROP) == quality


def set_shadow_layers(handle: SkyHandle, layers: tuple[CloudLayer, ...]) -> None:
    """Point the plane at a set of layers without touching its material: the layers' runtime values on the user scene, the
    altitude the plane sits at, and no shadow at all (nothing for the shadow pass to draw) when no layer casts one."""
    plane = handle.shadow_plane
    if plane is None:
        return
    write_runtime(handle.user_scene, layers_runtime(layers))
    base = shadow_base_m(layers)
    count = sum(layer.kind not in NO_SHADOW_KINDS for layer in layers)
    if plane.get("skyscape_layer_count") != count:
        plane["skyscape_layer_count"] = count
    if plane.get(BASE_ALTITUDE_PROP) != (base or 0.0):
        plane[BASE_ALTITUDE_PROP] = base or 0.0
    if plane.visible_shadow != (count > 0):
        plane.visible_shadow = count > 0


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
