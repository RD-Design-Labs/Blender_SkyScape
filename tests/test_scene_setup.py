"""Tests for skyscape.sky.scene_setup: create and cleanly remove the sky. Runs only under Blender."""

import contextlib

import pytest

from skyscape.constants import FOR_SCENE_PROP, NAME_PREFIX, OWNED_PROP, PREV_BACKGROUND_PROP, PREV_WORLD_PROP

bpy = pytest.importorskip("bpy")

from skyscape.sky import scene_setup  # isort: skip
from skyscape.sky.scene_setup import create_sky, find_owned, remove_sky  # isort: skip

pytestmark = pytest.mark.blender

DATA_TYPES = ("scenes", "objects", "lights", "meshes", "worlds", "collections", "cameras", "materials", "node_groups")


class FakeContext:
    """The bits of bpy.context that scene_setup reads, for a scene other than the active one."""

    def __init__(self, scene):
        self.scene = scene
        self.window = None


def _node_signature(tree):
    if tree is None:
        return None
    out = []
    for node in sorted(tree.nodes, key=lambda n: n.name):
        values = []
        for socket in node.inputs:
            value = getattr(socket, "default_value", None)
            with contextlib.suppress(TypeError):
                value = tuple(value)
            values.append((socket.name, repr(value)))
        out.append((node.name, node.bl_idname, tuple(values)))
    return tuple(out)


def _props(idblock, skip=()):
    keys = list(idblock.keys())  # an ID is not itself iterable, so .keys() is required
    return tuple(sorted((k, repr(idblock[k])) for k in keys if k not in skip))


def snapshot(ignore_scene_links=False):
    """Everything about datablocks SkyScape does not own, in comparable form."""
    skip = (PREV_WORLD_PROP, PREV_BACKGROUND_PROP) if ignore_scene_links else ()
    snap = {}
    for obj in bpy.data.objects:
        if obj.get(OWNED_PROP):
            continue
        snap[("object", obj.name)] = (
            obj.type, obj.data.name if obj.data else None, tuple(tuple(r) for r in obj.matrix_world),
            obj.parent.name if obj.parent else None, _props(obj), obj.hide_render, obj.hide_viewport, obj.visible_camera,
            tuple(sorted(c.name for c in obj.users_collection if not c.get(OWNED_PROP))),
        )
    for light in bpy.data.lights:
        if not light.get(OWNED_PROP):
            snap[("light", light.name)] = (light.type, light.energy, tuple(light.color), _props(light))
    for mesh in bpy.data.meshes:
        if not mesh.get(OWNED_PROP):
            snap[("mesh", mesh.name)] = (len(mesh.vertices), round(sum(v.co.x + 2 * v.co.y + 3 * v.co.z for v in mesh.vertices), 6))
    for world in bpy.data.worlds:
        if not world.get(OWNED_PROP):
            snap[("world", world.name)] = (_props(world), _node_signature(world.node_tree))
    for coll in bpy.data.collections:
        if not coll.get(OWNED_PROP):
            snap[("collection", coll.name)] = tuple(sorted(o.name for o in coll.objects if not o.get(OWNED_PROP)))
    for scene in bpy.data.scenes:
        if scene.get(OWNED_PROP):
            continue
        links = () if ignore_scene_links else (scene.world.name if scene.world else None, scene.background_set.name if scene.background_set else None)
        snap[("scene", scene.name)] = (
            scene.camera.name if scene.camera else None, scene.frame_start, scene.frame_end, links,
            _props(scene, skip=skip), tuple(sorted(o.name for o in scene.collection.all_objects if not o.get(OWNED_PROP))),
            tuple(sorted(c.name for c in scene.collection.children if not c.get(OWNED_PROP))),
        )
    return snap


def counts():
    return {name: len(getattr(bpy.data, name)) for name in DATA_TYPES}


def owned_datablocks():
    found = []
    for name in DATA_TYPES:
        found += [(name, d.name) for d in getattr(bpy.data, name) if d.get(OWNED_PROP)]
    return found


