"""Sky Condition: from one slider and a seed to a set of cloud layers, wind and visibility. Pure Python, no bpy.

The Sky Condition slider (0 clear to 1 overcast) chooses which cloud forms exist and how much of the sky each covers
(spec S5.5). The seed varies only weather-like parameters (pattern seeds, layer mix, base height, wind, visibility),
never astronomy (spec S5.7). Everything is drawn from ``random.Random(seed)``, never the global generator, and the
draws happen in a fixed order, so a given seed and condition always give the same state, with or without locks.

Units: metres, metres per second, degrees (wind direction is where the wind blows FROM, clockwise from north, the
meteorological convention), kilometres. Coverage and haze are 0 to 1.
"""

import math
import random
from dataclasses import dataclass, replace
from typing import Literal

CloudKind = Literal[
    "cirrus", "cirrostratus", "cirrocumulus", "altocumulus", "altostratus", "stratocumulus", "stratus", "cumulus"
]

# Realistic cloud base heights above ground, metres (spec S5.5, WMO cloud atlas, plan Task 12).
BASE_ALTITUDE_RANGE_M: dict[str, tuple[float, float]] = {
    "cirrus": (6000.0, 12000.0),
    "cirrostratus": (6000.0, 12000.0),
    "cirrocumulus": (6000.0, 10000.0),
    "altocumulus": (2000.0, 6000.0),
    "altostratus": (2000.0, 6000.0),
    "stratocumulus": (500.0, 2000.0),
    "stratus": (200.0, 1500.0),
    "cumulus": (500.0, 2500.0),
}
THICKNESS_RANGE_M: dict[str, tuple[float, float]] = {
    "cirrus": (300.0, 2000.0),
    "cirrostratus": (500.0, 3000.0),
    "cirrocumulus": (200.0, 1000.0),
    "altocumulus": (200.0, 1000.0),
    "altostratus": (1000.0, 3000.0),
    "stratocumulus": (200.0, 800.0),
    "stratus": (200.0, 1000.0),
    "cumulus": (300.0, 1500.0),
}
# How much a unit of coverage blocks direct sun: thin high ice cloud lets most of it through.
_OPACITY: dict[str, float] = {
    "cirrus": 0.25, "cirrostratus": 0.45, "cirrocumulus": 0.3, "altocumulus": 0.9,
    "altostratus": 0.97, "stratocumulus": 1.0, "stratus": 1.0, "cumulus": 1.0,
}
WIND_SPEED_RANGE_MS = (0.0, 25.0)
VISIBILITY_RANGE_KM = (5.0, 80.0)
_SEED_LIMIT = 2**31
MAX_LAYERS = 3  # the most layers any condition makes, and the number of layer slots in the shaders

OKTA_LABELS = ("Clear", "Few", "Scattered", "Broken", "Overcast")
_BAND_EDGES = (0.1, 0.3, 0.55, 0.9)  # slider values where Clear/Few/Scattered/Broken/Overcast begin


@dataclass(frozen=True)
class CloudLayer:
    kind: CloudKind
    base_altitude_m: float
    thickness_m: float
    coverage: float  # 0 to 1 of the sky
    wind_speed_ms: float
    wind_direction_deg: float  # where the wind blows from, clockwise from north
    seed: int  # pattern seed for the noise fields


@dataclass(frozen=True)
class SkyState:
    condition: float  # the Sky Condition slider, 0 clear to 1 overcast
    layers: tuple[CloudLayer, ...]  # lowest first
    visibility_km: float
    haze: float  # 0 clear air to 1 thick haze
    weather: None = None  # reserved hook for rain, snow, fog banks; v1 leaves it None


@dataclass(frozen=True)
class Locks:
    """Parameter groups that keep their previous values when the sky is regenerated."""

    condition: bool = False
    wind: bool = False  # every layer's wind speed and direction
    layers: bool = False  # the whole cloud-layer set (kinds, heights, coverage, patterns, wind)
    haze: bool = False  # visibility and haze


def okta_label(condition: float) -> str:
    """Coverage name for a Sky Condition value: Clear, Few, Scattered, Broken or Overcast."""
    c = min(max(condition, 0.0), 1.0)
    return OKTA_LABELS[sum(c >= edge for edge in _BAND_EDGES)]


def effective_cloud_cover(state: SkyState) -> float:
    """Chance, 0 to 1, that cloud blocks the sun: layers combine as independent screens weighted by opacity.

    This is the ``cloud_cover`` input of ``lighting.sun_light``.
    """
    clear = 1.0
    for layer in state.layers:
        clear *= 1.0 - _OPACITY[layer.kind] * layer.coverage
    return min(max(1.0 - clear, 0.0), 1.0)


def _ramp(c: float, c0: float, c1: float, v0: float, v1: float) -> float:
    t = min(max((c - c0) / (c1 - c0), 0.0), 1.0)
    return v0 + (v1 - v0) * t


