"""Tests for skyscape.timeline: frame to time mapping and pacing."""

import math
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pytest

from skyscape import timeline
from skyscape.astro.events import solar_events
from skyscape.astro.sun import sun_position
from skyscape.astro.timeutil import julian_day
from skyscape.timeline import TimelapseSpec, simulated_seconds_at_frame, time_at_frame

SEATTLE = (47.6062, -122.3321)
QUITO = (-0.1807, -78.4678)
LONGYEARBYEN = (78.2232, 15.6267)
PACINGS = ["linear_time", "linear_shadow_angle", "dwell"]


def _seattle_day():
    events = solar_events(date(2026, 6, 21), *SEATTLE, UTC)
    return events.sunrise, events.sunset


def _spec(pacing, frames=400, place=SEATTLE, start=None, end=None):
    if start is None:
        start, end = _seattle_day()
    return TimelapseSpec(start, end, 1, frames, pacing)


def _azimuth(when, place):
    return sun_position(julian_day(when), *place, refraction=False).azimuth_deg


def _step(a, b):
    return (b - a + 180.0) % 360.0 - 180.0


@pytest.mark.parametrize("pacing", PACINGS)
def test_endpoints(pacing):
    spec = _spec(pacing, frames=250)
    assert time_at_frame(spec, 1, *SEATTLE) == spec.start_utc
    assert time_at_frame(spec, 250, *SEATTLE) == spec.end_utc
    assert time_at_frame(spec, -50, *SEATTLE) == spec.start_utc  # held outside the range
    assert time_at_frame(spec, 9999, *SEATTLE) == spec.end_utc
    assert time_at_frame(spec, 1, *SEATTLE).tzinfo is not None


@pytest.mark.parametrize("pacing", PACINGS)
def test_monotonic_time(pacing):
    spec = _spec(pacing, frames=600)
    times = [time_at_frame(spec, f / 2.0, *SEATTLE) for f in range(2, 1201)]  # includes half frames
    assert all(b >= a for a, b in pairwise(times))
    assert len({*times}) > 1100  # and not stuck


@pytest.mark.parametrize("pacing", PACINGS)
def test_monotonic_time_when_the_sun_never_sets_and_across_midnight(pacing):
    start = datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
    spec = TimelapseSpec(start, start + timedelta(hours=14), 1, 300, pacing)  # dusk to dawn
    times = [time_at_frame(spec, f, *SEATTLE) for f in range(1, 301)]
    assert all(b >= a for a, b in pairwise(times))
    assert times[0] == start and times[-1] == start + timedelta(hours=14)


def test_linear_time_is_linear():
    spec = _spec("linear_time", frames=101)
    total = (spec.end_utc - spec.start_utc).total_seconds()
    for frame in (1, 11, 26, 51, 76, 101):
        expected = spec.start_utc + timedelta(seconds=total * (frame - 1) / 100.0)
        assert abs((time_at_frame(spec, frame, *SEATTLE) - expected).total_seconds()) < 1e-3


def test_linear_shadow_angle_steps_are_even():
    spec = _spec("linear_shadow_angle", frames=400)
    azimuths = [_azimuth(time_at_frame(spec, f, *SEATTLE), SEATTLE) for f in range(1, 401)]
    steps = [_step(a, b) for a, b in pairwise(azimuths)]
    mean = sum(steps) / len(steps)
    assert mean > 0
    trimmed = steps[20:-20]  # away from the extremes
    assert all(abs(s - mean) < 0.05 * mean for s in trimmed), (min(trimmed), max(trimmed), mean)
    # Evenly paced in azimuth is not the same as evenly paced in time: the sun is fastest around noon.
    gaps = [(time_at_frame(spec, f + 1, *SEATTLE) - time_at_frame(spec, f, *SEATTLE)).total_seconds() for f in range(1, 400)]
    assert max(gaps) > 1.5 * min(gaps)


def test_linear_time_azimuth_steps_are_not_even():
    # Guards the test above: with linear time the same measurement fails, so it can tell the pacings apart.
    spec = _spec("linear_time", frames=400)
    azimuths = [_azimuth(time_at_frame(spec, f, *SEATTLE), SEATTLE) for f in range(1, 401)]
    steps = [_step(a, b) for a, b in pairwise(azimuths)]
    mean = sum(steps) / len(steps)
    assert max(abs(s - mean) for s in steps[20:-20]) > 0.2 * mean


def test_dwell_slows_at_highlights():
    sunrise, sunset = _seattle_day()
    events = solar_events(date(2026, 6, 21), *SEATTLE, UTC)
    start, end = sunrise - timedelta(hours=2), sunset + timedelta(hours=2)
    spec = TimelapseSpec(start, end, 1, 1500, "dwell")
    times = [time_at_frame(spec, f, *SEATTLE) for f in range(1, 1501)]

    def per_hour(centre):
        return sum(abs((t - centre).total_seconds()) <= 1800 for t in times)  # frames in a one-hour window

    mid_morning = per_hour(sunrise + (events.solar_noon - sunrise) / 2)
    mid_afternoon = per_hour(events.solar_noon + (sunset - events.solar_noon) / 2)
    for name, centre in (("sunrise", sunrise), ("noon", events.solar_noon), ("sunset", sunset)):
        assert per_hour(centre) > 1.8 * mid_morning, name
        assert per_hour(centre) > 1.8 * mid_afternoon, name


