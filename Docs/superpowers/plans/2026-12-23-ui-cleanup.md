# UI Cleanup and Clock Dial Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The sky always shows the current frame's time, the sidebar shows the sky's real values, and date and time get a calendar and a drawn clock dial.

**Architecture:** `driver.current_moment` becomes the only source of "now"; `update_sky_time` uses it by default, so no caller can forget the timelapse. `properties` mirrors the generated state into the UI fields. The dial splits into pure geometry (`clockface.py`) and a modal `gpu` overlay (`clock_dial.py`).

**Tech Stack:** Blender 5.0+ Python API (`bpy`, `gpu`, `blf`), pytest under Blender.

**Spec:** `Docs/superpowers/specs/2026-12-23-ui-cleanup-design.md`

**Execution:** inline in the owner's session; the owner approved building on 2026-12-23.

## Global Constraints

- Blender 5.0 minimum; the suite must pass in 5.1 and 5.0. `python -m ruff check .` clean, no new ignores.
- The year, month, day, hour12, minute and meridiem properties stay the stored values and stay keyframable.
- The dial adds no datablocks. Units in names; pure modules import no `bpy`.
- Never use the owner's open Blender; GUI checks run in a separate factory-startup process.
- Each new test is seen to fail before its fix.

## Review Focus

- Timelapse on but its span does not occur (polar day): manual time is used and its controls stay active (Task 1, 4).
- Turning an override off again: the field returns to the sky's value (Task 2).
- Stepping from 31 January to February, and past the 1900/2200 limits: clamped, no error (Task 4).
- Dragging a hand across midnight: time wraps, date unchanged (Task 5).
- File load or add-on disable while the dial is open: overlay gone, no draw errors (Task 6).

---

### Task 0: Calendar popup check
- [x] Throwaway script in the scratchpad: a popover panel with an operator button, in a separate GUI Blender with simulated clicks. Does the popover survive two clicks? If not, Task 4's calendar uses the overlay of Task 6. Record the answer in `Docs/04_LessonsLearned.md`.

### Task 1: One current moment
**Files:** `skyscape/sky/driver.py`, `skyscape/handlers.py`, `skyscape/properties.py`, `skyscape/panels.py`; tests `test_driver.py`, `test_handlers.py`

**Produces:** `driver.Moment(utc: datetime, simulated_seconds: float, timelapse: bool)`; `driver.current_moment(settings) -> Moment`; `driver.active_timelapse(settings) -> TimelapseSpec | None` (cached; None when off or not occurring); `driver.clear_timelapse_cache()`.

- [x] Failing tests, each with a timelapse at a night frame: changing `north_offset_deg`, `condition`, `quality`, running Update Sky, and save/reload keep the sun direction; changing `tl_start_hour`, `tl_preset`, `tl_pacing` or `tl_frame_end` moves the sky without a frame change; a polar span falls back to the manual time.
- [x] Move the spec cache from `handlers.py` to the driver. `update_sky_time`, `refresh_sky`, `build_sky` and `refill_blank_table` use `current_moment`; the frame handler passes no time. Timelapse properties get `update=refresh_time`. Sun & Light and Moon & Night readouts use `current_moment`.
- [x] Tests pass; commit `fix: every sky update uses the current frame's time`.

### Task 2: Locks and visible values
**Files:** `driver.py`, `properties.py`, `operators.py`, `handlers.py`, `panels.py`; tests `test_driver.py`, `test_operators.py`, `test_properties.py`

**Produces:** `driver.regenerate_state(settings, randomizing: bool = False)`; `properties.show_state_values(settings) -> None`.

- [x] Failing tests: Randomize changes `condition` when unlocked and not when Condition or Layers is locked; the slider changes the stored state with Condition and Layers locked; wind and haze locks hold through a slider change; fields equal the lowest layer's wind and the state's visibility and haze after Randomize; an active override is untouched; turning it off restores the sky's value.
- [x] `regenerate_state` always builds from `settings.condition`; the layers lock applies only when `randomizing`. `refresh_structure`, Create Sky and file load call `show_state_values` (writes under `quiet()`). Randomize draws `round(random.random(), 2)`.
- [x] Tests pass; commit `fix: randomize drives the condition and the panel shows the sky's values`.