def _plan(c: float, rng: random.Random) -> list[tuple[str, float]]:
    """Which layers exist for slider value ``c``: ``(kind, coverage)`` pairs. Draws a fixed number of randoms.

    Coverages are true shares of the sky, chosen so that the layers together cover what the name says in oktas (eighths):
    Few 1-2, Scattered 3-4, Broken 5-7. They meet at the band edges, so the sky fills up without jumps."""
    pick_a, pick_b, pick_c, jitter_a, jitter_b = (rng.random() for _ in range(5))
    j = 0.85 + 0.3 * jitter_a  # +-15% coverage variation by seed
    k = 0.85 + 0.3 * jitter_b
    label = okta_label(c)
    plan: list[tuple[str, float]]
    if label == "Clear":
        plan = [("cirrus", _ramp(c, 0.0, 0.1, 0.01, 0.05) * j), ("cumulus", _ramp(c, 0.0, 0.1, 0.0, 0.03) * k)]
    elif label == "Few":
        plan = [("cirrus", _ramp(c, 0.1, 0.3, 0.05, 0.08) * j), ("cumulus", _ramp(c, 0.1, 0.3, 0.03, 0.17) * k)]
    elif label == "Scattered":
        high = "cirrocumulus" if pick_a < 0.5 else "altocumulus"
        plan = [
            ("cumulus" if pick_b < 0.6 else "stratocumulus", _ramp(c, 0.3, 0.55, 0.19, 0.38) * j),
            (high, _ramp(c, 0.3, 0.55, 0.06, 0.14) * k),
            ("cirrus", 0.05),
        ]
    elif label == "Broken":
        plan = [
            ("stratocumulus" if pick_b < 0.7 else "cumulus", _ramp(c, 0.55, 0.9, 0.36, 0.72) * j),
            ("altocumulus", _ramp(c, 0.55, 0.9, 0.14, 0.5) * k),
            ("cirrocumulus" if pick_c < 0.5 else "cirrostratus", _ramp(c, 0.55, 0.9, 0.1, 0.3)),
        ]
    else:  # Overcast: one deck that covers the sky, with a veil of ice cloud above
        deck = "stratus" if pick_a < 0.5 else "altostratus"
        plan = [(deck, _ramp(c, 0.9, 1.0, 0.93, 1.0)), ("cirrostratus", 0.4 + 0.5 * pick_b)]
    return [(kind, min(max(cover, 0.0), 1.0)) for kind, cover in plan]


def _generate(condition: float, seed: int) -> SkyState:
    rng = random.Random(seed)
    c = min(max(float(condition), 0.0), 1.0)
    plan = _plan(c, rng)
    base_wind_dir = rng.uniform(0.0, 360.0)
    base_wind_speed = rng.uniform(1.0, 9.0)
    layers = []
    for kind, coverage in plan:
        lo, hi = BASE_ALTITUDE_RANGE_M[kind]
        base = rng.uniform(lo, hi)
        thickness = rng.uniform(*THICKNESS_RANGE_M[kind])
        # Wind strengthens and veers with height: the jet-stream-level ice clouds move fastest.
        height_factor = 1.0 + 2.2 * min(base / 12000.0, 1.0)
        speed = min(base_wind_speed * height_factor * rng.uniform(0.8, 1.2), WIND_SPEED_RANGE_MS[1])
        direction = (base_wind_dir + 25.0 * (base / 12000.0) + rng.uniform(-10.0, 10.0)) % 360.0
        layers.append(CloudLayer(kind, base, thickness, coverage, speed, direction, rng.randrange(_SEED_LIMIT)))
    layers.sort(key=lambda layer: layer.base_altitude_m)
    # Fewer, clearer days are less hazy; overcast is murkier. Visibility 5-80 km, haze follows it on a log scale.
    low, high = _ramp(c, 0.0, 1.0, 30.0, 8.0), _ramp(c, 0.0, 1.0, 80.0, 35.0)
    visibility = min(max(rng.uniform(low, high), VISIBILITY_RANGE_KM[0]), VISIBILITY_RANGE_KM[1])
    haze = min(max(1.0 - math.log(visibility / VISIBILITY_RANGE_KM[0]) / math.log(VISIBILITY_RANGE_KM[1] / VISIBILITY_RANGE_KM[0]), 0.0), 1.0)
    return SkyState(c, tuple(layers), visibility, haze)


def build_sky_state(condition: float, seed: int, locks: Locks | None = None, previous: SkyState | None = None) -> SkyState:
    """Sky state for a Sky Condition value (0 to 1) and a seed.

    ``locks`` defaults to nothing locked. Locked groups are copied from ``previous`` (ignored when there is none). Locking ``condition`` also means the
    cloud mix is built for the previous condition, not the one passed in. A locked ``layers`` set is copied whole, so
    ``wind`` then has nothing left to do; a locked ``wind`` gives layer ``i`` the wind of ``previous.layers[i]``
    (the last previous layer if there are fewer).
    """
    locks = locks or Locks()
    if previous is not None and locks.condition:
        condition = previous.condition
    state = _generate(condition, seed)
    if previous is None:
        return state
    if locks.layers:
        state = replace(state, layers=previous.layers)
    elif locks.wind and previous.layers:
        last = len(previous.layers) - 1
        state = replace(state, layers=tuple(
            replace(layer, wind_speed_ms=previous.layers[min(i, last)].wind_speed_ms,
                    wind_direction_deg=previous.layers[min(i, last)].wind_direction_deg)
            for i, layer in enumerate(state.layers)
        ))
    if locks.haze:
        state = replace(state, visibility_km=previous.visibility_km, haze=previous.haze)
    return state
