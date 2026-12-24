# SkyScape Docs Index

## Active threads
| Thread | Doc | Status |
|--------|-----|--------|
| v1 implementation | `superpowers/plans/2026-12-11-skyscape-implementation.md` | Tasks 0-19 done (Background Set works; time/coords; sun position; solar events; time zones and DST; moon; planets; stars, sky rotation, Milky Way; offline cities; online lookup, coordinate paste; sun light model; sky condition; timeline; sky scene create/remove; world shader: Nishita atmosphere, stars, Milky Way, moon with phase, planets; cloud layers with lit form, wind and evolution; derived sun lamp and moving cloud-shadow plane; settings, operators and sidebar panels), frame handler, persistence and timelapse drive; Task 20 next |
| Performance pass | `Done/performance-pass-prompt.md`, numbers in `05_Testing.md` | Done, owner approved the look 2026-12-23, merged to `main`; RTX 3080 run: Standard at 60 fps |
| UI cleanup and clock dial | `superpowers/specs/2026-12-23-ui-cleanup-design.md` | Done, owner approved 2026-12-23, merged to `main` (plan `superpowers/plans/2026-12-23-ui-cleanup.md`) |
| Time panel and high-res Milky Way | `superpowers/specs/2026-12-23-time-panel-and-milky-way-design.md` | Done, owner approved 2026-12-23, merged to `main` (plan `superpowers/plans/2026-12-23-time-panel-and-milky-way.md`) |
| Cloud horizon and cloud height | `04_LessonsLearned.md` `[horizon]`, numbers in `05_Testing.md` | Merged; owner signed off 2026-12-24 |
| Cloud light and cover, compared with HDRIs | `04_LessonsLearned.md` `[hdri]`, numbers in `05_Testing.md` | Merged; owner signed off 2026-12-24 |
| Brighter cumulus, heavy cloud with structure | `04_LessonsLearned.md` `[hdri]`, numbers in `05_Testing.md` | Merged; owner signed off 2026-12-24. A daytime sky is pale at exposure 0, best near -4: exposure is left to the owner's separate auto-exposure add-on |

## Documents
| File | What it is |
|------|------------|
| `superpowers/specs/2026-12-11-skyscape-design.md` | Approved v1 design: goals, non-goals, anti-goals, decisions |
| `superpowers/specs/2026-12-23-ui-cleanup-design.md` | UI cleanup: frame-true time, visible randomized values, calendar, viewport clock dial |
| `superpowers/specs/2026-12-23-time-panel-and-milky-way-design.md` | Start/End Time instead of solar time, span presets, the Milky Way download, its size and compression |
| `superpowers/plans/2026-12-11-skyscape-implementation.md` | Task-by-task implementation plan |
| `superpowers/plans/2026-12-12-own-sky-table.md` | Own sky table rewrite (Nishita port, attribute-driven time): done, owner signed off the sheets 2026-12-13, merged to `main`; idea in `Done/own-sky-table.md`. Open owner decisions: Draft twilight (R7), shadow-plane frame time, packing the table |
| `05_Testing.md` | How to run the tests, why the flags matter, and visual-check records (renders in `renders/task15/`) |
| `04_LessonsLearned.md` | Tagged Blender surprises. grep by symptom or `[tag]` |
| `Ideas/`, `ToDo/`, `Done/` | Idea conveyor (see the `idea` skill) |

