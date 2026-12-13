"""Tests for skyscape.sky.runtime: per-frame values on the user's scene, read by View Layer attributes. Runs only under Blender."""

import os
import tempfile

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from skyscape.sky import night_nodes, runtime  # isort: skip
from skyscape.sky.nodebuilder import NodeBuilder  # isort: skip

pytestmark = pytest.mark.blender


@pytest.fixture
def scene():
    s = bpy.data.scenes.new("runtime test")
    yield s
    bpy.data.scenes.remove(s)


def test_write_then_read_back(scene):
    assert runtime.write_runtime(scene, {"sun_direction": (0.1, 0.2, 0.97), "night_factor": 0.4}) is True
    assert list(scene["skyscape_rt_sun_direction"]) == [0.1, 0.2, 0.97]
    assert scene["skyscape_rt_night_factor"] == pytest.approx(0.4)
    assert runtime.write_runtime(scene, {"sun_direction": (0.1, 0.2, 0.97), "night_factor": 0.4}) is False


def test_unknown_field_or_wrong_size_writes_nothing(scene):
    with pytest.raises(ValueError):
        runtime.write_runtime(scene, {"sun_direction": (1, 0), "night_factor": 0.3})
    assert "skyscape_rt_night_factor" not in scene
    assert "skyscape_rt_sun_direction" not in scene
    with pytest.raises(KeyError):
        runtime.write_runtime(scene, {"bogus": 1.0})
    with pytest.raises(KeyError):
        runtime.attribute_name("bogus")


def test_clear_removes_only_runtime_keys(scene):
    scene["mine"] = 1
    runtime.write_runtime(scene, {"night_factor": 0.5, "moon_direction": (0.0, 0.0, 1.0)})
    runtime.clear_runtime(scene)
    assert "skyscape_rt_night_factor" not in scene
    assert "skyscape_rt_moon_direction" not in scene
    assert scene["mine"] == 1


def test_fields_cover_every_planet():
    for name in night_nodes.PLANET_COLORS:
        assert runtime.FIELDS[f"planet_{name}_direction"] == 3
        assert runtime.FIELDS[f"planet_{name}_strength"] == 1
    assert sum(1 for f in runtime.FIELDS if f.startswith("planet_")) == 2 * len(night_nodes.PLANET_COLORS)


@pytest.mark.parametrize("engine", ["BLENDER_EEVEE", "CYCLES"])
def test_attribute_reaches_both_engines(engine):
    scene = bpy.data.scenes.new("runtime render")
    world = bpy.data.worlds.new("runtime world")
    cam_data = bpy.data.cameras.new("runtime cam")
    cam = bpy.data.objects.new("runtime cam", cam_data)
    try:
        scene.collection.objects.link(cam)
        scene.camera = cam
        scene.world = world
        tree = world.node_tree  # Blender 5 worlds have a node tree from the start
        tree.nodes.clear()
        b = NodeBuilder(tree)
        out = b.add("ShaderNodeOutputWorld", "Output", 2)
        bg = b.add("ShaderNodeBackground", "Background", 1)
        b.link(runtime.runtime_socket(b, "cloud_sun_rgb", 0), bg.inputs["Color"])
        b.link(bg.outputs["Background"], out.inputs["Surface"])
        runtime.write_runtime(scene, {"cloud_sun_rgb": (0.25, 0.5, 0.75)})
        scene.render.engine = engine
        if engine == "CYCLES":
            scene.cycles.samples = 4
            scene.cycles.device = "CPU"
            scene.cycles.use_denoising = False
        scene.view_settings.view_transform = "Standard"
        scene.render.resolution_x = scene.render.resolution_y = 8
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "32"
        path = os.path.join(tempfile.mkdtemp(prefix="skyscape_rt_"), "r.exr")
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True, scene=scene.name)
        img = bpy.data.images.load(path)
        try:
            px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
        finally:
            bpy.data.images.remove(img)
            os.remove(path)
        mean = px.reshape(-1, 4)[:, :3].mean(axis=0)
        assert mean == pytest.approx((0.25, 0.5, 0.75), abs=0.01)
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.worlds.remove(world)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cam_data)
