"""Tests for skyscape.sky.milkyway_map: converting, finding and showing the downloaded map. Runs only under Blender.

The downloaded original is a tiny made-up EXR in a temporary folder; no test reads the user's own folder."""

import os

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from skyscape import handlers  # isort: skip
from skyscape.constants import OWNED_PROP, owned_name  # isort: skip
from skyscape.sky import milkyway_map as mw  # isort: skip
from skyscape.sky import night_nodes  # isort: skip
from skyscape.sky.scene_setup import find_owned  # isort: skip
from skyscape.sky.world_nodes import BUILD_PROP, sky_tree  # isort: skip

pytestmark = pytest.mark.blender


def _pixels(image):
    data = np.empty(image.size[0] * image.size[1] * image.channels, np.float32)
    image.pixels.foreach_get(data)
    return data.reshape(image.size[1], image.size[0], image.channels)[:, :, :3]


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "data_dir", lambda create=False: str(tmp_path))
    monkeypatch.setattr(mw, "SOURCE_SIZE", (64, 32))
    monkeypatch.setattr(mw, "SIZES", {"8K": 64, "4K": 32, "2K": 16})
    return tmp_path


@pytest.fixture
def source(folder):
    """The "original": a smooth gradient with values far below what 8 bits can hold."""
    y, x = np.mgrid[0:32, 0:64].astype(np.float32)
    rgba = np.stack([0.002 + x / 6400, 0.001 + y / 3200, np.full_like(x, 0.004), np.ones_like(x)], axis=2)
    image = bpy.data.images.new("made up", 64, 32, float_buffer=True, is_data=True)
    image.pixels.foreach_set(rgba.ravel())
    image.filepath_raw, image.file_format = mw.source_path(), "OPEN_EXR"
    image.save()
    bpy.data.images.remove(image)
    return rgba[:, :, :3]


