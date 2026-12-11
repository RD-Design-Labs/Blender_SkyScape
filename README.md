# SkyScape

Realistic **Earth** skies for Blender, without the fuss. Pick a place on the map or search a city, set the
date and time (or jump to golden hour, blue hour, a solstice), and get matching sun, sky, clouds, moon and
stars, with the light tinted, scaled and softened correctly. Built for timelapses: clouds drift with the wind
and the light follows the sun, with no keyframing.

**Status: pre-alpha, in design/early implementation.** Nothing here is usable yet.

- Blender 5.0 or later, EEVEE (realtime) and Cycles.
- Free and open source, GPL-3.0-or-later. See [LICENSE](LICENSE).
- Design: [Docs/superpowers/specs/2026-12-11-skyscape-design.md](Docs/superpowers/specs/2026-12-11-skyscape-design.md)

## Data sources and credits
*(Filled in as data is bundled: map provider.)*

- **Cities:** [GeoNames](https://www.geonames.org/) (`cities15000`, `admin1CodesASCII`), licensed CC BY 4.0: cities of at
  least 100,000 people plus national capitals, in `skyscape/data/cities.csv.gz`, built by `scripts/build_city_db.py`.

- **Stars:** Yale Bright Star Catalogue, 5th revised edition (Hoffleit and Warren, 1991; CDS catalogue V/50), public
  domain, 9,096 stars with J2000 position, V magnitude and B-V. Fetched as `bsc5.dat` from the Harvard CfA
  mirror (<http://tdc-www.harvard.edu/catalogs/bsc5.dat.gz>) and packed by `scripts/build_star_catalog.py`.
- **Milky Way:** NASA/Goddard Space Flight Center Scientific Visualization Studio, "Deep Star Maps 2020"
  (<https://svs.gsfc.nasa.gov/4851/>), `starmap_2020_4k_print.jpg` (1024x512, celestial coordinates), public
  domain. Credit: NASA/GSFC SVS; Gaia DR2: ESA/Gaia/DPAC; Hipparcos and Tycho catalogues (ESA).
- **Moon:** NASA/Goddard Space Flight Center Scientific Visualization Studio, "CGI Moon Kit"
  (<https://svs.gsfc.nasa.gov/4720/>), `lroc_color_poles_1k.jpg` (1024x512, equirectangular colour map, public domain).
  Credit: NASA/GSFC/Arizona State University (LROC).
- **Time zones:** IANA tz database (public domain), compiled files from the `tzdata` Python package, in
  `skyscape/data/zoneinfo/`.

## Development
See [CLAUDE.md](CLAUDE.md) for conventions and [Docs/05_Testing.md](Docs/05_Testing.md) for running the tests.