@pytest.fixture
def user_file():
    """An empty file with a scene that has the user's own sun, world, camera and meshes."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    world = bpy.data.worlds.new("UserWorld")
    world["note"] = "mine"
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.37
    scene.world = world
    light = bpy.data.lights.new("UserSun", "SUN")
    light.energy = 3.7
    sun = bpy.data.objects.new("UserSun", light)
    sun.rotation_euler = (0.4, 0.2, 1.1)
    scene.collection.objects.link(sun)
    cam = bpy.data.objects.new("UserCam", bpy.data.cameras.new("UserCam"))
    cam.location = (7.0, -7.0, 5.0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    for name in ("UserCube", "SkyScape_mine"):  # the second has the prefix but NOT the tag
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 1)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new(name, mesh)
        obj["note"] = name
        scene.collection.objects.link(obj)
    collection = bpy.data.collections.new("UserStuff")
    scene.collection.children.link(collection)
    return scene


def test_default_mode_is_the_spike_result():
    assert scene_setup.DEFAULT_SCENE_MODE == "sky_scene"


@pytest.mark.parametrize("mode", ["sky_scene", "current_scene"])
def test_create_tags_everything_it_makes(user_file, mode):
    before = {name: {d.name for d in getattr(bpy.data, name)} for name in DATA_TYPES}
    handle = create_sky(bpy.context, mode)
    created = []
    for name in DATA_TYPES:
        created += [(name, d) for d in getattr(bpy.data, name) if d.name not in before[name]]
    assert created, "nothing was created"
    for name, d in created:
        assert d.get(OWNED_PROP) is True, (name, d.name)
        assert d.name.startswith(NAME_PREFIX), (name, d.name)
        assert d.get(FOR_SCENE_PROP) == user_file.name
    assert handle.sun and handle.shadow_plane and handle.compass and handle.world
    assert handle.sun.type == "LIGHT" and handle.sun.data.type == "SUN"
    assert handle.shadow_plane.visible_camera is False
    assert user_file.world == handle.world
    assert (user_file.background_set == handle.scene) if mode == "sky_scene" else (handle.collection in list(user_file.collection.children))


def test_user_datablocks_unchanged_after_create_and_remove(user_file):
    before = snapshot()
    create_sky(bpy.context)
    during = snapshot(ignore_scene_links=True)
    expected = snapshot_after_masking(before)
    assert during == expected
    remove_sky(bpy.context)
    assert snapshot() == before


def snapshot_after_masking(before):
    """``before`` with the user scene's pointer fields and the two restore properties removed, to match ignore_scene_links."""
    masked = {}
    for key, value in before.items():
        if key[0] == "scene":
            camera, start, end, _links, _props_tuple, objects, children = value
            masked[key] = (camera, start, end, (), tuple(p for p in _props_tuple if p[0] not in (PREV_WORLD_PROP, PREV_BACKGROUND_PROP)), objects, children)
        else:
            masked[key] = value
    return masked


@pytest.mark.parametrize("mode", ["sky_scene", "current_scene"])
def test_user_datablocks_unchanged_in_both_modes(user_file, mode):
    before = snapshot()
    create_sky(bpy.context, mode)
    remove_sky(bpy.context)
    assert snapshot() == before
    assert counts() == {name: len(getattr(bpy.data, name)) for name in DATA_TYPES}


def test_remove_restores_previous_world(user_file):
    user_world = user_file.world
    create_sky(bpy.context)
    assert user_file.world != user_world and user_file.world.get(OWNED_PROP)
    assert user_world.users >= 1  # kept alive while the sky is attached
    remove_sky(bpy.context)
    assert user_file.world == user_world
    assert PREV_WORLD_PROP not in user_file and PREV_BACKGROUND_PROP not in user_file


def test_remove_restores_no_world_and_a_previous_background_set(user_file):
    user_file.world = None
    other = bpy.data.scenes.new("UserBackdrop")
    user_file.background_set = other
    create_sky(bpy.context)
    assert user_file.background_set.get(OWNED_PROP)
    remove_sky(bpy.context)
    assert user_file.world is None
    assert user_file.background_set == other
    assert other.name in bpy.data.scenes


