"""Dev-only: print the clear-day light curve against published models (Meinel direct beam, Haurwitz global horizontal).
    python scripts/validate_light_curve.py
Meinel (1976): DNI = 1353 * 0.7**(AM**0.678). Haurwitz (1945): GHI = 1098 * cos(z) * exp(-0.059 / cos(z)).
"""

import math
import sys

sys.path.insert(0, ".")
from skyscape.sky.lighting import air_mass, sun_light

print(f"{'elev':>5} {'AM':>6} {'DNI':>7} {'Meinel':>7} {'GHI':>7} {'Haurwitz':>8} {'CCT K':>6} {'diff%':>6}")
for el in (2, 5, 10, 15, 20, 30, 40, 50, 60, 75, 90):
    s = sun_light(float(el), 0.0)
    am = air_mass(float(el))
    sin_e = math.sin(math.radians(el))
    meinel = 1353.0 * 0.7 ** (am**0.678)
    ghi = s.irradiance_w_m2 * sin_e / max(1.0 - s.diffuse_fraction, 1e-6)
    haur = 1098.0 * sin_e * math.exp(-0.059 / sin_e)
    print(f"{el:5d} {am:6.2f} {s.irradiance_w_m2:7.0f} {meinel:7.0f} {ghi:7.0f} {haur:8.0f} {s.color_temperature_k:6.0f} {100 * s.diffuse_fraction:6.1f}")
