"""The sky table as a Blender image, filled a few tiles at a time. Needs bpy.

``skytable`` gives the sky of one atmosphere for 64 sun elevations, but the shader only ever reads the two tiles around
the present sun. So a new atmosphere (haze, visibility, elevation: a slider being dragged) computes those two and shows
the sky at once; the rest are computed when they are needed:

* ``ensure_tiles`` computes, there and then, any tile a new sun elevation needs. The per-frame path calls it; on a full
  table it is one dictionary lookup.
* In a GUI Blender a worker thread fills the remaining tiles once the sliders have rested for ``REST_S``. The thread
  only runs numpy; a timer on the main thread uploads the result.
* ``complete_tables`` fills everything at once. Call it before a render, whose thread must not write an image.

A changed atmosphere reuses the image: the pixels are rewritten and the image is renamed to the new key, so no node is
edited and no shader regenerated. An image is told apart by its session id, never by name or address. What this module
remembers about it (``_fills``) is checked against the key stored on the image, because an undo restores the old key on an
image that may hold other pixels, or none.
"""

import threading
import time
from dataclasses import dataclass, field

import bpy
import numpy as np

from ..constants import OWNED_PROP, owned_name
from .skymodel import AtmosphereParams
from .skytable import TILE_H, TILE_W, TILES_X, TILES_Y, blank_table, fill_tile, fill_tiles, table_key, tiles_for

TABLE_KEY_PROP = "skyscape_table_key"
TABLE_PREFIX = owned_name("Sky Table ")
TABLE_PROBE_PROP = "skyscape_table_probe"  # the stored value of one texel, to tell a filled table from a blank one
PROBE_INDEX_PROP = "skyscape_table_probe_index"  # where that texel is in image.pixels
ALL_TILES = frozenset(range(TILES_X * TILES_Y))

REST_S = 0.6  # the background fill starts this long after the last change of atmosphere
_POLL_S = 0.1


@dataclass
class _Fill:
    """What an image holds: the atmosphere, and while tiles are missing, the table being filled."""

    params: AtmosphereParams
    key: str
    table: np.ndarray | None  # None once the image is full
    missing: set[int]
    changed_s: float = field(default_factory=time.monotonic)
    worker: threading.Thread | None = None
    cancelled: bool = False


_fills: dict[int, _Fill] = {}  # image session_uid -> what this session put in it


def forget_tables() -> None:
    """Forget what the table images hold (call after a file load: reloaded images come back blank)."""
    for fill in _fills.values():
        fill.cancelled = True
    _fills.clear()


def forget_table(image: "bpy.types.Image") -> None:
    """Forget one image (call before removing it)."""
    fill = _fills.pop(image.session_uid, None)
    if fill is not None:
        fill.cancelled = True


def table_pixels_present(image: "bpy.types.Image") -> bool:
    """True when the image holds the pixels it was filled with: its probe texel equals the stored probe value. A
    generated image reloaded from a file is blank there. Reads the pixel buffer once, so never on the per-frame path."""
    stored = image.get(TABLE_PROBE_PROP)
    if stored is None:
        return False
    return abs(float(image.pixels[int(image.get(PROBE_INDEX_PROP, 0))]) - float(stored)) <= 1e-6 * max(1.0, abs(float(stored)))


def _fill_of(image: "bpy.types.Image") -> _Fill | None:
    """The record of ``image``, if it is about the atmosphere the image says it holds."""
    fill = _fills.get(image.session_uid)
    return fill if fill is not None and fill.key == image.get(TABLE_KEY_PROP) else None


def table_is_filled(image: "bpy.types.Image") -> bool:
    """True when the image still shows the atmosphere of its key: this session filled it for that key and its pixels are
    there (for builds and undo, not the per-frame path)."""
    return _fill_of(image) is not None and table_pixels_present(image)


