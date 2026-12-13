"""Create and cleanly remove the SkyScape sky in a Blender file. Needs bpy.

Two modes (spec S4): ``sky_scene`` (default, from the Background Set spike, see Docs/04_LessonsLearned.md) puts the
Sun, the cloud-shadow plane and the compass in a new tagged Scene attached to the user's scene as its Background
Set; ``current_scene`` puts them in a tagged collection of the user's scene. Either way one tagged World is linked
to the user's scene (Blender takes the World from the active scene).

Ownership rules, enforced here and nowhere else:

* Everything created carries ``OWNED_PROP`` and a ``SkyScape`` name. Removal looks only at the tag, never at names, so
  a user object called ``SkyScape_mine`` is never touched.
* The only user datablock modified is the user's Scene: its ``world`` and ``background_set`` pointers change, and the
  previous values are kept in custom properties so ``remove_sky`` restores them exactly (and then deletes the properties).
  The per-frame runtime values (``skyscape_rt_*`` custom properties, see ``runtime``) also live on it; ``remove_sky``
  deletes them.
* Handles are looked up fresh on every call. Nothing caches a datablock, so a deleted piece cannot leave a stale reference.
"""

from dataclasses import dataclass
from typing import Literal

import bpy

from ..constants import (
    FOR_SCENE_PROP,
    OWNED_PROP,
    PREV_BACKGROUND_PROP,
    PREV_WORLD_PROP,
    ROLE_COMPASS,
    ROLE_PROP,
    ROLE_SHADOW_PLANE,
    ROLE_SUN,
    SCENE_MODE_CURRENT_SCENE,
    SCENE_MODE_SKY_SCENE,
    owned_name,
)
from . import probe_refresh
from .runtime import clear_runtime

DEFAULT_SCENE_MODE: Literal["sky_scene", "current_scene"] = SCENE_MODE_SKY_SCENE  # Task 1 spike: Background Set works
_SHADOW_PLANE_ALTITUDE_M = 1500.0
_SHADOW_PLANE_HALF_SIZE_M = 5000.0


@dataclass
class SkyHandle:
    """What SkyScape currently owns for one user scene. Any piece may be ``None`` if the user deleted it."""

    mode: str
    user_scene: "bpy.types.Scene"
    scene: "bpy.types.Scene | None"  # the Sky scene (sky_scene mode) or the user's own scene (current_scene mode)
    collection: "bpy.types.Collection | None"  # the tagged collection (current_scene mode)
    world: "bpy.types.World | None"
    sun: "bpy.types.Object | None"
    shadow_plane: "bpy.types.Object | None"
    compass: "bpy.types.Object | None"


def is_owned(datablock: "bpy.types.ID | None") -> bool:
    """True only for a datablock carrying the ownership tag."""
    return datablock is not None and bool(datablock.get(OWNED_PROP, False))


def _tag(datablock: "bpy.types.ID", user_scene: "bpy.types.Scene") -> None:
    datablock[OWNED_PROP] = True
    datablock[FOR_SCENE_PROP] = user_scene.name


def _owned_for(collection_of_ids, user_scene: "bpy.types.Scene"):
    return [d for d in collection_of_ids if is_owned(d) and d.get(FOR_SCENE_PROP) == user_scene.name]


def resolve_user_scene(context: "bpy.types.Context") -> "bpy.types.Scene":
    """The user's scene: ``context.scene``, unless that is a Sky scene, in which case the scene it is attached to."""
    scene = context.scene
    if is_owned(scene):
        for other in bpy.data.scenes:
            if not is_owned(other) and other.background_set == scene:
                return other
    return scene


def _find_role(objects, role: str):
    for obj in objects:
        if is_owned(obj) and obj.get(ROLE_PROP) == role:
            return obj
    return None


