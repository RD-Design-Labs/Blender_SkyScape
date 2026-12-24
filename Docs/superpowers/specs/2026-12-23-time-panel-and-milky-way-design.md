# Time panel and high-resolution Milky Way: design

Status: approved by the owner 2026-12-23 (in conversation), with one change: always download the 8K map and offer
compression and size settings for what SkyScape stores.

## Why
Solar time and a separate Timelapse section made the Time panel harder than it needs to be, and the bundled 1024x512 Milky Way is soft.

## Time panel
```
Timelapse off                 Timelapse on
[ Jun 21, 2026        ]       [ Jun 21, 2026        ]
[ Time: 12:00 PM   |v ]       [ Start Time: 5:11 AM |v ]
[ Event Presets     v ]       [ End Time: 9:10 PM   |v ]
[ Timelapse           ]       [ Span Presets         v ]
                              [ Timelapse (pressed)    ]
                                Pacing, first and last frame, Match Scene Range
```
- Solar time is gone. A file saved in Solar mode keeps its moment as clock time (its keyframes are not converted).
- Start Time is the manual time (hour, minute, AM/PM): turning the timelapse on keeps it, turning it off returns to it. End Time is new
  (`tl_end_minutes`, minutes after midnight, default 8 PM). Both open the clock dial; the arrow opens typed fields.
- An End Time earlier than Start Time is on the next day; equal times are 24 hours. A timelapse is never longer than a day.
- Span presets set the two times once: sunrise to sunset, dusk to dawn, full day, golden hour (morning), golden hour into blue hour (evening),
  sunset to full dark, Milky Way night. They do not follow a later change of date or place. A span that does not occur says so and changes nothing.
- A file with an active timelapse from an older version keeps its start and end, converted once on load.
- "Match Scene Range" sets the scene's frame range to the timelapse's. No keyframes are made.

## Milky Way
- **Download High-Res Milky Way** under Moon & Night: NASA SVS 4851 `milkyway_2020_8k.exr`, 8192x4096, 137 MB, celestial coordinates, without the bright
  stars (SkyScape draws those). Runs in the background with progress and Cancel. Needs Blender's Allow Online Access; the press of the button is the consent.
- The original is kept in the extension's own user folder, so a changed setting needs no new download. **Remove Download** deletes it.
- What a sky uses, and what is packed into the .blend, is a converted copy: EXR, half float, DWAA. Settings: **Compression** (Light 37 MB, Balanced 18 MB,
  Strong 12 MB at 8K; default Balanced) and **Size** (8K, 4K, 2K; default 8K). Compression makes the file smaller; Size also saves GPU memory.
- With the original there, every sky uses it (new, opened or existing). Without it, a file that has a copy packed keeps it, otherwise the bundled map shows.
- Added by the owner 2026-12-23: the bundled map is a 2K, strongly compressed copy of the same original (quality 15, 341 KB) instead of the
  1024x512 print version, whose blurred bright stars showed as rings around the drawn ones.
- Added after the owner's look: every copy is smoothed along right ascension by 1/cos(declination), or its grain makes rays at the poles; stars
  are drawn by the shader as round dots (see `[equirect-pole]` in `04_LessonsLearned.md`).

## Approaches
| | |
|---|---|
| **EXR DWAA through Blender's image saver (chosen)** | 2 s to write, full range, works in 5.0 to 5.3; blocks the interface about 3 s once |
| WebP / JPEG | 8 bit: bands in a map whose median is 0.3% grey; WebP at quality 95 took 61 s |
| OpenImageIO in a thread | no pause, but it wrote no file in Blender 5.0.1 |
| Spans that follow sunrise (as before) | the times above would not be plain values, which is what the owner asked to end |

## Not doing
Multi-day timelapses, other star maps, a 16K map.
