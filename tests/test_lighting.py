"""Tests for skyscape.sky.lighting against published clear-sky values."""

import math
from itertools import pairwise

import pytest

from skyscape.sky import lighting
from skyscape.sky.lighting import kelvin_to_rgb, sun_light


def _meinel(elevation_deg: float) -> float:
    """Meinel and Meinel (1976) direct normal irradiance for a clear sky: 1353 * 0.7**(AM**0.678), W/m2."""
    return 1353.0 * 0.7 ** (lighting.air_mass(elevation_deg) ** 0.678)


@pytest.mark.parametrize(("elevation", "published"), [(90.0, 1.000), (30.0, 1.995), (10.0, 5.60), (5.0, 10.32), (0.0, 38.0)])
def test_air_mass_matches_kasten_young_table(elevation, published):
    assert lighting.air_mass(elevation) == pytest.approx(published, rel=0.01)


def test_air_mass_is_held_at_the_horizon_below_it():
    assert lighting.air_mass(-10.0) == lighting.air_mass(0.0)


def test_clear_noon_irradiance_range():
    assert 800.0 <= sun_light(90.0, 0.0).irradiance_w_m2 <= 1100.0


@pytest.mark.parametrize("elevation", [10.0, 20.0, 30.0, 45.0, 60.0, 75.0, 90.0])
def test_clear_sky_agrees_with_meinel_above_10_degrees(elevation):
    assert sun_light(elevation, 0.0).irradiance_w_m2 == pytest.approx(_meinel(elevation), rel=0.15)


def test_low_sun_is_dim_but_not_zero():
    # Meinel's formula is crude near the horizon; require only a physically sensible few W/m2 to ~100 W/m2.
    assert 0.5 < sun_light(0.5, 0.0).irradiance_w_m2 < 60.0
    assert 20.0 < sun_light(2.0, 0.0).irradiance_w_m2 < 200.0


def test_irradiance_monotonic_with_elevation():
    values = [sun_light(h / 2.0, 0.0).irradiance_w_m2 for h in range(181)]  # 0 to 90 degrees in half degrees
    assert all(b > a for a, b in pairwise(values)), "irradiance must rise strictly with elevation"


def test_below_horizon_is_zero_direct():
    for elevation in (0.0, -0.1, -5.0, -45.0, -90.0):
        light = sun_light(elevation, 0.0)
        assert light.irradiance_w_m2 == 0.0
        assert light.illuminance_lux == 0.0
        assert light.diffuse_fraction == 1.0  # whatever light remains is sky light


def test_cct_range():
    assert sun_light(2.0, 0.0).color_temperature_k < 3000.0
    assert sun_light(0.5, 0.0).color_temperature_k < 2300.0
    assert sun_light(60.0, 0.0).color_temperature_k > 5000.0
    assert 5600.0 <= sun_light(90.0, 0.0).color_temperature_k <= 6000.0
    temps = [sun_light(h, 0.0).color_temperature_k for h in range(1, 91)]
    assert all(b > a for a, b in pairwise(temps))


def test_golden_hour_is_warm():
    # Golden hour (S5.3) is sun at -4 to +6 degrees; published sunlight there is about 2500 to 4000 K.
    assert 2300.0 < sun_light(3.0, 0.0).color_temperature_k < 3700.0
    assert 3000.0 < sun_light(6.0, 0.0).color_temperature_k < 4000.0


def test_haze_reddens_and_dims():
    clear, hazy = sun_light(60.0, 0.0, visibility_km=40.0), sun_light(60.0, 0.0, visibility_km=5.0)
    assert hazy.irradiance_w_m2 < 0.7 * clear.irradiance_w_m2
    assert hazy.color_temperature_k < clear.color_temperature_k - 500.0
    assert sun_light(60.0, 0.0, visibility_km=200.0).irradiance_w_m2 > clear.irradiance_w_m2


def test_overcast_kills_direct_and_softens():
    clear, overcast = sun_light(50.0, 0.0), sun_light(50.0, 1.0)
    assert overcast.irradiance_w_m2 < 0.1 * clear.irradiance_w_m2
    assert overcast.angular_diameter_deg > 30.0
    assert overcast.diffuse_fraction == pytest.approx(1.0)


