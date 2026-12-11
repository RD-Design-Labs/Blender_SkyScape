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
import urllib.request
from datetime import UTC, date, datetime, timedelta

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


# ---- Solar events (plan Task 4) -------------------------------------------------------------------------

EVENT_DATES = [date(2026, 3, 20), date(2026, 6, 21), date(2026, 9, 5), date(2026, 12, 21)]
# Event name -> (sun centre elevation in degrees, "rise" or "set", PyEphem search direction)
HORIZON_EVENTS = {
    "astro_dawn": (-18.0, "rise"), "nautical_dawn": (-12.0, "rise"), "civil_dawn": (-6.0, "rise"),
    "blue_hour_morning_start": (-8.0, "rise"), "golden_hour_morning_start": (-4.0, "rise"),
    "sunrise": (-0.833, "rise"), "golden_hour_morning_end": (6.0, "rise"),
    "golden_hour_evening_start": (6.0, "set"), "sunset": (-0.833, "set"),
    "golden_hour_evening_end": (-4.0, "set"), "blue_hour_evening_end": (-8.0, "set"),
    "civil_dusk": (-6.0, "set"), "nautical_dusk": (-12.0, "set"), "astro_dusk": (-18.0, "set"),
}
WINDOW_HOURS = 12.1  # crossings lie between the antitransit and the transit, 12 h either side of it


def _iso(d: ephem.Date | None) -> str | None:
    return None if d is None else d.datetime().strftime("%Y-%m-%dT%H:%M:%S")


def event_rows() -> list[dict]:
    rows = []
    for place, (lat, lon) in PLACES.items():
        offset = round(lon / 15.0)
        for day in EVENT_DATES:
            local_noon_utc = datetime(day.year, day.month, day.day, 12) - timedelta(hours=offset)
            obs = observer(lat, lon, local_noon_utc)
            sun = ephem.Sun()
            prev_t, next_t = obs.previous_transit(sun), obs.next_transit(sun)
            noon = prev_t if abs(prev_t - obs.date) <= abs(next_t - obs.date) else next_t
            events = {"solar_noon": _iso(noon)}
            obs.date = noon
            events["solar_midnight"] = _iso(obs.previous_antitransit(sun))
            for name, (horizon, kind) in HORIZON_EVENTS.items():
                obs.date = noon
                obs.horizon = str(horizon)
                try:
                    found = obs.previous_rising(sun, use_center=True) if kind == "rise" else obs.next_setting(sun, use_center=True)
                except (ephem.AlwaysUpError, ephem.NeverUpError):
                    found = None
                if found is not None and abs(found - noon) * 24.0 > WINDOW_HOURS:
                    found = None
                events[name] = _iso(found)
            rows.append({"place": place, "lat_deg": lat, "lon_deg": lon, "date": day.isoformat(),
                         "utc_offset_hours": offset, "pyephem": events, "usno": usno_sun(lat, lon, day, offset)})
    return rows


def usno_sun(lat: float, lon: float, day: date, offset: int) -> dict:
    """Official US Naval Observatory sun data (minute resolution, local time at the given whole-hour offset)."""
    url = f"https://aa.usno.navy.mil/api/rstt/oneday?date={day.isoformat()}&coords={lat},{lon}&tz={offset}"
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.load(resp)["properties"]["data"]
    names = {"Begin Civil Twilight": "civil_dawn", "Rise": "sunrise", "Upper Transit": "solar_noon",
             "Set": "sunset", "End Civil Twilight": "civil_dusk"}
    out = dict.fromkeys(names.values())
    for item in data["sundata"]:
        if item["phen"] in names:
            out[names[item["phen"]]] = item["time"]
    return out

# ---- Moon (plan Task 6) ---------------------------------------------------------------------------------

AU_KM = 149597870.7
MOON_EVENT_PLACES = ["Seattle", "Quito", "Sydney", "Longyearbyen"]
# (place, first date, number of consecutive days): spread through 2026, plus a month at 78N where days lack events.
MOON_EVENT_RUNS = [("Seattle", date(2026, 3, 1), 6), ("Quito", date(2026, 7, 10), 6), ("Sydney", date(2026, 11, 1), 6),
                   ("Longyearbyen", date(2026, 1, 1), 6), ("Longyearbyen", date(2026, 6, 1), 30),
                   ("Longyearbyen", date(2026, 12, 1), 30)]


def _limb_angle(moon: ephem.Moon, sun: ephem.Sun) -> float:
    """Position angle of the bright limb from the PyEphem geocentric places (Meeus 48.5), degrees 0-360."""
    a0, d0, a, d = sun.g_ra, sun.g_dec, moon.g_ra, moon.g_dec
    return math.degrees(math.atan2(math.cos(d0) * math.sin(a0 - a),
                                   math.sin(d0) * math.cos(d) - math.cos(d0) * math.sin(d) * math.cos(a0 - a))) % 360.0


