"""When a sun move re-bakes the world light probe. The decision is pure; ``note_sun`` needs bpy (imported lazily).

Runtime values (``runtime``) redraw the Rendered viewport's sky without touching the world, but the world light probe
(the light the world casts on the scene) only re-bakes on ``world.update_tag()``, which also regenerates the world
shader (about 330 ms with clouds). So the probe is refreshed at once only for a move of more than
``REFRESH_ANGLE_DEG`` at least ``MIN_INTERVAL_S`` after the last refresh; any other move leaves one pending
``bpy.app.timers`` callback per world that refreshes once things settle. Animation renders do not rely on this:
the frame handler tags the scene, which re-bakes per frame.

Module state (per world name: the last refresh, the latest direction, the pending timer) is small and cleared by
``forget``: on file load for all worlds, on Remove Sky for that world. Timers look the world up by name, never keep
an ID pointer. Units: degrees, seconds (``time.monotonic``), directions are unit vectors (dimensionless).
"""

import math
import time
from collections.abc import Callable

from ..constants import OWNED_PROP

Vec3 = tuple[float, float, float]

REFRESH_ANGLE_DEG = 1.0
MIN_INTERVAL_S = 0.5
_MOVED_DEG = 1e-4  # below this the sun has not moved: a deferred refresh would change nothing

REFRESH_COUNT = 0  # world refreshes so far (tests read it)
_last: dict[str, tuple[Vec3, float]] = {}  # world name -> (sun direction, monotonic seconds) at the last refresh
_latest: dict[str, Vec3] = {}  # world name -> the newest sun direction noted
_pending: dict[str, Callable[[], None]] = {}  # world name -> its registered timer callback


def angle_deg(a: Vec3, b: Vec3) -> float:
    """Angle between two directions in degrees (inputs need not be normalised; a zero vector counts as 180)."""
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    if na == 0.0 or nb == 0.0:
        return 180.0
    cos = sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)
    return math.degrees(math.acos(min(max(cos, -1.0), 1.0)))


def should_refresh(last_dir: Vec3 | None, last_time_s: float, new_dir: Vec3, now_s: float) -> bool:
    """True when nothing was refreshed yet, or the sun moved more than ``REFRESH_ANGLE_DEG`` and at least
    ``MIN_INTERVAL_S`` passed since the last refresh."""
    if last_dir is None:
        return True
    return angle_deg(last_dir, new_dir) > REFRESH_ANGLE_DEG and now_s - last_time_s >= MIN_INTERVAL_S


def _refresh(world, direction: Vec3, now_s: float) -> None:
    global REFRESH_COUNT
    world.update_tag()
    REFRESH_COUNT += 1
    _last[world.name] = (direction, now_s)


def note_sun(world, sun_direction: Vec3) -> None:
    """Refresh ``world``'s light probe now if ``should_refresh``; otherwise make sure one deferred refresh is pending."""
    import bpy

    name = world.name
    direction = tuple(float(c) for c in sun_direction)
    now = time.monotonic()
    last = _last.get(name)
    _latest[name] = direction
    if should_refresh(last[0] if last else None, last[1] if last else 0.0, direction, now):
        _refresh(world, direction, now)
        return
    if angle_deg(last[0], direction) <= _MOVED_DEG or name in _pending:
        return
    callback = _deferred_for(name)
    _pending[name] = callback
    bpy.app.timers.register(callback, first_interval=MIN_INTERVAL_S)


def note_change(world) -> None:
    """The sky's light changed without the sun moving (weather, haze): refresh the probe, at most every
    ``MIN_INTERVAL_S``, with one deferred refresh when it comes sooner. Call it after ``note_sun`` has seen the sun."""
    import bpy

    name = world.name
    last = _last.get(name)
    now = time.monotonic()
    if last is None or now - last[1] >= MIN_INTERVAL_S:
        _refresh(world, _latest.get(name, (0.0, 0.0, 1.0)), now)
        return
    _last[name] = ((0.0, 0.0, 0.0), last[1])  # a zero direction counts as 180 degrees away: the deferred refresh will fire
    if name not in _pending:
        callback = _deferred_for(name)
        _pending[name] = callback
        bpy.app.timers.register(callback, first_interval=MIN_INTERVAL_S)


def _deferred_for(name: str) -> Callable[[], None]:
    def deferred() -> None:
        """Timer: refresh the world called ``name`` if it still exists and the sun moved since its last refresh."""
        import bpy

        if _pending.get(name) is deferred:
            del _pending[name]
        world = bpy.data.worlds.get(name)
        if world is not None and not world.get(OWNED_PROP):
            world = None  # the name now belongs to a world SkyScape did not make: leave it alone
        latest, last = _latest.get(name), _last.get(name)
        if world is not None and latest is not None and (last is None or angle_deg(last[0], latest) > _MOVED_DEG):
            _refresh(world, latest, time.monotonic())
        # returning None unregisters the timer: one shot

    return deferred


def pending(world_name: str) -> Callable[[], None] | None:
    """The timer callback waiting to refresh ``world_name``, or ``None``."""
    return _pending.get(world_name)


def forget(world_name: str | None = None) -> None:
    """Drop the state (and unregister the pending timer) of one world, or of every world when no name is given."""
    names = list(set(_last) | set(_latest) | set(_pending)) if world_name is None else [world_name]
    for name in names:
        callback = _pending.pop(name, None)
        if callback is not None:  # only note_sun registers one, so bpy is there
            import bpy

            if bpy.app.timers.is_registered(callback):
                bpy.app.timers.unregister(callback)
        _last.pop(name, None)
        _latest.pop(name, None)
