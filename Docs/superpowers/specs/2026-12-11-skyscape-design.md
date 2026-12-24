# SkyScape: Design (v1)

Status: DRAFT for approval. Date: 2026-12-11. Author: RDdesignlabs (with Claude).

## 1. Intent and why

A free Blender add-on (Blender 5.x+) that produces realistic **Earth** skyscapes with almost no setup. The user picks a place, a date and a time, and gets physically plausible sun, sky, clouds, moon, stars and lighting, all driven by that one input and animated over time without hand keyframing.

Primary use: showcase renders and timelapses (sunrise to sunset, dusk to dawn) of tree scans and procedural trees for YouTube and Fab listings. The user frames shots in the realtime EEVEE viewport, then renders at higher quality (or bakes HDRIs as a secondary use).

Guiding test: **"Ultra Dynamic Sky look, Blender-simple."** Unreal's UDS and celestial vault are the quality bar; their complexity is the anti-model.

Why not the existing Sun Position add-on: it only places the sun. It does not tint sunlight, set its intensity or softness, or make clouds, so every one of those is keyframed by hand. SkyScape may reuse ideas or code from it (GPL).

## 2. Goals

1. Place: search a city (bundled offline DB), or look up online, or pick on a map (opens in the browser, result pasted back). Latitude, longitude, elevation and timezone (with DST) all auto-fill. Real-world units (meters, degrees, km, m/s, W/m², lux, K).
2. Time: AM/PM clock time, solar time, or photographic/astronomical event presets (see 5.3). Date and time are keyframable.
3. Timelapse mode: start and end time mapped onto the frame range, with pacing options (see 5.4).
4. Sun lighting derived automatically: direction, color temperature/tint, strength (W/m²), and shadow softness from the sun's elevation, atmosphere path, and cloud cover. No manual keyframing needed. Each value has an override.
5. Procedural clouds in real layers and forms (see 5.5) that evolve and drift with wind, tied to simulated time so timelapses look natural.
6. Moving cloud shadows on the scene (not just a sky backdrop).
7. Moon (correct position, phase, brightness) and night sky (real stars, bright planets, Milky Way) (see 5.6).
8. One **Sky Condition** slider, clear to overcast, drives everything sensible. Advanced controls are collapsed.
9. **Random seed** plus **Randomize**, varying weather-like parameters within realistic limits, with per-parameter **locks**.
10. Works in EEVEE (primary) and Cycles from the same settings, with Draft / Standard / High quality tiers.
11. Output physically plausible light levels so the user's separate metering/auto-exposure add-on can handle exposure. SkyScape does not do exposure.

## 3. Non-goals (v1)

- Alien or non-Earth atmospheres.
- Weather (rain, snow, fog banks, lightning). Leave clean hooks (a Weather section and cloud-layer inputs); no implementation.
- Eclipses.
- Towering cumulus, cumulonimbus anvils, mammatus, lenticular clouds.
- Real volumetric clouds / fly-through. The user has their own volume cloud library for that. Real parallax is out of scope.
- Exposure/metering (separate add-on).
- Blender versions before 5.0.

## 4. Anti-goals (failure even if it "works")

In priority order, from the user:
1. **Breaking scenes.** The add-on must only touch datablocks it created and tagged, never alter the user's objects, lights, or existing worlds, and remove cleanly.
2. **Fake-looking results.** Validate against references, not just by eye.
3. **Fiddly.** Three clicks and one slider must give a believable sky.

## 5. Design decisions

### 5.1 Approach (chosen: A, shader-driven sky)
- **A (chosen):** World shader draws atmosphere and all cloud layers procedurally (layered, domain-warped, time-evolving noise fields). Lit-cloud form comes from sampling the density field toward the sun (cheap self-shadow, silver edges, dark undersides), not volumes. Sun light driven from Python. A hidden plane at cloud altitude uses the same density fields to cast moving shadows. Same code path for EEVEE and Cycles.
  - *Note 2026-12-13 (own-sky-table plan, `Docs/superpowers/plans/2026-12-12-own-sky-table.md`; pending the owner's review):*
    the atmosphere is no longer a live Nishita node. It is read from a precomputed **sky table** (one float image, 8x8 tiles
    of ln-radiance per sun elevation) built by a numpy port of Blender's Nishita model (`skyscape/sky/skymodel.py`,
    `skytable.py`; single scattering on Draft, multiple scattering on Standard and High), once per atmosphere. **Time flows
    through attributes:** every per-frame value (sun direction, night, moon, planets, star rotation, cloud clock, colours) is a
    raw custom property `scene["skyscape_rt_*"]` read by View Layer Attribute nodes (`runtime.py`), so moving through time
    never edits the world or the shadow material. The viewport light probe is refreshed on a throttle (`probe_refresh.py`);
    renders tag the scene each frame (`handlers.py`) and are exact. Still approach A: same shader-driven sky, same code path
    for EEVEE and Cycles.
