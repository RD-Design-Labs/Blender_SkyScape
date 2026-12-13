"""Dev-only: undo/redo check in a real window. Written when ``bpy.ops.ed.undo`` had no context in --background; in
Blender 5.0.1 and 5.1.1 it runs in background too (tests/test_handlers.py drives it there). Run:

blender --factory-startup --enable-event-simulate <any .blend file> --python scripts/check_undo_gui.py

Prints UNDO_RESULT lines and quits. Creates a sky, undoes it, redoes it, removes it, and compares the counts of owned datablocks.
"""

import functools
import sys

import bpy

sys.path.insert(0, ".")
import skyscape
from skyscape.constants import OWNED_PROP

skyscape.register()
print = functools.partial(print, flush=True)


def counts():
    return {n: sum(1 for d in getattr(bpy.data, n) if d.get(OWNED_PROP)) for n in ("scenes", "objects", "worlds", "lights", "materials", "node_groups")}


def run():
    base = counts()
    bpy.ops.ed.undo_push(message="before")
    bpy.ops.skyscape.create_sky()
    bpy.ops.ed.undo_push(message="after create")
    created = counts()
    bpy.ops.ed.undo()
    after_undo = counts()
    bpy.ops.ed.redo()
    after_redo = counts()
    scene = bpy.context.scene
    print("UNDO_RESULT undo_restores_baseline", after_undo == base, base, after_undo)
    print("UNDO_RESULT redo_restores_created", after_redo == created, created, after_redo)
    bpy.context.scene.skyscape.hour12 = 3  # the update callback must still reach a live sky after undo/redo
    bpy.ops.skyscape.remove_sky()
    print("UNDO_RESULT remove_restores_baseline", counts() == base, counts())
    print("UNDO_RESULT handlers", len([h for h in bpy.app.handlers.frame_change_post if h.__module__ == "skyscape.handlers"]), scene.name)
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(lambda: (run(), None)[1], first_interval=2.0)
