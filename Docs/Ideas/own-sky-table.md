---
status: idea (spike done 2026-12-12, awaiting the owner's decision)
source: owner question after the performance pass: can we replace Nishita with our own sky and stop editing the world every frame?
---
# Our own sky: a precomputed table read with an attribute-driven sun

## The idea
Replace the live Nishita node with a sky **table** (one image) computed once per atmosphere (haze, altitude, tier), covering every
sun elevation. Each world pixel looks it up by view direction and sun direction. The sun direction, and every other per-frame value
(night factor, moon, planets, star rotation, cloud wind and evolution, sun colour), come from **View Layer Attribute** nodes reading
SkyScape scene properties, so moving through time never edits the world: no shader code regeneration, no recompile, no CPU sky
precompute.

## Spike (dev-only code in `scripts/spike_own_sky/`, laptop: AMD Radeon integrated, Blender 5.1.1)
- `spike_sky.py`: bakes the table from Blender's **own** Nishita node (Cycles equirect panoramas, so the look is Nishita's) and
  builds the lookup world. Table: 8x8 tiles of 256x128 (2048x1024 float RGBA, about 32 MB; 16 MB as half float), one tile per sun
  elevation from -12 to 90 degrees, spaced on sqrt(|elevation|) so the slices crowd the horizon. Inside a tile: azimuth from the
  sun (0..180 degrees, the sky is mirror-symmetric) by sqrt-mapped view elevation. Two image lookups and a blend per pixel. No sun disc yet.
- `look_check.py`: bakes (48 s) and compares the table world with a live Nishita node, sun at 37 degrees azimuth, elevations between
  slices. Upper-sky mean error: 0.04 to 0.27% from 0.8 to 47 degrees, 0.24% at 80, **3.0% at -4.4 (twilight)**; the horizon row
  itself about 3%.
- `cost_probe.py` (GUI, test scene, Rendered viewport, sun stepped 0.5 degrees per redraw):

  | World | ms per step | Lighting follows the sun? |
  |---|---|---|
  | Sky only: live Nishita node edited | 244 | yes |
  | Sky only: table, attribute only | 42 | no |
  | Sky only: table, attribute + `world.update_tag()` | 51 | yes |
  | With clouds: live Nishita node (today) | 512 | yes |
  | With clouds: table + `world.update_tag()` | 377 | yes |
  | With clouds: table + `scene.update_tag()` | 358 | no |
  | **With clouds: table, attribute only** | **43** | no |

  Any world update with the cloud graph costs about 330 ms whatever changed (probe resolution 128: 362 ms, 1024: 762 ms): Blender
  regenerates the whole 0.5 MB world shader's code. So the win needs **no world update on most frames**.
- `render_probe.py` (background EEVEE animation, sun 60 -> -4 -> 60 degrees by a frame handler): with `scene.update_tag()` in the
  handler the frames match fresh still renders **exactly, lighting included** (0.9142 / 0.0841 / 0.9142). Without it, or with a
  registered PropertyGroup property set from Python, the render keeps the first frame's sky.

## What production would look like
1. **Viewport:** write per-frame values to scene properties only (about 43 ms per step with clouds instead of 512, about 12x). The
   world light probe then goes stale; refresh it with `world.update_tag()` (about 350 ms) only when needed: when the sun has moved
   more than a degree or two since the last refresh, at most every half second, and once when playback stops.
2. **Final renders:** the frame handler adds `scene.update_tag()` while a render job runs: exact sky and lighting per frame.
3. **Table:** computed by a numpy port of Blender's Nishita model (GPL, like SkyScape; Blender's `sky_nishita.cpp`, plus the 5.x
   multiple-scattering model for Standard and High), cached per haze/altitude/tier; the Cycles bake takes 48 s, too slow to follow a
   slider. Blend slices in log space to fix the 3% twilight error.
4. **Sun disc:** our own nodes (colour from the transmittance SkyScape already computes for the lamp).
5. **Everything else per frame** (night, moon, planets, stars, clouds) moves to attributes too: same mechanism.

## Costs and risks
- A large rewrite of `world_nodes.py` and the per-frame path of `cloud_nodes.py`, plus a new model module with reference tests
  against Nishita renders.
- The viewport's ambient light and reflections lag the sun between refreshes while scrubbing (renders are exact).
- Twilight and the sun disc must be re-validated against Nishita and real photos; Cycles reads the same table (the spike's bake
  comparison is itself a Cycles render of the table world).
- Possibly fewer of the intermittent ~70 s stalls (they followed world regenerations), not proven.
