"""The high-resolution Milky Way map: where the download is kept, and the converted copy a sky shows. Needs bpy.

NASA's original (``SOURCE_FILE``, 8192x4096, half float) stays in the extension's own user folder. A sky uses a copy
converted from it for the scene's Size and Compression: EXR, half float, DWAA. Converted copies are kept in the same folder,
and the one in use is packed into the .blend, so a file also looks right on a computer without the download.

The bundled ``data/milkyway.exr`` is a 2K copy of the same original (``scripts/build_milkyway.py``), so orientation and brightness match.
Neither holds bright stars: ``night_nodes`` draws those.
No network here: ``milkyway_download`` fetches the original.
"""

import os

import bpy
import numpy as np

from ..constants import OWNED_PROP, owned_name
from .night_nodes import milky_way_image

SOURCE_URL = "https://assets.science.nasa.gov/content/dam/science/cds/svs/a000000/a004800/a004851/milkyway_2020_8k.exr"
SOURCE_FILE = "milkyway_2020_8k.exr"
SOURCE_SIZE = (8192, 4096)
SOURCE_MB = 137
SIZES: dict[str, int] = {"8K": 8192, "4K": 4096, "2K": 2048}  # width in pixels
COMPRESSION: dict[str, int] = {"LIGHT": 90, "BALANCED": 60, "STRONG": 30}  # Blender's quality number for DWAA
_COPY = "milkyway_even_"  # start of the converted copies' file names
_PREFIX = owned_name("Milky Way High-Res ")  # a new name for each new way to convert: older files and folders hold older copies


def data_dir(create: bool = False) -> str:
    """The extension's own user folder for the map, or "" when SkyScape does not run as an installed extension."""
    try:
        return bpy.utils.extension_path_user(__package__.rpartition(".")[0], path="milkyway", create=create)
    except ValueError:
        return ""


def source_path() -> str:
    return os.path.join(data_dir(), SOURCE_FILE)


def has_source() -> bool:
    return bool(data_dir()) and os.path.isfile(source_path())


def _variant(size: str, compression: str) -> str:
    return f"{size} {compression.title()}"


def variant_path(size: str, compression: str) -> str:
    return os.path.join(data_dir(), f"{_COPY}{_variant(size, compression).replace(' ', '_').lower()}.exr")


def is_map(path: str) -> bool:
    """True when the file at ``path`` is a readable picture of the original's size."""
    try:
        image = bpy.data.images.load(path)
    except RuntimeError:
        return False
    try:
        return tuple(image.size) == SOURCE_SIZE
    finally:
        bpy.data.images.remove(image)


def even_grain(pixels: np.ndarray) -> np.ndarray:
    """``pixels`` (height, width, channels of an equirectangular map) with each row smoothed along right ascension by as much as the
    projection stretches it there, so that the finest detail is as wide as it is high on the sky.

    The map has as many pixels in the short rows near a pole as at the equator. Faint stars a pixel wide show there as rays that
    meet at the pole."""
    height, width = pixels.shape[:2]
    declination = (np.arange(height) + 0.5) / height * np.pi - np.pi / 2
    sigma = 0.6 * np.sqrt(1.0 / np.cos(declination) ** 2 - 1.0)  # pixels; 0 at the equator
    frequency = np.fft.rfftfreq(width)  # cycles per pixel
    out = pixels.copy()
    for rows in np.array_split(np.flatnonzero(sigma > 0.25), 32):  # in parts: the 8K map would need gigabytes at once
        if len(rows):
            keep = np.exp(-2.0 * (np.pi * sigma[rows, None] * frequency) ** 2)[:, :, None]
            out[rows] = np.fft.irfft(np.fft.rfft(pixels[rows], axis=1) * keep, width, axis=1)
    return out