def test_clear_sun_is_hard_and_mostly_direct():
    clear = sun_light(50.0, 0.0)
    assert clear.angular_diameter_deg == pytest.approx(0.533, abs=0.01)
    assert 0.03 < sun_light(90.0, 0.0).diffuse_fraction < 0.2


def test_cloud_cover_is_monotonic():
    covers = [c / 20.0 for c in range(21)]
    lights = [sun_light(50.0, c) for c in covers]
    for a, b in pairwise(lights):
        assert b.irradiance_w_m2 <= a.irradiance_w_m2
        assert b.angular_diameter_deg >= a.angular_diameter_deg
        assert b.diffuse_fraction >= a.diffuse_fraction - 1e-12
    assert sun_light(50.0, 0.5).angular_diameter_deg == pytest.approx(0.533, abs=1e-9)  # softening starts after half cover


def test_cover_is_clamped():
    assert sun_light(50.0, -1.0) == sun_light(50.0, 0.0)
    assert sun_light(50.0, 7.0) == sun_light(50.0, 1.0)


def test_altitude_raises_irradiance():
    assert sun_light(60.0, 0.0, altitude_m=3000.0).irradiance_w_m2 > sun_light(60.0, 0.0, altitude_m=0.0).irradiance_w_m2
    assert sun_light(60.0, 0.0, altitude_m=3000.0).irradiance_w_m2 < 1361.0  # never above the solar constant
    assert sun_light(60.0, 0.0, altitude_m=9000.0).irradiance_w_m2 < 1361.0


def test_kelvin_to_rgb_is_warm_to_cool():
    warm, cool = kelvin_to_rgb(2000.0), kelvin_to_rgb(9000.0)
    assert warm[0] > warm[2] and cool[2] > cool[0]
    assert max(warm) == 1.0 and max(cool) == 1.0
    assert all(0.0 <= c <= 1.0 for c in warm + cool)
    assert warm[0] > 4 * warm[2]  # a 2000 K flame is strongly orange


def test_kelvin_to_rgb_neutral_near_daylight_and_ratio_monotonic():
    r, g, b = kelvin_to_rgb(6500.0)
    assert abs(r - b) < 0.08 and g > 0.9
    ratios = [kelvin_to_rgb(t)[2] / kelvin_to_rgb(t)[0] for t in range(1700, 20000, 300)]
    assert all(y >= x for x, y in pairwise(ratios))


def test_kelvin_to_rgb_clamps_outside_the_fit():
    assert kelvin_to_rgb(500.0) == kelvin_to_rgb(1667.0)
    assert kelvin_to_rgb(90000.0) == kelvin_to_rgb(25000.0)


def test_rgb_field_matches_colour_temperature():
    light = sun_light(10.0, 0.0)
    assert light.rgb == kelvin_to_rgb(light.color_temperature_k)


@pytest.mark.parametrize("elevation", [10.0, 20.0, 45.0, 90.0])
def test_lux_to_irradiance_ratio(elevation):
    light = sun_light(elevation, 0.0)
    assert 90.0 <= light.illuminance_lux / light.irradiance_w_m2 <= 120.0
    assert 90_000.0 < sun_light(90.0, 0.0).illuminance_lux < 125_000.0  # a clear noon is about 100 klx


@pytest.mark.parametrize("elevation", [10.0, 15.0, 20.0, 30.0, 40.0, 50.0, 60.0, 75.0, 90.0])
def test_global_horizontal_irradiance_agrees_with_haurwitz(elevation):
    """Task 21: the beam plus its diffuse share on level ground against the Haurwitz (1945) clear-sky model, within 18 percent
    (measured worst 17 percent at 10 degrees, 5 percent from 20 degrees up; see Docs/05_Testing.md)."""
    s = sun_light(elevation, 0.0)
    sin_e = math.sin(math.radians(elevation))
    ghi = s.irradiance_w_m2 * sin_e / (1.0 - s.diffuse_fraction)
    haurwitz = 1098.0 * sin_e * math.exp(-0.059 / sin_e)
    assert ghi == pytest.approx(haurwitz, rel=0.18)
