"""Timelapse mapping: scene frame to simulated UTC time, with pacing. Pure Python, no bpy.

A timelapse maps a frame range onto a stretch of simulated time. Three pacings (spec S5.4):

* ``linear_time``: frames are evenly spaced in time.
* ``linear_shadow_angle`` (default): frames are evenly spaced in the sun's azimuth, so shadows sweep at a steady
  rate. The pacing weight is the sun's azimuth rate clamped to 4 to 40 degrees per hour. The floor keeps slow
  stretches (night, a sun that barely changes azimuth) from vanishing, and the cap is what makes a near-zenith
  pass safe: there the azimuth swings through up to 180 degrees in minutes, and without a cap nearly every frame
  would be spent in those minutes. With the cap the mapping stays finite, strictly increasing and close to linear
  time there. Within the clamp (Seattle at any season) the azimuth steps are even.
* ``dwell``: slows near sunrise, solar noon and sunset (a Gaussian weight of 4x peak, 45 minutes wide) so the
  highlights get more frames and the stretches between pass faster.

``simulated_seconds_at_frame`` is separate and always linear in the frame number: it drives the cloud wind clock,
so clouds drift at a steady rate whatever the sun is doing and travel the correct distance (wind speed times the
whole simulated span) over the timelapse.

Units: seconds, degrees, UTC datetimes.
"""

import bisect
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Literal

from .astro.events import solar_events
from .astro.sun import sun_position
from .astro.timeutil import julian_day

Pacing = Literal["linear_time", "linear_shadow_angle", "dwell"]
PACINGS: tuple[str, ...] = ("linear_time", "linear_shadow_angle", "dwell")

MIN_AZIMUTH_RATE_DEG_PER_H = 4.0
MAX_AZIMUTH_RATE_DEG_PER_H = 40.0
DWELL_PEAK_EXTRA = 3.0  # weight at a highlight is 1 + this
DWELL_SIGMA_S = 45 * 60.0
_MAX_TABLE_CELLS = 20000
_MIN_TABLE_CELLS = 64
_TARGET_CELL_SECONDS = 120.0


@dataclass(frozen=True)
class TimelapseSpec:
    start_utc: datetime
    end_utc: datetime
    frame_start: int
    frame_end: int
    pacing: Pacing = "linear_shadow_angle"

    def __post_init__(self) -> None:
        for name in ("start_utc", "end_utc"):
            value = getattr(self, name)
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be an aware datetime")
        if self.end_utc <= self.start_utc:
            raise ValueError("end_utc must be after start_utc")
        if self.frame_end <= self.frame_start:
            raise ValueError("frame_end must be after frame_start")
        if self.pacing not in PACINGS:
            raise ValueError(f"unknown pacing {self.pacing!r}")


def _fraction(spec: TimelapseSpec, frame: float) -> float:
    """Position in the timelapse, 0 at the first frame to 1 at the last; frames outside the range are held."""
    return min(max((frame - spec.frame_start) / (spec.frame_end - spec.frame_start), 0.0), 1.0)


def simulated_seconds_at_frame(spec: TimelapseSpec, frame: float) -> float:
    """Simulated seconds since ``start_utc`` for the cloud wind clock: linear in the frame, whatever the pacing."""
    return _fraction(spec, frame) * (spec.end_utc - spec.start_utc).total_seconds()


def _wrap180(angle_deg: float) -> float:
    return (angle_deg + 180.0) % 360.0 - 180.0


def _event_offsets_s(start: datetime, end: datetime, lat_deg: float, lon_deg: float) -> list[float]:
    """Seconds after ``start`` of sunrise, solar noon and sunset near the span (events that do not occur are skipped)."""
    found: dict[int, float] = {}
    day = (start - timedelta(days=1)).date()
    last = (end + timedelta(days=1)).date()
    margin = 4 * DWELL_SIGMA_S
    total = (end - start).total_seconds()
    while day <= last:
        events = solar_events(day, lat_deg, lon_deg, UTC)
        for moment in (events.sunrise, events.solar_noon, events.sunset):
            if moment is None:
                continue
            offset = (moment - start).total_seconds()
            if -margin <= offset <= total + margin:
                found[round(offset / 300.0)] = offset  # the same event can appear under two days: keep one
        day += timedelta(days=1)
    return sorted(found.values())


@lru_cache(maxsize=16)
def _table(start: datetime, end: datetime, pacing: str, lat_deg: float, lon_deg: float) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Cell edge times (seconds after start) and the cumulative pacing weight at each edge."""
    total = (end - start).total_seconds()
    cells = min(max(math.ceil(total / _TARGET_CELL_SECONDS), _MIN_TABLE_CELLS), _MAX_TABLE_CELLS)
    times = [total * i / cells for i in range(cells + 1)]
    if pacing == "linear_shadow_angle":
        jd0 = julian_day(start)
        azimuths = [sun_position(jd0 + t / 86400.0, lat_deg, lon_deg, refraction=False).azimuth_deg for t in times]
        lo, hi = MIN_AZIMUTH_RATE_DEG_PER_H / 3600.0, MAX_AZIMUTH_RATE_DEG_PER_H / 3600.0
        weights = [
            min(max(abs(_wrap180(azimuths[i + 1] - azimuths[i])) / (times[i + 1] - times[i]), lo), hi) for i in range(cells)
        ]
    else:  # dwell
        offsets = _event_offsets_s(start, end, lat_deg, lon_deg)
        weights = []
        for i in range(cells):
            mid = 0.5 * (times[i] + times[i + 1])
            weights.append(1.0 + DWELL_PEAK_EXTRA * sum(math.exp(-0.5 * ((mid - e) / DWELL_SIGMA_S) ** 2) for e in offsets))
    cumulative = [0.0]
    for i, weight in enumerate(weights):
        cumulative.append(cumulative[-1] + weight * (times[i + 1] - times[i]))
    return tuple(times), tuple(cumulative)


def time_at_frame(spec: TimelapseSpec, frame: float, lat_deg: float, lon_deg: float) -> datetime:
    """Simulated UTC time shown at ``frame``. Non-decreasing in the frame; the first frame is exactly ``start_utc`` and
    the last exactly ``end_utc`` for every pacing."""
    u = _fraction(spec, frame)
    start, end = spec.start_utc.astimezone(UTC), spec.end_utc.astimezone(UTC)
    if u <= 0.0:
        return start
    if u >= 1.0:
        return end
    if spec.pacing == "linear_time":
        return start + (end - start) * u
    times, cumulative = _table(start, end, spec.pacing, lat_deg, lon_deg)
    target = u * cumulative[-1]
    i = min(max(bisect.bisect_right(cumulative, target) - 1, 0), len(times) - 2)
    span = cumulative[i + 1] - cumulative[i]
    fraction = (target - cumulative[i]) / span if span > 0.0 else 0.0
    return start + timedelta(seconds=times[i] + fraction * (times[i + 1] - times[i]))
