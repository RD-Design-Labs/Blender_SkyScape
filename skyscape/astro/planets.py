"""Bright planets (Venus, Mars, Jupiter, Saturn): apparent geocentric position, horizon position, magnitude.

Heliocentric positions come from the JPL "Keplerian elements for approximate positions of the major planets"
(E. M. Standish, Table 1, valid 1800 to 2050; arcminute-level for the planets used here, a few hundredths of a
degree for Jupiter and Saturn, degrading slowly after 2050). The geocentric conversion follows Meeus ch. 33
(light-time, precession in longitude, nutation, true obliquity); magnitudes follow Meeus ch. 41 with the ring
tilt term for Saturn (the small ring-longitude term is omitted: under 0.3 mag).

Units: degrees, astronomical units, Julian days (UT), stellar magnitude. Azimuth is from true north, clockwise.
"""

import math
from dataclasses import dataclass

from .coords import equatorial_to_horizontal
from .timeutil import delta_t_seconds

_J2000_JD = 2451545.0
_LIGHT_DAYS_PER_AU = 0.0057755183

# name: (a0, a_rate, e0, e_rate, I0, I_rate, L0, L_rate, long_peri0, long_peri_rate, long_node0, long_node_rate);
# angles in degrees, rates per Julian century, a in AU.
_ELEMENTS = {
    "venus": (0.72333566, 0.00000390, 0.00677672, -0.00004107, 3.39467605, -0.00078890,
              181.97909950, 58517.81538729, 131.60246718, 0.00268329, 76.67984255, -0.27769418),
    "earth": (1.00000261, 0.00000562, 0.01671123, -0.00004392, -0.00001531, -0.01294668,
              100.46457166, 35999.37244981, 102.93768193, 0.32327364, 0.0, 0.0),
    "mars": (1.52371034, 0.00001847, 0.09339410, 0.00007882, 1.84969142, -0.00813131,
             -4.55343205, 19140.30268499, -23.94362959, 0.44441088, 49.55953891, -0.29257343),
    "jupiter": (5.20288700, -0.00011607, 0.04838624, -0.00013253, 1.30439695, -0.00183714,
                34.39644051, 3034.74612775, 14.72847983, 0.21252668, 100.47390909, 0.20469106),
    "saturn": (9.53667594, -0.00125060, 0.05386179, -0.00050991, 2.48599187, 0.00193609,
               49.95424423, 1222.49362201, 92.59887831, -0.41897216, 113.66242448, -0.28867794),
}
PLANET_NAMES = ("venus", "mars", "jupiter", "saturn")


@dataclass(frozen=True)
class PlanetPosition:
    name: str
    ra_deg: float  # apparent, of date
    dec_deg: float
    azimuth_deg: float  # geometric, geocentric parallax ignored (under 0.01 degrees for these planets)
    elevation_deg: float
    magnitude: float


def _heliocentric(name: str, t: float) -> tuple[float, float, float]:
    """Heliocentric ecliptic rectangular coordinates (J2000 mean ecliptic), AU, ``t`` in Julian centuries from J2000."""
    a0, da, e0, de, i0, di, l0, dl, w0, dw, n0, dn = _ELEMENTS[name]
    a, e, inc = a0 + da * t, e0 + de * t, math.radians(i0 + di * t)
    mean_longitude, peri_longitude, node = l0 + dl * t, w0 + dw * t, math.radians(n0 + dn * t)
    mean_anomaly = math.radians((mean_longitude - peri_longitude + 180.0) % 360.0 - 180.0)
    omega = math.radians(peri_longitude) - node  # argument of perihelion
    ecc_anomaly = mean_anomaly + e * math.sin(mean_anomaly)
    for _ in range(30):  # Kepler's equation by Newton's method
        delta = (ecc_anomaly - e * math.sin(ecc_anomaly) - mean_anomaly) / (1.0 - e * math.cos(ecc_anomaly))
        ecc_anomaly -= delta
        if abs(delta) < 1e-12:
            break
    xp = a * (math.cos(ecc_anomaly) - e)
    yp = a * math.sqrt(1.0 - e * e) * math.sin(ecc_anomaly)
    co, so, cn, sn, ci, si = math.cos(omega), math.sin(omega), math.cos(node), math.sin(node), math.cos(inc), math.sin(inc)
    x = (co * cn - so * sn * ci) * xp + (-so * cn - co * sn * ci) * yp
    y = (co * sn + so * cn * ci) * xp + (-so * sn + co * cn * ci) * yp
    z = (so * si) * xp + (co * si) * yp
    return x, y, z


