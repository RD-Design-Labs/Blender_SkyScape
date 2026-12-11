"""Generate independent astronomy reference data for the tests. DEV-ONLY: never imported by the add-on.

    python -m pip install ephem
    python scripts/make_astro_reference.py

Uses PyEphem (libastro), whose solar, lunar and planetary theories are independent of the Meeus
formulas the add-on implements. Positions are *geometric*: refraction is switched off (pressure 0),
and PyEphem applies nutation and aberration, so they are comparable to Meeus "apparent" place.
Output goes to ``tests/data/`` with the tool version and generation date in each file.
"""

import json
import math
import os
from datetime import UTC, datetime

import ephem

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "tests", "data")

PLACES = {
    "Seattle": (47.6062, -122.3321),
    "Quito": (-0.1807, -78.4678),
    "Sydney": (-33.8688, 151.2093),
    "Reykjavik": (64.1466, -21.9426),
    "Longyearbyen": (78.2232, 15.6267),
    "Auckland": (-36.8485, 174.7633),
}

# UTC instants: eight spread over 2026, then three in years where the lunar node phase makes nutation
# peak (2011-02, 2020-05, 2029-09) so a missing nutation term shows up. Day and night at different places.
INSTANTS = [
    "2026-01-05T03:17:00",
    "2026-02-18T12:40:00",
    "2026-03-20T09:05:00",
    "2026-04-30T21:30:00",
    "2026-06-21T14:00:00",
    "2026-08-12T06:45:00",
    "2026-10-03T18:20:00",
    "2026-12-21T23:10:00",
    "2011-02-10T14:00:00",
    "2020-05-27T09:30:00",
    "2029-09-26T01:00:00",
]


def observer(lat_deg: float, lon_deg: float, when: datetime) -> ephem.Observer:
    obs = ephem.Observer()
    obs.lat, obs.lon = str(lat_deg), str(lon_deg)
    obs.elevation = 0
    obs.pressure = 0  # no refraction
    obs.date = when.strftime("%Y/%m/%d %H:%M:%S")
    return obs


def jd_ut(when: datetime) -> float:
    return 2440587.5 + when.replace(tzinfo=UTC).timestamp() / 86400.0


def header(tool_note: str) -> dict:
    return {
        "tool": f"PyEphem {ephem.__version__}",
        "note": tool_note,
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
    }


def make_sun() -> dict:
    rows = []
    for place, (lat, lon) in PLACES.items():
        for iso in INSTANTS:
            when = datetime.fromisoformat(iso)
            obs = observer(lat, lon, when)
            sun = ephem.Sun(obs)
            rows.append(
                {
                    "place": place,
                    "lat_deg": lat,
                    "lon_deg": lon,
                    "utc": iso,
                    "jd_ut": jd_ut(when),
                    "azimuth_deg": math.degrees(sun.az),
                    "elevation_deg": math.degrees(sun.alt),
                    "declination_deg": math.degrees(sun.g_dec),
                    "right_ascension_deg": math.degrees(sun.g_ra),
                    "distance_au": sun.earth_distance,
                }
            )
    return {"header": header("Geometric (pressure 0) topocentric az/el; geocentric apparent RA/Dec of date."), "rows": rows}


def main() -> None:
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "sun_reference.json"), "w", encoding="utf-8") as fh:
        json.dump(make_sun(), fh, indent=1)
    print("wrote tests/data/sun_reference.json")


if __name__ == "__main__":
    main()
