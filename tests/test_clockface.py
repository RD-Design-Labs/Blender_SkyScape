"""Tests for skyscape.clockface: the clock dial's angles, dragging and hit regions. Pure Python."""

import math

import pytest

from skyscape.clockface import DialLayout, drag_minutes, hand_angles_deg, snap


def _at(dial, angle_deg, radius_fraction):
    r = dial.radius * radius_fraction
    return dial.cx + r * math.sin(math.radians(angle_deg)), dial.cy + r * math.cos(math.radians(angle_deg))


@pytest.mark.parametrize(("minutes", "angles"), [(0, (0, 0)), (15 * 60 + 30, (105, 180)), (9 * 60, (270, 0)), (12 * 60, (0, 0))])
def test_hand_angles(minutes, angles):
    assert hand_angles_deg(minutes) == pytest.approx(angles)


def test_minute_hand_carries_the_time_across_twelve():
    assert drag_minutes(600.0, "minute", 350.0, 10.0) == pytest.approx(600.0 + 20.0 / 6.0)
    assert drag_minutes(719.0, "minute", 354.0, 0.0) == pytest.approx(720.0)  # 11:59 AM to noon
    assert drag_minutes(720.0, "minute", 0.0, 354.0) == pytest.approx(719.0)


def test_time_wraps_at_both_ends_of_the_day():
    assert drag_minutes(1439.0, "minute", 354.0, 0.0) == pytest.approx(0.0, abs=1e-6)
    assert drag_minutes(0.0, "minute", 0.0, 354.0) == pytest.approx(1439.0)


def test_hour_hand_flips_am_and_pm_at_twelve():
    assert drag_minutes(11 * 60, "hour", 330.0, 30.0) == pytest.approx(13 * 60)


def test_snap():
    assert [snap(m, 1) for m in (61.4, 1439.7)] == [61, 0]
    assert [snap(m, 5) for m in (62.4, 62.6, 1438.0)] == [60, 65, 0]


@pytest.mark.parametrize("size", [(1600, 900), (420, 380), (160, 140)])
def test_dial_stays_inside_the_viewport_and_clear_of_the_sidebar(size):
    for y in (0, size[1] / 2, size[1]):
        dial = DialLayout.fit(*size, right_inset=50, y=y, scale=1.5)
        left, bottom, right, top = dial.bounds
        assert left >= 0 and bottom >= 0 and right <= size[0] - 50 and top <= size[1]


def test_hit_regions():
    dial = DialLayout.fit(1600, 900, right_inset=300, y=450, scale=1.0)
    minutes = 3 * 60  # hour hand at 90 degrees, minute hand at 0
    assert dial.hit(*_at(dial, 90, 0.4), minutes) == "hour"
    assert dial.hit(*_at(dial, 0, 0.4), minutes) == "minute"
    assert dial.hit(*_at(dial, 90, 0.9), minutes) == "minute"  # beyond the hour hand's reach
    assert dial.hit(dial.cx, dial.cy, minutes) == "face"
    for name in ("am", "pm", "close"):
        x0, y0, x1, y1 = dial.button(name)
        assert dial.hit((x0 + x1) / 2, (y0 + y1) / 2, minutes) == name
    assert dial.hit(dial.bounds[0] - 1, dial.cy, minutes) == "outside"
    assert dial.hit(dial.bounds[0] + 1, dial.bounds[1] + 1, minutes) == "face"


def test_buttons_do_not_overlap_each_other_or_the_face():
    dial = DialLayout.fit(1600, 900, right_inset=300, y=450, scale=1.0)
    boxes = [dial.button(n) for n in ("am", "pm", "close")]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
        nearest = math.hypot(max(a[0] - dial.cx, 0, dial.cx - a[2]), max(a[1] - dial.cy, 0, dial.cy - a[3]))
        assert nearest >= dial.radius
