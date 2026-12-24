"""Dev-only: smoke path against the INSTALLED extension (not the checkout). Run in a clean profile:
  BLENDER_USER_RESOURCES=<empty dir> blender --background --factory-startup --command extension install-file -r user_default skyscape-0.1.2.zip
  BLENDER_USER_RESOURCES=<same dir> blender --background --factory-startup --python scripts/smoke_installed.py
Prints SMOKE PASS when create sky, change time and remove sky all work and leave the scene as found.
"""

import sys

import bpy

bpy.ops.preferences.addon_enable(module="bl_ext.user_default.skyscape")  # --factory-startup ignores the saved enabled state
mods = [m for m in sys.modules if m.endswith(".skyscape") or m == "skyscape"]
print("MODULE", mods)
assert bpy.ops.skyscape.create_sky.poll(), "operator missing: the extension is not enabled"
sc = bpy.context.scene
before = (sc.world, sc.background_set, len(bpy.data.objects), len(bpy.data.worlds))
bpy.ops.skyscape.create_sky()
s = sc.skyscape
s.hour12, s.minute, s.meridiem = 6, 15, "AM"
s.condition = 0.6
assert sc.world is not None and sc.world.name.startswith("SkyScape")
sky = sc.background_set
assert sky is not None and sky.name.startswith("SkyScape")
z_morning = sc["skyscape_rt_sun_direction"][2]  # time drives runtime values on the user's scene
s.hour12, s.meridiem = 12, "PM"
z_noon = sc["skyscape_rt_sun_direction"][2]
table = [i for i in bpy.data.images if i.name.startswith("SkyScape Sky Table")]
assert table, "sky table image missing"
print("SUN Z morning", round(z_morning, 3), "noon", round(z_noon, 3))
assert z_noon > z_morning > -0.2
bpy.ops.skyscape.remove_sky()
after = (sc.world, sc.background_set, len(bpy.data.objects), len(bpy.data.worlds))
assert after == before, (before, after)
assert not [k for k in list(sc.keys()) if k.startswith("skyscape_rt_")], "runtime values left on the scene"
print("SMOKE PASS")
