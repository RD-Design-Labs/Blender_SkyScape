# Lessons Learned

Tagged entries for Blender and tooling surprises. grep by symptom or `[tag]`. Newest first.
Format: `## [tag] Short title (YYYY-MM-DD)` then what happened, why, and what to do instead.

## [tooling] Extensions have no `bl_info` (2026-12-11)
SkyScape ships as a Blender Extension, so metadata lives in `skyscape/blender_manifest.toml`. A leftover `bl_info`
would drift out of sync with it; `tests/test_package.py` asserts there is none. Validate the manifest with
`blender --factory-startup --background --command extension validate skyscape`.
