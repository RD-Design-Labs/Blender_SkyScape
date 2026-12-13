"""The World shader: Nishita atmosphere plus the night sky, built from a ``SkyState`` and updated per frame. Needs bpy.

Node tree (every node tagged ``skyscape_owned``, named ``SkyScape <Name>``)::

    Texture Coordinate -> Atmosphere (Nishita, sun disc) -> Sky No Disc (disc masked by Sun Disc Mask) -> Sky Rays (camera rays: Atmosphere, others: Sky No Disc)
                          -> Night Mix (ADD, factor Night Factor) -> Moon Add -> Background -> Output
                          Texture Coordinate -> Celestial X/Y/Z -> Celestial Vector -> Stars, Milky Way, planets -> Night Colour -/
                          Texture Coordinate -> Moon (disc shaded by Sun Direction and Moon Direction) -/

``build_world`` rebuilds the owned nodes only; ``update_world_time`` changes input values only (Nishita sun angles,
Night Factor, the Sun/Moon/planet direction vectors and the nine rotation numbers), never nodes or links.
All directions are unit vectors in Blender world axes. The sun disc is seen by camera rays only: the Sun light object lights the scene.
There is one Nishita node: Blender recomputes each Nishita node's sky texture on every world update (any value, every frame of a
timelapse), so other rays get the same node with the disc masked out by angle instead of a second, disc-less node.
"""

import math
from collections.abc import Mapping

import bpy

from ..constants import OWNED_PROP, Quality
from .cloudmodel import SkyState
from .night_math import night_factor, star_peak, sun_elevation_deg
from .night_nodes import PLANET_COLORS, PLANET_MAX_RADIANCE, build_night
from .nodebuilder import NodeBuilder, set_value

Vec3 = tuple[float, float, float]
Matrix3 = tuple[Vec3, Vec3, Vec3]

REFERENCE_VISIBILITY_KM = 23.0  # Nishita aerosol density 1.0 is a typical clear day
AEROSOL_RANGE = (0.2, 12.0)


def aerosol_density(visibility_km: float) -> float:
    """Nishita ``aerosol_density`` for a meteorological visibility: proportional to extinction (Koschmieder, 3.9 / V)."""
    return min(max(REFERENCE_VISIBILITY_KM / max(visibility_km, 0.1), AEROSOL_RANGE[0]), AEROSOL_RANGE[1])


def _sun_rotation_rad(direction: Vec3) -> float:
    """Nishita sun azimuth for a sun direction: clockwise from +Y (0 puts the sun on +Y, 90 degrees on +X; measured by
    rendering, the node's ``sun_direction`` property does not reflect it for the Nishita types).

    It is applied as the node's texture-mapping Z rotation, never as ``sun_rotation``: EEVEE bakes ``sun_rotation`` into the
    world shader's source as a constant, so changing it compiles a new shader (about 0.5 MB of GLSL with the clouds) on every
    frame, while the mapping rotation is a uniform. The two render pixel-identically in EEVEE and Cycles."""
    return math.atan2(direction[0], direction[1])


DISC_MASK_SCALE = 1.5  # mask radius over disc radius, for rays other than the camera's

# EEVEE bakes the world shader into a light probe on every change; its resolution is the cost of animating the sky.
PROBE_RESOLUTION: dict[str, str] = {"draft": "128", "standard": "256", "high": "512"}


