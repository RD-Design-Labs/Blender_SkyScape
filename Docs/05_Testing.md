# Testing

> Standard: **Blender 5.1 locally**, Blender 5.0 LTS as the minimum supported version. Same pattern as the
> TreeGen add-on (`C:\ClaudeProjects\VegitationSimulation\TreeGen\Docs\05_Testing.md` has the long history).

## Which command

| Goal | Command |
|------|---------|
| Sign-off run (the only one that may claim "passed") | `.\run_tests_local.ps1` |
| One file | `.\run_tests_local.ps1 tests/test_x.py` |
| Minimum-version check | `.\run_tests_local.ps1 -Version 5.0` |
| Fast loop, pure-Python modules only | `python -m pytest tests/ -q` |
| Lint gate | `python -m ruff check .` |
| Extension manifest check | `blender --factory-startup --background --command extension validate skyscape` |

## Installs (this machine)

| Blender | Bundled Python | User-site for pytest/ruff |
|---------|----------------|---------------------------|
| 5.0 | 3.11 | `%APPDATA%\Python\Python311\site-packages` |
| 5.1 | 3.13 | `%APPDATA%\Python\Python313\site-packages` |

pytest, pytest-cov, coverage and ruff are installed in both. To (re)install for one Blender:
```powershell
& "C:\Program Files\Blender Foundation\Blender 5.1\5.1\python\bin\python.exe" -m pip install --user --no-warn-script-location pytest pytest-cov coverage ruff
```
System Python 3.11 has ruff and pytest too, which is what the fast loop uses.

## The two flags (raw `blender` calls only)

- `--factory-startup` keeps Blender from auto-loading any installed copy of the extension, so the checkout under test is the one tested.
- `--python-use-system-env` lets Blender see pytest in its user-site. Without it you get `No module named 'pytest'`.

The wrapper supplies both and derives `PYTHONPATH` from the chosen Blender's own interpreter. It also runs the
native call under `$ErrorActionPreference = "Continue"`: under `Stop`, PowerShell 5.1 turns the first harmless
stderr line into a terminating error and kills Blender mid-run (TreeGen lost weeks to this).

## No junction needed for tests

`tests/conftest.py` inserts the repo root on `sys.path` and imports `skyscape` directly. Nothing is installed into
Blender's add-on folders to run tests, so there is no stale-copy trap.

## Live Blender dev loop