### Task 3: Place and lock icons
**Files:** `panels.py`, `driver.py`; tests `test_panels.py`, `test_driver.py`
- [x] Failing tests: `place_readout` returns only the name, plus the warning for an unknown zone; `SKYSCAPE_PT_manual` is a closed child of Place holding the four fields; each lock's icon is `LOCKED` when on and `UNLOCKED` when off.
- [x] Implement; commit `feat: shorter Place panel and true lock icons`.

### Task 4: Calendar, time row and timelapse readout
**Files:** `panels.py`, `operators.py`, `properties.py`, `driver.py`; tests `test_panels.py`, `test_operators.py`, `test_driver.py`

**Produces:** `driver.shift_month(day: date, months: int) -> date` (day clamped, years 1900 to 2200); operators `skyscape.set_date(year, month, day)`, `skyscape.shift_month(months)`, `skyscape.set_today()`; property `solar_hours` (get/set over the stored fields, 0 to 24); popover panels `SKYSCAPE_PT_calendar` and `SKYSCAPE_PT_exact_time` (`INSTANCED`).

- [x] Failing tests: 31 January + 1 month is 28 February; the limits clamp; `set_date` moves the sun once; `solar_hours = 13.5` gives 1:30 PM; the clock row is drawn only in Clock mode and the slider only in Solar; the time row is disabled only while a timelapse is active; the date row stays enabled; the frame's date and time are shown.
- [x] Implement. Month arrows move the chosen date itself, so grid, fields and sky always agree. Commit `feat: calendar popup and mode-specific time controls`.

### Task 5: Dial geometry
**Files:** create `skyscape/clockface.py`, `tests/test_clockface.py`

**Produces:** `hand_angles_deg(minutes: float) -> tuple[float, float]` (hour, minute; clockwise from 12); `drag_minutes(minutes: float, hand: str, from_deg: float, to_deg: float) -> float` (0 to 1440, wraps); `snap(minutes: float, step: int) -> int`; `DialLayout.fit(width, height, right_inset, y, scale)`; `DialLayout.hit(x, y, minutes) -> "hour" | "minute" | "am" | "pm" | "close" | "face" | "outside"`.

- [x] Failing tests: 3:30 PM gives (105, 180); a minute hand dragged 350 to 10 degrees adds 3 1/3 minutes; 11:59 AM + 1 minute is noon; 11:59 PM + 1 minute is 0; the dial fits inside a small viewport; each hit region.
- [x] Implement; commit `feat: clock dial geometry`.

### Task 6: Dial overlay
**Files:** create `skyscape/clock_dial.py`, `tests/test_clock_dial.py`, `scripts/check_clock_dial_gui.py`; modify `__init__.py`, `panels.py`

**Produces:** operator `skyscape.clock_dial`; `clock_dial.close_dial() -> None` (idempotent).

- [x] Failing tests with stand-in events: a drag writes the time and updates the sky; Esc restores; Enter keeps; AM/PM click; navigation events pass through; `close_dial`, unregister and load leave no draw handler.
- [x] Implement per spec section 5, re-reading settings from the context on every event (undo makes references stale).
- [x] GUI script drives the dial with simulated input; screenshots in light and dark themes at UI scale 1.0 and 1.5; read them. Confirm one undo step.
- [x] Commit `feat: clock dial over the viewport`.

### Task 7: Sign-off
- [x] Break the fixes of Tasks 1, 2 and 6 one at a time and confirm their tests go red.
- [x] Full suite in 5.1 and 5.0; ruff clean.
- [x] Render a dark timelapse frame before and after a settings change; read both.
- [x] Amend v1 spec sections 5.3, 5.7 and 5.9; update `00_Index.md`, `04_LessonsLearned.md`, `CHANGELOG.md`, README if it describes the panel. Commit `docs: UI cleanup`.
- [ ] Fresh review of the branch diff, then show the owner before merging to `main`.
