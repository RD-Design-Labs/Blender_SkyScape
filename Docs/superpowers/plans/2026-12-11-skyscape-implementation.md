# SkyScape v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A free Blender 5.x Extension that turns a place, date and time into a realistic Earth sky (sun, clouds, moon, stars) with matching sun light, animated for timelapses.

**Architecture:** Pure-Python astronomy, geo and sky-model packages (no `bpy`, fast to test) feed a thin Blender layer. The Blender layer builds one World shader (atmosphere, procedural cloud layers, night sky), drives one Sun light and one hidden cloud-shadow plane, and owns them inside a tagged Sky scene attached as the user's Background Set. Everything is driven by one simulated clock.

**Tech Stack:** Blender 5.0+ Extension (Python 3.11/3.13), `zoneinfo`, `tomllib`, stdlib only at runtime (numpy only where Blender already bundles it), pytest + ruff for dev, skyfield as a dev-only reference generator.

**Spec:** `Docs/superpowers/specs/2026-12-11-skyscape-design.md` (approved 2026-12-11). Read it first; section numbers below (S5.3 etc.) refer to it.

## Global Constraints

- Blender 5.0+ only (`blender_version_min = "5.0.0"`); syntax must run on Python 3.11 and 3.13. Extension format, no `bl_info`.
- License GPL-3.0-or-later. Every bundled dataset is credited in `README.md`.
- Real-world units in models and UI: metres, kilometres, m/s, degrees, W/m², lux, kelvin. Radians only at the Blender API boundary; name variables with their unit (`elevation_deg`).
- Astronomy lives in `skyscape/astro/`, pure Python, no `bpy` import, no dependencies. It is never randomized.
- Every datablock the add-on creates carries custom property `skyscape_owned = True` and the name prefix `SkyScape`. Create, change and remove act only on those (spec anti-goal 1).
- Fully usable offline. Declare the manifest `network` permission only once code uses it (Task 10), with a one-line reason.
- Bundled data: a few MB total. If it approaches tens of MB, stop and ask the owner. Never hundreds.
- Golden hour = sun elevation -4° to +6°; blue hour = -8° to -4° (S5.3). Stars: about 9,000 real stars; planets: Venus, Mars, Jupiter, Saturn; Milky Way texture; moon with phase and brightness.
- Same settings drive EEVEE and Cycles. Quality tiers Draft / Standard / High. Standard targets 30+ fps at 1080p in EEVEE on an RTX 2070-class GPU; Draft must be realtime on a Ryzen 7000 integrated Radeon.
- Out of v1: eclipses, cumulonimbus, towering cumulus, mammatus, lenticular, real volumetrics, weather (leave hooks only), exposure/metering.
- UI: main panel shows only Place, Time, Sky. Everything else sits in one **Advanced** panel, collapsed by default (S5.9).
- Test and lint gates: `.\run_tests_local.ps1` (sign-off, Blender 5.1) and `python -m ruff check .` clean. `ruff format` is not applied.
- Reference test data comes from independent sources (skyfield dev run, NOAA, JPL Horizons), stored in `tests/data/` with source and date. Never derive expected values from the code under test.
- Commits: conventional prefixes, small, on a `feature/<desc>` branch, merged to `main` locally. No PRs.

## Review Focus

The spec implies these inputs but is silent on them. Each has a pinning test in the named task.

1. **Polar day and night:** at 78°N on the solstices sunrise or sunset does not exist; every event function must return `None` plus a status, and the UI must say "polar day/night", never raise (Tasks 4, 6, 18).
2. **DST gaps and overlaps, half-hour zones, date-line zones:** a local time that does not exist (spring-forward) or happens twice must resolve predictably (Task 5).
3. **Sun near zenith at low latitudes:** shadow-angle pacing must not divide by zero or jump when the sun passes almost overhead (Task 13).
4. **Remove Sky and file round-trips:** Remove twice, remove after the user deleted a piece, save/reload, undo, and a scene with the user's own sun and world must all leave user datablocks byte-for-byte untouched (Tasks 14, 19).
5. **Offline and non-ASCII search:** city search with no network and queries like `Sao Paulo` for `São Paulo`, `Zurich` for `Zürich`, an empty string, and a no-match string must behave sensibly; online failures must degrade to a message, never an exception (Tasks 9, 10).

## File Map

```
skyscape/
  __init__.py  blender_manifest.toml
  constants.py            OWNED_PROP, NAME_PREFIX, event/pacing/quality names
  astro/  timeutil.py coords.py sun.py solartime.py events.py moon.py planets.py stars.py milkyway.py
  geo/    tz.py cities.py online.py coords_text.py
  sky/    lighting.py cloudmodel.py          (pure Python models)
          scene_setup.py world_nodes.py cloud_nodes.py night_nodes.py sun_light.py shadow_plane.py   (bpy)
  timeline.py             (pure Python) frame <-> simulated UTC, pacing
  properties.py operators.py panels.py handlers.py            (bpy)
  data/   cities.csv.gz  stars.bin  milkyway.jpg  zoneinfo/
scripts/  build_city_db.py build_star_catalog.py make_astro_reference.py spike_background_set.py
tests/    one test_<module>.py per module, tests/data/ reference JSON
```

---

### Task 0: Repository scaffold (DONE 2026-12-11)

Created with the plan: `pyproject.toml` (ruff config identical to TreeGen, pytest markers), `.gitignore`, `LICENSE` (GPL-3.0-or-later), `skyscape/` package with manifest (validated by `blender --command extension validate`), `tests/conftest.py` (full run under Blender, fast loop under plain Python with an INCOMPLETE banner), `run_tests.py`, `run_tests_local.ps1`, `CLAUDE.md`, `README.md`, `Docs/`. Gates verified green; manifest checks negative-controlled.