def test_remove_twice_is_a_noop(user_file):
    before = snapshot()
    create_sky(bpy.context)
    remove_sky(bpy.context)
    remove_sky(bpy.context)
    assert snapshot() == before
    assert find_owned(bpy.context) is None


def test_remove_with_nothing_created_is_a_noop(user_file):
    before, before_counts = snapshot(), counts()
    remove_sky(bpy.context)
    assert snapshot() == before and counts() == before_counts


def test_remove_after_user_deleted_the_sun(user_file):
    before_counts = counts()
    handle = create_sky(bpy.context)
    bpy.data.objects.remove(handle.sun, do_unlink=True)
    assert find_owned(bpy.context).sun is None
    remove_sky(bpy.context)
    assert owned_datablocks() == []  # including the light data the user's deletion orphaned
    assert counts() == before_counts


def test_remove_after_user_deleted_everything_but_the_scene(user_file):
    handle = create_sky(bpy.context)
    for obj in (handle.sun, handle.shadow_plane, handle.compass):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.worlds.remove(handle.world)
    remove_sky(bpy.context)  # must not raise
    assert find_owned(bpy.context) is None


def test_remove_leaves_no_orphan_datablocks(user_file):
    before_counts = counts()
    create_sky(bpy.context)
    assert counts() != before_counts
    remove_sky(bpy.context)
    assert counts() == before_counts
    assert owned_datablocks() == []


def test_remove_also_drops_the_shader_node_groups_and_images_the_world_used(user_file):
    from skyscape.sky.cloud_nodes import build_clouds
    from skyscape.sky.cloudmodel import build_sky_state
    from skyscape.sky.world_nodes import build_world, sky_tree

    handle = create_sky(bpy.context)
    state = build_sky_state(0.5, 3)
    build_world(handle.world, state, "draft")
    build_clouds(sky_tree(handle.world), "draft")
    from skyscape.sky.shadow_plane import build_shadow_plane

    build_shadow_plane(handle, state.layers, "draft")
    assert any(m.get(OWNED_PROP) for m in bpy.data.materials)
    assert any(g.get(OWNED_PROP) for g in bpy.data.node_groups)
    assert any(i.get(OWNED_PROP) for i in bpy.data.images)
    remove_sky(bpy.context)
    assert not [m for m in bpy.data.materials if m.get(OWNED_PROP)]
    assert not [g for g in bpy.data.node_groups if g.get(OWNED_PROP)]
    assert not [i for i in bpy.data.images if i.get(OWNED_PROP)]


def test_create_twice_reuses_not_duplicates(user_file):
    first = create_sky(bpy.context)
    after_first = counts()
    second = create_sky(bpy.context)
    assert counts() == after_first
    assert (first.sun.name, first.world.name, first.scene.name) == (second.sun.name, second.world.name, second.scene.name)
    remove_sky(bpy.context)
    assert owned_datablocks() == []


def test_create_after_user_deleted_a_piece_restores_just_that_piece(user_file):
    handle = create_sky(bpy.context)
    bpy.data.objects.remove(handle.shadow_plane, do_unlink=True)
    again = create_sky(bpy.context)
    assert again.shadow_plane is not None and again.sun.name == handle.sun.name


def test_current_scene_mode_adds_only_tagged_objects(user_file):
    before_objects = {o.name for o in user_file.collection.all_objects}
    handle = create_sky(bpy.context, "current_scene")
    assert handle.scene == user_file and handle.collection is not None
    added = {o.name for o in user_file.collection.all_objects} - before_objects
    assert added and all(bpy.data.objects[n].get(OWNED_PROP) for n in added)
    assert not any(s.get(OWNED_PROP) for s in bpy.data.scenes)  # no Sky scene in this mode
    remove_sky(bpy.context)
    assert {o.name for o in user_file.collection.all_objects} == before_objects


