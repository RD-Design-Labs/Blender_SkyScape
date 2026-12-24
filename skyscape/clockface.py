"""Geometry of the clock dial: hand angles, dragging, snapping, placement and hit regions. Pure Python, no bpy.

Time is minutes after midnight, 0 to 1440. Angles are degrees clockwise from 12 o'clock. Lengths and positions are
pixels in the viewport region, y up. The dial is a 12-hour face; AM and PM come from the time itself.
"""

import math
from dataclasses import dataclass

DAY_MINUTES = 1440
HOUR_HAND_LENGTH = 0.42  # of the face radius
MINUTE_HAND_LENGTH = 0.62  # ends short of the numerals
_DEGREES_PER_MINUTE = {"minute": 6.0, "hour": 0.5}
_BASE_RADIUS_PX = 105.0  # at UI scale 1
_MARGIN_PX = 12.0
_HALF_WIDTH = 1.15  # half the panel's width, in radii
_STRIP = 0.36  # height of the strips above (readout, close) and below (AM, PM) the face, in radii
_HALF_HEIGHT = _HALF_WIDTH + _STRIP
_DEAD_CENTRE = 0.12  # in radii: too close to the pivot to tell the hands apart


def hand_angles_deg(minutes: float) -> tuple[float, float]:
    """(hour hand, minute hand) angles for a time."""
    return minutes * 0.5 % 360.0, minutes * 6.0 % 360.0


def _turn_deg(from_deg: float, to_deg: float) -> float:
    """The shorter signed turn between two angles, -180 to 180."""
    return (to_deg - from_deg + 180.0) % 360.0 - 180.0


def drag_minutes(minutes: float, hand: str, from_deg: float, to_deg: float) -> float:
    """The time after turning ``hand`` ("hour" or "minute") between two pointer angles; wraps within the day."""
    return (minutes + _turn_deg(from_deg, to_deg) / _DEGREES_PER_MINUTE[hand]) % DAY_MINUTES


def snap(minutes: float, step: int) -> int:
    """The nearest whole ``step`` minutes, 0 to 1439."""
    return round(minutes / step) * step % DAY_MINUTES


@dataclass(frozen=True)
class DialLayout:
    """Where the dial is drawn: the centre and radius of its face."""

    cx: float
    cy: float
    radius: float

    @classmethod
    def fit(cls, width: float, height: float, right_inset: float, y: float, scale: float) -> "DialLayout":
        """Against the right side of a ``width`` by ``height`` region, clear of ``right_inset`` (the sidebar), centred on
        ``y`` as far as it fits. Shrinks for a small region. ``scale`` is the UI scale."""
        room = width - right_inset
        margin = min(_MARGIN_PX * scale, room * 0.1, height * 0.1)
        radius = min(_BASE_RADIUS_PX * scale, (room - 2 * margin) / (2 * _HALF_WIDTH), (height - 2 * margin) / (2 * _HALF_HEIGHT))
        half = _HALF_HEIGHT * radius + margin
        return cls(room - margin - _HALF_WIDTH * radius, min(max(y, half), height - half), radius)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(left, bottom, right, top) of the whole panel."""
        w, h = _HALF_WIDTH * self.radius, _HALF_HEIGHT * self.radius
        return self.cx - w, self.cy - h, self.cx + w, self.cy + h

    def button(self, name: str) -> tuple[float, float, float, float]:
        """(left, bottom, right, top) of "am", "pm" or "close"."""
        left, bottom, right, top = self.bounds
        gap, size = 0.08 * self.radius, (_STRIP - 0.08) * self.radius
        if name == "close":
            return right - gap - size, top - gap - size, right - gap, top - gap
        if name == "am":
            return left + gap, bottom + gap, self.cx - gap / 2, bottom + gap + size
        if name == "pm":
            return self.cx + gap / 2, bottom + gap, right - gap, bottom + gap + size
        raise KeyError(name)

    def angle_deg(self, x: float, y: float) -> float:
        """Angle of a point seen from the centre, clockwise from 12."""
        return math.degrees(math.atan2(x - self.cx, y - self.cy)) % 360.0

    def hit(self, x: float, y: float, minutes: float) -> str:
        """What is under a point: "hour", "minute" (the hand a drag there turns), "am", "pm", "close", "face" or "outside"."""
        left, bottom, right, top = self.bounds
        if not (left <= x <= right and bottom <= y <= top):
            return "outside"
        for name in ("am", "pm", "close"):
            x0, y0, x1, y1 = self.button(name)
            if x0 <= x <= x1 and y0 <= y <= y1:
                return name
        distance = math.hypot(x - self.cx, y - self.cy) / self.radius
        if distance > 1.0 or distance < _DEAD_CENTRE:
            return "face"
        if distance > HOUR_HAND_LENGTH + 0.08:
            return "minute"
        hour, minute = hand_angles_deg(minutes)
        angle = self.angle_deg(x, y)
        return "hour" if abs(_turn_deg(hour, angle)) < abs(_turn_deg(minute, angle)) else "minute"
