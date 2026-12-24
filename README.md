# SkyScape

Realistic **Earth** skies for Blender, without the fuss. Pick a place on the map or search a city, set the
date and time (or jump to golden hour, blue hour, a solstice), and get matching sun, sky, clouds, moon and
stars, with the light tinted, scaled and softened correctly. Built for timelapses: clouds drift with the wind
and the light follows the sun, with no keyframing.

**Status: 0.1.1.** Usable end to end; visual refinement is ongoing (see [CHANGELOG.md](CHANGELOG.md)).

## Install
Download the extension zip (or build it, see below), then in Blender: Edit > Preferences > Get Extensions > the drop-down
(top right) > Install from Disk. Enable **SkyScape**. The panel is in the 3D Viewport sidebar (press N), tab **SkyScape**.

## Quick start
1. Open the SkyScape tab and press **Create Sky**. A separate "SkyScape Sky" scene is shown behind your scene (Background Set) with a Sun light; your own scene is not edited.
2. **Place:** search a city (offline), paste coordinates, open the map, or (optional) look a place up online.
3. **Time:** pick the date on a calendar and drag the hands of the clock, or pick an event: sunrise, golden hour, blue hour, a solstice, a full moon.
4. **Sky:** drag the Sky Condition slider from clear to overcast; the seed changes the cloud pattern. Quality (Draft, Standard, High) trades speed for detail.
5. **Timelapse:** press Timelapse in the Time panel, then set a Start Time and an End Time or pick a span (sunrise to sunset, Milky Way night, ...); the clouds drift with the wind.
6. **Remove Sky** puts your scene back exactly as it was.

SkyScape outputs physical light and does no exposure: set your camera or view exposure yourself.

## Sharing files and render farms
The sky is computed by SkyScape when a file opens; the computed sky is not stored in the .blend. **Whoever opens or renders the
file (a collaborator, a render farm) needs SkyScape installed and enabled**, or the sky renders black and does not follow the
timeline. The same goes for a SkyScape scene appended or linked from another file: press
**Update Sky** once after bringing it in.

## Changing the working colour space
Blender refuses to change a file's working colour space (Render Properties > Color Management) while the file has a SkyScape sky:
SkyScape's computed images count as modified images, and saving the file does not change that. To switch: **Remove Sky**, change
the working space, then **Create Sky** again (your settings are kept); the new sky is computed in the new working space.

## Build from source
```
blender --command extension build --source-dir skyscape --output-dir dist
```

- Blender 5.0 or later, EEVEE (realtime) and Cycles.
- Free and open source, GPL-3.0-or-later. See [LICENSE](LICENSE).
- Design: [Docs/superpowers/specs/2026-12-11-skyscape-design.md](Docs/superpowers/specs/2026-12-11-skyscape-design.md)

## Data sources and credits
Everything below ships inside the add-on (about 0.5 MB of data); nothing is downloaded at run time except the optional online city lookup and the optional high-resolution Milky Way.

- **Cities:** [GeoNames](https://www.geonames.org/) (`cities15000`, `admin1CodesASCII`), licensed CC BY 4.0: cities of at
  least 100,000 people plus national capitals, in `skyscape/data/cities.csv.gz`, built by `scripts/build_city_db.py`.

- **Stars:** Yale Bright Star Catalogue, 5th revised edition (Hoffleit and Warren, 1991; CDS catalogue V/50), public
  domain, 9,096 stars with J2000 position, V magnitude and B-V. Fetched as `bsc5.dat` from the Harvard CfA
  mirror (<http://tdc-www.harvard.edu/catalogs/bsc5.dat.gz>) and packed into `skyscape/data/stars.bin` by `scripts/build_star_catalog.py`.
- **Milky Way:** NASA/Goddard Space Flight Center Scientific Visualization Studio, "Deep Star Maps 2020"
  (<https://svs.gsfc.nasa.gov/4851/>), `starmap_2020_4k_print.jpg` (1024x512, celestial coordinates; shipped as `skyscape/data/milkyway.jpg`), public
  domain. Credit: NASA/GSFC SVS; Gaia DR2: ESA/Gaia/DPAC; Hipparcos and Tycho catalogues (ESA).
- **High-resolution Milky Way (optional, downloaded only when you press the button):** `milkyway_2020_8k.exr` (137 MB) from the same
  "Deep Star Maps 2020" (<https://science.nasa.gov/svs/deep-star-maps-2020>). Credit: NASA/GSFC SVS, Ernie Wright (USRA); Gaia DR2: ESA/Gaia/DPAC.
- **Moon:** NASA/Goddard Space Flight Center Scientific Visualization Studio, "CGI Moon Kit"
  (<https://svs.gsfc.nasa.gov/4720/>), `lroc_color_poles_1k.jpg` (1024x512, equirectangular colour map; shipped as `skyscape/data/moon.jpg`), public domain.
  Credit: NASA/GSFC/Arizona State University (LROC).
- **Time zones:** IANA tz database (public domain), compiled files from the `tzdata` Python package, in
  `skyscape/data/zoneinfo/`.
- **Online city lookup (optional, off unless you press the button):** [Open-Meteo geocoding API](https://open-meteo.com/en/docs/geocoding-api)
  (data from GeoNames, CC BY 4.0). Only the text you typed is sent.
- **Sky model:** `skyscape/sky/skymodel.py` is a numpy port of Blender's Nishita sky (Blender 5.1, `blender-v5.1-release`, read on
  projects.blender.org): `intern/sky/source/sky_single_scattering.cpp` (Apache-2.0; the 2020 "Nishita improved" model),
  `intern/sky/source/sky_multiple_scattering.cpp` (MIT, Fernando García Liñán, 2022), `intern/sky/source/sky_math.h`, and the
  Cycles parts that read the sky (`intern/cycles/kernel/svm/sky.h`, `intern/cycles/scene/shader_nodes.cpp`, `scene/image_sky.cpp`,
  `util/colorspace.cpp`; Apache-2.0). Credit: the Blender Foundation and contributors. Both licences are compatible with SkyScape's
  GPL-3.0-or-later; the module docstring lists exactly what was ported.
- **Astronomy:** the algorithms are from Jean Meeus, *Astronomical Algorithms*; tests are checked against PyEphem and the US Naval Observatory (dev only, not shipped).

## Development
See [CLAUDE.md](CLAUDE.md) for conventions and [Docs/05_Testing.md](Docs/05_Testing.md) for running the tests.
