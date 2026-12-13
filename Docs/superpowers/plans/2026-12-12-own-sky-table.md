# Own Sky Table Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Moving through time never edits the world or the shadow material: the atmosphere comes from a precomputed sky table and
every per-frame value from View Layer attributes, so a timelapse step costs about 43 ms instead of about 512 ms (laptop, Standard, clouds).

**Architecture:** A pure-numpy port of Blender's Nishita model (`sky/skymodel.py`) fills a sky table (`sky/skytable.py`) once per
atmosphere; the world reads it with two image lookups blended in log space. Per-frame values live in custom properties on the user's
scene (`sky/runtime.py`), read by Attribute nodes (type View Layer) in the world and the shadow material. The world is tagged for an
update only to refresh its light probe (throttled, `sky/probe_refresh.py`); final renders tag the scene each frame.

**Tech Stack:** Blender 5.0+ Extension, Python 3.11/3.13, numpy (bundled with Blender), pytest, ruff.

**Spec:** `Docs/superpowers/specs/2026-12-11-skyscape-design.md` (approach A, unchanged) plus the spike report
`Docs/Ideas/own-sky-table.md`, which this plan implements. Spike code: `scripts/spike_own_sky/` (read `spike_sky.py` before Tasks 3 and 4).

> **Note (2026-12-13, final fix wave): where the code deliberately differs from the task text below.** The task text is kept
> as written; read it with these changes. (1) **Ruling R10:** one lookup group per table key, `SkyScape Sky Table Lookup <key>`,
> not one shared `SkyScape Sky Table Lookup` group (Task 4): a shader node group cannot take an image input, so a group is tied to
> its table; `_drop_unused_tables` removes groups no world uses, then images no owned group reads. (2) **Task 7a:** the runtime
> field `sun_disc_rgb` (Tasks 1 and 4) became `sun_disc_bottom_rgb` and `sun_disc_top_rgb` (Cycles' bottom-to-top disc ramp, cut at
> the Earth's limb); `skytable.lookup` (Task 3) takes a keyword-only `fade_per_deg` (`below_fade_per_deg(params)`), and below the
> lowest tile (-12 deg) it fades that tile by `exp(fade_per_deg * (e + 12))`, so "-30 equals the -12 tile result" (Task 3 test
> list) is now "-30 equals the -12 tile times that fade"; the table and disc colours are in the file's working colour space
> (`AtmosphereParams.xyz_to_rgb`, part of the table key). (3) **Final fix wave:** table alpha marks a filled table (texels A = 1, the
> image's generated colour A = 0) and the lookup multiplies by it, so a blank table draws black (table version 3); `undo_post` /
> `redo_post` handlers refill a table an undo brought back blank; the frame handler skips `note_sun` during renders.

## Global Constraints

- Blender 5.0+ (`blender_version_min = "5.0.0"`); Python 3.11 and 3.13. GPL-3.0-or-later; ported Blender code (GPL-2.0-or-later) is compatible: credit it in `README.md` and the module docstring.
- Every datablock SkyScape creates carries `skyscape_owned = True` and the `SkyScape` name prefix. The user's scene is not ours: the only data SkyScape puts on it are `scene.skyscape` (existing) and the `skyscape_rt_*` custom properties of Task 1, which `remove_sky` deletes.
- Real-world units in models; radians only at the Blender boundary; unit in the name (`sun_elevation_rad`).
- `skyscape/sky/skymodel.py` and `skyscape/sky/skytable.py` import numpy, never `bpy` (testable in plain pytest).
- Radiance scale is the Nishita node's (sun intensity 1, zenith about 2 per channel at noon), so cloud gains (`SUN_GAIN`) and the lamp scale (`SUN_ENERGY_PER_W_M2 = 0.132`) stay valid.
- Same look in EEVEE and Cycles. Quality tiers: Draft = single scattering, Standard and High = multiple scattering (as today).
- Reference data comes from Blender's own Nishita node (rendered by a dev script), never from the port under test; JSON in `tests/data/` with source and date.
- Visual sign-off is the owner's: no merge to `main` before the owner has looked at the Task 7 sheets.

## Review Focus

- **Two user scenes with skies at different times:** each renders its own time (the attribute reads the rendering scene's values). Test in Task 6.
- **Sky Scene mode (Background Set):** values must land on the user's scene, not the Sky scene; the render shows the sun where expected. Test in Task 6.
- **Save, close, reopen:** generated table images are lost on save; the sky must come back on load (the load handler rebuilds). Test in Task 6.
- **Scrub, then stop:** the viewport's world lighting catches up within about half a second of the last change, with no further input. Test (decision logic plus timer registration) in Task 6.
- **Sun outside the table** (below -12 degrees, exactly 90): finite, non-negative, continuous lookup. Test in Task 3.

---

### Task 1: Runtime values on the user's scene

**Files:**
- Create: `skyscape/sky/runtime.py`
- Test: `tests/test_runtime.py`

**Interfaces:**
- Produces:
  - `FIELDS: dict[str, int]` (field name to size): `sun_direction` 3, `moon_direction` 3, `celestial_pole` 3, `celestial_x` 3, `celestial_y` 3, `celestial_z` 3, `night_factor` 1, `sun_disc_rgb` 3, `cloud_sun_rgb` 3, `cloud_clock_s` 1, and per planet in `PLANET_COLORS` (`venus`, `mars`, `jupiter`, `saturn`) `planet_<name>_direction` 3 and `planet_<name>_strength` 1.
  - `attribute_name(field: str) -> str`: `"skyscape_rt_" + field`; `KeyError` for a field not in `FIELDS`.
  - `write_runtime(scene: bpy.types.Scene, values: Mapping[str, float | tuple[float, ...]]) -> bool`: writes `scene[attribute_name(f)]` for each field whose value differs by more than 1e-9 (floats; tuples as lists); returns True when anything changed. Size mismatch or unknown field raises `ValueError` / `KeyError` before writing anything.
  - `clear_runtime(scene) -> None`: deletes every `skyscape_rt_*` key.
  - `runtime_socket(b: NodeBuilder, field: str, col: int) -> bpy.types.NodeSocket`: a tagged Attribute node, `attribute_type = "VIEW_LAYER"`, named `SkyScape RT <field>`; returns `outputs["Vector"]` for size 3, `outputs["Fac"]` for size 1.

- [x] **Step 1: Write the failing tests** (`pytestmark = pytest.mark.blender`)
  - `test_write_then_read_back`: writes `sun_direction=(0.1, 0.2, 0.97)`, `night_factor=0.4`; `scene["skyscape_rt_sun_direction"]` equals the list; returns True; writing the same values again returns False.
  - `test_unknown_field_or_wrong_size_writes_nothing`: `{"sun_direction": (1, 0), "night_factor": 0.3}` raises `ValueError` and `"skyscape_rt_night_factor" not in scene`; `{"bogus": 1.0}` raises `KeyError`.
  - `test_clear_removes_only_runtime_keys`: a user key `scene["mine"] = 1` survives `clear_runtime`.
  - `test_attribute_reaches_both_engines` (parametrize `BLENDER_EEVEE`, `CYCLES`): a world whose Background colour is `runtime_socket(b, "cloud_sun_rgb", 0)`, value `(0.25, 0.5, 0.75)`, Standard view transform, 8x8 render: the mean pixel is (0.25, 0.5, 0.75) within 0.01.
- [x] **Step 2: Run them, expect failures** — `.\run_tests_local.ps1 tests/test_runtime.py`: ImportError / ModuleNotFoundError.
- [x] **Step 3: Implement `skyscape/sky/runtime.py`** to the Interfaces above (module docstring: units per field, and why raw custom properties: a Python write tags nothing, so the viewport redraws for about 43 ms without regenerating any shader; renders need `scene.update_tag()`, Task 6).
- [x] **Step 4: Run them, expect PASS**; `python -m ruff check .` clean.
- [x] **Step 5: Commit** — `feat: runtime values on the user's scene, read by View Layer attributes`

### Task 2: Nishita sky model in numpy

**Files:**
- Create: `skyscape/sky/skymodel.py`, `scripts/make_sky_reference.py`, `tests/data/nishita_reference.json`
- Test: `tests/test_skymodel.py` (plain pytest, no Blender)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class AtmosphereParams: altitude_m: float; air_density: float; aerosol_density: float; ozone_density: float; multiple_scattering: bool`
  - `sky_radiance(params: AtmosphereParams, sun_elevation_rad: float, view_elevation_rad: np.ndarray, azimuth_from_sun_rad: np.ndarray) -> np.ndarray` — shape `view.shape + (3,)`, linear Rec.709, Nishita node scale, no sun disc; below the horizon the ground the node draws.
  - `sun_disc_radiance(params: AtmosphereParams, sun_elevation_rad: float) -> tuple[float, float, float]` — the disc centre radiance the node draws (sun size 0.545 degrees, intensity 1); zeros below the horizon.

- [x] **Step 1: Read Blender 5.1's `intern/sky` sources** (projects.blender.org, read-only: the single-scattering Nishita code and the 5.x multiple-scattering code, including constants: radii, scale heights, spectral samples, XYZ to Rec.709). Note in the module docstring which files and commit it ports.
- [x] **Step 2: Write `scripts/make_sky_reference.py`** (dev-only, background Blender, like `scripts/spike_own_sky/look_check.py`): Cycles equirect panoramas of a bare Nishita node, disc off, for `SINGLE_SCATTERING` and `MULTIPLE_SCATTERING`, sun elevations -8, -3, 0.5, 4, 12, 30, 60, 85 degrees, two parameter sets (`altitude 0, air 1, aerosol 1, ozone 1`; `altitude 2000, air 1, aerosol 4, ozone 1`). Sample 400 fixed directions per panorama (seeded grid over view elevation -10..90 and azimuth 0..180 from the sun, densest near the horizon) plus the disc centre with the disc on. Write `tests/data/nishita_reference.json` with `{"source": "Blender 5.1.1 ShaderNodeTexSky via Cycles", "generated": "<date>", "cases": [...]}`.
- [x] **Step 3: Write the failing tests**
  - `test_single_scattering_matches_blender`: for every single-scattering case, upper-sky mean relative error <= 2% and 99th percentile <= 6%.
  - `test_multiple_scattering_matches_blender`: mean <= 4%, 99th percentile <= 10%.
  - `test_sun_disc_matches_blender`: each channel within 5% for elevations >= 0.5 degrees.
  - `test_radiance_is_finite_and_non_negative`: elevations -90..90 by 1 degree.
- [x] **Step 4: Run them, expect failures** — `python -m pytest tests/test_skymodel.py -q`: ImportError.
- [x] **Step 5: Implement `skymodel.py`** as a vectorised port; a transmittance lookup table inside the module is allowed. If multiple scattering cannot reach the tolerances, **stop and ask the owner** (fallback: bake tables from Blender's node like the spike, cached).
- [x] **Step 6: Run them, expect PASS**; ruff clean.
- [x] **Step 7: Commit** — `feat: numpy port of Blender's Nishita sky, tested against the node`

### Task 3: The sky table

**Files:**
- Create: `skyscape/sky/skytable.py`
- Test: `tests/test_skytable.py` (plain pytest)

**Interfaces:**
- Consumes: `sky_radiance`, `AtmosphereParams` (Task 2).
- Produces:
  - Constants `TILES_X = TILES_Y = 8`, `TILE_W = 256`, `TILE_H = 128`, `SUN_EL_MIN_DEG = -12.0`, `SUN_EL_MAX_DEG = 90.0`, `LOG_FLOOR = 1e-7`.
  - `tile_elevation_deg(i: int) -> float` and `tile_position(sun_elevation_rad: float) -> float` (fractional tile index, clamped to `[0, K - 1 - 1e-4]`): the spike's sqrt spacing (`x = sign(e) * sqrt(|e| / 90)`).
  - `build_table(params: AtmosphereParams) -> np.ndarray` — float32 `(TILES_Y * TILE_H, TILES_X * TILE_W, 4)`, RGB = `ln(max(L, LOG_FLOOR))`, A = 1; tile layout and in-tile mapping as the spike (u = azimuth from sun / pi, v = 0.5 + 0.5 * sign(e) * sqrt(|e| / 90 deg)); row 0 is the bottom (Blender pixel order).
  - `lookup(table: np.ndarray, sun_elevation_rad: float, view_elevation_rad: np.ndarray, azimuth_from_sun_rad: np.ndarray) -> np.ndarray` — the reference implementation of the shader: half-texel clamp inside tiles, bilinear in-tile, log-space blend between the two tiles, then exp. Task 4's nodes must reproduce it.
  - `table_key(params: AtmosphereParams) -> str` — stable short hash of the rounded parameters (altitude to 10 m, densities to 0.01).

- [x] **Step 1: Write the failing tests**
  - `test_tile_position_round_trips`: `tile_position(radians(tile_elevation_deg(i))) == i` within 1e-6 for all i.
  - `test_lookup_matches_the_model_between_tiles`: sun elevations 0.8, 3.3, 9.7, 20.7, 47.1, 80 degrees, 2000 random directions above the horizon (seed 3): mean relative error vs `sky_radiance` <= 1%; at -4.4 and -9 degrees <= 2%.
  - `test_lookup_outside_the_table_is_safe`: sun at -30 and exactly 90 degrees gives finite, non-negative values; -30 equals the -12 tile result.
- [x] **Step 2: Run, expect failures**.
- [x] **Step 3: Implement `skytable.py`**, then time `build_table` once in plain Python on the laptop: target under 5 s (a structure change, such as the haze slider, waits for it). If it is far over, shrink `TILE_W`/`TILE_H` and give the time in the commit message.
- [x] **Step 4: Run, expect PASS**; ruff clean.
- [x] **Step 5: Commit** — `feat: sky table with log-space lookup`

### Task 4: World shader reads the table and the runtime values

**Files:**
- Modify: `skyscape/sky/world_nodes.py` (build_world, update_world_time replaced), `skyscape/sky/night_nodes.py` (value nodes become runtime sockets)
- Test: `tests/test_world_nodes.py`, `tests/test_sun_light_driver.py`

**Interfaces:**
- Consumes: `runtime_socket`, `write_runtime` (Task 1); `build_table`, `table_key`, layout constants (Task 3); `sun_disc_radiance`, `AtmosphereParams` (Task 2).
- Produces:
  - `atmosphere_params(state: SkyState, quality: Quality, altitude_m: float) -> AtmosphereParams` (aerosol from `aerosol_density(visibility_km)` as today; multiple scattering unless Draft).
  - `table_image(params: AtmosphereParams) -> bpy.types.Image` — reuses an owned image named `SkyScape Sky Table <table_key>` or creates it (float, Non-Color, owned, `["skyscape_table_key"]`); owned table images no world uses are removed on rebuild.
  - `build_world(world, state, quality, altitude_m=0.0) -> None` (signature unchanged): no `ShaderNodeTexSky`; a shared owned group `SkyScape Sky Table Lookup` (inputs `Direction`, `Sun Direction`, output `Colour`) reproducing `skytable.lookup`; a group node named `SkyScape Sky Colour` (its `Colour` output is the disc-free sky, used by clouds); camera rays add the disc where `dot(view, sun) > cos(sun_size / 2)` with colour from `runtime_socket(b, "sun_disc_rgb", ...)`. Every node that held a per-frame value (Night Factor, Sun/Moon Direction, Celestial Pole, Celestial X/Y/Z vectors, planet Direction/Strength) is replaced by `runtime_socket` of the matching field.
  - `world_runtime(sun_direction: Vec3, moon_direction: Vec3, sky_rotation: Matrix3, planets: Mapping[str, tuple[Vec3, float]], params: AtmosphereParams) -> dict[str, float | tuple]` — replaces `update_world_time`: pure values, no node writes (sun disc colour from `sun_disc_radiance`).

- [x] **Step 1: Rewrite the tests first**
  - Every test that called `update_world_time` now calls `write_runtime(scene, world_runtime(...))` on the scene it renders; helpers create that scene.
  - Replace `test_one_nishita_node_serves_every_ray` with `test_world_has_no_sky_texture_node_and_one_table_image`.
  - Add `test_time_change_edits_no_node`: snapshot every socket `default_value` and node property of the world tree, write runtime values for two different times, snapshot again: equal.
  - Add `test_table_world_matches_blender_nishita` (Cycles, small panorama, sun 20 degrees): mean relative error vs `tests/data/nishita_reference.json` points <= 3%.
  - Keep `test_sun_disc_is_seen_by_the_camera_but_does_not_light_the_scene` and `test_nishita_sun_sits_in_the_requested_direction` (renamed `test_sun_sits_in_the_requested_direction`) passing.
  - `tests/test_sun_light_driver.py::test_lamp_scale_matches_the_sky_sun_disc` becomes pure: disc irradiance `sun_disc_radiance(params, 90 deg) x disc solid angle` equals `SUN_ENERGY_PER_W_M2 x 1000` within 10%.
- [x] **Step 2: Run, expect failures** — `.\run_tests_local.ps1 tests/test_world_nodes.py tests/test_sun_light_driver.py`.
- [x] **Step 3: Implement** to the Interfaces; delete `_sun_rotation_rad`, `DISC_MASK_SCALE`, `PROBE_RESOLUTION` stays.
- [x] **Step 4: Negative control** — in the lookup group, swap the two tile indices fed to the blend: `test_table_world_matches_blender_nishita` must go red; confirm the break landed in the saved group, restore.
- [x] **Step 5: Run, expect PASS**; ruff clean.
- [x] **Step 6: Commit** — `feat: world reads the sky table and runtime values; no Nishita node`

### Task 5: Clouds and shadow plane read the runtime values

**Files:**
- Modify: `skyscape/sky/cloud_nodes.py`, `skyscape/sky/shadow_plane.py`
- Test: `tests/test_cloud_nodes.py`, `tests/test_shadow_plane.py`

**Interfaces:**
- Consumes: `runtime_socket`, `write_runtime` (Task 1); world node `SkyScape Sky Colour` output `Colour` (Task 4).
- Produces:
  - Cloud layers: `Wind Offset` = `(to_x, to_y, 0)` (build-time constants from the layer's wind) scaled by `cloud_clock_s`; `Evolution` = `cloud_clock_s / EVOLUTION_SECONDS`; sun direction from `sun_direction`, sun colour from `cloud_sun_rgb`; ambient from `SkyScape Sky Colour`.
  - Shadow material: same clock and evolution per layer; the per-layer shift is computed in nodes: `(sx, sy, 0) * rise_m / max(sz, 0.1)` with `rise_m` a build-time constant.
  - `clouds_runtime(simulated_seconds: float, sun_direction: Vec3) -> dict[str, float | tuple]` replaces `update_clouds_time` (`cloud_clock_s`, `cloud_sun_rgb`).
  - `update_shadow_plane(handle, simulated_seconds, sun_direction)` keeps its signature but only moves the plane object (location as today); no material writes.
- [x] **Step 1: Rewrite the tests first**: wind, evolution and drift-direction tests drive time through `write_runtime(scene, clouds_runtime(...))`; add `test_cloud_time_edits_no_node` (world tree and shadow material snapshots unchanged across two clocks) and `test_shadow_still_lines_up_with_clouds_at_low_sun` (existing alignment check, sun 15 degrees).
- [x] **Step 2: Run, expect failures**.
- [x] **Step 3: Implement**.
- [x] **Step 4: Run, expect PASS**; ruff clean.
- [x] **Step 5: Commit** — `feat: clouds and shadow plane move by runtime values`

### Task 6: Driver, handlers and lighting refresh

**Files:**
- Create: `skyscape/sky/probe_refresh.py`
- Modify: `skyscape/sky/driver.py`, `skyscape/handlers.py`, `skyscape/sky/scene_setup.py` (remove_sky clears runtime)
- Test: `tests/test_probe_refresh.py` (pure decision tests run in plain pytest; the timer test is `blender`), `tests/test_handlers.py`, `tests/test_driver.py`, `tests/test_scene_setup.py`

**Interfaces:**
- Consumes: Tasks 1 to 5.
- Produces:
  - `REFRESH_ANGLE_DEG = 1.0`, `MIN_INTERVAL_S = 0.5`.
  - `should_refresh(last_dir: Vec3 | None, last_time_s: float, new_dir: Vec3, now_s: float) -> bool` — True when `last_dir` is None, or the angle exceeds `REFRESH_ANGLE_DEG` and `now_s - last_time_s >= MIN_INTERVAL_S`.
  - `note_sun(world, sun_direction: Vec3) -> None` — calls `world.update_tag()` when `should_refresh`; otherwise registers one pending `bpy.app.timers` callback (per world name) that refreshes after `MIN_INTERVAL_S` if the world still exists and the sun moved since the last refresh.
  - `driver.update_sky_time(handle, settings, utc=None, simulated_seconds=None) -> SkyFrame | None` (signature unchanged): one `write_runtime(handle.user_scene, world_runtime(...) | clouds_runtime(...))`, then lamp, plane location and compass as today, then `note_sun(handle.world, frame.sun_direction)`.
  - `handlers._drive_sky`: after `update_sky_time`, if `bpy.app.is_job_running("RENDER")`, call `scene.update_tag()`.
- [x] **Step 1: Write the failing tests**
  - Pure: `test_first_call_refreshes`, `test_small_move_waits`, `test_big_move_after_interval_refreshes`, `test_big_move_inside_interval_waits`.
  - `test_note_sun_schedules_one_deferred_refresh` (blender): two small moves register exactly one timer for the world.
  - `test_animation_render_follows_the_sun` (EEVEE, 160x90, frames sun 60 / -4 / 60 degrees via the frame handler): frame 2's centre brightness within 2% of a fresh still at -4 degrees (the spike's `render_probe.py` as a test).
  - `test_two_scenes_keep_their_own_time`: two user scenes with skies, times 09:00 and 19:00, each renders its own sky (zenith brightness differs by more than 2x).
  - `test_sky_scene_mode_writes_to_the_user_scene`: runtime keys on the user scene, none on the Sky scene.
  - `test_sky_survives_save_and_reload`: save to a temp file, reopen, render: the table image exists and the zenith is not black.
  - `test_remove_sky_clears_runtime_values`.
- [x] **Step 2: Run, expect failures**.
- [x] **Step 3: Implement**.
- [x] **Step 4: Negative control** — remove the `scene.update_tag()` line: `test_animation_render_follows_the_sun` must go red; confirm, restore.
- [x] **Step 5: Full suite** `.\run_tests_local.ps1` and `.\run_tests_local.ps1 -Version 5.0`: all pass; ruff clean.
- [x] **Step 6: Commit** — `feat: time drives runtime values; throttled light probe refresh; renders tag the scene`

### Task 7: Measure, render, document

**Files:**
- Modify: `scripts/benchmark_viewport.py` (prints table build time), `Docs/05_Testing.md`, `Docs/04_LessonsLearned.md`, `Docs/00_Index.md`, `README.md` (credit the ported Blender sky code), `Docs/Ideas/own-sky-table.md` (move to `Docs/Done/` when merged), `Docs/superpowers/specs/2026-12-11-skyscape-design.md` (one dated note under approach A: atmosphere from a precomputed table of a Nishita port, time through attributes)

- [x] **Step 1: Benchmark** on copies of the test scene: `-- 8 none,timelapse-draft,timelapse-standard` and `scratch/probe9.py`-style frame split; record before (main) and after in `Docs/05_Testing.md`. Expected order of magnitude: Standard timelapse step well under 200 ms on the laptop (the frame change of the test scene itself is about 240 ms with Simplify off).
- [x] **Step 2: Render sheets for the owner**: `scripts/render_validation_matrix.py` and `scripts/render_tier_compare.py` on `main` and on the branch (same seed), plus sunrise, golden hour, blue hour and night panoramas side by side; note numeric differences next to each.
- [x] **Step 3: Docs**: LessonsLearned entry for every Blender surprise met; index the new modules; spec note; README credit.
- [ ] **Step 4: Owner review** — stop here with the sheets and numbers; merge to `main` (`--no-ff`) and push only on the owner's sign-off.