def planet_positions(jd_ut: float, lat_deg: float, lon_deg: float) -> dict[str, PlanetPosition]:
    """Apparent place and brightness of Venus, Mars, Jupiter and Saturn for a UT Julian day and a place."""
    jde = jd_ut + delta_t_seconds(2000.0 + (jd_ut - _J2000_JD) / 365.25) / 86400.0
    t_now = (jde - _J2000_JD) / 36525.0
    earth = _heliocentric("earth", t_now)
    omega = math.radians(125.04 - 1934.136 * t_now)
    obliquity = math.radians(23.439291 - 0.0130042 * t_now + 0.00256 * math.cos(omega))
    nutation_deg = -0.00478 * math.sin(omega)
    precession_deg = 1.3969713 * t_now + 0.0003086 * t_now**2  # general precession in longitude since J2000
    earth_sun = math.sqrt(sum(c * c for c in earth))

    out: dict[str, PlanetPosition] = {}
    for name in PLANET_NAMES:
        light_days = 0.0
        for _ in range(3):  # light-time: where the planet was when the light left it
            p = _heliocentric(name, t_now - light_days / 36525.0)
            gx, gy, gz = p[0] - earth[0], p[1] - earth[1], p[2] - earth[2]
            delta = math.sqrt(gx * gx + gy * gy + gz * gz)
            light_days = _LIGHT_DAYS_PER_AU * delta
        r = math.sqrt(sum(c * c for c in p))
        lon = (math.degrees(math.atan2(gy, gx)) + precession_deg + nutation_deg) % 360.0
        lat = math.degrees(math.atan2(gz, math.hypot(gx, gy)))
        lam, bet = math.radians(lon), math.radians(lat)
        ra = math.degrees(math.atan2(math.sin(lam) * math.cos(obliquity) - math.tan(bet) * math.sin(obliquity), math.cos(lam))) % 360.0
        dec = math.degrees(math.asin(math.sin(bet) * math.cos(obliquity) + math.cos(bet) * math.sin(obliquity) * math.sin(lam)))

        cos_i = (r * r + delta * delta - earth_sun * earth_sun) / (2.0 * r * delta)
        phase_deg = math.degrees(math.acos(max(-1.0, min(1.0, cos_i))))
        base = 5.0 * math.log10(r * delta)
        if name == "venus":
            mag = -4.40 + base + 0.0009 * phase_deg + 0.000239 * phase_deg**2 - 0.00000065 * phase_deg**3
        elif name == "mars":
            mag = -1.52 + base + 0.016 * phase_deg
        elif name == "jupiter":
            mag = -9.40 + base + 0.005 * phase_deg
        else:  # saturn: ring tilt B toward the earth; the ring plane is inclined 28.075 deg to the ecliptic, node at 169.508 deg
            ring_i, ring_node = math.radians(28.075216), math.radians(169.508470)
            lam_j2000 = math.radians(lon - precession_deg - nutation_deg)
            sin_b = math.sin(ring_i) * math.cos(bet) * math.sin(lam_j2000 - ring_node) - math.cos(ring_i) * math.sin(bet)
            mag = -8.88 + base - 2.60 * abs(sin_b) + 1.25 * sin_b**2
        az, el = equatorial_to_horizontal(ra, dec, jd_ut, lat_deg, lon_deg)
        out[name] = PlanetPosition(name, ra, dec, az, el, mag)
    return out