- **B (rejected):** Geometry Nodes instanced clouds/volumes. Real depth, but too heavy for the realtime goal and the integrated-GPU laptop, and more breakage risk.
- **C (rejected):** Baked cloud flipbooks. Fast, but cannot respond to seed, wind, time of day or sky condition, which defeats timelapse.

### 5.2 Scene ownership and integration
- Default: a separate **Sky scene**, attached to the user's scene via Background Set. It holds the Sun, the cloud-shadow plane, the compass, and anything else the add-on makes. One World datablock is linked to the user's scene (Blender takes the World from the active scene), and unlinked on removal.
- Option: "add to current scene instead."
- Everything the add-on makes is named with a `SkyScape` prefix and tagged with a custom property. **Remove Sky** deletes exactly those datablocks and restores the previous world link.
- Existing HDRI worlds are untouched until the user presses **Create Sky**.
- **North direction** control with a viewport compass arrow (scan scenes rarely have north on +Y).
- **Spike result (2026-12-11, plan Task 1):** lights and shadow-casting objects in a Background Set light and shadow the active scene correctly in final EEVEE and Cycles renders, including partial shadows from a transparent, camera-invisible plane. The Sky scene stays the default. Still to confirm in the live EEVEE viewport (plan Task 18). Details: `Docs/04_LessonsLearned.md` `[background-set]`.

### 5.3 Time and events
- Time modes: clock (AM/PM), solar time. Hours and minutes entry; AM/PM.
  - *Amended 2026-12-23 (`2026-12-23-ui-cleanup-design.md`):* the date is a calendar popup, clock time a dial over the viewport, solar time a slider.
  - *Amended 2026-12-23 (`2026-12-23-time-panel-and-milky-way-design.md`):* solar time removed; a timelapse runs from a Start Time to an End Time.
- Daily events, computed per place and date: astronomical, nautical and civil dawn; sunrise; golden hour (morning, evening); blue hour (morning, evening); solar noon; sunset; civil, nautical and astronomical dusk; solar midnight; moonrise, moonset, moon transit.
- Yearly events: summer and winter solstice, spring and autumn equinox, next full moon, new moon, supermoon.
- **Milky Way finder:** best Milky Way core viewing time for the place and date.
- Readout: day length, sunrise/sunset, polar day/night. Events that do not occur (high latitudes) must say so, never fail silently.
- Eclipses: not in v1.
- Defaults to define in implementation (documented in UI tooltips): golden hour = sun elevation roughly -4 to +6 degrees; blue hour roughly -4 to -8 degrees.

### 5.4 Timelapse mode
- Inputs: Start, End (event presets such as "sunrise to sunset", "dusk to dawn"), mapped to the scene frame range. Cloud motion uses the same simulated clock, so wind in m/s moves clouds the correct distance across the simulated day.
- Manual time remains a keyframable property.
- **Pacing options:** Linear time; **Linear shadow angle (default)**; Dwell at highlights (slows near sunrise, noon and sunset so the in-between stretches pass faster). The builder must handle near-overhead noon at low latitudes, where shadow direction swings fast.

### 5.5 Sky and clouds
- **Sky Condition** slider, mapped to coverage names (clear, few, scattered, broken, overcast), automatically selects layers and forms:
  - Clear/few: thin high cirrus, small fair-weather cumulus.
  - Scattered/broken: cumulus and stratocumulus (low), altocumulus or cirrocumulus (high).
  - Overcast: stratus or altostratus deck that softens the sun and flattens shadows.
