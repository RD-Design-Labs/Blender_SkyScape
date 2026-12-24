# Lessons Learned

Tagged entries for Blender and tooling surprises. grep by symptom or `[tag]`. Newest first.
Format: `## [tag] Short title (YYYY-MM-DD)` then what happened, why, and what to do instead.

## [equirect-pole] Anything a pixel wide in an equirectangular map is a ray at the pole (2026-12-23)
Owner report: the Milky Way pinched at the celestial pole and stars were stretched toward it. The projection was right. A row at declination d has
as many pixels as the equator for cos(d) of the length, so a round blob painted in pixels is 1/cos(d) times too narrow on the sky (Kochab: 3.7 to 1).
NASA's 8K original widens its stars for this, but averaging square blocks down to 2K removes it. Now `milkyway_map.even_grain` smooths each row
along right ascension, and the star map holds only WHICH star is near a pixel (direction and colour, sampled `Closest`): the shader draws the dot from
the true angle. The direction image needs `use_half_precision = False`; half floats are 0.03 degrees apart, a dot's own width.
Visible size comes from peak and width: a Gaussian of sigma s and peak P shows out to s*sqrt(2 ln(P/threshold)), so bright stars at sigma 0.12 degrees
were about 1 degree across. Checked by eye at +3.5 stops: the rays do not show at normal exposure.

## [exr-dwaa] Storing a big HDR map small, and which writer works in Blender 5.0 (2026-12-23)
NASA's 8192x4096 half-float Milky Way (137 MB) as DWAA EXR: quality 90 is 43.6 MB (2.9% RMS error), 60 is 20.4 MB (9.2%), 30 is 14.2 MB (14.3%),
each about 2 to 5 s through `image.save_render(path, scene=scene)` with the scene's `image_settings`. WebP at quality 95 is 8 bit and took 61 s.
Blender bundles OpenImageIO, which can do this in a thread in 5.1 to 5.3, but the same code wrote nothing in 5.0.1 (cause not found), so SkyScape
uses Blender's own saver on the main thread.

## [pixels-working-space] `image.pixels` is in the file's working space (2026-12-23)
In an ACEScg file, `pixels` of a float image marked Linear Rec.709 returns ACEScg numbers, and saving through a scene converts too. To copy numbers
unchanged, set the image to Non-Color first. `bpy.data.colorspace.working_space` is read-only; `bpy.ops.wm.set_working_color_space` changes it.

## [extension-user-folder] `extension_path_user` needs an extension package (2026-12-23)
`bpy.utils.extension_path_user(package)` raises `ValueError` unless the package is `bl_ext.<repo>.<id>`, so it fails in tests that import the
checkout as plain `skyscape`. With the repo linked in as an extension it gives a folder outside the repo, one per Blender version.

## [solar-events] How the daily events are defined, and what they were checked against (2026-12-11)
Every event is the sun's CENTRE crossing a fixed elevation (sunrise/sunset -0.833, civil -6, nautical -12, astronomical -18,
blue hour -8 to -4, golden hour -4 to +6). Morning events are searched between the preceding solar midnight and solar noon,
evening events between noon and the following midnight (elevation is monotonic there, so bisection is exact), which keeps a
sunset after local midnight attached to its own day. `solar_midnight` is the one just before that day's noon. Events that do not
occur are `None`; `status` is `polar_day`/`polar_night`/`normal`.
Checked against PyEphem (all 16 events, 24 place/date rows, worst 35 s) and the US Naval Observatory API (sunrise, sunset,
transit, civil twilight, worst 30 s, which is its minute rounding). The USNO API
(`aa.usno.navy.mil/api/rstt/oneday?date=..&coords=lat,lon&tz=..`) needs no key and also returns moon rise/set and phase: use
it for Task 6. Known 1.4 s convention gap: the equation of time keeps Meeus's 0.0057183 deg mean-sun constant, while PyEphem
reports the physical transit; the tests allow 2.5 s and do not pin that constant. Order reminder for the evening: sunset,
golden hour ends (-4), civil dusk (-6), blue hour ends (-8), nautical, astronomical.

## [astro-reference] Meeus low-accuracy sun vs PyEphem: what the tolerances mean (2026-12-11)
Reference data is PyEphem 4.2.1 (`scripts/make_astro_reference.py`; skyfield was dropped because it needs a ~17 MB JPL
ephemeris download). Measured worst error of `sun_position` over 66 rows (6 places x 11 instants, incl. 2011, 2020, 2029
where nutation peaks): elevation 0.0069 deg, declination 0.0025, right ascension 0.0075, azimuth 0.0106 (below 60 deg
elevation), distance 8e-5 AU. Cause: Meeus ch. 25 omits planetary perturbations (about 0.01 deg by design). Pinned by a
negative control: aberration, equation of equinoxes, the 2M equation-of-centre term, parallax. NOT pinned (below the
noise): nutation in longitude (max 0.0048 deg), nutation in obliquity (0.0026), eccentricity's time term. They stay
because they are part of the cited algorithm. Azimuth is only compared below 60 deg elevation (error grows as 1/cos(el)).
Refraction note: `refraction_deg(0)` is 0.483 deg for a TRUE altitude of 0 (Saemundsson); the familiar 34 arcmin
(0.567) is for an APPARENT altitude of 0. Do not mix them up when working on sunrise definitions.

## [background-set] Lights and shadows in a Background Set work in final renders (2026-12-11)
Spike `scripts/spike_background_set.py`, headless Blender 5.1.1 (EEVEE id `BLENDER_EEVEE`, and Cycles). Scene A (blue world,
ground, cube, ortho camera) with `background_set` = scene B (Sun, camera-invisible plane at 10 m with alpha 0.5, red world).
Linear EXR patch measurements, control render = same scene with `background_set = None`:

| Criterion | EEVEE | Cycles |
|-----------|-------|--------|
| a. Sun in B lights A (lit patch vs control) | pass, 0.66 vs 0.00 (red/green channels) | pass, 0.67 vs 0.00 |
| b. cube in A shadowed by B's Sun (shadow/lit luminance) | pass, 0.12 | pass, 0.15 |
| c. B's plane casts a partial shadow (0.15 to 0.85) | pass, 0.37 | pass, 0.54 |
| d. World comes from A, not B (shadow patch blue-dominant) | pass | pass |
| e. B's plane invisible to the camera (`visible_camera = False`) | pass, ratio 1.00 | pass, ratio 1.00 |