def test_prefix_without_tag_is_never_touched(user_file):
    mine = bpy.data.objects["SkyScape_mine"]
    for mode in ("sky_scene", "current_scene"):
        create_sky(bpy.context, mode)
        remove_sky(bpy.context)
        assert bpy.data.objects.get("SkyScape_mine") == mine
        assert mine.name in user_file.collection.objects
        assert mine["note"] == "SkyScape_mine"


def test_user_object_placed_in_the_sky_scene_survives_remove(user_file):
    handle = create_sky(bpy.context)
    keepsake = bpy.data.objects.new("UserBird", None)
    handle.scene.collection.objects.link(keepsake)
    remove_sky(bpy.context)
    assert bpy.data.objects.get("UserBird") == keepsake
    assert not any(o.get(OWNED_PROP) for o in bpy.data.objects)
    assert user_file.background_set is None and PREV_WORLD_PROP not in user_file


def test_find_owned(user_file):
    assert find_owned(bpy.context) is None
    handle = create_sky(bpy.context)
    found = find_owned(bpy.context)
    assert found.sun == handle.sun and found.world == handle.world and found.mode == "sky_scene"
    remove_sky(bpy.context)
    assert find_owned(bpy.context) is None


def test_works_from_inside_the_sky_scene(user_file):
    handle = create_sky(bpy.context)
    inside = FakeContext(handle.scene)  # the user switched to look at the Sky scene
    assert find_owned(inside).user_scene == user_file
    assert create_sky(inside).sun.name == handle.sun.name
    remove_sky(inside)
    assert owned_datablocks() == [] and user_file.world.name == "UserWorld"


def test_mode_mismatch_is_refused(user_file):
    create_sky(bpy.context, "sky_scene")
    with pytest.raises(RuntimeError, match="remove it before"):
        create_sky(bpy.context, "current_scene")
    with pytest.raises(ValueError):
        create_sky(bpy.context, "nonsense")  # type: ignore[arg-type]


def test_two_user_scenes_keep_separate_skies(user_file):
    second = bpy.data.scenes.new("SecondScene")
    create_sky(bpy.context)
    create_sky(FakeContext(second))
    assert len([s for s in bpy.data.scenes if s.get(OWNED_PROP)]) == 2
    remove_sky(bpy.context)
    assert find_owned(FakeContext(second)) is not None  # the other sky is untouched
    assert user_file.background_set is None
    remove_sky(FakeContext(second))
    assert owned_datablocks() == []


def test_remove_restores_the_users_world_even_if_the_skyscape_world_was_deleted_first(user_file):
    """Review finding: deleting the SkyScape world in the Outliner left the scene with no world after Remove."""
    scene = bpy.context.scene
    mine = scene.world
    handle = create_sky(bpy.context)
    bpy.data.worlds.remove(handle.world)
    assert scene.world is None
    remove_sky(bpy.context)
    assert scene.world == mine


def test_remove_after_the_user_renamed_the_scene_leaves_nothing_behind(user_file):
    """Review finding: a renamed scene made the world and the shared images unremovable."""
    before_counts = counts()
    create_sky(bpy.context)
    bpy.context.scene.name = "Renamed Shot"
    remove_sky(bpy.context)
    assert owned_datablocks() == []
    assert counts() == before_counts


def test_remove_sky_clears_runtime_values(user_file):
    """Remove deletes every ``skyscape_rt_*`` key from the user's scene and nothing else of theirs."""
    from skyscape.sky.runtime import PREFIX, write_runtime

    scene = bpy.context.scene
    scene["skyscape_note"] = "mine"  # the add-on's prefix without the runtime part: the user's, kept
    create_sky(bpy.context)
    write_runtime(scene, {"sun_direction": (0.0, 0.6, 0.8), "cloud_clock_s": 12.0})
    assert any(k.startswith(PREFIX) for k, _ in scene.items())
    remove_sky(bpy.context)
    assert [k for k, _ in scene.items() if k.startswith(PREFIX)] == []
    assert scene["skyscape_note"] == "mine"
