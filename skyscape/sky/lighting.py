"""Physical sun light: strength, colour, softness and daylight split for a sun elevation and sky state.

Pure Python, no bpy. Model summary:

* Relative air mass from Kasten and Young (1989), reduced with altitude by the barometric pressure ratio.
* Direct beam by Beer-Lambert extinction in four spectral bands (blue/UV, green, red, near infrared) so the
  sun still has a few W/m2 near the horizon, where a single grey optical depth would give nothing. Each band has
  Rayleigh scattering (wavelength^-4, scaled by pressure), aerosol extinction from the visibility
  (Koschmieder: 3.912/V per km over a 1.2 km layer, wavelength^-1.3, thinning with altitude, scale height 2 km), and ozone/water
  absorption. A clear sea-level zenith sun gives about 990 W/m2 at 40 km visibility.
* Colour temperature falls from about 5800 K to 1850 K as the effective optical path grows (empirical, matches
  golden-hour and sunset observations); ``kelvin_to_rgb`` turns it into linear sRGB.
* Cloud cover removes the direct beam as (1 - cover)^1.5 and, from cover 0.5, widens the source from the true
  0.53 degrees toward 60 degrees (very soft shadows). The diffuse share uses Liu and Jordan (1960) for clear sky and
  Kasten and Czeplak (1980) for the global reduction by cloud.

Units: degrees, kilometres, metres, W/m2, lux, kelvin. ``irradiance_w_m2`` is the direct beam on a surface facing
the sun, which is what Blender's Sun strength means.
"""

import math
from dataclasses import dataclass

SOLAR_CONSTANT_W_M2 = 1361.0
SUN_ANGULAR_DIAMETER_DEG = 0.533
OVERCAST_ANGULAR_DIAMETER_DEG = 60.0
_SCALE_HEIGHT_PRESSURE_M = 8434.5
_AEROSOL_SCALE_HEIGHT_KM = 1.2
_WATER_SCALE_HEIGHT_M = 2000.0
_AEROSOL_THINNING_HEIGHT_M = 2000.0  # aerosol above the observer thins with this scale height
_REFERENCE_BLUE_GREEN_DEPTH = 0.43  # mean of the blue and green scattering depths at 40 km visibility, sea level

# (wavelength um, share of extraterrestrial energy, ozone absorption, water absorption), shares sum to 1.
# Water vapour absorbs in saturating bands, so its depth grows as air mass**0.5 instead of linearly.
_BANDS = (
    (0.40, 0.17, 0.10, 0.00),
    (0.55, 0.23, 0.03, 0.00),
    (0.65, 0.17, 0.04, 0.00),
    (1.00, 0.43, 0.00, 0.25),
)
_WATER_MASS_EXPONENT = 0.5


@dataclass(frozen=True)
class SunLight:
    irradiance_w_m2: float  # direct beam facing the sun, after atmosphere and cloud
    illuminance_lux: float  # the same beam in lux
    color_temperature_k: float
    rgb: tuple[float, float, float]  # linear sRGB of the colour temperature, max channel 1
    angular_diameter_deg: float  # softness: 0.53 for a hard sun, up to 60 under full overcast
    diffuse_fraction: float  # share of the light on level ground that is sky light, 0 to 1


def air_mass(elevation_deg: float) -> float:
    """Relative optical air mass for a true elevation (Kasten and Young 1989), about 38 at the horizon.

    Elevations at or below the horizon are held at the horizon value.
    """
    h = max(elevation_deg, 0.0)
    return 1.0 / (math.sin(math.radians(h)) + 0.50572 * (h + 6.07995) ** -1.6364)


def kelvin_to_rgb(kelvin: float) -> tuple[float, float, float]:
    """Linear sRGB of a blackbody colour temperature, scaled so the largest channel is 1.

    Planckian locus fit of Kim et al. (2002), valid 1667 to 25000 K (values outside are clamped).
    """
    t = min(max(kelvin, 1667.0), 25000.0)
    if t <= 4000.0:
        x = -0.2661239e9 / t**3 - 0.2343589e6 / t**2 + 0.8776956e3 / t + 0.179910
    else:
        x = -3.0258469e9 / t**3 + 2.1070379e6 / t**2 + 0.2226347e3 / t + 0.240390
    if t <= 2222.0:
        y = -1.1063814 * x**3 - 1.34811020 * x**2 + 2.18555832 * x - 0.20219683
    elif t <= 4000.0:
        y = -0.9549476 * x**3 - 1.37418593 * x**2 + 2.09137015 * x - 0.16748867
    else:
        y = 3.0817580 * x**3 - 5.87338670 * x**2 + 3.75112997 * x - 0.37001483
    big_x, big_z = x / y, (1.0 - x - y) / y  # Y = 1
    r = 3.2406 * big_x - 1.5372 - 0.4986 * big_z
    g = -0.9689 * big_x + 1.8758 + 0.0415 * big_z
    b = 0.0557 * big_x - 0.2040 + 1.0570 * big_z
    r, g, b = max(r, 0.0), max(g, 0.0), max(b, 0.0)
    peak = max(r, g, b)
    return (r / peak, g / peak, b / peak)


