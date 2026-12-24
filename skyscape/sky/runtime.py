"""Per-frame sky values kept as raw custom properties on the user's scene (``scene["skyscape_rt_<field>"]``).

Shaders read them with Attribute nodes of type View Layer. Why raw custom properties: a Python write tags nothing
in the depsgraph, so the Rendered viewport redraws (about 43 ms) without regenerating any shader or editing a node
tree. Animation renders only see a value written by a frame handler if the handler also calls ``scene.update_tag()``
(done by the time-update task, not here).

Units per field: directions are unit vectors in world space (dimensionless); ``celestial_pole``/``celestial_x``/
``celestial_y``/``celestial_z`` are the unit axes of the celestial frame in world space; ``night_factor`` is 0..1;
``sun_disc_bottom_rgb``, ``sun_disc_top_rgb``, ``cloud_sun_rgb``, ``cloud_ambient_rgb`` and ``cloud_through_rgb`` are linear RGB
radiances; ``cloud_overcast`` is 0..1; ``cloud_clock_s`` is seconds
(a record of the cloud clock: no shader reads it, the ``cloud<slot>_`` values are computed from it);
``planet_<name>_strength`` is a dimensionless brightness multiplier; ``table_fade_per_rad`` is log radiance per radian of
sun elevation below the sky table; ``earth_limb_rad`` is the (negative) elevation of the Earth's limb.

The sky's clouds are here too, not in node sockets, so the weather sliders edit no shader, and whatever is the same for
every pixel (wind drift, rotation, evolution, threshold) is already worked out. Per layer slot ``i``, for ``cloud_nodes``:
``cloud<i>_u``, ``cloud<i>_v`` (x, y, constant: the noise image coordinate, in repeats, is their dot product with
(east m, north m, 1)); ``cloud<i>_base``, ``cloud<i>_fine`` (weights of the noise's R and G, and a constant; coarse and
fine); ``cloud<i>_sheet`` (metres above the camera, opacity, warp in repeats); ``cloud<i>_step`` (step toward the sun in
repeats, for self-shadow); ``cloud<i>_far`` (the density distant cloud
settles to; how fast its gaps close at a slant, metres; and how soon it settles, per square metre of distance);
``cloud<i>_air`` (haze in front of the layer, per metre; ln of the mean share of starlight distant cloud lets through, and
its growth at a slant, metres); ``cloud<i>_height`` (thickness m times the Earth's radius m, longest step between two
heights in m, how much the density falls from base to top). Keep the fields few: EEVEE searches a table for each attribute at each pixel.
"""

from collections.abc import Mapping

import bpy

from .cloudmodel import MAX_LAYERS
from .night_nodes import PLANET_COLORS
from .nodebuilder import NodeBuilder

PREFIX = "skyscape_rt_"

FIELDS: dict[str, int] = {
    "sun_direction": 3,
    "moon_direction": 3,
    "celestial_pole": 3,
    "celestial_x": 3,
    "celestial_y": 3,
    "celestial_z": 3,
    "night_factor": 1,
    "sun_disc_bottom_rgb": 3,
    "sun_disc_top_rgb": 3,
    "cloud_sun_rgb": 3,
    "cloud_ambient_rgb": 3,
    "cloud_through_rgb": 3,
    "cloud_overcast": 1,
    "cloud_clock_s": 1,
    "table_fade_per_rad": 1,
    "earth_limb_rad": 1,
}
LAYER_FIELDS = ("u", "v", "base", "fine", "sheet", "step", "far", "air", "height", "body")
for _slot in range(MAX_LAYERS):
    for _field in LAYER_FIELDS:
        FIELDS[f"cloud{_slot}_{_field}"] = 3
for _planet in PLANET_COLORS:
    FIELDS[f"planet_{_planet}_direction"] = 3
    FIELDS[f"planet_{_planet}_strength"] = 1

_EPSILON = 1e-9


def attribute_name(field: str) -> str:
    """Custom property / Attribute node name for ``field``; ``KeyError`` for a field not in ``FIELDS``."""
    if field not in FIELDS:
        raise KeyError(field)
    return PREFIX + field


def _as_tuple(value: float | tuple[float, ...]) -> tuple[float, ...]:
    return (float(value),) if isinstance(value, int | float) else tuple(float(v) for v in value)


def write_runtime(scene: "bpy.types.Scene", values: Mapping[str, float | tuple[float, ...]]) -> bool:
    """Write each field whose value changed by more than 1e-9; True when anything was written.

    Validates every field first (``KeyError`` unknown, ``ValueError`` wrong size) so a bad call writes nothing.
    """
    prepared = []
    for field, value in values.items():
        key = attribute_name(field)
        new = _as_tuple(value)
        if len(new) != FIELDS[field]:
            raise ValueError(f"{field} needs {FIELDS[field]} value(s), got {len(new)}")
        prepared.append((field, key, new))
    changed = False
    for field, key, new in prepared:
        old = scene.get(key)
        if old is not None:
            old_t = _as_tuple(old)
            if len(old_t) == len(new) and all(abs(a - b) <= _EPSILON for a, b in zip(old_t, new, strict=True)):
                continue
        scene[key] = new[0] if FIELDS[field] == 1 else list(new)
        changed = True
    return changed


def clear_runtime(scene: "bpy.types.Scene") -> None:
    """Delete every ``skyscape_rt_*`` key from ``scene``; other custom properties are untouched."""
    for key in [k for k, _ in scene.items() if k.startswith(PREFIX)]:
        del scene[key]


def runtime_socket(b: NodeBuilder, field: str, col: int) -> "bpy.types.NodeSocket":
    """Add a tagged View Layer Attribute node reading ``field``; returns its Vector (size 3) or Fac (size 1) output."""
    node = b.add("ShaderNodeAttribute", f"RT {field}", col, attribute_type="VIEW_LAYER", attribute_name=attribute_name(field))
    return node.outputs["Vector"] if FIELDS[field] == 3 else node.outputs["Fac"]
