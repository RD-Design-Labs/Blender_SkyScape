"""Tests for skyscape.astro.seasons against published equinox and solstice instants."""

from datetime import UTC, datetime, timedelta

import pytest

from skyscape.astro.seasons import next_season, season_after

# Published instants (UTC) for 2026 from the USNO / timeanddate season tables (independent of this code). The sun model is the
# low-accuracy Meeus series (0.01 degree, which is up to 14 minutes of time at an equinox), so the tolerance is 15 minutes.
REFERENCE = {
    "march_equinox": datetime(2026, 3, 20, 14, 46, tzinfo=UTC),
    "june_solstice": datetime(2026, 6, 21, 8, 24, tzinfo=UTC),
    "september_equinox": datetime(2026, 9, 23, 0, 5, tzinfo=UTC),
    "december_solstice": datetime(2026, 12, 21, 20, 50, tzinfo=UTC),
}


@pytest.mark.parametrize("season", REFERENCE)
def test_season_instants_match_published_values(season):
    found = next_season(datetime(2026, 1, 1, tzinfo=UTC), season)
    assert abs(found - REFERENCE[season]) < timedelta(minutes=15)


def test_next_season_is_strictly_after_and_wraps_to_next_year():
    just_after = REFERENCE["june_solstice"] + timedelta(minutes=1)
    nxt = next_season(just_after, "june_solstice")
    assert nxt.year == 2027


def test_season_after_picks_the_nearest_upcoming():
    name, when = season_after(datetime(2026, 7, 1, tzinfo=UTC))
    assert name == "september_equinox"
    assert abs(when - REFERENCE["september_equinox"]) < timedelta(minutes=15)


def test_unknown_season_is_rejected():
    with pytest.raises(ValueError):
        next_season(datetime(2026, 1, 1, tzinfo=UTC), "midsummer")  # type: ignore[arg-type]


def test_dates_before_1970_work_on_every_platform():
    """Review finding: datetime.fromtimestamp rejects negative timestamps on Windows, so pre-1970 dates crashed."""
    from datetime import date

    from skyscape.astro.events import solar_events
    from skyscape.astro.moon import moon_events

    assert next_season(datetime(1965, 1, 1, tzinfo=UTC), "march_equinox").year == 1965
    assert solar_events(date(1965, 6, 21), 51.5, 0.0, UTC).sunrise is not None
    assert moon_events(date(1960, 5, 1), 51.5, 0.0, UTC).transit is not None