def _difference(got, want):
    """Largest difference away from the poles and from the seam at the map's edge, where ``even_grain`` changes the gradient."""
    h, w = want.shape[:2]
    middle = np.s_[h // 4:h - h // 4, w // 8:w - w // 8]
    return np.abs(got[middle] - want[middle]).max()


def _shown():
    nodes = sky_tree(find_owned(bpy.context).world).nodes
    return nodes[owned_name("Milky Way")].image, nodes[owned_name("Milky Way Gain")].inputs["Scale"].default_value


def test_outside_an_installed_extension_there_is_no_folder():
    assert mw.data_dir() == "" and not mw.has_source()


@pytest.mark.parametrize("size", ["8K", "4K", "2K"])
def test_convert_keeps_the_values_at_every_size(source, size):
    scenes, images = set(bpy.data.scenes), set(bpy.data.images)
    assert mw.convert(size, "LIGHT")
    assert (set(bpy.data.scenes), set(bpy.data.images)) == (scenes, images)  # nothing left behind
    image = mw.map_image(size, "LIGHT")
    width = mw.SIZES[size]
    step = 64 // width
    want = source.reshape(width // 2, step, width, step, 3).mean(axis=(1, 3))
    assert tuple(image.size) == (width, width // 2) and image.is_float and image.packed_file is not None
    assert image.colorspace_settings.name == "Linear Rec.709"
    assert _difference(_pixels(image), want) < 5e-4


def test_convert_ignores_the_files_working_colour_space(source):
    """The original is Linear Rec.709; saving through the scene must not turn it into the file's working space."""
    space = bpy.data.colorspace.working_space
    assert space != "ACEScg"
    try:
        bpy.ops.wm.set_working_color_space(working_space="ACEScg", convert_colors=False)
        assert bpy.data.colorspace.working_space == "ACEScg"
        assert mw.convert("8K", "LIGHT")
        image = bpy.data.images.load(mw.variant_path("8K", "LIGHT"))
        image.colorspace_settings.name = "Non-Color"  # the numbers in the file; Blender gives pixels in the working space otherwise
        assert _difference(_pixels(image), source) < 5e-4
    finally:
        bpy.ops.wm.set_working_color_space(working_space=space, convert_colors=False)


def test_a_new_sky_uses_the_download_and_a_setting_changes_it(ui_scene, source):
    bpy.ops.skyscape.create_sky()
    image, gain = _shown()
    assert image.name == owned_name("Milky Way High-Res 8K Balanced") and gain == pytest.approx(night_nodes.MILKY_WAY_GAIN)
    ui_scene.skyscape.milky_way_size = "2K"
    assert _shown()[0].name == owned_name("Milky Way High-Res 2K Balanced")
    assert owned_name("Milky Way High-Res 8K Balanced") not in bpy.data.images  # not left in the file


def test_without_a_download_the_bundled_map_shows(ui_scene, folder):
    bpy.ops.skyscape.create_sky()
    image, gain = _shown()
    assert image.name == owned_name("Milky Way 2K Bundled") and gain == pytest.approx(night_nodes.MILKY_WAY_GAIN)


def test_a_file_keeps_its_packed_map_on_a_computer_without_the_download(ui_scene, source, folder):
    bpy.ops.skyscape.create_sky()
    for name in os.listdir(folder):
        os.remove(folder / name)
    handlers.load_post_handler()
    assert _shown()[0].name == owned_name("Milky Way High-Res 8K Balanced")
    ui_scene.skyscape.milky_way_size = "4K"  # cannot be made here: better the packed one than the small one
    assert _shown()[0].name == owned_name("Milky Way High-Res 8K Balanced")


def test_a_broken_original_is_not_used(ui_scene, folder):
    (folder / mw.SOURCE_FILE).write_bytes(b"not a picture")
    assert not mw.is_map(mw.source_path())
    bpy.ops.skyscape.create_sky()
    assert _shown()[0].name == owned_name("Milky Way 2K Bundled")


def test_an_older_files_dimmer_setting_is_not_kept_with_the_new_map(ui_scene, folder):
    """Versions up to 0.1.1 packed a map 2.1 times brighter, with a gain to match."""
    bpy.ops.skyscape.create_sky()
    tree = sky_tree(find_owned(bpy.context).world)
    old = bpy.data.images.new(owned_name("Milky Way Map"), 8, 4)
    old[OWNED_PROP] = True
    tree.nodes[owned_name("Milky Way")].image = old
    tree.nodes[owned_name("Milky Way Gain")].inputs["Scale"].default_value = 0.35
    tree[BUILD_PROP] = "2" + tree[BUILD_PROP][tree[BUILD_PROP].index("|"):]
    handlers.load_post_handler()
    image, gain = _shown()
    assert image.name == owned_name("Milky Way 2K Bundled") and gain == pytest.approx(night_nodes.MILKY_WAY_GAIN)


@pytest.mark.parametrize("dec_deg", [0.0, 60.0, 80.0, 86.0])
def test_fine_grain_is_as_wide_as_the_projection_stretches_it(dec_deg):
    """Owner report: faint stars turned into rays pinching at the pole. Two points half a map pixel apart on the sky must look alike
    at any declination, though they are many pixels apart along right ascension near the pole."""
    noise = np.random.default_rng(1).random((512, 1024, 3), dtype=np.float32)
    even = mw.even_grain(noise)
    row = round((dec_deg + 90.0) / 180.0 * 512)
    band = even[row - 3:row + 4] - even[row - 3:row + 4].mean(axis=1, keepdims=True)
    lag = round(0.5 / np.cos(np.radians(dec_deg)))
    alike = (band * np.roll(band, lag, axis=1)).mean() / (band * band).mean() if lag else 1.0
    assert alike > 0.6, alike
    assert abs(even[row].mean() - noise[row].mean()) < 1e-3
    if dec_deg == 0.0:
        assert np.allclose(even[row], noise[row], atol=1e-3)  # nothing is blurred where nothing is stretched


def test_the_bundled_map_has_no_rays_at_the_poles():
    pixels = _pixels(night_nodes.milky_way_image()).mean(axis=2)
    for dec_deg in (-85.0, 85.0):
        row = round((dec_deg + 90.0) / 180.0 * 1024)
        band = pixels[row - 3:row + 4]
        spectrum = np.fft.rfft(band - band.mean(axis=1, keepdims=True), axis=1)
        spectrum[:, :32] = 0.0  # real structure, wider than 11 degrees of right ascension
        assert np.fft.irfft(spectrum, 2048, axis=1).std() / band.mean() < 0.15
