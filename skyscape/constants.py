"""Names and tags shared across SkyScape. Pure Python, no bpy.

Ownership (spec anti-goal 1, "breaking scenes"): every datablock SkyScape creates carries the custom property
``OWNED_PROP`` and a name starting with ``NAME_PREFIX``. Create, change and remove act only on datablocks that carry
the property; the name prefix alone never grants ownership.
"""

from typing import Literal

OWNED_PROP = "skyscape_owned"
NAME_PREFIX = "SkyScape"
FOR_SCENE_PROP = "skyscape_for_scene"  # on owned datablocks: name of the user's scene they belong to
ROLE_PROP = "skyscape_role"  # on owned objects: one of the ROLE_* values
PREV_WORLD_PROP = "skyscape_prev_world"  # on the user's scene: the world it had before (an ID pointer)
PREV_BACKGROUND_PROP = "skyscape_prev_background_set"  # on the user's scene: its previous Background Set (ID pointer)

ROLE_SUN = "sun"
ROLE_SHADOW_PLANE = "shadow_plane"
ROLE_COMPASS = "compass"

SCENE_MODE_SKY_SCENE = "sky_scene"  # the sky lives in its own scene, attached as the Background Set
SCENE_MODE_CURRENT_SCENE = "current_scene"  # the sky's objects live in a tagged collection of the user's scene
SCENE_MODES = (SCENE_MODE_SKY_SCENE, SCENE_MODE_CURRENT_SCENE)

Quality = Literal["draft", "standard", "high"]  # one setting drives EEVEE and Cycles; Task 20 tunes the tiers
QUALITIES: tuple[Quality, ...] = ("draft", "standard", "high")


def owned_name(suffix: str) -> str:
    """Datablock name for something SkyScape creates, e.g. ``owned_name("Sun")`` is ``"SkyScape Sun"``."""
    return f"{NAME_PREFIX} {suffix}"
