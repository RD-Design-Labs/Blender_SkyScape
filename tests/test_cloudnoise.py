"""Tests for skyscape.sky.cloudnoise: the precomputed cloud noise. The comparison with Blender's own noise runs only under Blender."""

import os
import tempfile

import numpy as np
import pytest

from skyscape.sky import cloudnoise


@pytest.fixture(scope="module")
def noise():
    return cloudnoise.build_noise()


def test_noise_is_the_same_every_time(noise):
    assert noise.shape == (cloudnoise.SIZE, cloudnoise.SIZE, 4) and noise.dtype == np.float32
    assert np.array_equal(noise, cloudnoise.build_noise())


def test_noise_repeats_without_a_seam(noise):
    """The step across the image's edge, a line of the noise lattice, is like the step across every other lattice line."""
    cell = cloudnoise.SIZE // cloudnoise.PERIOD
    for axis in (0, 1):
        across = np.abs(np.roll(noise, -1, axis=axis) - noise).mean(axis=(1 - axis, 2))[cell - 1 :: cell]
        assert across[-1] == pytest.approx(across[:-1].mean(), rel=0.25)


def test_the_two_evolving_fields_are_independent_and_alike(noise):
    a, b = noise[..., 0].ravel(), noise[..., 1].ravel()
    assert abs(np.corrcoef(a, b)[0, 1]) < 0.06
    assert a.std() == pytest.approx(b.std(), rel=0.06)
    assert a.mean() == pytest.approx(0.5, abs=0.01) and b.mean() == pytest.approx(0.5, abs=0.01)


@pytest.mark.parametrize("octaves", [4, 6, 8])
def test_octave_weights_continue_the_series(octaves):
    base, fine = cloudnoise.octave_weights(octaves)
    assert fine / base == pytest.approx(cloudnoise.ROUGHNESS**cloudnoise.OCTAVES)
    assert 0.8 < base < 1.0


def test_seeds_start_in_different_places():
    offsets = {tuple(round(v, 3) for v in cloudnoise.seed_offset(seed)) for seed in range(500)}
    assert len(offsets) == 500
    assert all(0.0 <= v < cloudnoise.PERIOD for pair in offsets for v in pair)


@pytest.mark.blender
@pytest.mark.parametrize(("dims", "channel", "roughness"), [("4D", 0, cloudnoise.ROUGHNESS), ("3D", 2, cloudnoise.WARP_ROUGHNESS)])
def test_noise_spread_matches_blenders_noise_texture(noise, dims, channel, roughness):
    """Coverage thresholds the noise, so its mean and spread must be those of Blender's own Noise Texture (rendered here as
    an emission plane: the independent source), octave for octave."""
    bpy = pytest.importorskip("bpy")
    scene = bpy.data.scenes.new("noise reference")
    scene.render.engine = "CYCLES"
    scene.cycles.device, scene.cycles.samples, scene.cycles.use_denoising = "CPU", 1, False
    scene.cycles.filter_width = 0.01
    scene.render.resolution_x = scene.render.resolution_y = 512
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format, scene.render.image_settings.color_depth = "OPEN_EXR", "32"
    mesh = bpy.data.meshes.new("noise plane")
    mesh.from_pydata([(-32, -32, 0), (32, -32, 0), (32, 32, 0), (-32, 32, 0)], [], [(0, 1, 2, 3)])
    mat = bpy.data.materials.new("noise emission")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    geo, tex = nodes.new("ShaderNodeNewGeometry"), nodes.new("ShaderNodeTexNoise")
    emit, out = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeOutputMaterial")
    tex.noise_dimensions = dims
    tex.inputs["Scale"].default_value = 1.0
    tex.inputs["Detail"].default_value = cloudnoise.OCTAVES - 1.0  # Detail n sums n + 1 octaves
    tex.inputs["Roughness"].default_value = roughness
    offset = nodes.new("ShaderNodeVectorMath")
    offset.inputs[1].default_value = (3.1, 5.7, 0.43)
    links.new(geo.outputs["Position"], offset.inputs[0])
    links.new(offset.outputs[0], tex.inputs["Vector"])
    if dims == "4D":
        tex.inputs["W"].default_value = 0.37
    links.new(tex.outputs["Fac"], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs["Surface"])
    mesh.materials.append(mat)
    plane = bpy.data.objects.new("noise plane", mesh)
    cam_data = bpy.data.cameras.new("noise cam")
    cam_data.type, cam_data.ortho_scale = "ORTHO", 64.0
    cam = bpy.data.objects.new("noise cam", cam_data)
    cam.location = (0.0, 0.0, 10.0)
    scene.collection.objects.link(plane)
    scene.collection.objects.link(cam)
    scene.camera = cam
    path = os.path.join(tempfile.mkdtemp(prefix="skyscape_noise_"), "r.exr")
    scene.render.filepath = path
    try:
        bpy.ops.render.render(write_still=True, scene=scene.name)
        image = bpy.data.images.load(path)
        px = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(px)
        bpy.data.images.remove(image)
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.objects.remove(plane)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cam_data)
        bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(mat)
    theirs, ours = px.reshape(-1, 4)[:, 0], noise[..., channel]
    print(f"NOISE {dims}: Blender mean {theirs.mean():.4f} std {theirs.std():.4f} | ours mean {ours.mean():.4f} std {ours.std():.4f}")
    assert ours.mean() == pytest.approx(theirs.mean(), abs=0.015)
    assert ours.std() == pytest.approx(theirs.std(), rel=0.12)
