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

## Live Blender dev loop (not set up yet)

To see edits in an open Blender, junction `skyscape/` into the user extensions repo, e.g.
`%APPDATA%\Blender Foundation\Blender\5.1\extensions\user_default\skyscape`, then restart Blender (never call
`bpy.ops.script.reload()`; it also reloads the MCP add-on and kills the socket). This modifies the owner's
Blender profile, so ask before doing it.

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

Orientation of `skyscape/data/milkyway.jpg`: RA 0 h is the middle column and RA increases to the LEFT (the galactic centre bulge is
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
