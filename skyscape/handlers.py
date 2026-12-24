"""Blender app handlers: keep the sky in step with the frame, and rebuild what a file load loses.

``frame_change_handler`` runs after every frame change (viewport scrub, playback and render). For a scene with a SkyScape
sky it computes the moment to show (the timelapse mapping when the timelapse is on, else the manual time, which may be
keyframed) and calls ``driver.update_sky_time``, which writes runtime values on the scene. During a render it also
tags the scene (``scene.update_tag()``): without that an animation render can keep the first frame's values; that tag
also re-bakes the world light probe, so the throttled probe refresh (``probe_refresh.note_sun``) is skipped. The
render_init / render_complete / render_cancel handlers tell it a render is running, because a background render has
no render job for ``bpy.app.is_job_running``. A scene without a SkyScape sky is never touched.

``load_post_handler`` runs after a file opens: generated images (the baked star map) do not survive a save, so every sky
is rebuilt, which re-bakes them. ``undo_redo_post_handler`` refills a sky table that an undo or redo brought back blank.
All handlers are ``persistent`` (Blender drops other handlers on file load) and are registered at most once however
often ``register`` runs.
"""

import types

import bpy
from bpy.app.handlers import persistent

from .sky import driver, probe_refresh
from .sky.cloud_nodes import forget_noise
from .sky.night_nodes import forget_star_image
from .sky.scene_setup import find_owned, is_owned
from .sky.table_image import complete_tables, forget_tables, stop_background_fill
from .timeline import simulated_seconds_at_frame, time_at_frame

_spec_cache: dict[tuple, object] = {}
_SPEC_CACHE_LIMIT = 16


def _spec_for(settings):
    """The timelapse span for the settings, cached: finding sunrise and sunset costs far more than a frame update."""
    key = (
        settings.tl_preset, settings.tl_pacing, settings.tl_start_hour, settings.tl_end_hour, settings.tl_frame_start, settings.tl_frame_end,
        settings.year, settings.month, settings.day, settings.latitude_deg, settings.longitude_deg, settings.timezone,
    )
    if key not in _spec_cache:
        if len(_spec_cache) >= _SPEC_CACHE_LIMIT:
            _spec_cache.clear()
        _spec_cache[key] = driver.timelapse_spec(settings, settings.tl_frame_start, settings.tl_frame_end)
    return _spec_cache[key]


def _context_for(scene):
    return types.SimpleNamespace(scene=scene, window=None)


_reported: set[tuple[str, str]] = set()  # (scene, message) already printed, so a broken sky logs once instead of every frame


def _report_once(scene, exc: Exception) -> None:
    key = (scene.name, f"{type(exc).__name__}: {exc}")
    if key not in _reported:
        _reported.add(key)
        print(f"SkyScape: could not update the sky of scene {scene.name!r} ({key[1]}). Press Update Sky to rebuild it.")


@persistent
def frame_change_handler(scene, _depsgraph=None) -> None:
    """Move the sky of ``scene`` to the moment its frame stands for. Does nothing for scenes without a SkyScape sky.

    A failure (a node the user deleted, a bad time zone) is printed once per scene and message, never raised: an
    exception here would repeat on every frame change.
    """
    try:
        _drive_sky(scene)
    except Exception as exc:
        _report_once(scene, exc)


def _drive_sky(scene) -> None:
    settings = getattr(scene, "skyscape", None)
    if settings is None or is_owned(scene):  # a Sky scene is driven through the user's scene it is attached to
        return
    handle = find_owned(_context_for(scene))
    if handle is None:
        return
    spec = _spec_for(settings) if settings.tl_enabled else None
    in_render = rendering()
    if spec is None:  # manual time (possibly keyframed), or a timelapse span that does not exist here
        driver.update_sky_time(handle, settings, refresh_probe=not in_render)
    else:
        frame = scene.frame_current
        utc = time_at_frame(spec, frame, float(settings.latitude_deg), float(settings.longitude_deg))
        driver.update_sky_time(handle, settings, utc, simulated_seconds_at_frame(spec, frame), refresh_probe=not in_render)
    if in_render:
        scene.update_tag()  # a render only sees runtime values a frame handler wrote if the scene is tagged; the viewport needs no tag


_render_depth = 0  # renders between render_init and render_complete/render_cancel


def rendering() -> bool:
    """True during a render. ``is_job_running("RENDER")`` alone misses a background render (``blender -b -a``, or
    ``bpy.ops.render.render`` from a script): it runs without a job, so the init/complete handlers count it too."""
    return _render_depth > 0 or bpy.app.is_job_running("RENDER")


@persistent
def render_init_handler(_scene=None, _depsgraph=None) -> None:
    """Fill the sky tables first: during the render only its own thread runs our frame handler, and it must not write images."""
    global _render_depth
    _render_depth += 1
    complete_tables()


@persistent
def render_done_handler(_scene=None, _depsgraph=None) -> None:
    """render_complete and render_cancel."""
    global _render_depth
    _render_depth = max(_render_depth - 1, 0)


@persistent
def load_post_handler(_filepath=None) -> None:
    """After a file opens, drop cached images and rebuild every SkyScape sky (generated images are lost on save)."""
    _spec_cache.clear()
    forget_star_image()
    forget_tables()
    forget_noise()
    probe_refresh.forget()
    for scene in bpy.data.scenes:
        settings = getattr(scene, "skyscape", None)
        if settings is None or is_owned(scene):
            continue
        handle = find_owned(_context_for(scene))
        if handle is not None:
            try:
                driver.build_sky(handle, settings)
            except Exception as exc:  # one broken scene must not stop the others from being rebuilt
                _report_once(scene, exc)


@persistent
def undo_redo_post_handler(*_args) -> None:
    """After an undo or redo, refill every SkyScape sky table whose pixels are gone. Memfile undo brings a table image
    that a rebuild deleted back from the undo step, and a generated image read back that way is blank (it would draw a
    flat sky). A table that kept its pixels costs one ``is_dirty`` check per sky."""
    for scene in bpy.data.scenes:
        settings = getattr(scene, "skyscape", None)
        if settings is None or is_owned(scene):
            continue
        handle = find_owned(_context_for(scene))
        if handle is not None:
            try:
                driver.refill_blank_table(handle, settings)
            except Exception as exc:
                _report_once(scene, exc)


_HANDLERS = (
    ("frame_change_post", frame_change_handler),
    ("load_post", load_post_handler),
    ("undo_post", undo_redo_post_handler),
    ("redo_post", undo_redo_post_handler),
    ("render_init", render_init_handler),
    ("render_complete", render_done_handler),
    ("render_cancel", render_done_handler),
)


def _remove_ours(handler_list, function) -> None:
    for existing in [h for h in handler_list if getattr(h, "__name__", None) == function.__name__ and getattr(h, "__module__", None) == function.__module__]:
        handler_list.remove(existing)


def register() -> None:
    """Add the handlers, first removing any earlier copy (a reloaded module has new function objects), so there is one."""
    for list_name, function in _HANDLERS:
        handler_list = getattr(bpy.app.handlers, list_name)
        _remove_ours(handler_list, function)
        handler_list.append(function)


def unregister() -> None:
    global _render_depth
    for list_name, function in _HANDLERS:
        _remove_ours(getattr(bpy.app.handlers, list_name), function)
    _spec_cache.clear()
    stop_background_fill()
    _render_depth = 0
