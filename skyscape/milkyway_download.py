"""Downloads NASA's 8K Milky Way map in the background, when the user presses the button and at no other time.

A thread fetches the file (``geo.online.download_file``) and touches nothing of Blender. A timer on the main thread redraws
the progress, then checks the file, puts it in place and shows it in every open sky. State lives in ``_job``, never in the file.
"""

import os
import threading
import types
from dataclasses import dataclass, field

import bpy
from bpy.types import Operator

from .geo.online import OnlineError, download_file
from .sky import driver, milkyway_map
from .sky.scene_setup import find_owned, is_owned

_POLL_SECONDS = 0.25


@dataclass
class _Job:
    path: str  # where the download goes until it is checked
    cancel: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    got: int = 0  # bytes
    total: int = 0
    finished: bool = False  # the whole file arrived
    error: str = ""


_job: _Job | None = None
_error = ""


def online_access() -> bool:
    """Blender's own Allow Online Access preference."""
    return bpy.app.online_access


def running() -> bool:
    return _job is not None


def error() -> str:
    """Why the last download failed, or ""."""
    return _error


def progress() -> float:
    """0 to 1."""
    return _job.got / _job.total if _job is not None and _job.total else 0.0


def _work(job: _Job) -> None:
    def note(got: int, total: int) -> None:
        job.got, job.total = got, total

    try:
        job.finished = download_file(milkyway_map.SOURCE_URL, job.path, note, job.cancel.is_set)
    except OnlineError as exc:
        job.error = str(exc)
    except Exception as exc:  # a thread has nobody else to tell
        job.error = f"The download failed: {exc}"


def start() -> bool:
    """Begin the download. False when one is running or there is no folder to keep it in."""
    global _job, _error
    if _job is not None or not milkyway_map.data_dir(create=True):
        return False
    _error = ""
    _job = _Job(milkyway_map.source_path() + ".download.exr")
    _job.thread = threading.Thread(target=_work, args=(_job,), name="SkyScape Milky Way download", daemon=True)
    _job.thread.start()
    bpy.app.timers.register(poll, first_interval=_POLL_SECONDS, persistent=True)
    return True


def stop() -> None:
    """Give up a running download. Safe to call at any time."""
    global _job
    job, _job = _job, None
    if job is not None:
        job.cancel.set()
        job.thread.join(2.0)
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)


def poll() -> float | None:
    """Timer: redraw while the thread works, then finish on the main thread."""
    global _job, _error
    if _job is None:
        return None
    _redraw()
    if _job.thread.is_alive():
        return _POLL_SECONDS
    job, _job = _job, None
    _error = job.error
    if job.finished:
        try:
            if milkyway_map.is_map(job.path):
                os.replace(job.path, milkyway_map.source_path())
                show_everywhere()
            else:
                os.remove(job.path)
                _error = "The downloaded file is not the expected map. Try again later."
        except OSError as exc:
            _error = f"Could not save the map: {exc.strerror}"
    return None


def show_everywhere() -> None:
    """Show the map in every sky of the open file."""
    for scene in bpy.data.scenes:
        handle = None if is_owned(scene) else find_owned(types.SimpleNamespace(scene=scene, window=None))
        if handle is not None:
            driver.show_milky_way(handle, scene.skyscape)


def _redraw() -> None:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


class SKYSCAPE_OT_download_milky_way(Operator):
    bl_idname = "skyscape.download_milky_way"
    bl_label = "Download High-Res Milky Way"
    bl_description = f"Download NASA's 8192 x 4096 Milky Way map once ({milkyway_map.SOURCE_MB} MB). Every sky then uses it. Sends nothing about you or your file"

    @classmethod
    def poll(cls, _context):
        if not online_access():
            cls.poll_message_set("Turn on Allow Online Access in Preferences, System, Network")
            return False
        return not running()

    def execute(self, _context):
        if not start():
            self.report({"WARNING"}, "Install SkyScape as an extension to download the map.")
            return {"CANCELLED"}
        return {"FINISHED"}


class SKYSCAPE_OT_cancel_milky_way(Operator):
    bl_idname = "skyscape.cancel_milky_way"
    bl_label = "Cancel Download"
    bl_description = "Stop the download"

    def execute(self, _context):
        stop()
        return {"FINISHED"}


class SKYSCAPE_OT_remove_milky_way(Operator):
    bl_idname = "skyscape.remove_milky_way"
    bl_label = "Remove Download"
    bl_description = "Delete the downloaded map from this computer. Files that already use it keep their copy"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, _context):
        try:
            milkyway_map.remove_files()
        except OSError as exc:
            self.report({"WARNING"}, f"Could not delete the map: {exc.strerror}")
            return {"CANCELLED"}
        return {"FINISHED"}


CLASSES = (SKYSCAPE_OT_download_milky_way, SKYSCAPE_OT_cancel_milky_way, SKYSCAPE_OT_remove_milky_way)


def register() -> None:
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister() -> None:
    stop()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