def _probe_index(fill: _Fill) -> int:
    """Index in image.pixels of the red of a filled tile's top-left texel (the view at the zenith)."""
    tile = min(ALL_TILES - fill.missing)
    return (((tile // TILES_X + 1) * TILE_H - 1) * TILES_X * TILE_W + (tile % TILES_X) * TILE_W) * 4


def _upload(image: "bpy.types.Image", fill: _Fill) -> None:
    assert fill.table is not None
    flat = fill.table.ravel()
    image.pixels.foreach_set(flat)
    image.update()
    index = _probe_index(fill)
    image[PROBE_INDEX_PROP] = index
    image[TABLE_PROBE_PROP] = float(flat[index])
    if not fill.missing:
        fill.table = None  # the image has it all: 32 MB back


def _new_image(name: str) -> "bpy.types.Image":
    image = bpy.data.images.new(name, TILES_X * TILE_W, TILES_Y * TILE_H, alpha=True, float_buffer=True, is_data=True)
    image[OWNED_PROP] = True
    # Before the pixels (changing these afterwards regenerates the image). A blank table (reopened without SkyScape, or
    # back from an undo step) regenerates in the generated colour, alpha 0, and the lookup multiplies by alpha: it draws
    # black, not the radiance exp(0) = 1 of a zero log. Filled texels have alpha 1. Channel packed: the colour is never
    # premultiplied or divided by the alpha.
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    image.generated_color = (0.0, 0.0, 0.0, 0.0)
    return image


def table_image(
    params: AtmosphereParams, sun_elevation_rad: float | None = None, reuse: "bpy.types.Image | None" = None
) -> "bpy.types.Image":
    """The sky table image of an atmosphere (float, Non-Color, owned, ``["skyscape_table_key"]``). Filled whole, or with
    ``sun_elevation_rad`` only as far as that sun needs. An image that already holds this atmosphere is returned as it is;
    otherwise ``reuse`` (a table image nothing else uses) is refilled for it, or a new image is made."""
    key = table_key(params)
    name = TABLE_PREFIX + key
    image = bpy.data.images.get(name)
    if image is not None and not (image.get(OWNED_PROP) and tuple(image.size) == (TILES_X * TILE_W, TILES_Y * TILE_H)):
        image = None  # not ours, or not a table
    if image is None and reuse is not None:
        image = reuse
        image.name = name
    if image is None:
        image = _new_image(name)
    if image.get(TABLE_KEY_PROP) != key or not table_is_filled(image):
        forget_table(image)
        image[TABLE_KEY_PROP] = key
        _fills[image.session_uid] = _Fill(params, key, blank_table(), set(ALL_TILES))
    ensure_tiles(image, sun_elevation_rad)
    return image


def ensure_tiles(image: "bpy.types.Image", sun_elevation_rad: float | None = None) -> bool:
    """Compute and upload the tiles the lookup reads at a sun elevation (all of them with ``None``) if any is missing.
    Returns True when it wrote the image. An image this session has not filled is left alone."""
    fill = _fills.get(image.session_uid)
    if fill is None or not fill.missing:
        return False
    need = fill.missing if sun_elevation_rad is None else fill.missing.intersection(tiles_for(sun_elevation_rad))
    if not need:
        return False
    todo = sorted(need)
    fill_tiles(fill.params, fill.table, todo)
    fill.missing.difference_update(todo)
    _upload(image, fill)
    if fill.missing and not bpy.app.background:
        _start_rest_timer()
    return True


def complete_tables() -> None:
    """Fill every table that still misses tiles."""
    for image in [i for i in bpy.data.images if i.session_uid in _fills]:
        ensure_tiles(image)


# ---------------------------------------------------------------- the background fill


def _work(fill: _Fill, tiles: list[int]) -> None:
    """Worker thread: numpy only. Stops between tiles when the atmosphere has changed or the table is complete."""
    for i in tiles:
        if fill.cancelled:
            return
        table = fill.table
        if table is None:
            return
        fill_tile(fill.params, table, i)


def _background_fill() -> float | None:
    """Timer: once a table has rested, fill it in a thread, then upload. Returns None (stops) when nothing is missing."""
    busy = False
    images = {i.session_uid: i for i in bpy.data.images}
    for uid, fill in list(_fills.items()):
        if uid not in images:  # the image is gone (removed or undone)
            fill.cancelled = True
            del _fills[uid]
        elif not fill.missing:
            continue
        elif fill.worker is not None and not fill.worker.is_alive():
            fill.missing.clear()
            fill.worker = None
            _upload(images[uid], fill)
        else:
            busy = True
            if fill.worker is None and time.monotonic() - fill.changed_s >= REST_S:
                fill.worker = threading.Thread(target=_work, args=(fill, sorted(fill.missing)), name="SkyScape sky table", daemon=True)
                fill.worker.start()
    return _POLL_S if busy else None


def _start_rest_timer() -> None:
    if not bpy.app.timers.is_registered(_background_fill):
        bpy.app.timers.register(_background_fill, first_interval=REST_S)


def stop_background_fill() -> None:
    """Unregister the timer and stop the threads (unregister of the add-on). The tiles stay on demand."""
    if bpy.app.timers.is_registered(_background_fill):
        bpy.app.timers.unregister(_background_fill)
    for fill in _fills.values():
        fill.cancelled = True
        if fill.worker is not None:
            fill.worker.join()
            fill.worker = None
        fill.cancelled = False
