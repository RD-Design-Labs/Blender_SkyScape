# Lessons Learned

Tagged entries for Blender and tooling surprises. grep by symptom or `[tag]`. Newest first.
Format: `## [tag] Short title (YYYY-MM-DD)` then what happened, why, and what to do instead.

## [background-set] Lights and shadows in a Background Set work in final renders (2026-12-11)
Spike `scripts/spike_background_set.py`, headless Blender 5.1.1 (EEVEE id `BLENDER_EEVEE`, and Cycles). Scene A (blue world,
ground, cube, ortho camera) with `background_set` = scene B (Sun, camera-invisible plane at 10 m with alpha 0.5, red world).
Linear EXR patch measurements, control render = same scene with `background_set = None`:

| Criterion | EEVEE | Cycles |
|-----------|-------|--------|
| a. Sun in B lights A (lit patch vs control) | pass, 0.66 vs 0.00 (red/green channels) | pass, 0.67 vs 0.00 |
| b. cube in A shadowed by B's Sun (shadow/lit luminance) | pass, 0.12 | pass, 0.15 |
| c. B's plane casts a partial shadow (0.15 to 0.85) | pass, 0.37 | pass, 0.54 |
| d. World comes from A, not B (shadow patch blue-dominant) | pass | pass |
| e. B's plane invisible to the camera (`visible_camera = False`) | pass, ratio 1.00 | pass, ratio 1.00 |

Decision: `DEFAULT_SCENE_MODE = "sky_scene"` (plan Task 14). Caveats, not yet tested: (1) these are **final renders**; the
EEVEE **viewport** (our realtime target) must be confirmed on a scratch scene in a live Blender, folded into Task 18's live
check. (2) The shadow plane used a constant alpha, not the animated cloud-density texture; Task 17 retests that.
Unchanged from before: the World still has to be linked on the active scene (criterion d only shows A's world is the one used).

## [tooling] Extensions have no `bl_info` (2026-12-11)
SkyScape ships as a Blender Extension, so metadata lives in `skyscape/blender_manifest.toml`. A leftover `bl_info`
would drift out of sync with it; `tests/test_package.py` asserts there is none. Validate the manifest with
`blender --factory-startup --background --command extension validate skyscape`.
