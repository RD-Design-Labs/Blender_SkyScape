"""Tests for skyscape.sky.cloudmodel: Sky Condition, layers, seed and locks."""

import dataclasses
import random
from statistics import mean

import pytest

from skyscape.sky import cloudmodel as cm
from skyscape.sky.cloudmodel import CloudLayer, Locks, SkyState, build_sky_state, okta_label

CONDITIONS = [i / 20.0 for i in range(21)]
# Independent copy of the realistic base-height bands (plan Task 12 for cumulus, altostratus and cirrus; WMO atlas
# levels for the rest). Deliberately not imported from the module so a widened band there cannot hide.
BASE_BANDS_M = {
    "cumulus": (500.0, 2500.0), "altostratus": (2000.0, 6000.0), "cirrus": (6000.0, 12000.0),
    "cirrostratus": (6000.0, 12000.0), "cirrocumulus": (6000.0, 10000.0), "altocumulus": (2000.0, 6000.0),
    "stratocumulus": (500.0, 2000.0), "stratus": (200.0, 1500.0),
}
SEEDS = range(500)


def test_labels_at_boundaries():
    assert okta_label(0.0) == "Clear"
    assert okta_label(1.0) == "Overcast"
    assert okta_label(0.099) == "Clear" and okta_label(0.1) == "Few"
    assert okta_label(0.299) == "Few" and okta_label(0.3) == "Scattered"
    assert okta_label(0.549) == "Scattered" and okta_label(0.55) == "Broken"
    assert okta_label(0.899) == "Broken" and okta_label(0.9) == "Overcast"
    assert okta_label(-3.0) == "Clear" and okta_label(9.0) == "Overcast"  # clamped


def test_every_label_is_reachable():
    assert {okta_label(c) for c in CONDITIONS} == set(cm.OKTA_LABELS)


def test_same_seed_same_state():
    for c in (0.0, 0.2, 0.5, 0.8, 1.0):
        assert build_sky_state(c, 1234) == build_sky_state(c, 1234)


def test_different_seed_different_state():
    states = {build_sky_state(0.5, s) for s in range(30)}
    assert len(states) == 30
    a, b = build_sky_state(0.5, 1), build_sky_state(0.5, 2)
    assert a.layers != b.layers and a.visibility_km != b.visibility_km


def test_values_stay_in_realistic_ranges():
    for seed in SEEDS:
        for c in CONDITIONS:
            state = build_sky_state(c, seed)
            assert 0.0 <= state.condition <= 1.0 and 0.0 <= state.haze <= 1.0
            assert cm.VISIBILITY_RANGE_KM[0] <= state.visibility_km <= cm.VISIBILITY_RANGE_KM[1]
            assert state.layers and state.weather is None
            assert [layer.base_altitude_m for layer in state.layers] == sorted(layer.base_altitude_m for layer in state.layers)
            for layer in state.layers:
                lo, hi = BASE_BANDS_M[layer.kind]
                assert lo <= layer.base_altitude_m <= hi, (layer, seed, c)
                tlo, thi = cm.THICKNESS_RANGE_M[layer.kind]
                assert tlo <= layer.thickness_m <= thi
                assert 0.0 <= layer.coverage <= 1.0
                assert 0.0 <= layer.wind_speed_ms <= 25.0
                assert 0.0 <= layer.wind_direction_deg < 360.0
                assert 0 <= layer.seed < 2**31


def test_published_altitude_bands():
    assert cm.BASE_ALTITUDE_RANGE_M == BASE_BANDS_M


def test_overcast_has_a_deck():
    for seed in SEEDS:
        state = build_sky_state(1.0, seed)
        deck = next(layer for layer in state.layers if layer.kind not in ("cumulus", "cirrus"))  # lowest non-cumulus
        assert deck.kind in ("stratus", "altostratus") and deck.coverage >= 0.9, (seed, deck)
        assert cm.effective_cloud_cover(state) >= 0.9


def test_both_deck_kinds_occur():
    kinds = {build_sky_state(1.0, seed).layers[0].kind for seed in SEEDS}
    assert kinds == {"stratus", "altostratus"}


def test_clear_has_no_low_deck():
    for seed in SEEDS:
        state = build_sky_state(0.0, seed)
        assert not any(layer.kind in ("stratus", "stratocumulus", "altostratus") for layer in state.layers)
        assert all(layer.coverage < 0.2 for layer in state.layers)
        assert cm.effective_cloud_cover(state) < 0.1


def test_few_has_thin_cirrus_and_small_cumulus():
    for seed in range(100):
        state = build_sky_state(0.2, seed)
        assert {layer.kind for layer in state.layers} == {"cirrus", "cumulus"}
        assert all(layer.coverage <= 0.35 for layer in state.layers)


def test_scattered_and_broken_mix_forms():
    scattered = {layer.kind for seed in range(100) for layer in build_sky_state(0.45, seed).layers}
    assert {"cumulus", "stratocumulus", "cirrocumulus", "altocumulus"} <= scattered
    broken = {layer.kind for seed in range(100) for layer in build_sky_state(0.75, seed).layers}
    assert {"stratocumulus", "altocumulus"} <= broken