def find_owned(context: "bpy.types.Context") -> SkyHandle | None:
    """The sky SkyScape owns for the user's scene, or ``None`` when there is none."""
    user = resolve_user_scene(context)
    sky_scene = user.background_set if is_owned(user.background_set) else None
    if sky_scene is None:
        found = _owned_for(bpy.data.scenes, user)
        sky_scene = found[0] if found else None
    collection = next((c for c in user.collection.children if is_owned(c)), None)
    world = user.world if is_owned(user.world) else None
    if sky_scene is None and collection is None and world is None:
        return None
    if sky_scene is not None:
        objects, mode = sky_scene.collection.all_objects, SCENE_MODE_SKY_SCENE
    else:
        objects, mode = (collection.all_objects if collection else []), SCENE_MODE_CURRENT_SCENE
    return SkyHandle(
        mode=mode,
        user_scene=user,
        scene=sky_scene if sky_scene is not None else user,
        collection=collection,
        world=world,
        sun=_find_role(objects, ROLE_SUN),
        shadow_plane=_find_role(objects, ROLE_SHADOW_PLANE),
        compass=_find_role(objects, ROLE_COMPASS),
    )


def _new_object(name: str, data, role: str, user: "bpy.types.Scene", target: "bpy.types.Collection"):
    obj = bpy.data.objects.new(name, data)
    _tag(obj, user)
    obj[ROLE_PROP] = role
    if data is not None:
        _tag(data, user)
    target.objects.link(obj)
    return obj


def _make_sun(user, target):
    light = bpy.data.lights.new(owned_name("Sun"), "SUN")
    return _new_object(owned_name("Sun"), light, ROLE_SUN, user, target)


def _make_shadow_plane(user, target):
    mesh = bpy.data.meshes.new(owned_name("Cloud Shadow Plane"))
    h = _SHADOW_PLANE_HALF_SIZE_M
    mesh.from_pydata([(-h, -h, 0.0), (h, -h, 0.0), (h, h, 0.0), (-h, h, 0.0)], [], [(0, 1, 2, 3)])
    mesh.update()
    obj = _new_object(owned_name("Cloud Shadow Plane"), mesh, ROLE_SHADOW_PLANE, user, target)
    obj.location.z = _SHADOW_PLANE_ALTITUDE_M
    obj.visible_camera = False  # casts shadows but is never seen (Background Set spike, criterion e)
    return obj


def _make_compass(user, target):
    obj = _new_object(owned_name("Compass"), None, ROLE_COMPASS, user, target)
    obj.empty_display_type = "ARROWS"
    obj.empty_display_size = 5.0
    return obj


def create_sky(context: "bpy.types.Context", mode: Literal["sky_scene", "current_scene"] = DEFAULT_SCENE_MODE) -> SkyHandle:
    """Create the sky for the user's scene, or complete it if parts are missing (never duplicates).

    Links the tagged World to the user's scene, remembering the previous World and Background Set so ``remove_sky``
    can restore them.
    """
    if mode not in (SCENE_MODE_SKY_SCENE, SCENE_MODE_CURRENT_SCENE):
        raise ValueError(f"unknown scene mode {mode!r}")
    user = resolve_user_scene(context)
    existing = find_owned(context)
    if existing is not None and existing.mode != mode:
        raise RuntimeError(f"a sky already exists in {existing.mode!r} mode; remove it before switching to {mode!r}")

    world = existing.world if existing else None
    if world is None:
        if PREV_WORLD_PROP not in user and user.world is not None and not is_owned(user.world):
            user[PREV_WORLD_PROP] = user.world  # an ID pointer: keeps the user's world alive and restorable
        world = bpy.data.worlds.new(owned_name("World"))
        _tag(world, user)
        user.world = world

    if mode == SCENE_MODE_SKY_SCENE:
        sky_scene = existing.scene if existing else None
        if sky_scene is None:
            sky_scene = bpy.data.scenes.new(owned_name("Sky"))
            _tag(sky_scene, user)
        if user.background_set != sky_scene:
            if PREV_BACKGROUND_PROP not in user and user.background_set is not None and not is_owned(user.background_set):
                user[PREV_BACKGROUND_PROP] = user.background_set
            user.background_set = sky_scene
        target, collection = sky_scene.collection, None
    else:
        collection = existing.collection if existing else None
        if collection is None:
            collection = bpy.data.collections.new(owned_name("Sky"))
            _tag(collection, user)
            user.collection.children.link(collection)
        sky_scene, target = user, collection

    handle = find_owned(context)
    assert handle is not None
    if handle.sun is None:
        _make_sun(user, target)
    if handle.shadow_plane is None:
        _make_shadow_plane(user, target)
    if handle.compass is None:
        _make_compass(user, target)
    handle = find_owned(context)
    assert handle is not None
    return handle


