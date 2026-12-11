"""Drive the Sun light object from the derived sun light. Needs bpy.

``SUN_ENERGY_PER_W_M2`` links the two unit systems: the Nishita sky node's sun disc at intensity 1 lights a white plane exactly
like a Sun lamp of strength 132 (measured with ``scratch``-style renders, ``test_world_nodes``), and that disc stands for the real
sun (about 1000 W/m2 overhead), so one W/m2 of physical beam is 0.132 of Blender strength. The UI and the overrides speak real
W/m2; the lamp gets the scaled value, so sun and sky stay in the right ratio at the default exposure.
"""

import math
from dataclasses import dataclass

import bpy
from mathutils import Vector

from .lighting import SunLight

SUN_ENERGY_PER_W_M2 = 0.132


@dataclass(frozen=True)
class SunOverrides:
    """User overrides; a field left ``None`` keeps the derived value, so clearing an override is setting it back to ``None``."""

    strength_w_m2: float | None = None
    color_rgb: tuple[float, float, float] | None = None
    angle_deg: float | None = None


def apply_sun_light(
    sun_object: "bpy.types.Object",
    light: SunLight,
    direction: tuple[float, float, float],
    overrides: SunOverrides,
) -> None:
    """Set the Sun's strength (from W/m2), colour and angle (degrees to radians) and aim it along ``-direction``.

    ``direction`` is the unit vector toward the sun in Blender world axes. Any override that is set wins.
    """
    data = sun_object.data
    strength = light.irradiance_w_m2 if overrides.strength_w_m2 is None else overrides.strength_w_m2
    data.energy = strength * SUN_ENERGY_PER_W_M2
    data.color = light.rgb if overrides.color_rgb is None else overrides.color_rgb
    angle = light.angular_diameter_deg if overrides.angle_deg is None else overrides.angle_deg
    data.angle = math.radians(min(max(angle, 0.0), 180.0))
    sun_object.rotation_mode = "QUATERNION"
    sun_object.rotation_quaternion = Vector(direction).to_track_quat("Z", "Y")  # local +Z toward the sun, light travels along -Z