Decision: `DEFAULT_SCENE_MODE = "sky_scene"` (plan Task 14). Caveats, not yet tested: (1) these are **final renders**; the
EEVEE **viewport** (our realtime target) must be confirmed on a scratch scene in a live Blender, folded into Task 18's live
check. (2) The shadow plane used a constant alpha, not the animated cloud-density texture; Task 17 retests that.
Unchanged from before: the World still has to be linked on the active scene (criterion d only shows A's world is the one used).

## [tooling] Extensions have no `bl_info` (2026-12-11)
SkyScape ships as a Blender Extension, so metadata lives in `skyscape/blender_manifest.toml`. A leftover `bl_info`
would drift out of sync with it; `tests/test_package.py` asserts there is none. Validate the manifest with
`blender --factory-startup --background --command extension validate skyscape`.

## [timezone] Windows and Blender have no tz database; bundle one (2026-12-11)
`zoneinfo.ZoneInfo("Europe/Berlin")` raises `ZoneInfoNotFoundError` on Windows without the `tzdata` pip package, and Blender's
Python does not ship it. SkyScape bundles compiled zone files (IANA 2026f, from the dev-only `tzdata` package via
`scripts/bundle_zoneinfo.py`) in `skyscape/data/zoneinfo/`: 347 KiB of content (about 1.3 MB on disk with block rounding),
within the "few MB" budget. `get_tz` reads them with `ZoneInfo.from_file`, so the global `zoneinfo.TZPATH` is never changed.
DST rule: `replace(tzinfo=tz, fold=0).astimezone(UTC)` gives both wanted behaviours at once: a gap time uses the pre-change
offset (02:30 becomes 03:30), an overlap time is the first occurrence. `fold=1` flips both (verified red). Refresh the bundle
yearly or when a zone's rules change; the version is in `skyscape/data/zoneinfo/VERSION`.

## [astro] Moon: PyEphem's `earth_distance` is topocentric when an observer is passed (2026-12-11)
`ephem.Moon(observer).earth_distance` is the observer-to-moon distance (differs from geocentric by up to 6,400 km), and
`.size` is likewise topocentric. For geocentric reference values build `ephem.Moon(date)` with no observer
(`scripts/make_astro_reference.py` does). Meeus ch. 47 with all 60+60 terms matched PyEphem to 0.002 deg in elevation
and azimuth (66 rows), 30-50 s on full and new moon instants. A day with no moonrise is normal (about 50 min later each
day), and at 78N the moon can stay up or down for days: `moon_events` returns `None` for the missing event.

## [astro] Planets: JPL approximate Keplerian elements, Saturn is the limit (2026-12-11)
`planets.py` uses Standish's Table 1 elements (1800-2050), not the VSOP87 tables (too large to bundle for four dots).
Against PyEphem over 66 place/instant rows: Venus 0.010 deg, Mars 0.011, Jupiter 0.035, Saturn 0.107 (a steady
+0.07 deg RA offset in 2026, sign flipping in 2011). Switching Jupiter/Saturn to Table 2a plus the b,c,s,f terms changed Saturn
by under 0.002 deg, so it is the element fit, not a missing term. Saturn's test limit is therefore 0.12 deg (plan: 0.1);
invisible in a render (a fifth of the moon's width). Accuracy degrades slowly after 2050. Magnitudes (worst 0.27)
omit Saturn's ring-longitude term.

## [data] Star catalog and Milky Way sources (2026-12-11)
CDS's own ftp paths for V/50 return 404 now; the same `bsc5.dat.gz` (590 KB, 9,110 rows, 14 without position, so 9,096 stars)
is on the Harvard CfA mirror (http only: the https certificate does not match). Fixed-width columns (1-based): J2000 RA
76-83, Dec 84-90, V 103-107, B-V 110-114. `stars.bin` is 142 KiB. NASA SVS 4851 publishes star maps as 36 MB+ EXR; the only
small file is `starmap_2020_4k_print.jpg`, 1024x512 (43 KB, celestial coordinates), so that is what ships. It is low
resolution (0.35 deg per pixel) and has bright stars baked in; Task 15 must verify its orientation (RA direction, centre
at RA 0 or 12h) and decide whether to upscale or swap in a larger Milky Way-only texture. J2000 vectors need precession
to the date (0.36 deg after 26 years): `sky_rotation_matrix` includes it, and the star test goes red without it.

## [data] GeoNames city data: elevation holes and accent folding (2026-12-11)
`cities15000.txt` (columns 0-based: 1 name, 2 asciiname, 4 lat, 5 lon, 7 feature code, 8 country, 10 admin1, 14 population,
15 elevation, 16 dem, 17 timezone) gives 6,369 rows at 100,000+ people or PPLC (capital); `cities.csv.gz` is 197 KiB. The DEM
column uses -9999 for "no data" (it hit Bao'an, pop 4.5M): the builder maps it to 0, and `test_every_city_has_valid_fields`
pins the range. NFKD alone does not fold every Latin letter (ß, ø, ł, đ, æ), so `fold` has a small translation table;
"Zürich" has ASCII name "Zuerich", so both spellings are indexed. Admin1 names come from `admin1CodesASCII.txt` keyed
`CC.code`. `country` is the ISO code (UI can show it as is). Source is CC BY 4.0, credited in the README.

## [network] Open-Meteo geocoding shape and the network permission (2026-12-11)
`geocoding-api.open-meteo.com/v1/search?name=&count=&language=en&format=json` returns `results[]` with `name, latitude,
longitude, elevation, timezone, country_code, admin1, population` (population is often absent; a no-hit reply has no
`results` key at all). For a point, `api.open-meteo.com/v1/forecast?latitude=&longitude=&timezone=auto&current=temperature_2m`
returns top-level `elevation` and `timezone`; there is no separate reverse-geocoding call, so that is the one used.
Both are keyless and carry only the typed name or the coordinates. `default_transport` refuses non-https, sends the User-Agent
`SkyScape-Blender-Addon`, times out at 5 s. `OnlineError` wraps OSError/URLError/timeouts and any unreadable reply. The manifest
declares `[permissions] network = "Optional city lookup by name"` (a test pins that only `geo/online.py` imports networking and
the reason is at most 64 characters); `extension validate` passes. Coordinate paste: plain space-separated D M S without
`°` marks is not accepted (it would be ambiguous with two decimals). City.tz_name from the service is not validated against
the bundled zones: Task 18 must catch `KeyError` from `get_tz`.

## [lighting] A single grey optical depth cannot give a sun model (2026-12-11)
Plain Beer-Lambert (`exp(-tau * air_mass)`) with one broadband tau matched noon (990 W/m2) but gave ~1e-6 W/m2 at the horizon
and 35% too little at 10 degrees: real extinction is spectral and water-vapour absorption saturates. `skyscape/sky/lighting.py`
therefore uses four bands (blue/UV, green, red, near-IR; Rayleigh wavelength^-4, aerosol from visibility by Koschmieder over a
1.2 km layer, ozone, and water vapour growing as air mass^0.5). Against Meinel and Meinel (1353 * 0.7^(AM^0.678)) it is within
7% from 10 to 90 degrees (400/431 at 10, 649/649 at 20, 992/947 at zenith) and gives 21 W/m2 at 0.5, 67 at 2, 199 at 5 degrees.
Known limits: 3000 m altitude gives ~1190 W/m2 (real clear DNI is ~1050-1100, about 10% high); the sun's own colour is an
empirical CCT curve (5800 K high down to 1850 K at the horizon, driven by blue-green optical path), not integrated from the bands.
`irradiance_w_m2` is the beam on a surface facing the sun (Blender's Sun strength); diffuse share uses Liu-Jordan clear-sky
diffuse and Kasten-Czeplak cloud reduction. Kasten-Young air mass at 0 degrees is 38.0.

## [clouds] Sky Condition model: one range test must not read its own table (2026-12-11)
The first `test_values_stay_in_realistic_ranges` imported the module's altitude table, so widening cumulus to 5,000 m
could not turn it red; the check now holds an independent copy and a separate test pins the module table equal to it
(negative control: cumulus to 5,000 m goes red in both). Design: slider bands Clear <0.1, Few <0.3, Scattered <0.55, Broken
<0.9, Overcast; every random draw happens in a fixed order from `random.Random(seed)` so a lock never shifts the stream
(`test_locks_do_not_change_the_random_stream`). `effective_cloud_cover` (opacity-weighted screens: cirrus 0.25, stratus 1.0)
is the `cloud_cover` input for `lighting.sun_light`; a full overcast deck gives >= 0.9. Wind direction is meteorological
(blowing FROM); Task 16 must convert to drift direction. Locking `condition` rebuilds the mix for the previous slider value.

## [timeline] Zenith passes need a rate cap, and the test must measure what it breaks (2026-12-11)
Pacing "linear shadow angle" weights each time cell by the sun's azimuth rate. Near the zenith the azimuth flips up to 180
degrees in minutes, so the weight is clamped to 4-40 degrees per hour (the floor stops slow stretches vanishing). Seattle
stays inside the clamp, so its azimuth steps are even to 0.3%. Quito 2026-03-20 (noon sun 0.23 deg from zenith): worst adjacent
azimuth jump 12.3 deg at 500 frames, against 22.7 deg for linear time. Removing the cap left the original azimuth-jump
assertion green (the flip merely eats all the frames), so the test also bounds frame gaps (max < 4x mean) and elevation steps
(< 2 deg); with those, removing the cap goes red. A 0.1 deg pass (Quito 2026-09-23) flips azimuth inside one frame
at any sane frame count: no pacing can avoid that, and the test uses the 0.23 deg case. The mapping is a table
(120 s cells, up to 20,000) cached per span and place by `lru_cache`, then bisected: about 10 ms to build, microseconds per frame.
`simulated_seconds_at_frame` is linear in the frame for every pacing so cloud drift never stutters.

## [ownership] Create/remove: tag decides, restore through ID pointers (2026-12-11)
Blender 5.1: `bpy.data.worlds.new` already has a node tree (`World.use_nodes` is deprecated, removal in 6.0: do not set it);
`Sun` light defaults to 10 W/m2 and 0.53 deg (`angle` 0.00918 rad). A custom property can hold an ID pointer
(`scene["x"] = world`) and it counts as a user, so the user's previous World/Background Set stays alive while the sky is
attached and can be restored exactly; deleting the property releases it. Removal never matches names: a test object called
`SkyScape_mine` (prefix, no tag) must survive, and a prefix-only `remove_sky` turns 9 tests red. Every owned datablock also
carries `skyscape_for_scene` (the user's scene name) so two scenes can each have a sky and a deleted-sun orphan light is swept;
the Sky scene is found structurally (`background_set`) so a renamed scene still works. Edge rules: a user object placed in
the Sky scene or tagged collection keeps its container alive (nothing user-made is deleted); if the window is showing the Sky
scene, removal first switches it back to the user's scene. In the tests an ID is not iterable: use `.keys()`.
Modes cannot be switched in place: `create_sky` refuses with "remove it before switching".

## [world-shader] Nishita sky node, images and renders in headless Blender 5.1 (2026-12-11)
- The Nishita types (`SINGLE_SCATTERING`, `MULTIPLE_SCATTERING`) have **no usable Vector input** (`inputs["Vector"]` raises KeyError after
  the type is set) and the node's `sun_direction` property stays (0,0,1) for them. Measured by rendering: `sun_rotation = atan2(x, y)` of the
  sun direction (0 puts the sun on +Y, 90 degrees on +X), `sun_elevation = asin(z)`. `test_nishita_sun_sits_in_the_requested_direction` renders it.
- Generated float images: **set `colorspace_settings.name` before `pixels.foreach_set`**; changing it afterwards regenerates (blanks) the image.
  `list(image.pixels)` and `image.pixels[0::4]` are unreliable in 5.1 (empty / TypeError): use `foreach_get` into a numpy array.
- A world's Generated texture coordinate is the unit view direction; Environment Texture fed `(cos dec cos ra, cos dec sin ra, sin dec)` gives
  u = 0.5 - ra/360, so a celestial equirect map has RA 0 in the middle and RA increasing to the LEFT. `milkyway.jpg` already follows that.
- A new output node made with `nodes.new` is not active: set `is_active_output = True` or the world renders black. In scratch renders remember the
  default scene's Cube sits at the origin around the camera (black frames).
- Stars: 9,096 Gaussian blobs baked with numpy into a 4096x2048 float map take well under a second, 134 MB in RAM (draft 2048 wide). Real star
  magnitudes (2.5x per magnitude) with a low floor look right; a compressed ratio made 6th-magnitude stars as loud as the Milky Way and
  ruined it. A plain smoothstep night factor showed stars at golden hour (sun +4 deg): the factor is cubed.
- Test wins: Cycles at 32x32 and 8 samples takes about a second, and EEVEE (`BLENDER_EEVEE`) renders a world headless. The "moon shows its phase" test
  measures the light the moon ADDS (render with it minus render with it hidden), because aiming at a below-horizon new moon proves nothing.

## [moon] Moon texture mapping (2026-12-11)
`skyscape/data/moon.jpg` is NASA SVS 4720 `lroc_color_poles_1k.jpg` (139 KB, 1024x512; the larger kit files are TIFF/EXR; the `.tif` name 404s).
Near side centred, longitude increasing to the right (Mare Crisium at x=680). Each disc point's lon = atan2(normal . right, normal . toward-us),
lat = asin(normal . up), with up = celestial north projected onto the disc and right = moon direction x up (celestial west = lunar east).
Libration is ignored (the near side is centred), but the tilt follows the sky, so a moon in the east is rotated like the real one.
`test_moon_texture_shows_the_near_side_with_north_up` correlates the render with an orthographic view computed from the map pixels;
flipping either texture axis drops it from above 0.8 to 0.18 and 0.56.

## [clouds] Procedural cloud sheets in a world shader (2026-12-11)
A cloud layer is a flat sheet: `P = direction * altitude / direction.z`, so cloud size follows perspective and the horizon needs a fade
(smoothstep on direction.z, 0.02 to 0.15; replaced 2026-12-24, see the curved-layer entry at the end). Noise 4D `Fac` is only about 0.5 +- 0.1, so a coverage threshold on it alone gives faint, patchy cloud: stretch
it (x2.2) first, then threshold with slope -0.7 per unit coverage, and ramp the threshold down over 0.8-1.0 for overcast. Coverage 0 needs an explicit
guard (`clamp(coverage*20)`) or the noise still lets some density through. Cloud brightness must be in the Nishita node's scale (zenith about 2 per channel):
constant ambient colours came out far darker than the sky, so shaded cloud now multiplies the Atmosphere colour by a tint and the sun-lit part adds
`SUN_GAIN` x beam. Tier switches must be values, not nodes: six toward-sun samples always exist and `Sun Samples` (1/3/6) weights them. In tests, isolate
clouds by subtracting a clear-sky render before cross-correlating, or the sky gradient dominates the correlation peak. Cycles at 960x540x32 samples
takes about 1 minute per standard frame (7 noise-4D evaluations per layer).
`remove_sky` now drops owned node groups and images once no owned world is left.

## [sun-light] Lamp scale, double lighting and the shadow plane (2026-12-11)
Nishita's sun disc and a Sun lamp both light the scene: keep the disc for camera rays only (Light Path "Is Camera Ray"; other rays get the same node with the
disc masked out by angle, `Sky No Disc`. Until 2026-12-12 this was a second, disc-less sky node: see the one-node entry below for why it went). Measured: disc intensity 1 lights a white plane like a Sun lamp of strength about 132, so `SUN_ENERGY_PER_W_M2 = 0.132`.
Cloud shadows: a plane with Mix(Transparent, Diffuse) whose alpha is the cloud density, ray visibility only `visible_shadow`. Probing traps: the camera default
clip_end is 1 km (a plane at cloud height is clipped, so every "is it visible" probe reads black: set clip_end large); the default material has view-dependent
specular, use a plain diffuse for ground in tests; test ground must be wider than the footprint (cloud features are about 1 km); `scene.view_layers[0].update()`
not `bpy.context.view_layer.update()` for a non-active scene. `remove_sky` now also removes owned materials.

## [ui] Properties, operators and panels (2026-12-11)
`self.report({'ERROR'}, ...)` makes `bpy.ops.x()` RAISE RuntimeError for a script caller (tests included): report user-fixable failures as WARNING and return
CANCELLED. Property `update` callbacks fire for every write, so an operator that sets several properties wraps them in `properties.quiet()` and updates once.
A `PropertyGroup` on a non-active scene: `settings.id_data` is the scene. `bpy.context.temp_override(scene=scene)` makes operators act on a scratch scene in
background tests. Draw tests need no window: call `Panel.draw(SimpleNamespace(layout=FakeLayout()), context)`. `Region.active_panel_category` is read-only;
to screenshot a sidebar tab run a GUI Blender with `--enable-event-simulate`, open a `.blend` file (that skips the splash), and `Window.event_simulate` a click on
the tab, then `screen.screenshot_area` from a timer. Enum items from a callback must stay referenced (module-level list) or the strings corrupt.
The low-accuracy Meeus sun puts equinoxes and solstices within 10 minutes of the published instants (0.01 degree is up to 14 minutes of time).

## [handlers] Frame handler, file reload, undo and cost (2026-12-11)
Handlers must be `@persistent` or Blender drops them on file load; register by removing any earlier copy with the same name and module first, so a reload never
doubles them. Generated images (the baked star map) come back blank from a saved file: `load_post` re-bakes by rebuilding every sky. `bpy.ops.ed.undo` has no
context under `--background` (poll fails; no longer true in 5.0.1 and 5.1.1, see `[undo] [image]` below): `scripts/check_undo_gui.py` runs it in a GUI Blender (with `ed.undo_push` after the step, or redo has nothing to go to);
result: undo removes the sky with no orphan, redo restores identical counts, one handler. COST: every `default_value` write into the 118-node world tree costs
about 0.27 ms (Blender re-propagates the whole tree on each socket write; a 1-node tree is 0.01 ms), so about 40 writes a frame is about 15 ms. `set_value` skips
unchanged writes; the rest (sun, moon, pole, celestial matrix, planet and cloud vectors written per axis) can shrink by holding vectors in RGB nodes (one write
instead of three) or by reusing nodes. The Meeus moon age search (24 evaluations) is now cached per lunation. Keyframing the 12-hour time fields works (ints, LINEAR).

## [performance] Cloud cost, quality tiers and benchmarking (2026-12-12)
Headless `--background` EEVEE renders are not a viewport proxy: they cost 1.6 s per frame on an integrated Radeon even with no sky. Time real redraws in a GUI
Blender (`bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP')` inside a `temp_override` of the 3D view, shading RENDERED, from an `app.timers` callback). The Nishita world costs
about 50 ms; the cloud layers cost about 1 s because the GPU evaluates every node, disabled or not: "Sun Samples" masks a sample's weight but not its noise, so a
fixed topology means unused samples must be fed Detail 0 (and the warp noise detail capped by it). `World.probe_resolution` (128..4096, default 1024) is the cost of re-baking the
world light probe whenever the sky changes; tier it. Only touch it on owned worlds. A sky that animates every frame is the worst case; a still sky redraws at scene speed.

## [validation] Render cost and checks (2026-12-12)
In the Sky-scene mode an EEVEE background render costs 90 to 190 s per frame on an integrated Radeon (384x216, 4 samples) while the Rendered viewport redraws in about 0.7 s and Cycles CPU takes 5 s: use Cycles for
review sheets. A full moon is 0.5 degrees across, about 2 px at 16 mm: aim a 80 mm camera at it to check it exists. Blender flips `images["Viewer Node"].has_data` by itself, so a datablock diff needs a no-action control run.

## [review] Final review findings worth remembering (2026-12-12)
A regex with several adjacent `\s*` quantifiers backtracks without bound on a failing paste (200 spaces never finished): collapse whitespace before matching. `datetime.fromtimestamp` rejects
negative values on Windows: add timedelta to a UTC epoch datetime. Datablocks shared by name across scenes (a material, an image) get clobbered by the second scene: name them per scene or per size.
A frame handler must never raise (it repeats every frame): catch, print once, keep going. When the Sky scene is the active scene, `context.scene.skyscape` is the Sky scene's own defaults: resolve the user scene first.

## [performance] The world shader recompiled every frame: Nishita sun_rotation is a shader constant (2026-12-12)
Symptom: every timelapse frame cost 300 to 450 ms more than a value change should, on any GPU (CPU-bound, so a fast GPU does not help).
`--debug-gpu-shader-source "WOSkyScape*"` showed the whole world shader (about 0.5 MB of GLSL with the clouds) generated again per frame,
differing only in `cons523`/`cons542`: EEVEE bakes the Nishita/Multiple Scattering node's **`sun_rotation` into the source as a constant**
(sun elevation goes into the precomputed sky texture and uniforms). Fix: keep `sun_rotation` at 0 and put the azimuth in the node's
`texture_mapping.rotation[2]` (a uniform): pixel-identical in EEVEE and Cycles (sign +, checked against the old path with the frame
handler unregistered, or the handler converts the "old" render back). Draft timelapse 640 to 350 ms, Standard 900 to 530 ms per frame (laptop).
Rule: before animating any node *property* (not a socket), diff the dumped shader source across two values; socket `default_value`s are uniforms.
Benchmarking: Python output is lost when a GUI Blender is killed by a timeout (set `PYTHONUNBUFFERED=1`); renders run the frame handler,
so unregister it to render a hand-set state. Unresolved: an **intermittent 70 s / 133 s redraw stall** (OpenGL and Vulkan, both tiers,
with or without the shadow plane, frame 1 to 11, never in the synthetic benchmark). Same run conditions reproduced it four times in a row,
then not at all; window focus was logged as background in the clean runs. Suspects: deferred shader optimization, GPU contention with
another Blender, window occlusion. `scratch/probe8.py` reproduces it when it happens.

## [performance] Every world update recomputes every Nishita node: one sky node, disc masked (2026-12-12)
Measured on a real timelapse (`scratch/probe9.py`, frame_set then redraw, Standard, laptop): changing **only** the Nishita elevation, or **only**
its texture-mapping rotation (a uniform), cost the same as the whole frame (~900 ms vs 355 ms with nothing written). Blender regenerates the
GPU material on any world update and each Nishita node recomputes its sky texture then, whatever changed; earlier, removing the nodes made a
world change cost 54 ms. So the second, disc-less lighting node cost a full recompute per frame. Now one node: rays other than the camera's
get it through `Sky No Disc` (Sun Disc Mask: dot(view, sun) > cos(1.5 x disc radius) -> black). Timelapse frames 2-11: Standard 805 to ~640 ms,
Draft 504 to 389 ms. Renders vs the two-node build: identical toward the sun; scene view max 11/255 on 0.5% of pixels, only in soft leaf
shadows (EEVEE's world-sun extraction no longer sees the bright cone right around the sun). Consequence: routing per-frame values through
Attribute nodes saves only Python (~15 ms) in a timelapse, because the sun moves the Nishita node every frame anyway; it pays off only when
clouds move at a fixed time. Also measured: a bare frame change of the 1,516-object test scene costs 240 ms with no sky at all; turning the
Sun lamp costs ~340 ms (Standard) with or without the shadow plane, and the plane's noise Detail (5 to 0) changes nothing, so cheaper
shadow-plane noise is not a lever (the earlier "plane +200 ms, Detail 0 cuts 60%" was measured before the recompile fix).
Test trap: with one node, the lamp-calibration test must switch the disc back off before measuring the lamp, or it measures disc + lamp
(45.6 vs 21.9). Independent references: a bare Sun lamp of 132 lights a 0.8 grey ground at 45 degrees to 23.65, Blender's own lone Nishita
disc adds 21.5 (`scratch/disc_ref.py`). Render trap: this test scene renders EEVEE frames black with alpha 0 when a fresh 40 km ground and a
far clip are added in background mode (Cycles is fine); not investigated. The intermittent ~70 s stall recurred in about 1 in 5 GUI runs
(frame 2 after the sky was built or its nodes changed), and never with `--log gpu.shader` or `--debug-gpu-shader-source` on: a timing race.

## [performance] Attribute-driven world values: what updates, what costs (2026-12-12)
Spike for a table sky (`Docs/Done/own-sky-table.md`, `scripts/spike_own_sky/`). A View Layer Attribute reading a Scene custom
property: changing it re-renders the Rendered viewport for about 43 ms even with the full cloud graph, but the **world light probe
does not re-bake**, and `scene.update_tag()` does not re-bake it either (and costs 358 ms); only `world.update_tag()` does. Any world
update with the cloud graph costs about 330 ms whatever changed (probe 128: 362 ms, 1024: 762 ms): the cost is the code regeneration
of the 0.5 MB world shader, not the probe. In an **animation render**, a value set by a frame handler (custom property, or a
registered PropertyGroup property set from Python) does **not** reach the render unless the handler also calls `scene.update_tag()`;
with it, frames match fresh stills exactly, world lighting included. Panorama bakes: never bilinear-blend across the horizon (sky about
150, ground about 2: one row came out 7x too bright).

## [color] [nishita] Porting the Nishita sky: Cycles' XYZ is D65, and the single-scattering texture is half a texel off (2026-12-12)
`skyscape/sky/skymodel.py` (numpy port of `intern/sky`) against Cycles renders of a bare node (`scripts/make_sky_reference.py`).
Three surprises. (1) Colour: Blender's OCIO `reference` role is "Linear CIE-XYZ E", but Cycles builds its XYZ-to-RGB matrix through the
`aces_interchange` role (`intern/cycles/util/colorspace.cpp`), i.e. XYZ D65 -> the config's Linear Rec.709 matrix, with no E-to-D65
adaptation. Adapting E to D65 put every channel 6-18% off (red low, blue high) at unchanged luminance; the plain D65 matrix matches the
rendered sun disc to 0.13%. (2) `SKY_single_scattering_precompute_texture` stores row y at elevation pi/2 (y/128 - 1)^2 and column x at
longitude 2 pi x/512 - pi, while the kernel reads texel centres ((y + 0.5), (x + 0.5)): everything is shifted half a texel, up to 0.7
degrees near the zenith. Evaluating the model directly gave ~1% mean and ~5% p99 error (worst with a high sun); reproducing the texel grid
gives 0.01%. The multiple-scattering texture uses texel centres, so it matches directly. (3) Cycles clamps negative channels after adding
disc and sky, so with a reddened disc (sun 0.5 degrees) `disc_on - disc_off` is negative in blue: compare only channels that are > 0 with the
disc on. Render trap: Blender's minimum render size is 4 x 4 (a 3 x 3 request silently renders 4 x 4); use 5 x 5 to have a centre pixel.

## [performance] [numpy] Building the sky table fast: block shapes, not FLOPs, set the speed (2026-12-12)
`skyscape/sky/skytable.py` builds 64 tiles of `sky_radiance` (Task 3 of the own-sky-table plan). Measured on numpy 1.26, Windows,
12 threads. (1) Elementwise ops whose **last axis is tiny and broadcast** (`a[..., None] * nodes8`, `x * fx[..., None]` over 4
channels) run 5-7x slower than the same op with that axis first; put small axes (quadrature nodes, wavelengths) first. (2) **BLAS is
slow at skinny shapes**: `(8,) @ (8, N)` took 160 us where `einsum("j,jn->n")` took 19 us, `(21, 3) @ (3, N)` lost to einsum too;
but `take(idx, axis=0)` of whole 4-float rows is ~5x faster than `take(idx, axis=1)` of a channel-first table. (3) **Threads only pay
with big blocks**: numpy releases the GIL inside its loops, but blocks of 8192 cells gave 1.5x on 8 threads (Python overhead holds
the GIL), 32768 cells gave 3.8x. Some ops do not scale at all in threads (small einsums, a Python loop of in-place ufuncs).
(4) lru_cache does not lock: build one tile first so 8 threads do not all compute the same per-atmosphere cache at once.


## [eevee] [render] [shader] Checking a world in EEVEE: no panoramas, horizon AA, groups cannot take images (2026-12-12)
Met while verifying the sky-table world (own-sky-table Task 4). (1) An **EEVEE equirect panorama in background mode is not the world**:
a bare Nishita world rendered 80 at the zenith where Cycles gives 5.3, flat in azimuth (the table world did the same). Check EEVEE
with perspective cameras; those match the numpy lookup within about 1% away from the horizon. (2) EEVEE's film filter (about 1.5 px)
blends the bright horizon into the first ground rows, so per-pixel relative errors there reach 10x; exclude a few rows around the
horizon (or use Cycles with `filter_width = 0.01`) for numeric checks. (3) A **shader node group has no image input**, so a group that
reads an image is tied to that image: the table lookup is one group per table (`SkyScape Sky Table Lookup <key>`). (4) The negative
control "swap the two tiles fed to the blend" is invisible at sun 20 degrees (neighbouring tiles differ by about 1%); a check at sun
0.5 degrees catches it (7-10% error).
(5) **EEVEE's Linear image interpolation mipmaps** (Cycles never does). An atlas read whose coordinates jump between neighbouring
pixels (the azimuth at the zenith) picks a coarse mip that mixes other tiles: a dark spot straight up (EEVEE/Cycles ratio down to
0.0005). Fix: `Closest` reads at exact texel centres plus the bilinear in nodes (4 taps per tile); EEVEE then matches Cycles within
0.1%. (6) A generated image's `as_pointer()` is not proof it still holds the pixels you wrote: after a file load the blank reloaded
image can reuse the address. Store a probe texel value as an ID property (it survives the save) and compare.


## [render] [handlers] [depsgraph] Animation renders and runtime custom properties: is_job_running is False in background, and any object write hides the bug (2026-12-13)
Met in own-sky-table Task 6. (1) **`bpy.app.is_job_running("RENDER")` is False inside frame handlers of a background render**
(`bpy.ops.render.render(animation=True)` from a script, and so `blender -b -a`): the render runs without a job. Printed per frame:
False on every frame. A "tag only while a render job runs" check never fires there; `handlers.rendering()` also counts
render_init against render_complete/render_cancel. (2) The spike's rule (a raw scene custom property written by a frame handler
reaches an animation render only with `scene.update_tag()`) holds, but **any other depsgraph-tagging write in the same handler also
carries the values**: the compass `rotation_euler` assignment (even to the same value), the lamp, the shadow plane location or a
`world.update_tag()` each made the render follow without the scene tag; so did keyframed settings (the animated scene re-evaluates).
A test of the scene tag must take all of those out (`test_animation_render_follows_the_sun[runtime_only]`), or its negative control
stays green. (3) A test camera's default `clip_end` (100 m) hides a ground seen from hundreds of metres up: the render shows only the
world, and shadow checks read "no shadow". Set `clip_end` for altitude shots.


## [shadow-plane] [test] A shadow-alignment check must use a point sun: the penumbra shifts with the occluder distance (2026-12-13)
Met in own-sky-table Task 5 (`test_shadow_still_lines_up_with_clouds_at_low_sun`). With the lamp's real angular size the alignment
check failed (offset 0.47 against a spread of 2.09) on the old code and the new code alike: the shadow plane at 1500 m stands in
for cloud at about 3000 m with one fixed shift along the central sun direction, so its penumbra is narrower and its soft edge sits
differently than a real cloud's would. That is design behaviour, not a bug. Set `sun.data.angle = 0` in a test that checks the
shadow's **position**; check softness separately, by eye.

## [color] [nishita] A .blend can work in ACEScg: the Sky node follows the working space, a precomputed table does not (2026-12-13)
Met in own-sky-table Task 7. Blender 5.x stores a **working colour space per file** (`bpy.data.colorspace.working_space`); the
owner's test scene `Tester_001.blend` uses **ACEScg** (view ACES 2.0 sRGB). Cycles builds the Sky Texture's XYZ-to-RGB matrix for the
file's working space, so the live Nishita node is right in any file. Until Task 7a the sky table held **linear Rec.709** values (the port used the
Rec.709 matrix; fixed in Task 7a, see the next entry), and an image read as Non-Color is taken as working-space numbers unchanged: in an ACEScg file the sky comes out with
green right and red/blue wrong. Measured with a bare node in that file (aerosol 1): sun -7.4 deg, view 40 deg up, model/node red 0.19,
blue 1.12; sun 3 deg, view 5 deg up, red 1.25, blue 0.72. The reference tests did not catch it because they render in a fresh file
(Linear Rec.709). Any precomputed colour (table, lamp colour) must be converted to the file's working space, and a test needs one
render in a non-default working space.

## [color] [ocio] [test] Working space: the D65 XYZ matrix from the bundled OCIO is Cycles' Sky matrix; dirty images block the switch (2026-12-13)
Met in own-sky-table Task 7a. (1) **Blender's bundled `PyOpenColorIO` (2.5.0) can be imported from add-on code**, and
`GetCurrentConfig()` is Blender's config, with the roles `cie_xyz_d65_interchange` ("Linear CIE-XYZ D65") and `aces_interchange`.
`bpy.data.colorspace.working_space` ("Linear Rec.709", "Linear Rec.2020", "ACEScg") is read-only but is also an OCIO colour space
name. The processor D65 XYZ to that name reproduces the Sky Texture node in an ACEScg file to 0.05% (the route through ACES2065-1
gives the same matrix; the CIE-XYZ E route misses by 10%). `world_nodes.working_space_xyz_to_rgb` uses it, with Blender 5.1's three
matrices as a fallback. (2) **`bpy.ops.wm.set_working_color_space(working_space=..., convert_colors=False)` changes it from a
script, even in background mode**, but it returns `{'CANCELLED'}` with "Can't change working space with modified images, save them
first" while any image is dirty, and **generated images whose pixels were set from Python (the sky table, the star map) are
dirty**. A test must drop them first. **Saving does not help** (checked in the final fix wave, 5.1.1, background): after
`save_as_mainfile`, a second `save_mainfile` and a reopen (the load handler refills the table and star map), both images are still
dirty and the switch is still CANCELLED; a saved file cannot hold a generated image's pixels, so it never clears the flag. What works:
**Remove Sky, switch the working space, Create Sky** (no dirty image left, the switch FINISHES, and the new sky is built in the new space).
(3) The test runner (`run_tests.py`) passes only path arguments to pytest: `-k` and `-s` are dropped. Use node ids.

## [nishita] [sun] Cycles' sun disc is a bottom-to-top ramp cut at the Earth's limb, not one colour (2026-12-13)
Met in own-sky-table Task 7a. `kernel/svm/sky.h` (5.1) draws the disc as `mix(pixel_bottom, pixel_top, y) * limb_darkening` with
`y = (view elevation - sun elevation) / sun_size + 0.5`, only where the view elevation is above `-earth_intersection_angle`, and adds
the sky texture on top. A disc of one colour (the mean of the two pixels) with no cut had the right sum by day but at sunrise
(sun -0.17 deg, 56 m) summed 21% (multiple) / 44% (single scattering) too high and peaked 23% low. Note the **Earth's limb at 56 m
is 0.24 deg below the horizon**, so at altitude 0 a disc half below the horizon is cut in half, and at 56 m it shows a little more.

## [undo] [image] [test] Undo brings a deleted generated image back blank; `ed.undo` runs in background Blender 5.x (2026-12-13)
Met in the own-sky-table final fix wave (review I1). (1) **`bpy.ops.ed.undo_push`, `ed.undo` and `ed.redo` work under
`blender -b` in 5.0.1 and 5.1.1** (FINISHED, data restored; a pytest test can drive them), unlike the 2026-12-11 note above. After
an undo, every Python reference to an ID is stale: re-read `bpy.context.scene`. (2) **A generated image that a step deleted comes
back from the undo step with no pixels**: it regenerates in its generated colour and is **not dirty**, while a generated image
filled from Python is dirty. So `is_dirty` is a free first check for "pixels lost"; a probe texel stored as an ID property settles
a clean image. Nothing runs `load_post` on undo: refill in `undo_post` / `redo_post` (persistent). (3) A lost float table that
stores logs decodes to `exp(0) = 1`, a plausible white sky. Give the image `alpha=True`, `alpha_mode = "CHANNEL_PACKED"` and
`generated_color` alpha 0 (set before the pixels: changing it regenerates the image), fill texels with alpha 1, multiply the
lookup by one tap's alpha: lost reads black, filled renders bit-identically (Cycles and EEVEE, max difference 0.0). (4) Saving the
file does not clear a generated image's dirty flag (see `[color] [ocio]`). (5) A camera at the origin of a factory-startup scene
sits inside the default cube: a black render (a 1.3 KB EXR). Delete the default objects in scratch render scripts.

## [performance] [shadow] [gpu] Procedural noise on a shadow-casting plane can hang the GPU driver (2026-12-23)
Met in the performance pass. The 64 km cloud-shadow plane computed noise in its material. EEVEE runs a transparent caster's shader for
every shadow-map texel it covers, in one GPU job; on the integrated Radeon (Vulkan) that job outlived the Windows driver time-out:
"AMD driver timeout", 3 runs of 3. One texture read per casting layer has not hung since. Measured on the way: (1) View Layer Attribute
nodes in a shadow shader cost as much as the texture reads (203 against 135 ms); values stored as mesh attributes on the plane's
corners do not. (2) Everything equal for the whole layer belongs on the CPU. (3) Driver resets are in the Windows event log
(LiveKernelEvent); test GPU changes with one short run at a time.

## [performance] [eevee] Tagging the scene redraws the shadow maps, whatever changed (2026-12-23)
Changing any scene property, even one nothing reads, makes EEVEE sync again and redraw the sun's shadow maps. In a low wide view over
open ground that costs about 330 ms per step on the laptop with the shadow plane and about 160 ms with it hidden. In an ordinary scene
view a timelapse frame is about 100 ms. The first two redraws after a change can return early: discard them when timing.

## [performance] [test] Custom property writes tag nothing: a benchmark can time the old sky (2026-12-23)
`scene["key"] = value` from Python does not tag the scene, so a redraw shows the old values. Call `scene.update_tag()` (the add-on's
operators, property updates and frame changes already cause it). `scripts/benchmark_viewport.py` had this fault in its direct modes.

## [test] [render] A render runs the frame handler, which resets what a test just wrote (2026-12-23)
`bpy.ops.render.render` fires `frame_change_post`, so the add-on moves the sky to the scene's own time before the pixels are drawn.
A test that wants another cloud clock must change its source (`driver.manual_simulated_seconds`), not call an update first. Symptom:
two renders with different values differ by exactly 0.0.

## [cycles] [performance] Cycles' automatic world light map follows the biggest image in the world (2026-12-23)
With sampling on AUTO, Cycles sized its importance map from the sky table and spent most of a small frame building it: 23.8 s a frame
against 0.9 s with MANUAL 512. Set only on worlds SkyScape owns.

## [ui] [sun-position] The Sun Position add-on's "Sky Texture" list shows every world node (2026-12-23)
The long list of SkyScape entries there was not textures but the nodes of the World's top level (143). They now sit in one group, so
the list has 3.

## [ui] [popup] A popup that stays open between clicks: `wm.call_panel` with `keep_open=True` (2026-12-23)
Operator buttons inside such a popup can be clicked again and again, and its draw runs after each one. The panel needs
`bl_options = {"INSTANCED"}`, or it is listed in the sidebar too. The calendar uses this.

## [ui] [gpu] [test] Drawing over the viewport: what bites (2026-12-23)
(1) `preferences.system.ui_scale` is **0.0 in background Blender**: anything sized by it collapses to a point, so tests need a
stand-in. (2) A draw handler runs for every 3D viewport: compare `context.region.as_pointer()`. (3) After an undo every Python
reference to scene data is stale, and reading one **crashes** Blender (access violation), so look settings up again on every event.
(4) Semi-transparent edges let bright scene objects shine through a panel: mix the colour yourself and draw it opaque.

## [test] [gui] A GUI test script that quits Blender overwrites the user's recovery file (2026-12-23)
`wm.quit_blender` writes `quit.blend` into the shared temp folder, which is what File > Recover > Last Session opens. Give the test
process its own `TEMP` and `TMP`, and leave with `os._exit(0)`.

## [clouds] [sun] Compositing by alpha does not hide the sun disc (2026-12-23)
The owner saw the sun, moon and Milky Way "in front of" the clouds. The order was right; the disc is about 300,000 times brighter than
the sky, so the 5% a 95% opaque stratus lets through was still 5,000 times brighter than the cloud. Clouds now go over the plain sky, and the
light of the disc, moon and stars is added after them, dimmed by `cloud_nodes.celestial_transmittance` (exponential, by cloud kind).
A first formula that used only alpha failed: a 60% dense patch of an overcast has the alpha of cirrus. Test the disc at several seeds.
Measuring trap: switching `image_settings.file_format` to PNG and back to OPEN_EXR leaves `color_depth` at 16, which clips at 65504: set "32".

## [clouds] [horizon] Layers that reach the horizon, and clouds with height (2026-12-24)
The old horizon fade made every layer transparent below 1.1 degrees and thin up to 8.6: by day it passed for haze, but at a Milky Way exposure it was a bright
strip under a solid overcast. A layer is now met on the curved Earth (`rise (2R + rise) / (R z + sqrt((R z)^2 + rise (2R + rise)))`, this form does not cancel in 32-bit
floats), so it reaches the horizon 80 to 340 km away. What the fade had also hidden needs its own answer: (1) far features are smaller than a pixel, so the density
settles to the pattern's mean (closed form of a clamped normal, checked on the noise); (2) gaps close at a slant, because clouds have depth; (3) haze may only
change the cloud's COLOUR, never its alpha, or the stars come back. The light of the stars through far cloud is the mean of the transmittance over the
pattern, not the transmittance of the mean alpha: the latter blacks out every star at a cover of 15%.
Height: the ray reads the field at 1/4/6 heights (Draft/Standard/High) in the layer, thresholded higher toward the top. More than about 0.3 features sideways between two
heights and the silhouette falls apart into stacked plates; a taper linear in height gives cones, the square of the height gives domes. Stretching the pattern in
screen space instead would have separated clouds from their shadows and wind. The heights share the warp of the base (one read each).
The camera's height comes from the scene camera when the sky updates (frame change or any setting), like the shadow plane: the free viewport is not followed.
`run_tests_local.ps1` drops `-k`: select tests by node id. Its summary line is the only proof of a finished run (test names contain "failed").

## [clouds] [hdri] What the photographs showed: blue clouds, and a coverage that was not one (2026-12-24)
Shaded cloud took the colour of the sky behind it, so a nearly solid deck looked like clear sky. A cloud is lit by the whole sky and by the sunlit ground: that sum
(`clouds_runtime`, `skytable.sky_mean`) is grey. Sunlit cloud is now tied to what the Sun lamp gives a white surface, so clouds and scene share one sun.
Coverage: the threshold was a straight line that only fitted near 0.5. A layer set to 0.45 covered 0.16 of the sky and one set to 0.3 covered 0.04, while the Sun strength used the set
value. It now comes from the spread of the noise (inverse normal curve). The Sky Condition recipe had been tuned around the error and had to be redone, by oktas.
Stacking the height reads by alpha built faint edges up to solid cloud (10% became 21 to 31% straight overhead): the densest read is what is seen.
The mean of the sky needs many elevations: in twilight the light is a thin band at the horizon (12 steps were up to 29% off, 48 within 2%).

## [eevee] [panorama] EEVEE renders panoramas only from Blender 5.3 (2026-12-24)
5.0, 5.1 and 5.2 accept `camera.type = "PANO"` with EEVEE and silently render a perspective view. The middle of an equirectangular image is the camera's forward (+Y for rotation 90, 0, 0).

## [clouds] [hdri] Heavy cloud was flat and dark: the density clips, and no light came through (2026-12-24)
About half of a cumulus deck is past full density, so everything computed from the clamped density is one shade there. The density group also gives the sum before the clamp
("Body"), at no extra read: the light that comes through falls with it. How much comes through on average is not free to choose: 25% of the daylight, the figure
`lighting` uses for the ground under an overcast; without it the base was 3 to 4 times too dark for the light on the scene.
Judge clouds at a sensible exposure: at -2 stops by day they look like flat white, at -4 the shading is there. `render_cloud_horizon.py` sets -2 by day.