def _prepared(image: "bpy.types.Image", width: int) -> "bpy.types.Image":
    """A new image of ``width`` pixels: the means of whole blocks of ``image``, with even grain."""
    full_w, full_h = image.size
    step = full_w // width
    pixels = np.empty(full_w * full_h * image.channels, np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(full_h, full_w, image.channels)[:, :, :3]
    if step > 1:
        pixels = pixels.reshape(full_h // step, step, width, step, 3).mean(axis=(1, 3))
    rgba = np.ones((full_h // step, width, 4), np.float32)
    rgba[:, :, :3] = even_grain(pixels)
    out = bpy.data.images.new(owned_name("Milky Way Conversion"), width, full_h // step, float_buffer=True, is_data=True)
    out.pixels.foreach_set(rgba.ravel())
    return out


def convert(size: str, compression: str) -> bool:
    """Write the copy for ``size`` and ``compression`` from the original (about 5 seconds). False when that is not possible."""
    return write_copy(source_path(), variant_path(size, compression), SIZES[size], COMPRESSION[compression])


def write_copy(source: str, path: str, width: int, quality: int) -> bool:
    """Write the original at ``source`` to ``path``, ``width`` pixels wide, as half-float DWAA EXR of Blender's ``quality`` (0 to 100)."""
    part = path + ".part.exr"
    images, scene = [], None
    try:
        images.append(bpy.data.images.load(source))
        if tuple(images[0].size) != SOURCE_SIZE:
            return False
        images[0].colorspace_settings.name = "Non-Color"  # plain numbers: saving must not convert them to the file's working space
        images.append(_prepared(images[0], width))
        scene = bpy.data.scenes.new(owned_name("Milky Way Conversion"))  # the only place Blender takes these settings from
        options = scene.render.image_settings
        options.file_format, options.color_mode, options.color_depth = "OPEN_EXR", "RGB", "16"
        options.exr_codec, options.quality = "DWAA", quality
        images[-1].save_render(part, scene=scene)
        os.replace(part, path)
    except (RuntimeError, OSError):
        return False
    finally:
        if scene is not None:
            bpy.data.scenes.remove(scene)
        for image in images:
            bpy.data.images.remove(image)
        if os.path.isfile(part):
            os.remove(part)
    return True


def map_image(size: str, compression: str) -> "bpy.types.Image | None":
    """The converted map, from the file it is packed in or from the folder; ``None`` when neither has it."""
    name = _PREFIX + _variant(size, compression)
    image = bpy.data.images.get(name)
    if image is not None and image.get(OWNED_PROP):
        return image
    if not data_dir() or not os.path.isfile(variant_path(size, compression)):
        return None
    try:
        image = bpy.data.images.load(variant_path(size, compression))
    except RuntimeError:
        return None
    if image.size[0] != SIZES[size]:
        bpy.data.images.remove(image)
        return None
    image.name = name
    image[OWNED_PROP] = True
    image.colorspace_settings.name = "Linear Rec.709"
    image.pack()
    return image


def _packed_maps() -> list:
    return [i for i in bpy.data.images if i.get(OWNED_PROP) and i.name.startswith(_PREFIX) and i.library is None]


def apply_map(tree: "bpy.types.ShaderNodeTree", size: str, compression: str, may_convert: bool = True) -> bool:
    """Show the best Milky Way there is in a sky tree: the wanted copy (converted now if only the original is there), else a
    copy the file already holds, else the bundled map. Edits the nodes only when that changes something; returns whether."""
    node = tree.nodes.get(owned_name("Milky Way"))
    if node is None:
        return False
    image = map_image(size, compression)
    if image is None and may_convert and has_source() and convert(size, compression):
        image = map_image(size, compression)
    if image is None:
        image = next(iter(_packed_maps()), None)
    image = image or milky_way_image()
    if node.image == image:
        return False
    node.image = image
    for other in _packed_maps():
        if other.users == 0:
            bpy.data.images.remove(other)  # or the .blend would carry every copy tried
    return True


def remove_files() -> None:
    """Delete the original and the converted copies. Skies keep the copy packed in their file."""
    old = [variant_path(s, c).replace(_COPY, "milkyway_") for s in SIZES for c in COMPRESSION]  # made before the grain was evened
    ours = [source_path(), *(variant_path(s, c) for s in SIZES for c in COMPRESSION), *old]
    for path in ours if data_dir() else []:
        if os.path.isfile(path):
            os.remove(path)