## Codebase map
```
skyscape/                 the extension (zip root for Blender Extensions)
  constants.py           OWNED_PROP, NAME_PREFIX, role and scene-mode names, owned_name(), pure Python
  timeline.py             frame to simulated UTC (linear time, linear shadow angle, dwell) and the linear wind clock, pure Python
  __init__.py             register/unregister (properties, operators, panels)
  handlers.py             (bpy) persistent frame_change_post (timelapse or manual/keyframed time; tags the scene while rendering and skips the probe refresh then), load_pre (close the clock dial), load_post (rebuild skies, re-bake star map), undo_post/redo_post (refill a sky table or cloud noise an undo brought back blank) and render_init/complete/cancel (render-state count) handlers, registered once
  milkyway_download.py    (bpy) background download of the high-res Milky Way (thread + timer), its three operators, stop()
  properties.py           (bpy) SkyScapeSettings on Scene.skyscape, update callbacks, quiet(), found_places; operators.py (bpy) create/remove sky, search, online, paste, map, event, randomize, timelapse; panels.py (bpy) sidebar: Place, Time (+Timelapse), Sky, Advanced (5 sub-panels)
  clockface.py            clock dial geometry: hand angles, dragging, snapping, placement, hit regions, pure Python
  clock_dial.py           (bpy) skyscape.clock_dial: modal operator and gpu/blf draw handler of the dial; close_dial()
  astro/                  pure-Python astronomy: timeutil.py (JD, delta T, sidereal), coords.py, sun.py (apparent sun, refraction),
                          solartime.py (equation of time, solar time), events.py (dawn to dusk, polar status),
                          moon.py (Meeus ch. 47 position, phase, rise/set, supermoon, illuminance),
                          planets.py (Venus, Mars, Jupiter, Saturn: JPL elements, apparent place, magnitude),
                          seasons.py (equinoxes and solstices),
                          stars.py (catalog loader, sky rotation matrix with precession), milkyway.py (core viewing window)
  geo/                    tz.py (bundled IANA zones, DST resolution, offset labels), cities.py (offline GeoNames search, nearest),
                          online.py (the only network code: optional Open-Meteo lookup, download_file, OnlineError), coords_text.py (paste parser)
  sky/                    scene_setup.py (bpy: create_sky, remove_sky, find_owned; tag-based ownership), lighting.py (air mass, spectral-band sun irradiance, CCT, kelvin_to_rgb, softness, diffuse share), pure Python
                          world_nodes.py (bpy: build_world: the World itself holds 3 nodes, the rest is in the SkyScape Sky group; world_runtime, atmosphere_params, working_space_xyz_to_rgb (D65 XYZ to the file's working space via the bundled OCIO; prints a SkyScape: line on a fallback), table_is_filled/world_table: sky table lookup group per atmosphere and working space, camera-only sun disc drawn like Cycles (bottom-top ramp, Earth-limb cut), + night mix; per-frame values from runtime attributes), night_nodes.py (bpy: star map bake, Milky Way, moon, planets),
                          cloudnoise.py (the tileable 1024x1024 cloud noise, and the pre-warped copy for shadows; same spread as Blender's Noise Texture; pure, no bpy)
                          cloud_nodes.py (bpy: noise images, density groups, build_clouds with 1/3/6 sun samples and 1/4/6 heights per tier; layers follow the curved Earth to the horizon, seen from the scene camera's height; layers_runtime/shadow_values: all per-layer maths on the CPU, so weather sliders and time edit no node),
                          table_image.py (bpy: the sky-table image; only the tiles the sun needs are computed at once, a worker thread fills the rest when the sliders rest, complete_tables before a render),
                          sun_light.py (bpy: apply_sun_light, SunOverrides, SUN_ENERGY_PER_W_M2 calibration), shadow_plane.py (bpy: build/update the cloud-shadow plane; its material reads one texture per casting layer and values stored on the plane's own corners)
                          runtime.py (bpy: per-frame values as raw custom properties scene["skyscape_rt_<field>"]: FIELDS, write_runtime (only changed values), clear_runtime, runtime_socket = a View Layer Attribute node; moving through time edits no node)
                          probe_refresh.py (throttled world light-probe refresh: should_refresh pure, note_sun with one bpy.app.timers callback per world)
                          night_math.py (night factor, star brightness and colour, pure), nodebuilder.py (tagged node helper)
                          driver.py (bpy: settings to sky: moment_utc (manual time), current_moment (the ONLY source of "now": timelapse frame or manual time), compute_frame, update_sky_time, build_sky, events, timelapse_spec, readouts)
                          milkyway_map.py (bpy: where the downloaded map is kept, convert() to EXR DWAA, apply_map() picks converted, packed or bundled map)
                          cloudmodel.py (Sky Condition to layers, seeded, locks, effective_cloud_cover), pure Python
                          skymodel.py (numpy port of Blender 5.1's Nishita sky, both types: sky_radiance, sun_disc_edges, sun_disc_radiance; colours in AtmosphereParams.xyz_to_rgb, the working space; pure, no bpy)
                          skytable.py (the sky table: 8x8 tiles of 256x128 ln-radiance per sun elevation -12..90, faded by a fixed rate per degree below -12 (below_fade_per_deg), build_table, lookup = the shader's reference (times the table alpha: a blank table reads black), table_key incl. the working-space matrix, version 3; pure, no bpy)
  data/zoneinfo/          compiled IANA zone files (VERSION inside), built by scripts/bundle_zoneinfo.py
  data/cities.csv.gz      6,369 GeoNames cities (100k+ people and capitals), built by scripts/build_city_db.py
  data/stars.bin          9,096 Yale BSC stars (float32 ra, dec, V, B-V), built by scripts/build_star_catalog.py
  data/moon.jpg           NASA SVS 4720 lunar colour map, 1024x512 (credits in README)
  data/milkyway.exr       NASA SVS Milky Way without bright stars, 2048x1024 celestial coordinates (credits in README; scripts/build_milkyway.py)
  blender_manifest.toml   extension metadata and permissions
tests/                    one test file per skyscape/ module, flat
scripts/make_astro_reference.py  dev-only reference generator (PyEphem) for tests/data/*.json
scripts/bundle_zoneinfo.py        dev-only: copies tzdata zone files into skyscape/data/zoneinfo/
scripts/benchmark_viewport.py  dev-only: sky table build time (TABLE lines), viewport frame time per quality tier, `breakdown` (per component) and `timelapse-<tier>` (real frame handler) modes (GUI Blender, copy of a scene); render_tier_compare.py renders the tiers side by side
scripts/check_clock_dial_gui.py  dev-only: drives the dial and calendar in a real window with simulated input, with screenshots
scripts/make_sky_reference.py   dev-only: Cycles renders of a bare Nishita node -> tests/data/nishita_reference.json (background Blender)
scripts/spike_own_sky/          dev-only spike: Nishita baked into a sky table read with an attribute-driven sun (look, viewport cost, render behaviour); see Docs/Done/own-sky-table.md (historical: cost_probe.py's Nishita variant no longer runs)
scripts/make_validation_reference.py  dev-only: fresh PyEphem + USNO reference for tests/data/validation_reference.json
scripts/validate_light_curve.py, render_validation_matrix.py, safety_check.py  dev-only Task 21 checks (see Docs/Done/validation-report.md)
scripts/smoke_installed.py  dev-only: smoke path against the installed extension zip in a clean profile
scripts/render_world_frames.py   dev-only: renders the day/golden/blue/night review frames
scripts/render_cloud_sweep.py   dev-only: renders the Sky Condition sweep
scripts/compare_hdri.py         dev-only: SkyScape panoramas beside 360 sky photographs, same measurements of both (Blender 5.3+; the HDRIs are not in the repo)
scripts/render_cloud_horizon.py   dev-only: the horizon under clouds, night (Milky Way exposure), day and golden hour, from any camera height
run_tests.py              runs pytest inside Blender
run_tests_local.ps1       Windows wrapper that supplies the mandatory Blender flags
link_blender.ps1          junctions skyscape/ into every installed Blender 5.0+ and enables it (see 05_Testing.md)
```
Planned subpackages (see the plan's file map): `astro/`, `geo/`, `sky/`, `data/`.
