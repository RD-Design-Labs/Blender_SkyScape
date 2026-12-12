"""Generate FRESH reference data for Task 21 (three places and dates not used by the earlier reference files). DEV-ONLY.

    python scripts/make_validation_reference.py

Positions come from PyEphem (independent of the add-on's Meeus code); sunrise, sunset, civil twilight and transit
come from the US Naval Observatory API (the only network use, public city coordinates only). Output:
``tests/data/validation_reference.json`` with tool versions and the generation date.
"""

import json
import math
import os
import sys
from datetime import UTC, date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ephem
from make_astro_reference import jd_ut, observer, usno_sun

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACES = {"Cape Town": (-33.9249, 18.4241, 2), "Mumbai": (19.0760, 72.8777, 5), "Anchorage": (61.2181, -149.9003, -9)}
INSTANTS = ["2026-05-09T04:10:00", "2026-07-30T13:25:00", "2026-09-17T22:40:00", "2026-11-04T08:05:00",
            "2027-02-12T16:50:00", "2027-04-25T01:15:00"]
DATES = [date(2026, 5, 9), date(2026, 8, 30), date(2027, 1, 14)]

rows = []
for place, (lat, lon, _off) in PLACES.items():
    for iso in INSTANTS:
        when = datetime.fromisoformat(iso)
        obs = observer(lat, lon, when)
        sun, moon = ephem.Sun(obs), ephem.Moon(obs)
        rows.append({"place": place, "lat_deg": lat, "lon_deg": lon, "utc": iso, "jd_ut": jd_ut(when),
                     "sun_azimuth_deg": math.degrees(sun.az), "sun_elevation_deg": math.degrees(sun.alt),
                     "moon_azimuth_deg": math.degrees(moon.az), "moon_elevation_deg": math.degrees(moon.alt),
                     "moon_illuminated_fraction": moon.phase / 100.0})
events = []
events.extend(
    {"place": place, "lat_deg": lat, "lon_deg": lon, "date": day.isoformat(), "utc_offset_hours": off,
     "usno": usno_sun(lat, lon, day, off)}
    for place, (lat, lon, off) in PLACES.items()
    for day in DATES
)
out = {"header": {"tool": f"PyEphem {ephem.__version__}; USNO aa.usno.navy.mil rstt API",
                  "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
                  "note": "Geometric (pressure 0) topocentric az/el; USNO times are local minutes at the whole-hour offset."},
       "rows": rows, "events": events}
with open(os.path.join(ROOT, "tests", "data", "validation_reference.json"), "w", encoding="utf-8") as fh:
    json.dump(out, fh, indent=1)
print(len(rows), "position rows,", len(events), "event rows")