def build_world(world: "bpy.types.World", state: SkyState, quality: Quality, altitude_m: float = 0.0) -> None:
    """(Re)build the SkyScape nodes of ``world`` from ``state``. Nodes without the ``skyscape_owned`` tag are left alone,
    except in a world SkyScape owns itself, where Blender's untouched default nodes are dropped too.

    ``altitude_m`` is the observer's height above sea level (Nishita ``altitude``, 0 to 60 km).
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

    b = NodeBuilder(tree)
    coord = b.add("ShaderNodeTexCoord", "View Direction", 0)
    direction = coord.outputs["Generated"]  # in a world shader this is the unit view direction

    def nishita(name: str, disc: bool):
        # the Nishita types read the ray direction themselves (no Vector socket)
        return b.add(
            "ShaderNodeTexSky",
            name,
            1,
            sky_type="SINGLE_SCATTERING" if quality == "draft" else "MULTIPLE_SCATTERING",
            sun_disc=disc,
            altitude=min(max(altitude_m, 0.0), 60000.0),
            air_density=1.0,
            aerosol_density=aerosol_density(state.visibility_km),
            ozone_density=1.0,
        )

    sky_view = nishita("Atmosphere", True)
    night_colour, moon_colour = build_night(b, direction, quality)

    # The Sun light object lights the scene, so rays other than the camera's see the sky without the sun disc: a mask
    # by angle from the sun, half again as wide as the disc, so its limb never leaks into lighting or cloud ambient.
    mask_cos = math.cos(DISC_MASK_SCALE * 0.5 * sky_view.sun_size)
    sun_dir = _n(world, "Sun Direction").outputs[0]
    to_sun = b.vmath("Sun Alignment", "DOT_PRODUCT", direction, sun_dir, col=1)
    in_disc = b.math("Sun Disc Mask", "GREATER_THAN", to_sun.outputs["Value"], mask_cos, col=2)
    no_disc = b.add("ShaderNodeMix", "Sky No Disc", 2, data_type="RGBA", blend_type="MIX")
    b.link(in_disc.outputs[0], no_disc.inputs["Factor"])
    b.link(sky_view.outputs["Color"], no_disc.inputs[6])
    no_disc.inputs[7].default_value = (0.0, 0.0, 0.0, 1.0)
    path = b.add("ShaderNodeLightPath", "Ray Type", 1)
    sky = b.add("ShaderNodeMix", "Sky Rays", 3, data_type="RGBA", blend_type="MIX")
    b.link(path.outputs["Is Camera Ray"], sky.inputs["Factor"])
    b.link(no_disc.outputs[2], sky.inputs[6])
    b.link(sky_view.outputs["Color"], sky.inputs[7])

    factor = b.add("ShaderNodeValue", "Night Factor", 9)
    factor.outputs[0].default_value = 0.0
    mix = b.add("ShaderNodeMix", "Night Mix", 10, data_type="RGBA", blend_type="ADD")
    b.link(factor.outputs[0], mix.inputs["Factor"])
    b.link(sky.outputs[2], mix.inputs[6])
    b.link(night_colour, mix.inputs[7])
    moon = b.add("ShaderNodeMix", "Moon Add", 16, data_type="RGBA", blend_type="ADD")
    moon.inputs["Factor"].default_value = 1.0
    b.link(mix.outputs[2], moon.inputs[6])
    b.link(moon_colour, moon.inputs[7])

    bg = b.add("ShaderNodeBackground", "Background", 17)
    b.link(moon.outputs[2], bg.inputs["Color"])
    out = b.add("ShaderNodeOutputWorld", "Output", 18, is_active_output=True)
    b.link(bg.outputs[0], out.inputs["Surface"])


def _n(world: "bpy.types.World", name: str):
    return world.node_tree.nodes[f"SkyScape {name}"]


def update_world_time(
    world: "bpy.types.World",
    sun_direction: Vec3,
    moon_direction: Vec3,
    sky_rotation: Matrix3,
    planets: Mapping[str, tuple[Vec3, float]],
) -> None:
    """Cheap per-frame update of input values on a world made by ``build_world``; the topology never changes.

    ``sky_rotation`` is ``stars.sky_rotation_matrix`` (celestial to world axes); ``planets`` maps names in
    ``PLANET_COLORS`` to (world direction, apparent magnitude); planets not given are hidden. The moon's phase needs
    no input: the disc is shaded from the sun and moon directions.
    """
    z = sun_direction[2]
    elevation_rad, rotation_rad = math.asin(min(max(z, -1.0), 1.0)), _sun_rotation_rad(sun_direction)
    sky = _n(world, "Atmosphere")
    if abs(sky.sun_elevation - elevation_rad) > 1e-9:
        sky.sun_elevation = elevation_rad
    if sky.sun_rotation != 0.0:  # 0.1.0 wrote the azimuth here (a shader constant): move it to the mapping
        sky.sun_rotation = 0.0
    mapping = sky.texture_mapping
    if abs(mapping.rotation[2] - rotation_rad) > 1e-9:
        mapping.rotation[2] = rotation_rad
    set_value(_n(world, "Night Factor").outputs[0], night_factor(sun_elevation_deg(z)))
    for name, vec in (("Sun Direction", sun_direction), ("Moon Direction", moon_direction)):
        node = _n(world, name)
        for axis, value in zip("XYZ", vec, strict=True):
            set_value(node.inputs[axis], value)
    pole = _n(world, "Celestial Pole")  # celestial north in world axes: orients the moon map
    for axis, value in zip("XYZ", (sky_rotation[0][2], sky_rotation[1][2], sky_rotation[2][2]), strict=True):
        set_value(pole.inputs[axis], value)
    for j, axis in enumerate("XYZ"):  # celestial component j = sum over i of R[i][j] * world[i]: the matrix columns
        set_value(_n(world, f"Celestial {axis}").inputs[1], tuple(sky_rotation[i][j] for i in range(3)))
    for name in PLANET_COLORS:
        title = name.capitalize()
        direction, magnitude = planets.get(name, ((0.0, 0.0, -1.0), None))
        direction_node = _n(world, f"{title} Direction")
        for axis, value in zip("XYZ", direction, strict=True):
            set_value(direction_node.inputs[axis], value)
        strength = 0.0 if magnitude is None else min(star_peak(magnitude), PLANET_MAX_RADIANCE)
        set_value(_n(world, f"{title} Strength").outputs[0], strength)
