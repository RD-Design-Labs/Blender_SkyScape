"""Daily solar events for a place: dawn, sunrise, golden and blue hour, noon, sunset, dusk, midnight.

Every event is a moment the sun's centre crosses a fixed elevation (spec S5.3):

    astronomical -18, nautical -12, civil -6, blue hour -8 to -4, golden hour -4 to +6,
    sunrise/sunset -0.833 (refraction plus the sun's radius).

An event that does not happen (polar day or night, or a twilight that never reaches that depth) is ``None``,
never an error. Morning events lie between the preceding solar midnight and solar noon, evening events between
noon and the following solar midnight, so a late sunset after local midnight still belongs to its own day.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Literal

from .solartime import solar_to_utc
from .sun import sun_position
from .timeutil import julian_day

DayStatus = Literal["normal", "polar_day", "polar_night"]

SUNRISE_ELEVATION_DEG = -0.833
_UNIX_EPOCH_JD = 2440587.5
_UNIX_EPOCH_DT = datetime(1970, 1, 1, tzinfo=UTC)  # not fromtimestamp: it rejects negative values on Windows


@dataclass(frozen=True)
class SolarEvents:
    """Event times as aware datetimes in the requested zone, or ``None`` when the event does not occur."""

    solar_midnight: datetime | None  # the one just before this day's solar noon
    astro_dawn: datetime | None
    nautical_dawn: datetime | None
    blue_hour_morning_start: datetime | None  # sun at -8
    civil_dawn: datetime | None
    golden_hour_morning_start: datetime | None  # sun at -4 (blue hour ends)
    sunrise: datetime | None
    golden_hour_morning_end: datetime | None  # sun at +6
    solar_noon: datetime | None
    golden_hour_evening_start: datetime | None  # sun at +6
    sunset: datetime | None
    civil_dusk: datetime | None
    golden_hour_evening_end: datetime | None  # sun at -4 (blue hour starts)
    blue_hour_evening_end: datetime | None  # sun at -8
    nautical_dusk: datetime | None
    astro_dusk: datetime | None
    status: DayStatus
    day_length_hours: float | None  # sunset minus sunrise; None for polar day or night


def _from_jd(jd: float) -> datetime:
    return _UNIX_EPOCH_DT + timedelta(seconds=(jd - _UNIX_EPOCH_JD) * 86400.0)


def _crossing(elevation: Callable[[float], float], jd_lo: float, jd_hi: float, threshold: float, rising: bool) -> float | None:
    """Julian day where the (monotonic) elevation crosses ``threshold`` between the two moments, else None."""
    f_lo, f_hi = elevation(jd_lo) - threshold, elevation(jd_hi) - threshold
    if not ((f_lo < 0.0 < f_hi) if rising else (f_lo > 0.0 > f_hi)):
        return None
    lo, hi = jd_lo, jd_hi
    for _ in range(40):  # 12 hours / 2**40 is well under a microsecond
        mid = 0.5 * (lo + hi)
        if (elevation(mid) - threshold < 0.0) == rising:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def solar_events(day: date, lat_deg: float, lon_deg: float, tz: tzinfo) -> SolarEvents:
    """Solar events for the local calendar ``day`` in zone ``tz`` (the transit nearest local noon)."""

    def elevation(jd: float) -> float:
        return sun_position(jd, lat_deg, lon_deg, refraction=False).elevation_deg

    local_noon = datetime(day.year, day.month, day.day, 12, tzinfo=tz)
    candidates = [(solar_to_utc(day + timedelta(days=k), 12.0, lon_deg), day + timedelta(days=k)) for k in (-1, 0, 1)]
    noon, noon_solar_date = min(candidates, key=lambda c: abs(c[0] - local_noon))
    midnight_before = solar_to_utc(noon_solar_date, 0.0, lon_deg)
    midnight_after = solar_to_utc(noon_solar_date + timedelta(days=1), 0.0, lon_deg)
    jd_before, jd_noon, jd_after = (julian_day(t) for t in (midnight_before, noon, midnight_after))

    def at(threshold: float, morning: bool) -> datetime | None:
        if morning:
            jd = _crossing(elevation, jd_before, jd_noon, threshold, rising=True)
        else:
            jd = _crossing(elevation, jd_noon, jd_after, threshold, rising=False)
        return None if jd is None else _from_jd(jd).astimezone(tz)

    sunrise, sunset = at(SUNRISE_ELEVATION_DEG, True), at(SUNRISE_ELEVATION_DEG, False)
    if min(elevation(jd_before), elevation(jd_after)) >= SUNRISE_ELEVATION_DEG:
        status: DayStatus = "polar_day"
    elif elevation(jd_noon) <= SUNRISE_ELEVATION_DEG:
        status = "polar_night"
    else:
        status = "normal"
    day_length = None if sunrise is None or sunset is None else (sunset - sunrise).total_seconds() / 3600.0

    return SolarEvents(
        solar_midnight=midnight_before.astimezone(tz),
        astro_dawn=at(-18.0, True),
        nautical_dawn=at(-12.0, True),
        blue_hour_morning_start=at(-8.0, True),
        civil_dawn=at(-6.0, True),
        golden_hour_morning_start=at(-4.0, True),
        sunrise=sunrise,
        golden_hour_morning_end=at(6.0, True),
        solar_noon=noon.astimezone(tz),
        golden_hour_evening_start=at(6.0, False),
        sunset=sunset,
        civil_dusk=at(-6.0, False),
        golden_hour_evening_end=at(-4.0, False),
        blue_hour_evening_end=at(-8.0, False),
        nautical_dusk=at(-12.0, False),
        astro_dusk=at(-18.0, False),
        status=status,
        day_length_hours=day_length,
    )