- Forms in v1: cirrus, cirrostratus, cirrocumulus, altocumulus, altostratus, stratocumulus, stratus, cumulus (fair weather).
- Advanced: per-layer (low/mid/high) altitude (m), coverage, type, wind speed (m/s) and direction.
- Atmosphere (advanced): visibility (km), haze, air density, dust/aerosol, ozone, ground albedo, elevation effects. Defaults derived from place and condition.
- Sun & Light (advanced): shows computed irradiance (W/m²), lux, color temperature, softness; each overridable.

### 5.6 Moon and night
- Moon: correct position, phase, brightness; tinted and scaled moonlight; fades behind clouds.
- Stars: bundled catalog of real stars (about 9,000, to roughly naked-eye limit) in true positions for date and place; Milky Way texture; bright planets (Venus, Jupiter, Mars, Saturn) computed for the date; whole sky rotates correctly over a night timelapse.
- Size: a few megabytes is acceptable. **If the add-on approaches tens of MB or more, stop and ask.** Never hundreds.
- Astronomy: **pure Python**, standard published algorithms (Meeus), no heavy dependencies. Validate sun/moon times against NOAA tables.

### 5.7 Seed and randomization
- Astronomy is never randomized. The seed varies only weather-like parameters within realistic ranges: cloud pattern, layer mix, wind direction and speed, haze/visibility, cirrus streak direction, cloud base height.
- **Locks** per parameter group (for example lock Sky Condition and Wind, shuffle only shapes).
  - *Amended 2026-12-23:* Randomize draws the Sky Condition too. Condition and Layers locks hold only against Randomize; Wind and Haze locks always hold.

### 5.8 Location data
- **Hybrid:** bundled offline city database (a few thousand cities: lat, long, elevation, timezone) for instant search; optional "look up online" for anything else; "pick on map" opens a map in the browser and pastes the result back.
- Likely sources: GeoNames (attribution required, CC-BY). Credit all data sources in the add-on and README.
- Extensions platform: declare **network permission** with a clear reason.
- Timezone/DST: Blender's bundled Python may lack timezone data on Windows. Bundle needed tz data (or precomputed rules) so DST is correct offline.

### 5.9 UI (3D Viewport sidebar, "SkyScape" tab)
```
SKYSCAPE
[ Create Sky ]
▾ Place    Search city… [Map…]  readout: name, lat/long, elevation, timezone
▾ Time     Date, Time (AM/PM), Clock/Solar, Event presets, ▸ Timelapse
▾ Sky      Sky Condition slider, Seed, Randomize, locks
▸ Advanced (collapsed by default)
     ▸ Clouds   ▸ Atmosphere   ▸ Sun & Light   ▸ Moon & Night   ▸ North & Scene
```
Main panel shows only Place, Time and Sky. All advanced controls sit under one collapsed **Advanced** group.
*Amended 2026-12-23:* the Place readout is the name only; latitude, longitude, elevation and time zone sit in a collapsed **Manual** sub-panel.

### 5.10 Performance, versions, packaging
- Blender 5.x and later only.
- Realtime target: smooth EEVEE viewport at 30+ fps at 1080p on an RTX 2070-class GPU at **Standard**. On integrated GPUs (Ryzen 7000 Radeon) **Draft** is realtime; users frame in Draft, then render at High. **High** is used for Cycles and HDRI bakes.
- Distribution: free, public GitHub repo under the RDdesignlabs account, GPL; optionally the Blender Extensions platform (GPL-compatible, manifest, declared permissions, size limits).

## 6. Validation (against "fake-looking")
- Astronomy: sunrise/sunset, twilight, moon phase/rise/set vs NOAA and reference ephemerides; star positions vs a known planetarium for a few place/date samples.
- Lighting: irradiance, color temperature vs elevation checked against published values.
- Look: side-by-side with real reference photos for each condition and for golden/blue hour; cloud forms checked against a cloud-atlas reference.
- Safety: create, change, remove sky on a copy of a real scene; confirm no user datablocks change.

## 7. Left to the builder
Node-graph structure and cloud noise design; exact color/irradiance model; DST data packaging; quality-tier parameters; shadow-plane method details; map-pick round-trip mechanism; file/module layout; the Background Set spike result and any fallback.

## 8. Open points and calls made by the author
Calls I made (change any): Sky scene by default; Linear shadow angle default pacing; Milky Way core finder in v1; golden/blue hour elevation definitions above; Draft/Standard/High naming; pure-Python Meeus astronomy; GeoNames for cities.
