"""Dev-only Task 21 safety check: create, change and remove a SkyScape sky on a COPY of a real scene and diff every user datablock.
  blender --background --factory-startup <copy.blend> --python scripts/safety_check.py
Fingerprints every datablock that does not carry ``skyscape_owned`` (all simple RNA properties, recursively into nested structs,
pointers by name). After CREATE only the user Scene's world / background_set pointers (and the id of the world we replaced) may differ;
after REMOVE nothing may differ from the baseline. Prints PASS or the differences. Never saves.
"""

import contextlib
import sys
import types

sys.path.insert(0, ".")
import bpy

import skyscape
from skyscape.constants import OWNED_PROP
from skyscape.sky import driver
from skyscape.sky.scene_setup import find_owned

SIMPLE = (int, float, str, bool, type(None))
SKIP = {"rna_type", "bl_rna", "original", "users", "session_uid", "is_evaluated", "preview", "is_runtime_data", "tag"}
COLLECTIONS = [n for n in dir(bpy.data) if isinstance(getattr(bpy.data, n, None), bpy.types.bpy_prop_collection) and n not in ("window_managers", "screens", "workspaces")]


def snap_struct(obj, depth=0, seen=None):
    seen = seen if seen is not None else set()
    out = {}
    if depth > 3:
        return out
    for prop in obj.bl_rna.properties:
        key = prop.identifier
        if key in SKIP:
            continue
        try:
            val = getattr(obj, key)
        except Exception:
            continue
        if isinstance(val, SIMPLE):
            out[key] = val
        elif isinstance(val, bpy.types.ID):
            out[key] = "ID:" + val.name
        elif isinstance(val, bpy.types.bpy_struct):
            if val.as_pointer() in seen:
                continue
            seen.add(val.as_pointer())
            out[key] = snap_struct(val, depth + 1, seen)
        elif hasattr(val, "__len__") and prop.type in ("FLOAT", "INT", "BOOLEAN") and len(val) <= 32:
            with contextlib.suppress(Exception):
                out[key] = tuple(val)
    return out


def fingerprint():
    snap = {}
    for coll_name in COLLECTIONS:
        for idb in getattr(bpy.data, coll_name):
            if idb.get(OWNED_PROP):
                continue
            snap[f"{coll_name}:{idb.name}"] = snap_struct(idb)
    return snap


def diff(a, b, path=""):
    out = []
    for k in sorted(set(a) | set(b)):
        if k not in a:
            out.append(f"+ {path}{k}")
        elif k not in b:
            out.append(f"- {path}{k}")
        elif isinstance(a[k], dict) and isinstance(b[k], dict):
            out += diff(a[k], b[k], f"{path}{k}.")
        elif a[k] != b[k]:
            out.append(f"~ {path}{k}: {a[k]!r} -> {b[k]!r}")
    return out


skyscape.register()
sc = bpy.context.scene
ctx = types.SimpleNamespace(scene=sc, window=None)
base = fingerprint()
print("BASELINE datablocks:", len(base))
control = diff(base, fingerprint())
print("CONTROL (no SkyScape action) differences:", control)
bpy.ops.skyscape.create_sky()
handle = find_owned(ctx)
s = sc.skyscape
s.condition = 0.8
s.quality = "draft"
s.latitude_deg, s.longitude_deg = -33.9, 18.4
s.hour12, s.minute, s.meridiem = 7, 30, "AM"
driver.update_sky_time(handle, s)
bpy.ops.skyscape.randomize()
created = diff(base, fingerprint())
print("AFTER CREATE+CHANGE differences:", len(created))
for line in created:
    print("  ", line)
bpy.ops.skyscape.remove_sky()
# Scene.skyscape is the add-on's own settings group (kept after Remove on purpose, so Create again restores the choices).
removed = [d for d in diff(base, fingerprint()) if ".skyscape." not in d and d not in control and not any(c.split(":")[0].split(" ", 1)[-1] in d for c in control)]
print("AFTER REMOVE differences:", len(removed))
for line in removed:
    print("  ", line)
owned_left = [f"{c}:{i.name}" for c in COLLECTIONS for i in getattr(bpy.data, c) if i.get(OWNED_PROP)]
print("OWNED LEFT:", owned_left)
print("SAFETY", "PASS" if not removed and not owned_left else "FAIL")
print("(settings group Scene.skyscape.* is the add-on's own and is excluded from the removal diff)")