def test_zenith_pass_is_finite():
    # Quito, a few days after the March equinox: the noon sun passes about 0.2 degrees from the zenith.
    events = solar_events(date(2026, 3, 20), *QUITO, UTC)
    assert sun_position(julian_day(events.solar_noon), *QUITO, refraction=False).elevation_deg > 89.5
    spec = TimelapseSpec(events.sunrise, events.sunset, 1, 500, "linear_shadow_angle")
    times = [time_at_frame(spec, f, *QUITO) for f in range(1, 501)]
    assert all(b >= a for a, b in pairwise(times))
    positions = [sun_position(julian_day(t), *QUITO, refraction=False) for t in times]
    assert all(math.isfinite(p.azimuth_deg) and math.isfinite(p.elevation_deg) for p in positions)
    jumps = [abs(_step(a.azimuth_deg, b.azimuth_deg)) for a, b in pairwise(positions)]
    assert max(jumps) < 15.0, max(jumps)
    # No stall and no skip: without the rate cap the flip at the zenith eats most frames and the rest of the day leaps.
    gaps = [(b - a).total_seconds() for a, b in pairwise(times)]
    assert max(gaps) < 4.0 * (sum(gaps) / len(gaps)), (max(gaps), sum(gaps) / len(gaps))
    assert max(abs(b.elevation_deg - a.elevation_deg) for a, b in pairwise(positions)) < 2.0
    # Linear time would swing 22 degrees in one frame here, so the pacing is doing real work.
    linear = TimelapseSpec(events.sunrise, events.sunset, 1, 500, "linear_time")
    lin = [_azimuth(time_at_frame(linear, f, *QUITO), QUITO) for f in range(1, 501)]
    assert max(abs(_step(a, b)) for a, b in pairwise(lin)) > 15.0


@pytest.mark.parametrize("pacing", PACINGS)
def test_polar_day_span_works(pacing):
    start = datetime(2026, 6, 21, 0, 0, tzinfo=UTC)
    spec = TimelapseSpec(start, start + timedelta(hours=24), 1, 240, pacing)
    assert solar_events(date(2026, 6, 21), *LONGYEARBYEN, UTC).sunrise is None  # really polar day
    times = [time_at_frame(spec, f, *LONGYEARBYEN) for f in range(1, 241)]
    assert all(b >= a for a, b in pairwise(times))
    assert times[0] == start and times[-1] == start + timedelta(hours=24)
    elevations = [sun_position(julian_day(t), *LONGYEARBYEN, refraction=False).elevation_deg for t in times]
    assert min(elevations) > 0.0  # the sun stays up all day


def test_multi_day_span_works():
    start = datetime(2026, 6, 20, 12, 0, tzinfo=UTC)
    for pacing in PACINGS:
        spec = TimelapseSpec(start, start + timedelta(days=30), 1, 720, pacing)
        times = [time_at_frame(spec, f, *SEATTLE) for f in range(1, 721, 5)]
        assert all(b >= a for a, b in pairwise(times))
        assert times[-1] <= spec.end_utc


def test_wind_clock_is_linear_even_with_dwell():
    spec = _spec("dwell", frames=401)
    total = (spec.end_utc - spec.start_utc).total_seconds()
    for pacing in PACINGS:
        s = _spec(pacing, frames=401)
        values = [simulated_seconds_at_frame(s, f) for f in range(1, 402)]
        steps = [b - a for a, b in pairwise(values)]
        assert max(steps) - min(steps) < 1e-6 * total  # perfectly even
        assert values[0] == 0.0 and values[-1] == pytest.approx(total)
    # ...while the sun's own clock is visibly not linear under dwell.
    sun_steps = [(time_at_frame(spec, f + 1, *SEATTLE) - time_at_frame(spec, f, *SEATTLE)).total_seconds() for f in range(1, 400)]
    assert max(sun_steps) > 1.5 * min(sun_steps)


def test_wind_clock_holds_outside_the_frame_range():
    spec = _spec("linear_time", frames=100)
    assert simulated_seconds_at_frame(spec, -5) == 0.0
    assert simulated_seconds_at_frame(spec, 500) == pytest.approx((spec.end_utc - spec.start_utc).total_seconds())


def test_spec_validation():
    t0 = datetime(2026, 6, 21, tzinfo=UTC)
    with pytest.raises(ValueError, match="aware"):
        TimelapseSpec(datetime(2026, 6, 21), t0, 1, 10, "linear_time")
    with pytest.raises(ValueError, match="after start"):
        TimelapseSpec(t0, t0, 1, 10, "linear_time")
    with pytest.raises(ValueError, match="frame_end"):
        TimelapseSpec(t0, t0 + timedelta(hours=1), 10, 10, "linear_time")
    with pytest.raises(ValueError, match="pacing"):
        TimelapseSpec(t0, t0 + timedelta(hours=1), 1, 10, "warp")  # type: ignore[arg-type]


def test_default_pacing_is_linear_shadow_angle_and_zones_are_accepted():
    t0 = datetime(2026, 6, 21, 5, tzinfo=timedelta_zone(-7))
    spec = TimelapseSpec(t0, t0 + timedelta(hours=8), 1, 50)
    assert spec.pacing == "linear_shadow_angle"
    result = time_at_frame(spec, 1, *SEATTLE)
    assert result == t0 and result.utcoffset() == timedelta(0)  # returned in UTC


def timedelta_zone(hours):
    from datetime import timezone
    return timezone(timedelta(hours=hours))


def test_pacing_names_match_the_literal():
    import typing
    assert set(typing.get_args(timeline.Pacing)) == set(timeline.PACINGS) == set(PACINGS)