def make_moon() -> dict:
    rows = []
    for place, (lat, lon) in PLACES.items():
        for iso in INSTANTS:
            when = datetime.fromisoformat(iso)
            obs = observer(lat, lon, when)
            moon, sun = ephem.Moon(obs), ephem.Sun(obs)
            geo = ephem.Moon(obs.date)  # no observer: geocentric distance and size
            rows.append({
                "place": place, "lat_deg": lat, "lon_deg": lon, "utc": iso, "jd_ut": jd_ut(when),
                "azimuth_deg": math.degrees(moon.az), "elevation_deg": math.degrees(moon.alt),
                "illuminated_fraction": moon.phase / 100.0, "distance_km": geo.earth_distance * AU_KM,
                "angular_diameter_deg": geo.size / 3600.0, "bright_limb_angle_deg": _limb_angle(moon, sun),
                "last_new_moon_utc": _iso(ephem.previous_new_moon(obs.date)),
            })
    phases = {"full": [], "new": []}
    d = ephem.Date("2026/01/01")
    for kind, fn in (("full", ephem.next_full_moon), ("new", ephem.next_new_moon)):
        t = d
        while True:
            t = fn(t)
            if t.datetime().year > 2026:
                break
            moon = ephem.Moon(t)
            phases[kind].append({"utc": _iso(t), "distance_km": moon.earth_distance * AU_KM})
    return {"header": header("Topocentric geometric az/el (pressure 0); geocentric distance; phase from PyEphem."),
            "rows": rows, "phases_2026": phases, "events": moon_event_rows()}


def moon_event_rows() -> list[dict]:
    """Rise, set and transit for whole local days (fixed whole-hour UTC offset); None when absent that day."""
    rows = []
    for place, first, count in MOON_EVENT_RUNS:
        lat, lon = PLACES[place]
        offset = round(lon / 15.0)
        for k in range(count):
            day = first + timedelta(days=k)
            start = datetime(day.year, day.month, day.day) - timedelta(hours=offset)
            end = start + timedelta(days=1)
            obs = observer(lat, lon, start)
            obs.horizon = "-0.5667"
            moon = ephem.Moon()
            found = {}
            for name, fn in (("moonrise", obs.next_rising), ("moonset", obs.next_setting), ("transit", obs.next_transit)):
                obs.date = start.strftime("%Y/%m/%d %H:%M:%S")
                try:
                    t = fn(moon)
                except (ephem.AlwaysUpError, ephem.NeverUpError):
                    t = None
                if t is not None and t.datetime() >= end:
                    t = None
                found[name] = _iso(t)
            rows.append({"place": place, "lat_deg": lat, "lon_deg": lon, "date": day.isoformat(),
                         "utc_offset_hours": offset, **found})
    return rows

# ---- Planets (plan Task 7) ------------------------------------------------------------------------------

def make_planets() -> dict:
    rows = []
    for place, (lat, lon) in PLACES.items():
        for iso in INSTANTS:
            when = datetime.fromisoformat(iso)
            obs = observer(lat, lon, when)
            for name in ("venus", "mars", "jupiter", "saturn"):
                body = getattr(ephem, name.capitalize())(obs)
                rows.append({
                    "planet": name, "place": place, "lat_deg": lat, "lon_deg": lon, "utc": iso, "jd_ut": jd_ut(when),
                    "ra_deg": math.degrees(body.g_ra), "dec_deg": math.degrees(body.g_dec), "magnitude": body.mag,
                    "azimuth_deg": math.degrees(body.az), "elevation_deg": math.degrees(body.alt),
                })
    return {"header": header("Geocentric apparent RA/Dec of date; topocentric geometric az/el (pressure 0); V magnitude."),
            "rows": rows}

# ---- Stars (plan Task 8) --------------------------------------------------------------------------------

REFERENCE_STARS = ["Sirius", "Polaris", "Vega", "Arcturus", "Betelgeuse", "Antares"]


def make_stars() -> dict:
    """Apparent az/el of well-known stars from J2000 catalog places, to pin the sky rotation matrix."""
    rows = []
    for place, (lat, lon) in PLACES.items():
        for iso in INSTANTS:
            when = datetime.fromisoformat(iso)
            obs = observer(lat, lon, when)
            for name in REFERENCE_STARS:
                star = ephem.star(name)
                star.compute(obs)
                rows.append({
                    "star": name, "place": place, "lat_deg": lat, "lon_deg": lon, "utc": iso, "jd_ut": jd_ut(when),
                    "ra2000_deg": math.degrees(star.a_ra), "dec2000_deg": math.degrees(star.a_dec),
                    "magnitude": star.mag, "azimuth_deg": math.degrees(star.az), "elevation_deg": math.degrees(star.alt),
                })
    return {"header": header("J2000 catalog RA/Dec (a_ra, a_dec); apparent topocentric az/el, pressure 0."), "rows": rows}


def main() -> None:
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "sun_reference.json"), "w", encoding="utf-8") as fh:
        json.dump(make_sun(), fh, indent=1)
    print("wrote tests/data/sun_reference.json")
    note = ("pyephem: UTC ISO times, sun centre crossing the stated elevation, no refraction. usno: official "
            "aa.usno.navy.mil/api/rstt/oneday, local HH:MM at utc_offset_hours; null where the event does not occur.")
    with open(os.path.join(DATA, "solar_events_reference.json"), "w", encoding="utf-8") as fh:
        json.dump({"header": header(note), "rows": event_rows()}, fh, indent=1)
    print("wrote tests/data/solar_events_reference.json")
    with open(os.path.join(DATA, "moon_reference.json"), "w", encoding="utf-8") as fh:
        json.dump(make_moon(), fh, indent=1)
    print("wrote tests/data/moon_reference.json")
    with open(os.path.join(DATA, "planet_reference.json"), "w", encoding="utf-8") as fh:
        json.dump(make_planets(), fh, indent=1)
    print("wrote tests/data/planet_reference.json")
    with open(os.path.join(DATA, "star_reference.json"), "w", encoding="utf-8") as fh:
        json.dump(make_stars(), fh, indent=1)
    print("wrote tests/data/star_reference.json")


if __name__ == "__main__":
    main()
