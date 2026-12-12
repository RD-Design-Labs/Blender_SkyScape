"""When the Milky Way's bright core is well placed for viewing or photography.

The core is the galactic centre (J2000 RA 266.405, Dec -28.936). A "window" is a stretch of astronomical night
(sun centre below -18 degrees) in which the core is above ``MIN_CORE_ELEVATION_DEG``.

Units: degrees, aware datetimes.
"""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo

from .coords import equatorial_to_horizontal
from .stars import precession_matrix
from .sun import sun_position
from .timeutil import julian_day

GALACTIC_CENTRE_RA_DEG = 266.40499
GALACTIC_CENTRE_DEC_DEG = -28.93617
MIN_CORE_ELEVATION_DEG = 10.0
ASTRONOMICAL_NIGHT_SUN_DEG = -18.0
_UNIX_EPOCH_JD = 2440587.5
_UNIX_EPOCH_DT = datetime(1970, 1, 1, tzinfo=UTC)  # not fromtimestamp: it rejects negative values on Windows


@dataclass(frozen=True)
class MilkyWayWindow:
    start: datetime
    end: datetime
    core_peak_elevation_deg: float


def core_elevation_deg(jd_ut: float, lat_deg: float, lon_deg: float) -> float:
    """Geometric elevation of the galactic centre (precessed from J2000)."""
    ra, dec = math.radians(GALACTIC_CENTRE_RA_DEG), math.radians(GALACTIC_CENTRE_DEC_DEG)
    v = (math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec))
    p = precession_matrix(jd_ut)
    x, y, z = (sum(p[i][k] * v[k] for k in range(3)) for i in range(3))
    ra_d, dec_d = math.degrees(math.atan2(y, x)) % 360.0, math.degrees(math.asin(max(-1.0, min(1.0, z))))
    return equatorial_to_horizontal(ra_d, dec_d, jd_ut, lat_deg, lon_deg)[1]


def _from_jd(jd: float) -> datetime:
    return _UNIX_EPOCH_DT + timedelta(seconds=(jd - _UNIX_EPOCH_JD) * 86400.0)


def milky_way_core_window(day: date, lat_deg: float, lon_deg: float, tz: tzinfo) -> MilkyWayWindow | None:
    """Longest stretch of the night starting on the evening of ``day`` (local noon to the next local noon) with
    astronomical darkness and the core above 10 degrees; ``None`` if the core never gets there."""

    def good(jd: float) -> bool:
        return (
            sun_position(jd, lat_deg, lon_deg, refraction=False).elevation_deg <= ASTRONOMICAL_NIGHT_SUN_DEG
            and core_elevation_deg(jd, lat_deg, lon_deg) >= MIN_CORE_ELEVATION_DEG
        )

    start = julian_day(datetime(day.year, day.month, day.day, 12, tzinfo=tz))
    end = julian_day(datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=tz) + timedelta(hours=12))
    step = 5.0 / 1440.0
    n = round((end - start) / step)
    runs: list[tuple[float, float]] = []
    run_start: float | None = None
    for k in range(n + 1):
        jd = start + k * step
        if good(jd):
            if run_start is None:
                run_start = jd
        elif run_start is not None:
            runs.append((run_start, jd))
            run_start = None
    if run_start is not None:
        runs.append((run_start, start + n * step))
    if not runs:
        return None

    def refine(inside: float, outside: float) -> float:
        for _ in range(30):
            mid = 0.5 * (inside + outside)
            if good(mid):
                inside = mid
            else:
                outside = mid
        return inside

    first, last = max(runs, key=lambda r: r[1] - r[0])
    first_edge = refine(first, first - step) if first > start else first
    last_edge = refine(last - step, last) if last < end else last - step
    samples = [first_edge + (last_edge - first_edge) * k / 40.0 for k in range(41)]
    peak = max(core_elevation_deg(jd, lat_deg, lon_deg) for jd in samples)
    return MilkyWayWindow(_from_jd(first_edge).astimezone(tz), _from_jd(last_edge).astimezone(tz), peak)
