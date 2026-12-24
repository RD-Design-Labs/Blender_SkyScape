"""Pure-Python helpers for the night sky layer (no bpy): when it shows, how bright a star is, what colour.

Units: degrees, stellar magnitudes, B-V colour index. Brightness values are linear radiance in the world
shader's own scale (the Nishita sky node is about 0.1 to 1 by day), not physical units.
"""

import math

from .lighting import kelvin_to_rgb

NIGHT_FULL_ELEVATION_DEG = -18.0  # astronomical twilight ends: night layer at full strength
NIGHT_NONE_ELEVATION_DEG = 10.0  # above this the night layer is off


def night_factor(sun_elevation_deg: float) -> float:
    """0 when the sun is 10 degrees or more above the horizon, 1 at -18 degrees or lower.

    A smoothstep cubed: the first stars come out about -6 degrees (about a quarter strength), the full sky at the end of astronomical
    twilight; a plain smoothstep showed stars at golden hour.
    """
    t = (NIGHT_NONE_ELEVATION_DEG - sun_elevation_deg) / (NIGHT_NONE_ELEVATION_DEG - NIGHT_FULL_ELEVATION_DEG)
    t = min(max(t, 0.0), 1.0)
    return (t * t * (3.0 - 2.0 * t)) ** 3


STAR_SIGMA_DEG = 0.03  # Gaussian width of every star's and planet's dot; the moon is 0.53 degrees across
PEAK_MAX = 100.0


def star_peak(magnitude: float) -> float:
    """Radiance at the centre of a star's dot: 0.125 at magnitude 6, 2.5x per magnitude (the true ratio), up to ``PEAK_MAX``.

    Every dot has the same width, as in an eye or a lens; a bright star looks larger because more of its dot can be seen, about 0.25
    degrees for the brightest."""
    return min(0.125 * 10.0 ** (-0.4 * (magnitude - 6.0)), PEAK_MAX)


def bv_to_rgb(bv: float) -> tuple[float, float, float]:
    """Linear RGB of a star from its B-V index (Ballesteros 1.0 temperature fit), half-way to white.

    Real stars are pale to the eye; the full blackbody colour looks cartoonish in a render.
    """
    bv = min(max(bv, -0.4), 2.0)
    kelvin = 4600.0 * (1.0 / (0.92 * bv + 1.7) + 1.0 / (0.92 * bv + 0.62))
    r, g, b = kelvin_to_rgb(kelvin)
    return tuple(0.5 * c + 0.5 for c in (r, g, b))  # type: ignore[return-value]


def sun_elevation_deg(z: float) -> float:
    """Elevation of a sun direction from its world Z component (a unit vector)."""
    return math.degrees(math.asin(min(max(z, -1.0), 1.0)))
