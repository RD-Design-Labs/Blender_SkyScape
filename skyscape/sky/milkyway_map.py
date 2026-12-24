"""The high-resolution Milky Way map: where the download is kept, and the converted copy a sky shows. Needs bpy.

NASA's original (``SOURCE_FILE``, 8192x4096, half float) stays in the extension's own user folder. A sky uses a copy
converted from it for the scene's Size and Compression: EXR, half float, DWAA. Converted copies are kept in the same folder,
and the one in use is packed into the .blend, so a file also looks right on a computer without the download.

The map has the orientation of ``data/milkyway.jpg`` (see ``night_nodes``) and holds no bright stars: ``night_nodes`` draws those.
No network here: ``milkyway_download`` fetches the original.
"""

import os

import bpy
import numpy as np

from ..constants import OWNED_PROP, owned_name
from .night_nodes import MILKY_WAY_GAIN as BUNDLED_GAIN
from .night_nodes import milky_way_image

SOURCE_URL = "https://assets.science.nasa.gov/content/dam/science/cds/svs/a000000/a004800/a004851/milkyway_2020_8k.exr"
SOURCE_FILE = "milkyway_2020_8k.exr"
SOURCE_SIZE = (8192, 4096)
SOURCE_MB = 137
SIZES: dict[str, int] = {"8K": 8192, "4K": 4096, "2K": 2048}  # width in pixels
COMPRESSION: dict[str, int] = {"LIGHT": 90, "BALANCED": 60, "STRONG": 30}  # Blender's quality number for DWAA
MAP_GAIN = 2.1 * BUNDLED_GAIN  # the original is 2.1 times darker than the bundled print version (median and 99th percentile)
_PREFIX = owned_name("Milky Way Map ")  # the bundled map is "SkyScape Milky Way Map", without a size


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
    return os.path.join(data_dir(), f"milkyway_{_variant(size, compression).replace(' ', '_').lower()}.exr")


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


def _shrunk(image: "bpy.types.Image", width: int) -> "bpy.types.Image":
    """A new image of ``width`` pixels whose pixels are the means of whole blocks of ``image``."""
    full_w, full_h = image.size
    step = full_w // width
    pixels = np.empty(full_w * full_h * image.channels, np.float32)
    image.pixels.foreach_get(pixels)
    small = pixels.reshape(full_h // step, step, width, step, image.channels).mean(axis=(1, 3))
    rgba = np.ones((full_h // step, width, 4), np.float32)
    rgba[:, :, :3] = small[:, :, :3]
    out = bpy.data.images.new(owned_name("Milky Way Conversion"), width, full_h // step, float_buffer=True, is_data=True)
    out.pixels.foreach_set(rgba.ravel())
    return out


def convert(size: str, compression: str) -> bool:
    """Write the copy for ``size`` and ``compression`` from the original (about 3 seconds). False when that is not possible."""
    path = variant_path(size, compression)
    part = path + ".part.exr"
    images, scene = [], None
    try:
        images.append(bpy.data.images.load(source_path()))
        if tuple(images[0].size) != SOURCE_SIZE:
            return False
        images[0].colorspace_settings.name = "Non-Color"  # plain numbers: saving must not convert them to the file's working space
        if SIZES[size] < SOURCE_SIZE[0]:
            images.append(_shrunk(images[0], SIZES[size]))
        scene = bpy.data.scenes.new(owned_name("Milky Way Conversion"))  # the only place Blender takes these settings from
        options = scene.render.image_settings
        options.file_format, options.color_mode, options.color_depth = "OPEN_EXR", "RGB", "16"
        options.exr_codec, options.quality = "DWAA", COMPRESSION[compression]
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
    node, gain = tree.nodes.get(owned_name("Milky Way")), tree.nodes.get(owned_name("Milky Way Gain"))
    if node is None or gain is None:
        return False
    image = map_image(size, compression)
    if image is None and may_convert and has_source() and convert(size, compression):
        image = map_image(size, compression)
    if image is None:
        image = next(iter(_packed_maps()), None)
    value = MAP_GAIN if image is not None else BUNDLED_GAIN
    image = image or milky_way_image()
    if node.image == image:
        return False
    node.image = image
    gain.inputs["Scale"].default_value = value
    for other in _packed_maps():
        if other.users == 0:
            bpy.data.images.remove(other)  # or the .blend would carry every copy tried
    return True


def remove_files() -> None:
    """Delete the original and the converted copies. Skies keep the copy packed in their file."""
    ours = [source_path(), *(variant_path(s, c) for s in SIZES for c in COMPRESSION)]
    for path in ours if data_dir() else []:
        if os.path.isfile(path):
            os.remove(path)