def test_cover_rises_with_condition_on_average():
    means = [mean(cm.effective_cloud_cover(build_sky_state(c, s)) for s in range(100)) for c in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert means == sorted(means) and len(set(means)) == 5, means
    assert means[0] < 0.2 and means[-1] >= 0.9


@pytest.mark.parametrize(("condition", "low", "high"), [(0.05, 0.0, 1.0), (0.2, 1.0, 2.0), (0.42, 3.0, 4.0), (0.72, 5.0, 7.0), (1.0, 7.5, 8.0)])
def test_the_layers_together_cover_what_the_name_says(condition, low, high):
    """In oktas, by the WMO names: few 1-2, scattered 3-4, broken 5-7. Layers lie over each other at random."""
    def oktas(state):
        clear = 1.0
        for layer in state.layers:
            clear *= 1.0 - layer.coverage
        return 8.0 * (1.0 - clear)

    assert low - 0.25 <= mean(oktas(build_sky_state(condition, seed)) for seed in range(100)) <= high + 0.25


def test_effective_cover_blocks_by_opacity():
    thin = SkyState(0.3, (CloudLayer("cirrus", 8000.0, 1000.0, 1.0, 5.0, 90.0, 1),), 40.0, 0.2)
    thick = SkyState(0.3, (CloudLayer("stratus", 800.0, 500.0, 1.0, 5.0, 90.0, 1),), 40.0, 0.2)
    assert cm.effective_cloud_cover(thin) < 0.4 and cm.effective_cloud_cover(thick) == 1.0
    assert cm.effective_cloud_cover(SkyState(0.0, (), 40.0, 0.2)) == 0.0


def _wind(state):
    return [(layer.wind_speed_ms, layer.wind_direction_deg) for layer in state.layers]


def test_locks_preserve_fields():
    previous = build_sky_state(0.6, 7)
    new = build_sky_state(0.1, 99, Locks(condition=True, wind=True), previous)
    assert new.condition == previous.condition  # the slider value is held
    last = len(previous.layers) - 1
    for i, layer in enumerate(new.layers):
        assert (layer.wind_speed_ms, layer.wind_direction_deg) == (previous.layers[min(i, last)].wind_speed_ms, previous.layers[min(i, last)].wind_direction_deg)
    assert new.layers != previous.layers  # the new seed still reshuffles the rest
    unlocked = build_sky_state(0.1, 99)
    assert _wind(new) != _wind(unlocked)


def test_locks_condition_alone_ignores_the_new_slider_value():
    previous = build_sky_state(0.95, 1)
    assert build_sky_state(0.0, 1, Locks(condition=True), previous) == build_sky_state(0.95, 1)


def test_lock_layers_and_haze():
    previous = build_sky_state(0.6, 7)
    other = build_sky_state(0.6, 8)
    locked = build_sky_state(0.6, 8, Locks(layers=True, haze=True), previous)
    assert locked.layers == previous.layers
    assert (locked.visibility_km, locked.haze) == (previous.visibility_km, previous.haze)
    assert (other.visibility_km, other.haze) != (previous.visibility_km, previous.haze)


def test_locks_without_previous_are_ignored():
    assert build_sky_state(0.4, 3, Locks(True, True, True, True)) == build_sky_state(0.4, 3)


def test_locks_do_not_change_the_random_stream():
    previous = build_sky_state(0.5, 1)
    a = build_sky_state(0.5, 2, Locks(wind=True), previous)
    b = build_sky_state(0.5, 2)
    assert [(layer.kind, layer.base_altitude_m, layer.coverage, layer.seed) for layer in a.layers] == [
        (layer.kind, layer.base_altitude_m, layer.coverage, layer.seed) for layer in b.layers]
    assert a.visibility_km == b.visibility_km


def test_condition_extremes_and_seed_extremes():
    for seed in (0, 1, 2**31 - 1, 2**31, 2**40, -1, -(2**31)):
        for c in (0.0, 1.0, -0.5, 1.5, 0.5):
            state = build_sky_state(c, seed)
            assert state.layers and 0.0 <= state.condition <= 1.0


def test_astronomy_untouched():
    assert {f.name for f in dataclasses.fields(SkyState)} == {"condition", "layers", "visibility_km", "haze", "weather"}
    assert {f.name for f in dataclasses.fields(CloudLayer)} == {
        "kind", "base_altitude_m", "thickness_m", "coverage", "wind_speed_ms", "wind_direction_deg", "seed"}
    # The sun, moon and stars cannot depend on the seed: nothing here accepts a place or a time.
    import inspect
    assert list(inspect.signature(build_sky_state).parameters) == ["condition", "seed", "locks", "previous"]


def test_global_random_generator_is_not_used():
    random.seed(42)
    before = random.getstate()
    build_sky_state(0.5, 5)
    build_sky_state(0.9, 6, Locks(wind=True), build_sky_state(0.1, 1))
    assert random.getstate() == before


def test_feeds_the_sun_light_model():
    from skyscape.sky.lighting import sun_light
    clear = sun_light(50.0, cm.effective_cloud_cover(build_sky_state(0.0, 1)), visibility_km=build_sky_state(0.0, 1).visibility_km)
    grey = sun_light(50.0, cm.effective_cloud_cover(build_sky_state(1.0, 1)))
    assert grey.irradiance_w_m2 < 0.1 * clear.irradiance_w_m2
    assert grey.angular_diameter_deg > 30.0


def test_wind_is_faster_aloft_on_average():
    low, high = [], []
    for seed in SEEDS:
        for layer in build_sky_state(0.75, seed).layers:
            (high if layer.base_altitude_m > 5000 else low).append(layer.wind_speed_ms)
    assert mean(high) > mean(low)


def test_pattern_seeds_differ_between_layers():
    state = build_sky_state(0.75, 3)
    assert len({layer.seed for layer in state.layers}) == len(state.layers)


def test_cloud_kind_literal_matches_tables():
    import typing
    assert set(typing.get_args(cm.CloudKind)) == set(cm.BASE_ALTITUDE_RANGE_M) == set(cm.THICKNESS_RANGE_M)


def test_layers_is_a_tuple():
    assert isinstance(build_sky_state(0.5, 1).layers, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        build_sky_state(0.5, 1).condition = 0.2  # type: ignore[misc]
