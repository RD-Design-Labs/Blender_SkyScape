# Changelog

## 0.1.1 (2026-12-23)
A speed release.

- Fixed: the cloud-shadow plane could hang the graphics driver ("AMD driver timeout") in the Rendered viewport.
- Much faster viewport: clouds and their shadows read a ready-made noise texture. On an integrated AMD GPU a Standard timelapse
  frame went from about 650 ms to about 105 ms; on an RTX 3080 Standard runs at 60 fps.
- Sky Condition, seed and elevation changes take about 0.12 s of calculation, down from almost 2 s.
- Faster Cycles renders with small frames: the world's light-sampling map has a fixed size.
- The World holds 3 nodes, so the Sun Position add-on's "Sky Texture" list is short again.
- Changed: the same seed now gives a different cloud arrangement (same coverage and character).

## 0.1.0 (2026-12-13)
First release.

- Sun, moon (phase, texture), planets, 9,096 stars and the Milky Way from place, date and time, checked against PyEphem and the US Naval Observatory.
- Procedural cloud layers (eight kinds) driven by one Sky Condition slider, with wind, evolution, cloud shadows on your scene and a derived Sun light.
- City search (6,369 bundled cities, offline), coordinate paste, map, optional online lookup, time zones with daylight saving.
- Event presets (sunrise, golden and blue hour, solstices, full moon, ...), timelapse and keyframed time, undo and file reload safe.
- Own sky table: a port of Blender's Nishita sky precomputed into one image, so changing the time only updates values instead of rebuilding the world shader (sun move about 45 ms instead of 180-250 ms); correct in any working colour space (ACEScg included). A file opened without SkyScape enabled renders a black sky: render farms and collaborators need the add-on.
- Quality tiers (Draft, Standard, High). Known: an animating timelapse still runs at about 2 fps in the viewport on an integrated GPU (the cloud-shadow plane is the remaining cost); see Docs/05_Testing.md.
- Known: visual refinement pending (star and planet size, daylight brightness, cloud detail): Docs/Ideas/visual-refinement-after-task21.md.
