"""Tests for skyscape.sky.probe_refresh: when a sun move re-bakes the world light probe.

The decision (``should_refresh``) is pure and runs in plain pytest; the deferred-refresh timer test needs Blender.
Angles in degrees, times in seconds.
"""

import math

import pytest

from skyscape.constants import OWNED_PROP
from skyscape.sky import probe_refresh
from skyscape.sky.probe_refresh import MIN_INTERVAL_S, REFRESH_ANGLE_DEG, should_refresh


def _dir(az_deg: float, el_deg: float) -> tuple[float, float, float]:
    az, el = math.radians(az_deg), math.radians(el_deg)
    return (math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el))


SUN = _dir(150.0, 30.0)


def _refreshes() -> int:
    return probe_refresh.REFRESH_COUNT


def test_thresholds_are_the_planned_values():
    assert (REFRESH_ANGLE_DEG, MIN_INTERVAL_S) == (1.0, 0.5)


def test_first_call_refreshes():
    assert should_refresh(None, 0.0, SUN, 0.0)


def test_small_move_waits():
    """Under a degree never refreshes at once, however long ago the last refresh was (the deferred timer settles it)."""
    assert not should_refresh(SUN, 0.0, _dir(150.0, 30.5), 100.0)


def test_big_move_after_interval_refreshes():
    assert should_refresh(SUN, 10.0, _dir(150.0, 32.0), 10.0 + MIN_INTERVAL_S)


def test_big_move_inside_interval_waits():
    assert not should_refresh(SUN, 10.0, _dir(150.0, 32.0), 10.0 + MIN_INTERVAL_S * 0.5)


@pytest.mark.blender
def test_note_sun_schedules_one_deferred_refresh():
    """First note refreshes at once; two small moves after it register exactly one timer for the world; the timer
    refreshes once (the sun moved), stops itself (returns None), and does nothing once the world is gone."""
    bpy = pytest.importorskip("bpy")
    world = bpy.data.worlds.new("SkyScape probe test world")
    world[OWNED_PROP] = True
    name = world.name
    probe_refresh.forget()
    try:
        start = _refreshes()
        probe_refresh.note_sun(world, SUN)
        assert _refreshes() == start + 1  # first call: refreshed at once
        assert not probe_refresh.pending(name)
        probe_refresh.note_sun(world, _dir(150.0, 30.3))
        first = probe_refresh.pending(name)
        probe_refresh.note_sun(world, _dir(150.0, 30.6))
        second = probe_refresh.pending(name)
        assert first is not None and second is first  # one timer per world, not one per move
        assert bpy.app.timers.is_registered(first)
        assert _refreshes() == start + 1  # small moves wait

        assert first() is None  # called by hand: background Blender does not run timers while a script runs
        assert _refreshes() == start + 2  # the sun moved since the last refresh
        assert probe_refresh.pending(name) is None
        if bpy.app.timers.is_registered(first):
            bpy.app.timers.unregister(first)

        probe_refresh.note_sun(world, _dir(150.0, 30.9))
        timer = probe_refresh.pending(name)
        assert timer is not None
        bpy.data.worlds.remove(world)
        world = None
        assert timer() is None  # the world is gone: nothing to refresh, no error
        assert _refreshes() == start + 2

        world = bpy.data.worlds.new(name)  # the user's world now has the name: a stale timer must not touch it
        probe_refresh._latest[name] = _dir(150.0, 45.0)
        assert probe_refresh._deferred_for(name)() is None
        assert _refreshes() == start + 2
    finally:
        probe_refresh.forget()
        if world is not None:
            bpy.data.worlds.remove(world)
    assert probe_refresh.pending(name) is None


@pytest.mark.blender
def test_forget_one_world_keeps_the_others():
    bpy = pytest.importorskip("bpy")
    worlds = [bpy.data.worlds.new(f"SkyScape probe test world {i}") for i in range(2)]
    probe_refresh.forget()
    try:
        for w in worlds:
            probe_refresh.note_sun(w, SUN)
            probe_refresh.note_sun(w, _dir(150.0, 30.4))
        kept = probe_refresh.pending(worlds[1].name)
        probe_refresh.forget(worlds[0].name)
        assert probe_refresh.pending(worlds[0].name) is None
        assert probe_refresh.pending(worlds[1].name) is kept
    finally:
        probe_refresh.forget()
        for w in worlds:
            bpy.data.worlds.remove(w)