`.\link_blender.ps1` junctions `skyscape/` into the user extensions folder of every installed Blender 5.0 or later and enables
it there (set up on the owner's desktop 2026-12-23 for 5.0 to 5.3). Run it again after installing a new Blender. To see an edit,
restart Blender (never call `bpy.ops.script.reload()`; it also reloads the MCP add-on and kills the socket).

- Every linked Blender runs **whatever branch is checked out**.
- Do not install the SkyScape zip or press Uninstall in a linked Blender: that folder is this repo. To unlink, close Blender and
  remove only the link: `cmd /c rmdir "%APPDATA%\Blender Foundation\Blender\5.1\extensions\user_default\skyscape"`.
- The script changes the owner's Blender profile, so ask before running it.

## Conventions for writing tests
See `CLAUDE.md` § Tests. Short version: one file per module, negative-control every new check, reference data from
independent sources with provenance in `tests/data/`, and render-and-look for anything visual.

## Visual checks: Task 15 world shader (2026-12-11)

Rendered with `scripts/render_world_frames.py` (the blender command is in its docstring) (Cycles, 48 samples, AgX, standard quality, Seattle 47.61 N 122.33 W, no ground
so the black band is Nishita's ground). PNGs are in `Docs/renders/task15/`. **Looked at by Claude only; visual sign-off is the owner's.**

| Frame | Local time | What it shows | Reads as |
|-------|------------|---------------|----------|
| `day.png` | 21 Jun 12:00 PDT, sun 62 deg | view south, 25 deg up | a pale, hazy blue gradient to a white horizon: plausible for AgX at exposure 0, a touch washed out (exposure belongs with Task 17's light strength) |
| `golden.png` | 21 Jun 20:40, sun 3.7 deg | view north-west, 12 deg up | warm orange-white glow at the horizon fading to grey-blue overhead, no stars: right for golden hour |
| `blue.png` | 21 Jun 21:55, sun -6.4 deg | view north-west | deep blue gradient with a mauve band at the horizon, a handful of bright stars and planets: right for the start of civil dusk |
| `night_milkyway.png` | 16 Aug 00:30, sun -28 deg | view south, 40 deg up, 90 deg fov | black sky, a few hundred stars, the Milky Way as a brown dust-laned band entering at the right (Sagittarius/Scutum side) |
| `night_moon.png` | 28 Aug 22:30, full moon 22 deg up | camera aimed at the moon | the moon at dead centre of the frame (direction pipeline correct), stars and one planet |
| `moon_crescent_zoom.png` | 18 Aug 20:15, 41% lit | 2.5 deg field | waxing crescent, bright limb on the sun side (right, sun in the west), daytime-twilight sky behind it |

(Since 2026-12-23 the bundled map is `milkyway.exr`, 2048x1024, same orientation.) Orientation of `skyscape/data/milkyway.jpg`: RA 0 h is the middle column and RA increases to the LEFT (the galactic centre bulge is
at x = 790 of 1024, 0.35 deg per pixel); that is exactly Blender's Environment Texture convention, so no flip is needed.
`test_milky_way_map_has_its_core_where_the_galactic_centre_is` pins it. The map is low resolution (1024x512): at a 90 deg field
(960 px) it is visibly soft, though the dust lanes read. Upscaling would not add detail; a larger Milky Way-only texture is a later swap.

## Visual checks: Task 16 clouds (2026-12-11)

`scripts/render_cloud_sweep.py` (Cycles, 32 samples, AgX, sun 45 deg, seed 5, 80 deg field looking away from the sun, 30 min of simulated
drift). PNGs in `Docs/renders/task16/` (standard quality; one draft frame). **Looked at by Claude only; visual sign-off is the owner's.**

| Sky Condition | Layers (seed 5) | Reads as |
|---|---|---|
| 0.00 | none | clear gradient |
| 0.25 | a few wisps and tiny cumulus near the horizon | "few": nearly invisible against a near-white horizon |
| 0.50 | faint high cloud plus small cumulus | scattered, but low contrast |
| 0.75 | broken cumulus/stratocumulus | the best frame: lit tops, grey bases, ragged edges, perspective squash toward the horizon; reads as real broken cloud |
| 1.00 | overcast deck | an even soft grey-white veil with little structure; correct but plain (no cloud-atlas stratus texture yet) |

Findings: the sky is bright and pale at this exposure (AgX at 0, same as Task 15), so thin cloud has little contrast: exposure is
Task 17's light-strength job. Cumulus edges are soft because the toward-sun samples are few; High tier has six.
No real cloud-atlas photo was compared (none bundled); the broken-cloud frame matches the look of a fair-weather stratocumulus field.

## Visual checks: Task 17 sun lamp and cloud shadows (2026-12-11)

`scripts/render_shadow_frames.py` on a read-only copy of `Tester_001.blend` (its own lamp and stand-in cube hidden; Cycles 48 samples, AgX, exposure -1.5,
one cumulus layer at 1500 m, wind 15 m/s from the west, sun 52 deg), frames 15 simulated seconds apart. PNGs in `Docs/renders/task17/`.
Measured mean brightness of the ground and trunk by frame: steady (0.503 / 0.439) for frames 0 to 3, a dip of about 6 to 7 percent at frame 4 (0.472 / 0.407) as a cloud
shadow crosses the whole scene, back to normal at frame 5. At tree scale (12 m) a 1 km-class cloud shadow covers the scene almost uniformly, so "moving patches
on the trunk" shows as a whole-scene light dip passing through rather than a sharp edge sweeping across; the effect is real but subtle at this coverage.
**Looked at and measured by Claude only; visual sign-off is the owner's.** Exposure: a physical-scale sun lamp (about 125 at 950 W/m2) over-exposes at the default,
so these renders use -1.5; an exposure helper belongs to the UI task.

## Visual check: Task 18 sidebar (2026-12-11)

`Docs/renders/task18/panel.png`: a separate Blender GUI process (not the owner's live session) opened on an empty scratch `.blend`, add-on registered from the
checkout, sky created, SkyScape tab clicked with `--enable-event-simulate`, area captured with `screen.screenshot_area` (script: `scratch/ui_shot.py`, git-ignored).
It matches the S5.9 sketch: Create/Update Sky and Remove, Place (search, Map, online, paste, readout), Time (Clock/Solar, date, 12-hour time, Event Presets,
sunrise/sunset/day length, collapsed Timelapse), Sky (condition slider with coverage name, seed and randomize, four locks, quality) and a collapsed Advanced.
Not captured: the five Advanced sub-panels opened (they are exercised by the draw smoke tests). **Looked at by Claude only; sign-off is the owner's.**

## Performance: Task 20 viewport benchmark (2026-12-12)

`scripts/benchmark_viewport.py` (GUI Blender on a copy of `Tester_001.blend`; each frame advances the cloud clock then forces a Rendered-viewport redraw;
1 EEVEE sample; 12 frames after 3 warm-up). Machine: owner's laptop, **AMD Radeon (TM) Graphics (integrated)**, Blender 5.1.1. The window is the default
GUI window, not a measured 1920x1080 viewport, so absolute numbers are indicative. Worst case: the sky changes every frame (a still sky redraws in about 56 ms).

| Sky | Median ms/frame | fps |
|---|---|---|
| none (the tree scene alone) | 56 | 17.8 |
| Draft, world only (no clouds) | 49 | 20.6 |
| Draft, world + clouds (before tuning) | 1076 | 0.9 |
| Draft, full (before tuning) | 1439 | 0.7 |
| Draft / Standard / High, after probe resolution tiers | 852 / 1298 / 1592 | 1.2 / 0.8 / 0.6 |
| **Draft / Standard / High, after zero-detail unused samples (shipped)** | **686 / 1075 / 1538** | **1.5 / 0.9 / 0.7** |

Findings: the Nishita world is cheap (49 ms); the cost is the cloud layers (3 layers x 7 density groups x 2 noises, evaluated per pixel and per world-probe
face every time the sky changes) plus the shadow plane. Tiers must keep topology identical, so a "switched-off" toward-sun sample still runs: it now gets Detail 0
(one octave) instead of the full tier detail, and the world light-probe resolution is 128 / 256 / 512 for Draft / Standard / High. Together these halved Draft.
**Acceptance not met on this machine:** Draft is 1.5 fps against the 30 fps target while the sky animates (the integrated GPU is about 20x short), and the
RTX 2070 Standard number is **unverified** (needs the owner's desktop: run the command in the script header). Ideas not done, because they change topology or look:
a Draft that drops the shadow plane and all but one cloud layer, a baked cloud map (texture) updated every N frames, or lower-resolution cloud evaluation.
The headless `--background` mode of the script is a regression check only (it measured 1.6 s even with no sky: fixed per-render cost).
Visual: `Docs/renders/task20/tier_{draft,standard,high}.png` (`scripts/render_tier_compare.py`, EEVEE 960x540, same sky): the tiers show the same cloud layout; Draft has
crisper, more contrasty clouds (fewer samples, less blur) and a soft hazy horizon where High shows the dark ground below it (single vs multiple scattering, from Task 16).
**Looked at by Claude only; the tier look difference and the performance verdict are the owner's call.**

### Performance pass (2026-12-12): component breakdown and the per-frame recompile
`scripts/benchmark_viewport.py -- 6 breakdown` (laptop, AMD Radeon integrated, Blender 5.1.1, viewport 1453x895). ORBIT turns the view a hair
(every pixel shaded again, sky unchanged); SUN moves the sun; CLOUD advances the cloud clock; SHADOW changes only the shadow plane.
Measured **before** the recompile fix:

| Row | ms/frame |
|---|---|
| scene alone, orbit | 45 |
| world, orbit / sun move (Draft) / sun move (Standard) | 42 / 302 / 447 |
| world + clouds, orbit (Draft / Standard) | 227 / 390 |
| world + clouds, cloud clock (Draft / Standard) | 377 / 557 |
| world + shadow plane: plane change / Sun lamp turn | 437 / 253 |
| full, cloud clock (Draft / Standard) | 806 / 1114 |

Findings: (1) any world edit cost about 250 ms (Draft) and 400 ms (Standard) because the world shader was **compiled again** each time
the Nishita sun azimuth changed (see LessonsLearned); probe resolution made no difference (128 vs 1024: 300 vs 314 ms). (2) Clouds cost
about 180 / 350 ms per resample (per pixel). (3) The shadow plane's noise is evaluated in the shadow-map pass whenever the sun or the plane
changes (+200 ms per sun move; Detail 0 cuts it 60%, a constant alpha removes it); its size does not matter below about 3 km either way (the
virtual shadow map already culls to the camera). (4) A View Layer Attribute node reading a Scene (or `Scene.skyscape` RNA path) property
updates the viewport at no extra cost and does not edit the world; the world light probe then does **not** re-bake, shadows do follow.
Real timelapse (`probe8`, frame_set + redraw, steady state) **after the fix**: Draft 640 to **350 ms**, Standard 900 to **530 ms** per
frame. Full sky render new vs old azimuth path: max difference 2/255 (EEVEE) and 1/255 (Cycles), `Docs/renders/perf/azimuth_*`.
The RTX 3080 desktop numbers are still to be run (`-- 8 breakdown` and `-- 8 none,timelapse-draft,timelapse-standard`).

**Frame split and one sky node (2026-12-12).** `scratch/probe9.py` (real timelapse, Standard, median redraw per frame): no sky 244 ms; sky
present but nothing written 355; lamp only 561; Nishita elevation only or rotation only ~900; everything 790 to 900. Any world edit costs
~450 to 500 ms because every Nishita node recomputes its texture on every world update, so the world now has **one** node (other rays: disc
masked by angle). Timelapse, frames 2-11: Standard 805 to ~640 ms, Draft 504 to 389 ms. Renders before/after in
`Docs/renders/perf/onenode_*` (sun views max 2/255; scene view max 11/255 on 0.5% of pixels, in soft leaf shadows; `main` rendered twice
differs by 0, so that is real, not noise). Lamp turn (`scratch/probe10.py`, Standard): 321 to 355 ms whatever the shadow-plane noise Detail
(5 to 0), constant alpha, one layer or the plane hidden, so the shadow plane is not a lever. Shadow look per Detail (Cycles, 400 m view):
3 matches 5, 2 smooths edges, 1 and 0 change the shapes.

## Own sky table: before (`main`) and after (`feature/own-sky-table`) (2026-12-13)

Laptop, AMD Radeon (TM) Graphics (integrated), Blender 5.1.1, GUI Blender on fresh copies of `scratch/Tester_001_copy.blend`, Rendered
viewport 1453 x 895 px, EEVEE. "Before" ran `main`'s own scripts in a `git worktree` of `main` (5c4125d) against its own copy of the
scene; "after" ran the branch. Each number is one GUI run (two runs for the timelapse rows); about 1 run in 5 shows the known
~70 s stall and is rerun, none did here.

**Timelapse** (`scripts/benchmark_viewport.py -- 8 none,timelapse-draft,timelapse-standard`: Create Sky with the timelapse on, then
`frame_set` + one redraw per frame, median of 8 frames after 3 warm-up; two runs each):

| Row | before (ms/frame) | after, Task 7 (ms/frame) | change | after Task 7a + final fixes (ms/frame) |
|---|---|---|---|---|
| none (scene alone, no frame change) | 45 / 44 | 44 / 43 | same | 29 / 29 (p95 331 / 326) |
| timelapse, Draft | 478 / 486 | 415 / 407 | -13 to -16% | 439 / 399 |
| timelapse, Standard | 816 / 801 | 702 / 656 | -14 to -18% | 707 / 653 |

**Frame split** (scratch `frame_split.py`, a `probe9.py`-style real timelapse, 12 frames, frames 2-11; mean ms, `frame_set` = Python incl. the
frame handler, redraw = the Rendered redraw that follows):

| Variant | before frame_set / redraw / total | after frame_set / redraw / total |
|---|---|---|
| no sky (the scene's own frame change) | 2 / 286 / 287 | 1 / 286 / 287 |
| Draft | 62 / 412 / 474 | 49 / 300 / 349 |
| Standard | 67 / 709 / 776 | 48 / 479 / 528 (after Task 7a + final fixes: 50 / 497 / 546; medians 51 / 576 / 633) |
| Standard, lamp frozen | 61 / 645 / 706 | 50 / 478 / 528 |
| Standard, no light-probe refresh | n/a | 50 / 465 / 515 |
| Standard, cloud-shadow plane hidden | 59 / 462 / 521 | 51 / 304 / 355 |

Frame-by-frame the redraw times have the same shape on both (the scene itself has heavy and light frames, 60 to 1300 ms); the branch is
lower on every frame, by 110 to 370 ms (median about 210 ms) for Standard. The throttled light-probe refresh fired on 6 of 12 frames
(about every 0.5 s, the sun moving more than 1 degree per frame) and costs about 13 ms on average over frames.

**Component breakdown** (`-- 8 breakdown`, median ms per redraw; ORBIT = view turned a hair, sky unchanged; SUN / CLOUD = only that value moves):

| Row | before | after |
|---|---|---|
| scene alone, orbit | 43 | 44 |
| world, orbit (Draft): per-pixel cost of the sky | 42 | 43 |
| world, sun move (Draft / Standard) | 181 / 253 | **45 / 46** |
| world + clouds, orbit (Draft / Standard) | 218 / 341 | 226 / 344 |
| world + clouds, cloud clock (Draft / Standard) | 281 / 479 | **49 / 50** |
| world + shadow plane, cloud clock (Draft) | 464 | 470 |
| world + shadow plane, Sun lamp turn (Draft) | 251 | 253 |
| full sky, cloud clock (Draft / Standard) | 703 / 984 | 639 / 889 |

**Sky table build inside Blender** (8 threads, `TABLE` lines of the benchmark): Draft (single scattering) 3.5 s cold, 3.3 s warm
including the copy into the image; Standard/High (multiple scattering) 1.6 s cold, 1.3 s warm. Create Sky (Standard) took 3.0 s in all.

Findings. (1) What the plan set out to remove is gone: moving the sun costs nothing over a redraw (45 ms instead of 181/253), and the
cloud clock in the world costs nothing (49 ms instead of 281/479). (2) The lookup's 8 image reads per pixel are **not visible**: world
orbit 43 ms against 42 for the Nishita node, the scene alone 44. (3) A Standard timelapse frame is still about 530 ms, not "well under
200 ms": the scene's own frame change is about 290 ms of it, and the **cloud-shadow plane** is most of the rest (hidden: 355 ms, so
the sky without the plane adds about 70 ms to the scene's frame): its material reads the cloud clock, so every frame re-renders the shadow
maps (world + shadow plane, clock change: about 470 ms on both). That is unchanged by this rewrite and is the next lever (for example:
update the plane's clock every N frames, or drop the plane on Draft). (4) Not measured:
the RTX desktop; a timelapse with the probe refresh fired at a given rate in real playback (here the refreshes ran inside the frame loop).

### Render sheets: `main` vs branch (2026-12-13)

Same scripts, same settings and seed on both checkouts (Seattle, 21 June 2026; validation matrix condition 0.35 seed 7; panoramas
condition 0.35 seed 7; twilight sheets clear sky, camera 15 degrees up towards the sun, exposure +3). Each sheet: `main` left or above,
branch right or below, labelled. Numbers: `Docs/renders/own-sky-table/stats_*.json` (linear EXR ratios branch/main per channel, the
luminance relative difference per pixel; display differences in 8-bit steps). **Looked at and measured by Claude only; the look is the
owner's call.**

**Important: the owner's test scene works in ACEScg.** `Tester_001.blend` has `bpy.data.colorspace.working_space = "ACEScg"` (view ACES
2.0). The live Nishita node follows the working space; since Task 7a so does the sky table (see LessonsLearned `[color] A .blend can
work in ACEScg` and `[color] [ocio] Working space`). So the sheets come in two sets. "After" is the branch after Task 7a (2026-12-13:
working colour space, night fade below -12 deg, Cycles-style sun disc); the Task 7 branch numbers are in the Task 7a report.

| Sheet (`Docs/renders/own-sky-table/`) | Engine | Branch vs main (after Task 7a) |
|---|---|---|
| `testscene_acescg_matrix_day_timelapse_exposure-1.png` (24 frames sunrise to sunset) | Cycles | mean 0.06, p99 1 (8-bit) |
| `testscene_acescg_matrix_golden_and_blue_hour_exposure0.png` | Cycles | mean 0.14, p99 2 |
| `testscene_acescg_matrix_conditions_0_25_50_75_100_exposure-1.png` | Cycles | mean 0.04, p99 1 |
| `testscene_acescg_matrix_night_timelapse_exposure+5.png` | Cycles | mean 0.11, p99 1 |
| `testscene_acescg_tiers_eevee.png` (Draft / Standard / High, sun 40) | EEVEE | mean 0.02 / 0.02 / 0.02, p99 1 / 1 / 1 |
| `testscene_acescg_panoramas_standard.png` (sunrise, golden +3, blue -6, night -19) | Cycles | red/green/blue mean ratios: sunrise 0.995 / 0.996 / 0.997, golden 0.999 / 0.996 / 0.999, blue hour 1.000 / 0.999 / 0.999, night 1.000 / 1.000 / 1.000 |
| `testscene_acescg_twilight_standard.png` (-4.5 / -6.25 / -7.5) | Cycles | per channel within 1.2%; pixel luminance mean 0.6-0.9%, p99 2.1-3.1% |
| `testscene_acescg_twilight_draft.png` | Cycles | red 0.98 / 0.98 / 0.97, blue 0.98 / 0.95 / 0.94 (the R7 Draft twilight error, as in the Rec.709 file) |
| `factory_rec709_panoramas_standard.png` (same shots in a factory-startup file, Linear Rec.709) | Cycles | sunrise 1.000 / 0.997 / 0.997 (the disc fix: red was 1.23), golden and blue hour within 0.5%, night 1.000 / 1.000 / 1.001 (was 1.04 / 1.29 / 2.18) |
| `factory_rec709_twilight_standard.png` | Cycles | within 2.5% per channel (pixel luminance mean 0.6-0.8%, p99 2.3-3.4%); unchanged by Task 7a |
| `factory_rec709_twilight_draft.png` (Ruling R7: the owner's decision) | Cycles | 2.0 / 3.5 / 6.6% mean per-pixel luminance error, p99 3.2 / 7.0 / 19.6%; branch 2-8% darker, bluest channel most; unchanged by Task 7a |

Findings. (1) After Task 7a the branch matches main in both files on every sheet (display differences: p99 at most 3 steps in 8 bits,
except the Draft twilight, which is Ruling R7's known error). (2) Task 7 found three regressions, fixed in Task 7a: the table ignored
the working space (in ACEScg, blue hour red 0.47x); the night kept the -12 deg twilight (blue 2.2x); the sun disc at sunrise was one
colour with no cut at the Earth's limb (summed 21-44% too bright). Real reference photos: none in the repo, so none are beside the
sheets. Sheets made by scratch scripts (`t7_pano.py`, `t7_compose.py`, output-redirected copies of `render_validation_matrix.py` and
`render_tier_compare.py`); scratch is not committed. The viewport benchmark was re-run after Task 7a and the final-review fixes (2026-12-13, same machine, method and scene copy; see the last column of the timelapse table and the Standard frame-split row): Draft 439 / 399 and Standard 707 / 653 ms per frame against 415 / 407 and 702 / 656 before 7a, so the about 25 scalar math nodes 7a added per pixel (disc ramp, night fade) and the alpha multiply are within the run-to-run spread; the frame split moved from 528 to 546 ms total (redraw 479 to 497 ms, the scene's own heavy frames dominate: redraws 83 to 1204 ms), the probe refresh fired on 7 of 12 frames. The "none" row read 29 ms this time (44 before) with a p95 above 300 ms: that is the scene alone with no frame change, unaffected by the add-on. Sky table build in the GUI run: Draft 3.45 s cold / 3.35 s warm, Standard 1.54 / 1.33 s; sky table build in background Blender 3.6 s Draft / 1.7 s Standard (Rec.709), 3.6 / 1.5 s (ACEScg).

## Performance pass: `main` against `feature/perf-pass` (2026-12-23)
Owner's laptop (integrated AMD Radeon), Blender 5.1.1. The old shadow plane hangs this GPU's driver under Vulkan, so old GPU numbers
are the ones recorded earlier in this file, not new runs.

Python time (background Blender, median, `main` and the branch timed one after the other):

| Action | `main` | branch |
|---|---|---|
| Sky condition slider, one step | 1876 ms | 122 ms |
| Seed | 1888 ms | 120 ms |
| Elevation | 1735 ms | 118 ms |
| Create Sky | 2998 ms | 2355 ms |
| Time, one minute | 1.5 ms | 1.9 ms |
| Timelapse frame | 2.9 ms | 3.2 ms |

Rendered viewport (`scripts/benchmark_viewport.py`, `scratch/Tester_001_copy.blend`, 12 frames, median):

| Row | earlier in this file | branch |
|---|---|---|
| scene alone | 29 to 56 ms | 51 ms |
| Draft, clouds moving | 686 ms (2026-12-12) | 70 ms |
| Standard, clouds moving | 1075 ms (2026-12-12) | 82 ms |
| Timelapse Draft | 399 ms (2026-12-13) | 102 ms |
| Timelapse Standard | 653 ms (2026-12-13) | 105 ms |

A 40-frame Standard timelapse gives the same median on OpenGL and Vulkan, in both scene modes (100 to 103 ms). Hardest view tried (low
and wide over open ground, Vulkan): about 330 ms per time step and 380 ms per condition step; turning the view there takes about 58 ms.

RTX 3080 desktop, Blender 5.1.2, 30 frames, run by the owner while another GPU job was running:

| Row | median | p95 |
|---|---|---|
| scene alone | 16.6 ms | 37.1 ms |
| Draft, clouds moving | 16.4 ms | 17.7 ms |
| Standard, clouds moving | 16.5 ms | 18.8 ms |
| High, clouds moving | 16.4 ms | 18.6 ms |
| Timelapse Standard | 15.7 ms (64 fps) | 79.3 ms |

Every row equals the scene alone at about 60 fps, so a 60 Hz display limit probably hides the real cost. The target (Standard at
30 fps) is met on the median. At least two of the 30 timelapse frames took 79 ms or more; cause not isolated (the other job, or sky
table tiles filling early in a timelapse). There is no desktop run of the old version to compare with.

Look (`renders/perf-pass/`, Cycles on the CPU, top row `main`, bottom row branch, condition 0.2 / 0.4 / 0.6 / 0.8): the clouds and
shadows are arranged differently for the same seed; coverage, character and softness match by eye. **Owner signed off 2026-12-23.**
The repo still has no reference photo to compare with.

## Cloud horizon and height, viewport cost (2026-12-24)
Integrated Radeon, Blender 5.1.1, 1920x1080, 60 frames, `benchmark_viewport.py -- 60 draft,standard,high`, median ms per frame:

| Tier | Before (`main`, 0.1.2) | After |
|------|------------------------|-------|
| Draft | 25.3 | 28.5 |
| Standard | 32.7 | 43.2 |
| High | 36.9 | 62.6 |

Not yet run on the RTX 3080. Looked at with `render_cloud_horizon.py` (Cycles, and EEVEE for night and day): no strip under the clouds at night at Sky Condition 0.5, 0.8 and 1.0; at 0.3 (few clouds) stars rightly reach
the horizon.

## Clouds against sky photographs (2026-12-24)
`scripts/compare_hdri.py` renders panoramas (EEVEE, Blender 5.3, seeds 5 and 8) beside Poly Haven "puresky" HDRIs with the same sun height and measures both the same
way (definitions in the script). Sky Condition is a match by eye and every photograph has its own white balance, so read these as "same ballpark", not as a fit.

| | Photographs | Before | After |
|---|---|---|---|
| Clear sky, blue / red (sun 29 deg) | 4.9 | 4.4, 4.5 | 4.3, 4.5 |
| Clear sky, luminance 6-10 deg over 40-60 deg | 3.9 | 4.0, 4.2 | 3.5, 4.1 |
| Cloud blue / red, six skies with cloud | 1.1 to 1.6 | 2.0 to 2.5 | 1.1 to 1.9 |
| Brightest cloud (90th percentile) over blue sky, sun 43 to 48 deg | 4.1, 6.0 | 2.3 to 2.5 | 3.0 to 3.7 |

Still different: the brightest cumulus are dimmer than in the photographs, and heavy cloud (0.8) is flatter and darker. "puresky" files have their lowest degrees painted in, so
they say nothing about the horizon; the night ones have town glow or the moon, so nothing about the Milky Way.

Viewport cost, yesterday's commit and this one back to back, twice (integrated Radeon, 60 frames, median ms): Draft 77, 79 and 80, 81; Standard 91, 91 and 92, 92; High 105, 107
and 105, 107. The machine was about twice as slow as for the table above: compare only runs made together.

### Brighter cumulus, heavy cloud with structure (2026-12-24, same method)
Cloud luminance over blue sky at the 10th / 50th / 90th percentile, seeds 5 and 8:

| Photograph (sun, condition) | Photograph | Before | After |
|---|---|---|---|
| kloofendal (48 deg, 0.4) | 2.0 / 3.5 / 6.0 | 1.2 / 1.7 / 3.0, 1.5 / 2.2 / 3.7 | 1.7 / 2.9 / 5.3, 2.0 / 3.4 / 6.6 |
| sunflowers (43 deg, 0.45) | 1.1 / 2.2 / 4.1 | 1.2 / 1.8 / 3.0, 1.5 / 2.2 / 3.7 | 1.7 / 3.0 / 5.3, 2.0 / 3.5 / 6.6 |
| farm_field (50 deg, 0.6) | 1.1 / 1.7 / 2.8 | 0.8 / 1.0 / 1.9, 1.1 / 1.8 / 2.9 | 1.0 / 1.6 / 2.4, 2.4 / 3.8 / 6.0 |
| citrus_orchard (7.6 deg, 0.8) | 0.8 / 1.2 / 1.9 | 0.5 / 0.6 / 0.9, 0.5 / 0.7 / 1.1 | 0.5 / 0.8 / 1.2, 0.7 / 1.0 / 1.4 |

Viewport, `main` and this back to back, twice (integrated Radeon, 40 frames, median ms): Draft 79, 77 and 80, 78; Standard 86, 85 and 86, 84; High 98, 96 and 98, 98.
Exposure: by day the clouds show their shading at about -4 stops (AgX); at -2 they are pale, at Blender's default of 0 paler still.
