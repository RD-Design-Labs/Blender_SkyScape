# SkyScape: UI cleanup, clock dial and frame-true time (design)

Status: DRAFT for approval. Date: 2026-12-23. Amends sections 5.3, 5.7 and 5.9 of `2026-12-11-skyscape-design.md`.

## Intent

The sidebar should show what the sky is doing right now, without duplicates, and make the time mode obvious. The viewport
should never jump to a time other than the one the current frame stands for.

**Goals:** one correct moment everywhere; visible randomized values; a calendar and an analog clock; a shorter Place panel.
**Non-goals:** new sky features, a map or timeline widget, changes to the astronomy or the look of the sky.
**Anti-goals:** losing keyframable date and time; an overlay that gets stuck on screen; a dial that is the only way to set a time.

## Causes found in the code

- **Mid-day jump:** `driver.update_sky_time` falls back to `moment_utc(settings)`, the manual time. Only the frame handler
  passes the timelapse time, so every property callback, `refresh_sky`, `build_sky` (Update Sky, file load) and the
  Sun & Light and Moon & Night readouts use the manual time while the timelapse is on.
- **Timelapse settings** (span, hours, pacing, frame range) have no update callback, so they show only after a frame change.
- **Condition:** Randomize never draws a condition. With the lock on, `build_sky_state` uses the previous condition, so
  dragging the slider does nothing.
- **Lock icons** are hard-coded to `LOCKED`.

## Design

### 1. One current moment
One function in `driver.py` gives the moment and cloud clock for a scene: the timelapse mapping at the current frame when the
timelapse is on and its span exists, otherwise the manual time. The frame handler, callbacks, rebuilds, file load, undo refill and
panel readouts all use it. The timelapse settings get update callbacks.

### 2. Randomize, locks and visible values
- Randomize draws a new Sky Condition unless **Condition** is locked, and the slider and its label follow.
- A locked **Layers** also holds the condition, or the slider would disagree with the clouds on screen.
- The Condition and Layers locks act only on Randomize: the slider and seed always work by hand.
- The Wind and Haze locks also hold while the slider or seed is changed by hand, so a locked value never moves.
- Wind speed, wind direction, visibility and haze fields show the sky's values while their override is off (greyed). Wind
  shows the lowest cloud layer; the per-layer list stays. A field with its override on is never overwritten.
- Lock buttons show `LOCKED` or `UNLOCKED`.

### 3. Place
The readout box shows the place name only, plus the warning for an unknown time zone. Latitude, longitude, elevation and time
zone move to a **Manual** sub-panel, collapsed by default.

### 4. Time
```
[ Clock | Solar ]
[ Dec 23, 2026        ]   opens the calendar
[ 12:00 PM        ][v]    Clock mode: opens the dial; v holds the exact hour, minute and AM/PM fields
[ Solar time    12.00 ]   Solar mode: this slider replaces the clock row
```
- **Calendar:** a popup with previous/next month and year, a weekday grid with the chosen day highlighted, Today, and the exact year,
  month and day fields. The first build step checks that it stays open between clicks; if Blender closes it, the calendar is
  drawn with the dial's overlay code instead.
- The existing year, month, day, hour, minute and AM/PM properties remain the stored values, so keyframes and saved files keep working.
- **Timelapse on:** the time controls are greyed out and a line shows the current frame's date and time. The date stays editable
  because it sets the timelapse day. If the span does not occur, the manual time is in use, so its controls stay active with a warning.

### 5. Clock dial
A dial drawn over the 3D Viewport beside the sidebar, using Blender's `gpu` and `blf` modules and a modal operator.
- Hour and minute hands, 12 numerals, minute ticks, a digital readout, and AM/PM buttons. Colours and size follow the user's theme and UI scale.
- Drag either hand and the sky follows live. The minute hand carries the hour; crossing 12 flips AM/PM. The date never changes.
  Steps are 1 minute, or 5 with Ctrl.
- Enter, the close button or a click outside keeps the time. Esc or right-click restores the original. One use is one undo step.
- Orbit, pan and zoom still work while it is open.
- It removes itself when its viewport closes, a file loads or the add-on is disabled. It adds no datablocks.
- Angle and hit-test maths live in a pure-Python module; drawing and the operator live in a separate one.

## Approaches

| Clock | Trade-off |
|---|---|
| Clock face made of Blender buttons | Native and cheap, but no hands |
| **Drawn dial over the viewport (owner's pick)** | More impressive, live dragging; more custom code to maintain |

For the time bug, passing the timelapse time at each call site was rejected: any caller missed later brings the jump back.

## Verification

- A failing test first for each bug, then the full suite in Blender 5.1 and 5.0.
- Unit tests for the dial maths, including crossing 12 and both ends of the day.
- Dial and calendar exercised in a separate GUI Blender with simulated input, in light and dark themes and at two UI scales, with
  screenshots read by eye. The owner's open Blender session is not used without asking.
- A dark timelapse frame rendered before and after a settings change, to confirm it stays dark.

## Left to the builder

Module names, dial proportions, exact placement, and the wording of tooltips and warnings.
