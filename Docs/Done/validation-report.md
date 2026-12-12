# SkyScape validation report (Task 21, 2026-12-12)

Machine: owner's laptop (AMD Radeon integrated graphics), Blender 5.1.1. Everything below ran in separate Blender processes on scratch copies; nothing touched the owner's live session.

## 1. Astronomy against fresh references: pass

`scripts/make_validation_reference.py` generated `tests/data/validation_reference.json` for three places not used before (Cape Town, Mumbai, Anchorage) at six new instants
(2026-05 to 2027-04) and three new dates. Positions come from PyEphem 4.2.1 (independent of the add-on's Meeus code); sunrise, sunset, civil twilight and solar noon come from
the US Naval Observatory API (NOAA's calculator has no public API; USNO is the same kind of independent official source the earlier event tests use).
`tests/test_validation_astro.py`: 27 tests, all pass with the existing tolerances (sun 0.013 deg, moon 0.01 deg, illuminated fraction 0.005, events within 90 s of USNO minutes).
No drift found, so nothing needed fixing. Negative controls: a wrong sunrise elevation (-0.5 instead of -0.833) turned 6 event tests red; a wrong nutation term turned 16 position tests red.

## 2. Light curve against published clear-sky values: pass

`scripts/validate_light_curve.py` (sea level, 40 km visibility, clear). Meinel (1976) direct beam and Haurwitz (1945) global horizontal irradiance:

| Elevation | Air mass | Direct W/m2 | Meinel | Global W/m2 | Haurwitz | Colour temperature K | Sky-light share |
|---|---|---|---|---|---|---|---|
| 2 | 19.43 | 67 | 94 | 15 | 7 | 2364 | 84% |
| 5 | 10.31 | 199 | 239 | 44 | 49 | 3261 | 61% |
| 10 | 5.59 | 400 | 431 | 113 | 136 | 4228 | 39% |
| 20 | 2.90 | 649 | 649 | 283 | 316 | 5051 | 22% |
| 30 | 1.99 | 785 | 766 | 461 | 488 | 5390 | 15% |
| 50 | 1.30 | 920 | 883 | 780 | 779 | 5671 | 10% |
| 75 | 1.03 | 983 | 939 | 1027 | 998 | 5786 | 8% |
| 90 | 1.00 | 992 | 947 | 1069 | 1035 | 5802 | 7% |

Direct beam is within 7% of Meinel from 20 degrees up (within 15% down to 10); global horizontal is within 5% of Haurwitz from 20 degrees up, 17% at 10 degrees. Colour temperature runs
from 5800 K at noon to 3260 K at 5 degrees and 2360 K near the horizon, in line with golden-hour observation. New test `test_global_horizontal_irradiance_agrees_with_haurwitz`
(18% ceiling; goes red when the diffuse model is altered). Limitation: no measured irradiance data was compared, only the two textbook models.

## 3. Render matrix: for the owner's sign-off (not signed off)

`scripts/render_validation_matrix.py`, through the add-on's own path (Create Sky operator, settings, driver), Seattle, Cycles CPU 384x216, 32 samples, denoised, camera facing south
at 25 degrees up, 16 mm, sky only (scene objects hidden). Sheets in `Docs/renders/task21/`:

* `day_timelapse_exposure-1.png`: 24 frames sunrise to sunset on 2026-06-21, condition 0.35 (read left to right, top to bottom).
* `golden_and_blue_hour_exposure0.png`: morning golden, morning blue, evening golden, evening blue.
* `conditions_0_25_50_75_100_exposure-1.png`: the five Sky Conditions at solar noon.
* `night_timelapse_exposure+5.png`: civil dusk to civil dawn the night of the 2026-06-29 full moon, condition 0.2.

What Claude saw (not a verdict): the day sheet runs from a warm low-sun horizon through pale blue noon back to sunset, with sparse small clouds at 0.35; the conditions sheet grows from clear through
scattered to a broken deck at 0.75 and a smooth veil at 1.0; the night sheet shows the sky darken to stars with the Milky Way crossing (brightened +5 stops since SkyScape does no exposure), then
return to dawn. Observations for you to judge: (a) the whole sky reads pale and washed at these exposures, so cloud contrast is low; (b) the dark band under the horizon is the missing ground, because
these frames are sky only; (c) the full moon is a 0.5 degree disc, about 2 px at 16 mm, so it is invisible in the night sheet (checked separately at 80 mm: the disc is at the computed position,
az 173, el 14.6); (d) the night sky stays blue until the stars are bright because the +5 stop boost lifts the airglow floor; (e) no real reference photos are bundled, so no photo comparison was made:
**this step is the fake-looking gate and needs your eye against photos you choose.**
A finding: EEVEE background renders of the Sky scene cost 90 to 190 s per frame on this laptop even at 384x216 and 4 samples (the same scene in the Rendered viewport redraws in about 0.7 s), while Cycles costs
5 s per frame. Cause not isolated (the world probe bake and shadow plane are suspects); recorded in lessons.

### Owner's first review of the sheets (2026-12-12, provisional: sheets are small)

Stars and planets look too large and maybe too bright; the Milky Way looks good; daylight is a bit bright; cloud forms look good but probably too soft and round, and a smaller tiling
detail field or fractal noise on top might add detail. Not signed off yet: refinement is queued in `Docs/Ideas/visual-refinement-after-task21.md`; Task 22 proceeds first.

## 4. Safety check on a copy of a real scene: pass

`scripts/safety_check.py` on a copy of `Tester_001.blend` (a real TreeGen scene, 1,558 datablocks): fingerprint every datablock without `skyscape_owned` (all simple properties, recursively), create a sky, change place, time,
condition, quality and seed, randomize, then remove. After create and change the only differences were the user Scene's `world` (to the SkyScape world), `background_set` and the add-on's own `Scene.skyscape` settings group.
After remove: **0 differences**, no owned datablock left, `world` and `background_set` restored. A control run with no SkyScape action showed Blender's own `Viewer Node` image flag flipping on its own, so that one line is excluded
(in the script, it is subtracted via the control). The `Scene.skyscape` settings stay after Remove on purpose, so Create again restores the user's choices.
