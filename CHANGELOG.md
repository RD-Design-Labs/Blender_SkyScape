# Changelog

## 0.1.2 (2026-12-23)
A simpler panel and a better night sky.

- Fixed: changing a setting while the timelapse was on showed the manual time (often mid-day) until the next frame change. The sky
  now always shows the current frame's time, and timelapse settings take effect at once.
- Fixed: the Sky Condition slider did nothing while Condition or Layers was locked.
- New: a clock dial over the viewport. Drag its hands and the sky follows.
- New: one date button with a month calendar. The exact date and time fields are still there to type or keyframe.
- Changed: Randomize also picks a Sky Condition unless Condition or Layers is locked, and the panel shows the sky's current wind,
  visibility and haze.
- Changed: a shorter Place panel, with coordinates, elevation and time zone under Manual; lock buttons show open or closed locks.
- Changed: solar time is gone. One Time button shows the time and opens the clock; a file saved in Solar mode keeps its moment.
- Changed: Timelapse is a button. It turns Time into Start Time and End Time, each with its own clock. An End Time before the Start Time is
  the next day. Seven span presets fill in both times. A timelapse lasts 24 hours at most; older files are converted when opened.
- Changed: a sharper built-in Milky Way (2048 x 1024, 0.3 MB) without the blurred copies of bright stars that ringed the real ones.
- New: Download High-Res Milky Way, under Moon & Night: NASA's 8192 x 4096 map (137 MB, once per Blender version), used by every sky from
  then on. Size and Compression set how much it adds to a .blend file (about 18 MB by default).
- Fixed: stars were stretched toward the celestial poles, and the brightest looked larger than the moon. Every star and planet is now a
  round dot, the brightest less than half the moon's width, and sharp at any zoom.
- Fixed: stars, planets and the Milky Way shone through the moon.
- Fixed: the faint stars of the Milky Way map turned into rays that met at the celestial poles.
- Clouds hide the sun, moon, stars and Milky Way: an overcast let 5% through, which left the sun shining in front of it. Thin high cloud still veils them.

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