def _band_depths(altitude_m: float, visibility_km: float) -> list[tuple[float, float]]:
    """Per band ``(scattering depth, water depth)`` for one air mass at the zenith."""
    pressure = math.exp(-altitude_m / _SCALE_HEIGHT_PRESSURE_M)
    aod_550 = 3.912 / visibility_km * _AEROSOL_SCALE_HEIGHT_KM * math.exp(-altitude_m / _AEROSOL_THINNING_HEIGHT_M)
    water = math.exp(-altitude_m / _WATER_SCALE_HEIGHT_M)
    depths = []
    for wavelength, _share, ozone, water_abs in _BANDS:
        rayleigh = 0.00864 * wavelength**-4 * pressure
        aerosol = aod_550 * (wavelength / 0.55) ** -1.3
        depths.append((rayleigh + aerosol + ozone, water_abs * water))
    return depths


def _clear_beam_fraction(elevation_deg: float, altitude_m: float, visibility_km: float) -> float:
    """Direct beam divided by the solar constant for a cloudless sky (0 at or below the horizon)."""
    if elevation_deg <= 0.0:
        return 0.0
    mass = air_mass(elevation_deg)
    depths = _band_depths(altitude_m, visibility_km)
    return sum(
        share * math.exp(-scatter * mass - water * mass**_WATER_MASS_EXPONENT)
        for (_w, share, _o, _wa), (scatter, water) in zip(_BANDS, depths, strict=True)
    )


def _color_temperature_k(elevation_deg: float, altitude_m: float, visibility_km: float) -> float:
    """Colour temperature of the direct sun: 5800 K at high elevation down to about 1850 K at the horizon."""
    depths = _band_depths(altitude_m, visibility_km)
    blue_green_depth = 0.5 * (depths[0][0] + depths[1][0])  # haze and thin air both show in the blue first
    effective_mass = air_mass(elevation_deg) * blue_green_depth / _REFERENCE_BLUE_GREEN_DEPTH
    return 1850.0 + (5800.0 - 1850.0) * math.exp(-(effective_mass - 1.0) / 9.0)


def _luminous_efficacy(elevation_deg: float) -> float:
    """Lumens per watt of the direct beam, about 105 at high sun, 90 at 5 degrees, lower still at the horizon."""
    return 105.0 * (1.0 - 0.3 * math.exp(-max(elevation_deg, 0.0) / 6.0))


def sun_light(elevation_deg: float, cloud_cover: float, altitude_m: float = 0.0, visibility_km: float = 40.0) -> SunLight:
    """Light from the sun for a true elevation (degrees), cloud cover 0 to 1, altitude (m) and visibility (km)."""
    cover = min(max(cloud_cover, 0.0), 1.0)
    altitude = min(max(altitude_m, -500.0), 9000.0)
    visibility = min(max(visibility_km, 0.5), 200.0)

    clear_beam = SOLAR_CONSTANT_W_M2 * _clear_beam_fraction(elevation_deg, altitude, visibility)
    beam = clear_beam * (1.0 - cover) ** 1.5
    sin_h = math.sin(math.radians(max(elevation_deg, 0.0)))

    # Light on level ground: Liu and Jordan clear-sky diffuse, Kasten and Czeplak global reduction by cloud.
    clear_diffuse = SOLAR_CONSTANT_W_M2 * sin_h * (0.271 - 0.294 * clear_beam / SOLAR_CONSTANT_W_M2)
    clear_global = clear_beam * sin_h + max(clear_diffuse, 0.0)
    global_level = clear_global * (1.0 - 0.75 * cover**3.4)
    direct_level = beam * sin_h
    diffuse_fraction = 1.0 if global_level <= 1e-9 else min(1.0, max(0.0, (global_level - direct_level) / global_level))

    t_k = _color_temperature_k(elevation_deg, altitude, visibility)
    softness = 0.0 if cover <= 0.5 else ((cover - 0.5) / 0.5) ** 1.5
    diameter = SUN_ANGULAR_DIAMETER_DEG + (OVERCAST_ANGULAR_DIAMETER_DEG - SUN_ANGULAR_DIAMETER_DEG) * softness
    return SunLight(beam, beam * _luminous_efficacy(elevation_deg), t_k, kelvin_to_rgb(t_k), diameter, diffuse_fraction)