- [x] Scaffold, gates verified, committed on `main`

---

### Task 1: Spike: do Background Set lights and shadows work? (throwaway)

Decides S5.2's default. Throwaway, labelled as such; keep only the recorded result.

**Files:**
- Create: `scripts/spike_background_set.py` (run under Blender, writes to `scratch/`)
- Modify: `Docs/04_LessonsLearned.md`, `Docs/superpowers/specs/2026-12-11-skyscape-design.md` § 5.2 (record the outcome)

**Interfaces:** Produces the decision `DEFAULT_SCENE_MODE: "sky_scene" | "current_scene"` consumed by Task 14.

- [x] **Step 1:** In a new scene `A` (never the user's), add a ground plane and a cube. In scene `B`, add a Sun light and a plane at 50 m with a transparent (alpha-textured) material casting shadow. Set `A.background_set = B`. Give `A` its own world.
- [x] **Step 2:** Render `A` in EEVEE and Cycles at 64x64. Measure mean luminance of a ground patch inside the cube's expected shadow versus a lit patch.
- [x] **Step 3:** Pass criteria, for each engine: (a) the Sun in `B` lights objects in `A`; (b) the shadow patch luminance is below 0.5x the lit patch; (c) the transparent plane's shadow is partial, not all-or-nothing; (d) the world used is `A`'s.
- [x] **Step 4:** Record results (pass/fail per criterion per engine) in `Docs/04_LessonsLearned.md` tagged `[background-set]`. If any of a, b, d fails in either engine, the default becomes `"current_scene"` and S5.2 is amended to say so.
- [x] **Step 5:** Commit `docs: record background set spike result`. Do not commit `scratch/`.

---

### Task 2: Time and coordinate utilities

**Files:** Create `skyscape/astro/timeutil.py`, `skyscape/astro/coords.py`; Test `tests/test_timeutil.py`, `tests/test_coords.py`.

**Interfaces (produces):**
- `julian_day(dt: datetime) -> float` (aware `dt`, any zone; raises `ValueError` if naive)
- `delta_t_seconds(decimal_year: float) -> float` (TT-UT, Espenak-Meeus polynomial)
- `gmst_deg(jd_ut: float) -> float`, `local_sidereal_deg(jd_ut: float, lon_deg: float) -> float`
- `equatorial_to_horizontal(ra_deg, dec_deg, jd_ut, lat_deg, lon_deg) -> tuple[float, float]` returning `(azimuth_deg, elevation_deg)`, azimuth from north, clockwise
- `horizontal_to_direction(azimuth_deg, elevation_deg, north_offset_deg=0.0) -> tuple[float, float, float]`: Blender axes (+Y north when offset is 0, +X east, +Z up), unit vector

- [x] **Step 1: Tests.** `test_julian_day_j2000`: `julian_day(datetime(2000,1,1,12,tzinfo=UTC)) == 2451545.0`. `test_julian_day_rejects_naive`. `test_gmst_known`: GMST at J2000 is 280.46061837° (+/-1e-6, published constant). `test_delta_t_2026_is_about_69s` (+/-2 s). `test_horizontal_zenith`: object at dec = lat with hour angle 0 gives elevation 90° (+/-1e-6). `test_direction_axes`: az 0 el 0 -> (0,1,0); az 90 el 0 -> (1,0,0); el 90 -> (0,0,1); `north_offset_deg=90` rotates az 0 to (+/-1,0,0) per the rotation sign you choose, documented in the docstring.
- [x] **Step 2:** Run `python -m pytest tests/test_timeutil.py tests/test_coords.py -q`; expect FAIL (modules missing).
- [x] **Step 3:** Implement the five functions with the signatures above; Meeus ch. 7, 12 formulas.
- [x] **Step 4:** Rerun; expect PASS. Negative control: change the GMST constant by 0.01 and confirm `test_gmst_known` goes red, then revert.
- [x] **Step 5:** `python -m ruff check .`; commit `feat: time and coordinate utilities`.

---

### Task 3: Sun position

**Files:** Create `skyscape/astro/sun.py`, `scripts/make_astro_reference.py`, `tests/data/sun_reference.json`; Test `tests/test_sun.py`.

**Interfaces:** Consumes Task 2. Produces `SunPosition` dataclass `(azimuth_deg, elevation_deg, declination_deg, right_ascension_deg, distance_au)` and `sun_position(jd_ut: float, lat_deg: float, lon_deg: float, refraction: bool = True) -> SunPosition`.

- [x] **Step 1:** `make_astro_reference.py` (dev-only, needs `pip install skyfield`; not imported by the package) generates `tests/data/sun_reference.json`: for 6 places (Seattle, Quito, Sydney, Reykjavik, Longyearbyen, Auckland) x 8 UTC instants spread across a year, the geometric (no refraction) azimuth/elevation/declination from skyfield. File header records tool version and date.
- [x] **Step 2: Tests.** `test_matches_skyfield_within_0_02_deg` over every reference row for az, el, dec. `test_declination_at_solstice` is 23.44 +/-0.02 on 2026-06-21. `test_refraction_raises_horizon_sun`: with `refraction=True` elevation at geometric 0° is about +0.57° (+/-0.1).
- [x] **Step 3:** Run, expect FAIL. Implement `sun_position` (Meeus ch. 25 low-precision with nutation and aberration, apparent place) and generate the reference JSON.
- [x] **Step 4:** Run, expect PASS. Negative control: drop the aberration term and confirm the tolerance test goes red.
- [x] **Step 5:** Commit `feat: sun position validated against skyfield`.

---

### Task 4: Solar events, solar time, polar handling

**Files:** Create `skyscape/astro/solartime.py`, `skyscape/astro/events.py`, `tests/data/noaa_events.json`; Test `tests/test_solartime.py`, `tests/test_events.py`.

**Interfaces:** Consumes Tasks 2, 3. Produces:
- `equation_of_time_minutes(jd_ut) -> float`; `solar_to_utc(day: date, solar_hour: float, lon_deg: float) -> datetime`; `utc_to_solar_hour(dt: datetime, lon_deg: float) -> float`
- `DayStatus = Literal["normal", "polar_day", "polar_night"]`
- `SolarEvents` dataclass, every field `datetime | None` (aware, in the requested `tz`): `astro_dawn, nautical_dawn, civil_dawn, blue_hour_morning_start (-8), golden_hour_morning_start (-4), sunrise, golden_hour_morning_end (+6), solar_noon, golden_hour_evening_start (+6), sunset, golden_hour_evening_end (-4), blue_hour_evening_end (-8), civil_dusk, nautical_dusk, astro_dusk, solar_midnight`, plus `status: DayStatus` and `day_length_hours: float | None`
- `solar_events(day: date, lat_deg: float, lon_deg: float, tz: tzinfo) -> SolarEvents`

- [x] **Step 1:** Record NOAA Solar Calculator results by hand for the six places on 4 dates (both solstices, one equinox, one DST-edge date) into `tests/data/noaa_events.json` with source URL and retrieval date. Do not compute them with this code.
- [x] **Step 2: Tests.** `test_sunrise_sunset_match_noaa_within_1_minute` over the JSON. `test_golden_hour_elevations`: sun elevation at each golden/blue boundary equals -8/-4/+6 within 0.05° (use `sun_position`, no refraction). `test_polar_day_longyearbyen_june`: `status == "polar_day"`, `sunrise is None`, `sunset is None`, `day_length_hours is None`. `test_polar_night_longyearbyen_december`. `test_civil_twilight_may_not_exist_in_summer_reykjavik`: `astro_dawn is None` while `sunrise` is not. `test_equation_of_time_range` within -15 to +17 minutes for every day of 2026. `test_solar_time_round_trip` to 1 second.
- [x] **Step 3:** Run, expect FAIL. Implement by root-finding the elevation crossing (bisection on `sun_position`, no refraction for twilight levels, refraction-corrected -0.833° for sunrise/sunset).
- [x] **Step 4:** Run, expect PASS. Negative control: set the sunrise threshold to 0° and confirm the NOAA test goes red.
- [x] **Step 5:** Commit `feat: solar events, solar time and polar-day handling`.

---

### Task 5: Time zones and daylight saving

**Files:** Create `skyscape/geo/tz.py`, `skyscape/data/zoneinfo/` (compiled IANA files from the dev-only `tzdata` pip package, copied by `scripts/build_city_db.py` or a short helper), Test `tests/test_tz.py`.

**Interfaces (produces):**
- `get_tz(name: str) -> tzinfo` (works with no system tzdata, e.g. Windows; falls back to the bundled folder via `zoneinfo.reset_tzpath`, raises `KeyError` with a clear message for unknown names)
- `local_to_utc(local_naive: datetime, tz: tzinfo) -> datetime`: nonexistent local times (spring-forward gap) move forward by the gap; ambiguous times (fall-back overlap) resolve to the first occurrence
- `offset_label(dt: datetime) -> str`, e.g. `"UTC-8 (PST)"`, `"UTC+5:30 (IST)"`

- [x] **Step 1: Tests.** `test_gap_resolves_forward`: `America/Los_Angeles` 2026-03-08 02:30 local -> UTC 10:30 (i.e. 03:30 PDT). `test_overlap_picks_first`: 2026-11-01 01:30 -> 08:30 UTC (PDT). `test_half_hour_zone`: `Asia/Kolkata` is +5:30 and `offset_label` prints `UTC+5:30`. `test_date_line_neighbours`: `Pacific/Auckland` and `Pacific/Kiritimati` (+14) convert correctly across the date. `test_unknown_zone_message`. `test_works_without_system_tzdata`: with `zoneinfo.TZPATH` forced empty, `get_tz("Europe/London")` still succeeds.
- [x] **Step 2:** Run, expect FAIL. Implement; bundle the zone files (target under 1 MB; record size in `Docs/04_LessonsLearned.md`).
- [x] **Step 3:** Run, expect PASS; negative control: break the gap rule and confirm red.
- [x] **Step 4:** Commit `feat: bundled timezone data with predictable DST resolution`.

---

### Task 6: Moon

**Files:** Create `skyscape/astro/moon.py`; Test `tests/test_moon.py`; extend `scripts/make_astro_reference.py` to write `tests/data/moon_reference.json`.

**Interfaces:** Consumes Tasks 2-5. Produces:
- `MoonPosition(azimuth_deg, elevation_deg, illuminated_fraction, phase_angle_deg, age_days, distance_km, angular_diameter_deg, bright_limb_angle_deg)` and `moon_position(jd_ut, lat_deg, lon_deg) -> MoonPosition`
- `MoonEvents(moonrise, moonset, transit: datetime | None ...)` and `moon_events(day: date, lat_deg, lon_deg, tz: tzinfo) -> MoonEvents` (a day with no moonrise or no moonset returns `None` for it; this is normal, not an error)
- `next_phase(after: datetime, phase: Literal["new", "full"]) -> datetime`; `is_supermoon(full_moon: datetime) -> bool` (distance under 360,000 km at the full moon instant)
- `moon_illuminance_lux(position: MoonPosition) -> float` (roughly 0.25 lux at full moon high in the sky, scaling with phase and distance)

- [x] **Step 1: Tests.** Position within 0.1° of skyfield over the reference rows (Meeus ch. 47 truncated series meets this). `test_known_full_moons_2026`: `next_phase` matches skyfield's dated full moons within 2 minutes. `test_phase_fraction_extremes`: illuminated fraction is below 0.01 at new moon and above 0.99 at full moon. `test_event_may_not_exist_at_high_latitude`: a day with no moonrise at 78°N returns `None` for it. `test_illuminance_full_moon_range`: 0.1 to 0.3 lux at full moon, elevation above 45°. `test_supermoon_flag` on a known 2026 supermoon from the skyfield reference.
- [x] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: remove the dominant perturbation term and confirm the 0.1° test goes red.
- [x] **Step 3:** Commit `feat: moon position, phase, events and brightness`.

---

### Task 7: Planets and the celestial coordinate chain

**Files:** Create `skyscape/astro/planets.py`; Test `tests/test_planets.py`; extend the reference script and add `tests/data/planet_reference.json`.

**Interfaces:** Produces `PlanetPosition(name, ra_deg, dec_deg, azimuth_deg, elevation_deg, magnitude)` and `planet_positions(jd_ut: float, lat_deg: float, lon_deg: float) -> dict[str, PlanetPosition]` with keys `"venus", "mars", "jupiter", "saturn"` (Meeus ch. 31-33 heliocentric elements; geocentric conversion).

- [x] **Step 1: Tests.** RA/Dec within 0.1° of skyfield over the reference rows for all four planets; apparent magnitude within 0.5 of skyfield; elevation consistent with `equatorial_to_horizontal`.
- [x] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: swap Venus/Mars mean longitudes and confirm red.
- [x] **Step 3:** Commit `feat: bright planet positions`.

---

### Task 8: Star catalog, sky rotation, Milky Way finder

**Files:** Create `scripts/build_star_catalog.py`, `skyscape/data/stars.bin`, `skyscape/data/milkyway.jpg`, `skyscape/astro/stars.py`, `skyscape/astro/milkyway.py`; Test `tests/test_stars.py`, `tests/test_milkyway.py`.

**Interfaces:** Produces:
- `StarCatalog` with parallel sequences `ra_deg, dec_deg, magnitude, bv` and `load_catalog() -> StarCatalog` (reads `stars.bin`: packed floats, about 9,000 stars to magnitude about 6.5; source is a public-domain catalog such as Yale BSC; the build script records source and licence in `README.md` credits)
- `star_horizontal(catalog, jd_ut, lat_deg, lon_deg)` is not needed: the shader rotates a fixed celestial-sphere texture. Produce instead `sky_rotation_matrix(jd_ut: float, lat_deg: float, lon_deg: float, north_offset_deg: float = 0.0) -> tuple[tuple[float, ...], ...]` (3x3, celestial-to-Blender-world)
- `MilkyWayWindow(start: datetime, end: datetime, core_peak_elevation_deg: float)` and `milky_way_core_window(day: date, lat_deg: float, lon_deg: float, tz: tzinfo) -> MilkyWayWindow | None` (None when the core never gets above 10° elevation during astronomical night)

- [x] **Step 1: Tests.** `test_catalog_size_and_licence_note`: 8,000 to 10,000 stars, `stars.bin` under 400 KB. `test_sirius_present`: brightest star magnitude within 0.1 of -1.46 at RA about 101.29°, Dec about -16.72°. `test_rotation_matrix_is_orthonormal` (determinant 1 +/-1e-9). `test_polaris_stays_put_in_the_north`: Polaris elevation is within 1° of the latitude at 47.6°N for any hour. `test_milky_way_core_summer_seattle` has a window in July and `None` in December. `test_milky_way_window_only_in_astronomical_night`. `test_total_bundled_data_under_budget`: sum of `skyscape/data` under 10 MB (a failing check means stop and ask, per the constraint).
- [x] **Step 2:** Run, expect FAIL; implement the build script, loader, rotation matrix and finder; run, expect PASS; negative control: transpose the rotation matrix and confirm the Polaris test goes red.
- [x] **Step 3:** Commit `feat: star catalog, sky rotation and Milky Way finder`.

---

### Task 9: Offline city database and search

**Files:** Create `scripts/build_city_db.py`, `skyscape/data/cities.csv.gz`, `skyscape/geo/cities.py`; Test `tests/test_cities.py`.

**Interfaces:** Produces `City(name, admin1, country, lat_deg, lon_deg, elevation_m, tz_name, population)` and `CityDB.open(path: str | None = None) -> CityDB` with `search(query: str, limit: int = 8) -> list[City]` (accent-, case- and punctuation-insensitive prefix and word match, ranked by population) and `nearest(lat_deg, lon_deg) -> City`. Source: GeoNames (CC-BY 4.0), cities with population of at least 100,000 plus capitals (a few thousand; target under 1.5 MB gzipped), credited in `README.md`.

- [x] **Step 1: Tests.** `test_search_is_accent_insensitive`: `"sao paulo"` finds São Paulo; `"zurich"` finds Zürich. `test_search_ranks_by_population`: `"london"` returns London, GB first. `test_empty_and_no_match_return_empty_list`. `test_every_city_has_valid_fields`: lat in [-90, 90], lon in [-180, 180], `get_tz(tz_name)` succeeds, elevation in [-500, 6000]. `test_nearest_of_exact_coordinates`. `test_database_size`: file under 2 MB.
- [x] **Step 2:** Run, expect FAIL; write the build script (downloads GeoNames once on the developer machine; the add-on never does), implement search; run, expect PASS; negative control: remove accent folding and confirm red.
- [x] **Step 3:** Commit `feat: bundled offline city database and search`.

---

### Task 10: Online lookup, coordinate paste, network permission

**Files:** Create `skyscape/geo/online.py`, `skyscape/geo/coords_text.py`; Modify `skyscape/blender_manifest.toml`; Test `tests/test_online.py`, `tests/test_coords_text.py`.

**Interfaces:** Produces:
- `Transport = Callable[[str], bytes]` (injected; the default uses `urllib.request` with a 5 s timeout and a generic User-Agent, no personal data in any request)
- `lookup_place(query: str, transport: Transport = default_transport) -> list[City]` using the Open-Meteo geocoding API (returns elevation and timezone in one call); `lookup_elevation_tz(lat_deg, lon_deg, transport=...) -> tuple[float, str] | None`
- `OnlineError(Exception)` with a human-readable message; the operator layer shows it and never lets it propagate
- `parse_coordinates(text: str) -> tuple[float, float] | None` accepting `47.6062, -122.3321`, `47.6062 N 122.3321 W`, `47°36'22"N 122°19'59"W`, OSM URLs (`#map=12/47.6/-122.3`) and Google Maps URLs (`@47.6,-122.3,12z`); `None` for anything else or out-of-range values

- [ ] **Step 1: Tests.** Use a fake transport returning canned JSON. `test_lookup_parses_name_elevation_timezone`; `test_network_failure_raises_online_error_with_message` (transport raises `OSError`); `test_malformed_json_raises_online_error`; `test_no_results_returns_empty_list`; `test_request_url_contains_only_the_query` (no other user data); `test_parse_coordinates` for each format above; `test_parse_rejects_lat_91_and_garbage`.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: make the fake transport return junk and confirm the error test sees it.
- [ ] **Step 3:** Add `[permissions] network = "Optional city lookup by name"` (reason must be 64 characters or fewer) to the manifest; rerun `extension validate`; the map button opens the user's browser with `webbrowser.open` on an OpenStreetMap URL and the paste button calls `parse_coordinates` (wired in Task 18).
- [ ] **Step 4:** Commit `feat: optional online lookup and coordinate paste`.

---

### Task 11: Sun light model

**Files:** Create `skyscape/sky/lighting.py`; Test `tests/test_lighting.py`.

**Interfaces:** Produces `SunLight(irradiance_w_m2, illuminance_lux, color_temperature_k, rgb: tuple[float, float, float], angular_diameter_deg, diffuse_fraction)` and `sun_light(elevation_deg: float, cloud_cover: float, altitude_m: float = 0.0, visibility_km: float = 40.0) -> SunLight`; also `kelvin_to_rgb(kelvin: float) -> tuple[float, float, float]` (linear sRGB, normalized so max channel is 1).

Model: Kasten-Young air mass, Beer-Lambert extinction with a turbidity term from `visibility_km`, altitude pressure correction, colour temperature rising from about 2000 K at the horizon to about 5800 K at high elevation, cloud cover attenuating direct light and raising `angular_diameter_deg` from the true 0.53° toward a very soft source as cover goes from 0.5 to 1.0.

- [ ] **Step 1: Tests.** `test_clear_noon_irradiance_range`: 800 to 1100 W/m² at 90° at sea level. `test_irradiance_monotonic_with_elevation` for 0 to 90°. `test_below_horizon_is_zero_direct`. `test_cct_range`: below 3000 K at 2° elevation, above 5000 K at 60°. `test_overcast_kills_direct_and_softens`: cover 1.0 gives direct under 10% of clear and angular diameter above 30°. `test_altitude_raises_irradiance`: 3000 m beats 0 m. `test_kelvin_to_rgb_is_warm_to_cool`: red over blue at 2000 K, blue over red at 9000 K. `test_lux_to_irradiance_ratio`: illuminance/irradiance between 90 and 120 lm/W for daylight.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: remove the air-mass term and confirm monotonic test goes red.
- [ ] **Step 3:** Commit `feat: physical sun light model`.

---

### Task 12: Sky Condition, cloud layers, seed and locks

**Files:** Create `skyscape/sky/cloudmodel.py`; Test `tests/test_cloudmodel.py`.

**Interfaces:** Produces:
- `CloudKind = Literal["cirrus", "cirrostratus", "cirrocumulus", "altocumulus", "altostratus", "stratocumulus", "stratus", "cumulus"]`
- `CloudLayer(kind, base_altitude_m, thickness_m, coverage, wind_speed_ms, wind_direction_deg, seed)`; `SkyState(condition, layers: tuple[CloudLayer, ...], visibility_km, haze, weather: None = None)` (the `weather` field is the reserved hook; leave `None`)
- `Locks(condition: bool = False, wind: bool = False, layers: bool = False, haze: bool = False)`
- `build_sky_state(condition: float, seed: int, locks: Locks = Locks(), previous: SkyState | None = None) -> SkyState` (locked groups are copied from `previous`)
- `okta_label(condition: float) -> str` -> one of `"Clear", "Few", "Scattered", "Broken", "Overcast"`

Mapping (S5.5): clear/few gives thin cirrus plus small cumulus; scattered/broken gives cumulus/stratocumulus low and altocumulus/cirrocumulus high; overcast gives a stratus or altostratus deck. Seed varies pattern seeds, layer mix, wind direction and speed, visibility and base height within realistic ranges (cumulus base 500-2,500 m, altostratus 2,000-6,000 m, cirrus 6,000-12,000 m; wind 0-25 m/s).

- [ ] **Step 1: Tests.** `test_labels_at_boundaries` (0.0 Clear, 1.0 Overcast, and each band). `test_same_seed_same_state` and `test_different_seed_different_state`. `test_values_stay_in_realistic_ranges` over 500 seeds and conditions 0.0 to 1.0 (altitude bands, wind, visibility 5-80 km, coverage 0-1). `test_overcast_has_a_deck`: coverage of the lowest-above-cumulus layer at least 0.9. `test_clear_has_no_low_deck`. `test_locks_preserve_fields`: with `Locks(condition=True, wind=True)` and a `previous`, those fields come back unchanged after a new seed. `test_condition_extremes_and_seed_extremes`: seed 0 and `2**31 - 1`, condition exactly 0 and 1 never raise. `test_astronomy_untouched`: `SkyState` has no astronomy fields (guard against drift).
- [ ] **Step 2:** Run, expect FAIL; implement using `random.Random(seed)` (never the global generator); run, expect PASS; negative control: let cumulus base reach 5,000 m and confirm the range test goes red.
- [ ] **Step 3:** Commit `feat: sky condition, cloud layers, seeded randomization with locks`.

---

### Task 13: Timeline, timelapse mapping, pacing

**Files:** Create `skyscape/timeline.py`; Test `tests/test_timeline.py`.

**Interfaces:** Consumes Tasks 3-4. Produces `Pacing = Literal["linear_time", "linear_shadow_angle", "dwell"]`; `TimelapseSpec(start_utc: datetime, end_utc: datetime, frame_start: int, frame_end: int, pacing: Pacing)`; `time_at_frame(spec: TimelapseSpec, frame: float, lat_deg: float, lon_deg: float) -> datetime` (UTC); `simulated_seconds_at_frame(spec, frame) -> float` (drives the cloud wind clock, always linear in real simulated time regardless of pacing, so clouds do not stutter).

- [ ] **Step 1: Tests.** `test_endpoints`: first frame returns `start_utc`, last returns `end_utc`, for every pacing. `test_monotonic_time`: strictly non-decreasing across all frames for every pacing. `test_linear_time_is_linear`. `test_linear_shadow_angle_steps_are_even`: Seattle sunrise to sunset, per-frame azimuth steps vary by under 5% of their mean away from the extremes. `test_dwell_slows_at_highlights`: frames-per-hour near sunrise, solar noon and sunset exceed the mid-morning rate. `test_zenith_pass_is_finite` (Quito, near an equinox noon): no NaN, no azimuth jump over 15° between adjacent frames, time still monotonic. `test_polar_day_span_works` (Longyearbyen in June, 24 h span). `test_wind_clock_is_linear_even_with_dwell`.
- [ ] **Step 2:** Run, expect FAIL. Implement: linear shadow angle inverts the unwrapped azimuth by bisection and falls back to linear time within 3° of zenith.
- [ ] **Step 3:** Run, expect PASS; negative control: remove the zenith fallback and confirm the zenith test goes red.
- [ ] **Step 4:** Commit `feat: timelapse mapping and pacing`.

---

### Task 14: Sky scene ownership: create and remove

**Files:** Create `skyscape/constants.py`, `skyscape/sky/scene_setup.py`; Test `tests/test_scene_setup.py` (all `@pytest.mark.blender`).

**Interfaces:** Produces `OWNED_PROP = "skyscape_owned"`, `NAME_PREFIX = "SkyScape"`; `create_sky(context, mode: Literal["sky_scene", "current_scene"] = DEFAULT_SCENE_MODE) -> SkyHandle` (`SkyHandle`: scene, world, sun object, shadow-plane object, compass object); `remove_sky(context) -> None` (idempotent); `find_owned(context) -> SkyHandle | None`; `DEFAULT_SCENE_MODE` set from Task 1's result. `create_sky` remembers the user's previous world on the scene so `remove_sky` restores it.

- [ ] **Step 1: Tests.** Build a fixture scene with the user's own sun light, world, camera and meshes. `test_create_tags_everything_it_makes`; `test_user_datablocks_unchanged_after_create_and_remove` (snapshot names, properties, transforms, light energy, world node trees before and after; equal); `test_remove_restores_previous_world`; `test_remove_twice_is_a_noop`; `test_remove_after_user_deleted_the_sun` (no exception); `test_remove_leaves_no_orphan_datablocks`; `test_create_twice_reuses_not_duplicates`; `test_current_scene_mode_adds_only_tagged_objects`.
- [ ] **Step 2:** Run under Blender, expect FAIL; implement; run, expect PASS; negative control: make `remove_sky` delete by name prefix only (not the tag) and confirm that a user object named `SkyScape_mine` being deleted turns the test red.
- [ ] **Step 3:** Commit `feat: create and cleanly remove the Sky scene`.

---

### Task 15: World shader: atmosphere and night sky

**Files:** Create `skyscape/sky/world_nodes.py`, `skyscape/sky/night_nodes.py`; Test `tests/test_world_nodes.py` (`blender`).

**Interfaces:** Consumes Tasks 8, 11. Produces `build_world(world, state: SkyState, quality: Quality) -> None` (rebuilds only nodes tagged `skyscape_owned`; leaves the node tree structure documented in the docstring) and `update_world_time(world, sun_direction, moon_direction, sky_rotation, planets) -> None` (cheap per-frame update of driver-free input values: sun and moon directions, celestial rotation, planet directions and magnitudes, moon phase). The atmosphere uses Blender's Nishita sky node with sun elevation/rotation, altitude and air/dust/ozone from the state; night adds the star texture (baked once from `stars.bin` to a celestial-sphere float image), the Milky Way texture, moon disc with phase, and planet points, blended in by sun elevation.

- [ ] **Step 1: Tests.** `test_world_has_expected_tagged_nodes`; `test_update_changes_only_input_values_not_topology` (node count and link count unchanged); `test_night_layer_fades_with_sun_elevation` (night contribution zero at +10°, full at -18°); `test_star_texture_bakes_once_and_is_cached`; `test_world_renders_without_error_in_eevee_and_cycles` (64x64, mean luminance finite and greater than zero by day).
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: unlink the night mix and confirm the fade test goes red.
- [ ] **Step 3:** Render a day, golden hour, blue hour, and night frame; read the PNGs and compare with reference photos (record in `Docs/05_Testing.md`). Visual sign-off belongs to the owner.
- [ ] **Step 4:** Commit `feat: world shader with atmosphere and night sky`.

---

### Task 16: Cloud shader: layers, lit-cloud form, evolution, quality tiers

**Files:** Create `skyscape/sky/cloud_nodes.py`; Test `tests/test_cloud_nodes.py` (`blender`).

**Interfaces:** Consumes Tasks 12, 15. Produces `build_clouds(world, layers: tuple[CloudLayer, ...], quality: Quality) -> None` and `update_clouds_time(world, simulated_seconds: float, sun_direction) -> None`. `Quality = Literal["draft", "standard", "high"]`. Each layer is a node group: a domain-warped, 4D-evolving noise density field (wind offset from `simulated_seconds * wind_speed_ms`, kind-specific shaping per S5.5), lit by sampling the field toward the sun (self-shadow, silver edge, dark base, powder darkening), with sample counts per tier (draft 1 toward-sun sample, standard 3, high 6+). The same density node group is reused by the shadow plane in Task 17.

- [ ] **Step 1: Tests.** `test_each_kind_builds_a_layer_group`; `test_quality_tiers_change_sample_count_only` (topology constant, tier parameter differs); `test_time_advance_moves_the_pattern` (two renders at t and t+3600 s differ; render at t and t+0 are identical); `test_wind_direction_moves_pattern_the_right_way` (a bright blob's centroid shifts along the wind vector); `test_coverage_zero_is_clear_sky` (renders identical to no cloud layer within 1%); `test_density_group_is_shared_with_shadow_plane` (one node group datablock, two users).
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: zero the wind offset and confirm the movement tests go red.
- [ ] **Step 3:** Render the Sky Condition sweep (0, 0.25, 0.5, 0.75, 1.0) at one seed in Draft and Standard; read the PNGs and compare each band with a real cloud-atlas reference; record findings.
- [ ] **Step 4:** Commit `feat: procedural cloud layers with lit-form shading`.

---

### Task 17: Sun light driver and cloud-shadow plane

**Files:** Create `skyscape/sky/sun_light.py`, `skyscape/sky/shadow_plane.py`; Test `tests/test_sun_light_driver.py`, `tests/test_shadow_plane.py` (`blender`).

**Interfaces:** Consumes Tasks 4, 11, 13, 16. Produces `apply_sun_light(sun_object, light: SunLight, direction: tuple[float, float, float], overrides: SunOverrides) -> None` (strength in W/m², colour from `rgb`, `angle` from `angular_diameter_deg` in radians, rotation aiming the light along `-direction`; any override field set by the user wins) and `build_shadow_plane(handle: SkyHandle, layers) -> None` / `update_shadow_plane(handle, simulated_seconds, sun_direction)` (a large plane at the lowest shadow-casting layer's altitude, invisible to camera and reflections, casting shadow with alpha from the shared density group, position kept under the camera so it never ends).

- [ ] **Step 1: Tests.** `test_strength_colour_angle_applied`; `test_override_wins_and_clears`; `test_sun_aims_opposite_the_direction_vector`; `test_plane_is_invisible_to_camera_but_casts_shadow` (render: plane not visible, ground shadowed); `test_shadow_moves_with_the_wind_clock`; `test_overcast_shadow_is_broad_and_dim`; `test_plane_follows_camera_within_tolerance`.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: ignore overrides and confirm the override test goes red.
- [ ] **Step 3:** Render the tree test scene (`C:\ClaudeProjects\VegitationSimulation\Tests\Tester_001.blend`, read-only copy under `scratch/`) with moving shadows across 6 frames; read the PNGs; confirm moving patches of light fall on the trunk.
- [ ] **Step 4:** Commit `feat: derived sun light and moving cloud shadows`.

---

### Task 18: Properties, operators and panels

**Files:** Create `skyscape/properties.py`, `skyscape/operators.py`, `skyscape/panels.py`; modify `skyscape/__init__.py`; Test `tests/test_properties.py`, `tests/test_operators.py`, `tests/test_panels.py` (`blender`).

**Interfaces:** Produces `SkyScapeSettings` (a `PropertyGroup` on `Scene.skyscape`: place fields, date, time, clock/solar mode, event preset, sky condition, seed, lock flags, quality, north offset, all overrides, timelapse spec fields, advanced values); operators `skyscape.create_sky`, `skyscape.remove_sky`, `skyscape.search_city`, `skyscape.lookup_online`, `skyscape.paste_coordinates`, `skyscape.open_map`, `skyscape.apply_event` (sets date/time from an event name), `skyscape.randomize`, `skyscape.bake_timelapse`; panels in the 3D Viewport sidebar tab "SkyScape": Place, Time (with a collapsed Timelapse sub-panel), Sky, and one **Advanced** panel (`DEFAULT_CLOSED`) containing sub-panels Clouds, Atmosphere, Sun & Light, Moon & Night, North & Scene (S5.9 sketch). The Place panel shows name, lat/long, elevation, timezone label; the Time panel shows the day readout (day length, sunrise/sunset, or "Polar day"/"Polar night").

- [ ] **Step 1: Tests.** `test_register_unregister_twice_leaves_no_leftovers`; `test_advanced_panel_is_closed_by_default` (`bl_options` contains `DEFAULT_CLOSED`) and the five sub-panels have it as parent; `test_main_panel_shows_only_place_time_sky` (parent ids); `test_apply_event_sets_expected_time` (golden hour evening matches Task 4 values); `test_event_with_no_occurrence_reports_instead_of_raising` (Longyearbyen, sunset, June); `test_randomize_respects_locks`; `test_search_city_with_network_blocked_still_works` (offline path); `test_online_error_is_reported_not_raised`; `test_paste_coordinates_fills_place_and_looks_up_tz_from_nearest_city`; `test_changing_time_updates_sun_and_world_without_rebuilding_nodes`.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: remove `DEFAULT_CLOSED` and confirm red.
- [ ] **Step 3:** In the live Blender (with the owner's go-ahead, on a scratch scene), capture a screenshot of the panel; compare with the S5.9 sketch.
- [ ] **Step 4:** Commit `feat: settings, operators and sidebar panels`.

---

### Task 19: Handlers, persistence and the timelapse run

**Files:** Create `skyscape/handlers.py`; Test `tests/test_handlers.py` (`blender`).

**Interfaces:** Produces `frame_change_handler(scene)` (computes simulated time via `time_at_frame` when timelapse is on, else uses the manual time property, then calls the update functions of Tasks 15-17; does nothing for scenes without a SkyScape sky), `load_post_handler(_)` (re-seeds caches such as the baked star image after file load), and registration in `register()`/`unregister()` that never leaves a duplicate handler.

- [ ] **Step 1: Tests.** `test_handler_registered_once_after_double_register`; `test_scene_without_sky_is_untouched_by_handler`; `test_timelapse_frames_produce_expected_sun_directions` (frame_start, mid, frame_end against Task 3); `test_manual_time_keyframe_drives_sun` (keyframe the time property at two frames, check an in-between frame); `test_save_and_reload_round_trip` (save to `scratch/`, reopen, sky still correct, handler present, no duplicates); `test_undo_does_not_orphan_or_duplicate_owned_datablocks`; `test_playback_of_100_frames_stays_under_5_ms_per_update_in_python` (update cost excluding render).
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS; negative control: register the handler twice and confirm the duplicate test goes red.
- [ ] **Step 3:** Commit `feat: frame handler, persistence and timelapse drive`.

---

### Task 20: Quality tiers and performance

**Files:** Create `scripts/benchmark_viewport.py`; modify `skyscape/sky/cloud_nodes.py`, `skyscape/sky/world_nodes.py` as needed; Document results in `Docs/05_Testing.md`.

**Interfaces:** Uses the existing `Quality` tiers; produces a benchmark that prints EEVEE viewport frame time at 1920x1080 for each tier on the tree test scene.

- [ ] **Step 1:** Write the benchmark (200 frames, median and 95th percentile frame time, GPU name).
- [ ] **Step 2:** Run on the owner's machines. Acceptance: Standard at or above 30 fps on an RTX 2070-class GPU; Draft at or above 30 fps on the integrated Radeon; High is not constrained. The RTX 2070 number needs the owner's machine; if only the laptop is available, record Draft results and mark Standard as unverified.
- [ ] **Step 3:** Adjust per-tier sample counts to meet the targets; keep topology identical across tiers (Task 16 test still passes).
- [ ] **Step 4:** Commit `perf: tune quality tiers against viewport benchmark`.

---

### Task 21: Validation against references

**Files:** Create `Docs/Done/validation-report.md` (when finished), `tests/data/` additions; extend earlier test files only where gaps are found.

- [ ] **Step 1:** Re-run all astronomy reference tests against fresh NOAA values for three new places and dates; fix any drift.
- [ ] **Step 2:** Light check: compare computed irradiance and colour temperature across a clear day with published clear-sky values; record the curve.
- [ ] **Step 3:** Render matrix for the owner: sunrise to sunset timelapse (24 frames) at one place, a night timelapse (moon and stars), the five Sky Conditions, golden and blue hour; compare each with real reference photos. This is the fake-looking gate: the owner signs off.
- [ ] **Step 4:** Safety check on a copy of a real production scene: create, change, remove; diff the user datablocks; none changed.
- [ ] **Step 5:** Commit `docs: validation report`.

---

### Task 22: Packaging and release

**Files:** Modify `skyscape/blender_manifest.toml` (website, final tagline), `README.md` (credits, install, usage), add `CHANGELOG.md`; Test `tests/test_package.py` (extend).

- [ ] **Step 1: Tests.** `test_every_bundled_dataset_is_credited_in_readme`; `test_extension_zip_size_under_budget` (build with `blender --command extension build --source-dir skyscape --output-dir dist`, assert under 10 MB and report the number); `test_permissions_match_code`: the manifest `network` permission exists if and only if `skyscape/geo/online.py` is imported by the package.
- [ ] **Step 2:** Run, extend, run; build and install the zip into a clean Blender profile and run the smoke path: create sky, change time, remove sky.
- [ ] **Step 3:** With the owner: create the public GitHub repository under the RDdesignlabs account, add the remote, push `main`, and decide whether to submit to the Blender Extensions platform. Do not create or push anything public before the owner confirms the account and repository name.
- [ ] **Step 4:** Commit `chore: release 0.1.0`.

---

## Self-Review

**Spec coverage:** S5.1 Tasks 15-17. S5.2 Tasks 1, 14. S5.3 Tasks 4, 6, 8, 18. S5.4 Tasks 13, 19. S5.5 Tasks 11, 12, 16, 18. S5.6 Tasks 6, 7, 8, 15. S5.7 Task 12. S5.8 Tasks 5, 9, 10. S5.9 Task 18. S5.10 Tasks 20, 22. S6 validation Task 21. Goal 11 (plausible light levels for the owner's exposure add-on) Task 11 values and Task 17 application. Weather hook Task 12 (`weather` field).

**Calls made while planning (not in the spec):** map picking is "open the map, then paste coordinates" with a tolerant parser instead of a local web server (simpler, nothing listening on a port); Open-Meteo as the single online provider because its geocoder returns elevation and timezone together (verify its current terms when Task 10 starts); timezone data bundled by pointing `zoneinfo` at a copied folder; stars baked to one celestial-sphere image and rotated by sidereal time in the shader (stars never move per frame); the add-on dev loop (junction into Blender's user extensions folder) is documented but not set up because it changes the owner's Blender profile.