def remove_sky(context: "bpy.types.Context") -> None:
    """Remove everything SkyScape created for the user's scene and restore its previous World and Background Set.

    Idempotent. Deletes only tagged datablocks. A user object that was placed inside the Sky scene or the tagged
    collection is not deleted: the container is kept (and still tagged) in that case.
    """
    user = resolve_user_scene(context)
    handle = find_owned(context)
    owned_scenes = {s.name for s in _owned_for(bpy.data.scenes, user)}
    if handle is not None and handle.mode == SCENE_MODE_SKY_SCENE and handle.scene is not None and is_owned(handle.scene):
        owned_scenes.add(handle.scene.name)

    # 1. Give the user's scene back its own pointers, but only if they still point at our datablocks.
    if user.world is None or is_owned(user.world):  # None: the user deleted the SkyScape world first
        previous = user.get(PREV_WORLD_PROP)
        user.world = previous if isinstance(previous, bpy.types.World) else None
    if is_owned(user.background_set):
        previous = user.get(PREV_BACKGROUND_PROP)
        user.background_set = previous if isinstance(previous, bpy.types.Scene) else None
    for prop in (PREV_WORLD_PROP, PREV_BACKGROUND_PROP):
        if prop in user:
            del user[prop]
    clear_runtime(user)  # only the skyscape_rt_* values SkyScape wrote
    if handle is not None and handle.world is not None:
        probe_refresh.forget(handle.world.name)

    # 2. Delete owned objects (and their owned data) belonging to this sky. The tag and the user-scene name find
    # them even if the user renamed things; the handle finds them even if the user renamed the scene.
    victims = {obj.name for obj in _owned_for(bpy.data.objects, user)}
    if handle is not None:
        victims |= {obj.name for obj in (handle.sun, handle.shadow_plane, handle.compass) if obj is not None}
    for name in sorted(victims):
        obj = bpy.data.objects.get(name)
        if obj is None or not is_owned(obj):
            continue
        data = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if is_owned(data) and data.users == 0:
            if isinstance(data, bpy.types.Light):
                bpy.data.lights.remove(data)
            elif isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)

    # Owned object data that lost its object (the user deleted the sun or the plane) is orphaned: sweep it too.
    for data_collection in (bpy.data.lights, bpy.data.meshes):
        for data in _owned_for(list(data_collection), user):
            if data.users == 0:
                data_collection.remove(data)

    # 3. Delete owned containers, unless the user put their own things in them.
    for collection in _owned_for(list(bpy.data.collections), user):
        if not collection.objects and not collection.children:
            bpy.data.collections.remove(collection)
    for name in owned_scenes:
        scene = bpy.data.scenes.get(name)
        if scene is None or not is_owned(scene):
            continue
        if scene.collection.all_objects or scene.collection.children:
            continue  # the user's own objects are in it: leave the scene alone
        if context.window is not None and context.window.scene == scene:
            context.window.scene = user
        bpy.data.scenes.remove(scene)

    # 4. Delete owned worlds that nothing the user owns points at any more.
    candidates = _owned_for(list(bpy.data.worlds), user)
    if handle is not None and handle.world is not None and is_owned(handle.world) and handle.world not in candidates:
        candidates.append(handle.world)  # found through the handle even if the user renamed the scene
    for world in candidates:
        if user.world != world:
            bpy.data.worlds.remove(world)

    # 5. With no owned world left anywhere, the shader materials, node groups and baked or bundled images are unused: drop them too.
    if not any(is_owned(w) for w in bpy.data.worlds):
        for material in [m for m in bpy.data.materials if is_owned(m)]:
            bpy.data.materials.remove(material)
        for group in [g for g in bpy.data.node_groups if is_owned(g)]:
            bpy.data.node_groups.remove(group)
        for image in [i for i in bpy.data.images if is_owned(i)]:
            bpy.data.images.remove(image)
