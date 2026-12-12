"""Parse coordinates pasted by the user: decimal, hemisphere letters, degrees-minutes-seconds, map links.

Pure Python. Returns ``(lat_deg, lon_deg)`` or ``None`` for anything it does not understand or that is out of range
(latitude beyond 90, longitude beyond 180, minutes or seconds of 60 or more). Plain space-separated degrees,
minutes and seconds without ``°`` marks are deliberately not accepted: ``"47.6 122.3"`` means two decimals.
"""

import re
import urllib.parse

_NUM = r"\d+(?:\.\d+)?"


def _angle(i: int) -> str:
    return (
        rf"(?:(?P<pre{i}>[NSEW])\s*)?(?P<sign{i}>[-+])?\s*(?P<d{i}>{_NUM})(?![\d.])\s*"
        rf"(?:[°º]\s*(?:(?P<m{i}>{_NUM})(?![\d.])\s*['′’]\s*(?:(?P<s{i}>{_NUM})(?![\d.])\s*[\"″”]?)?)?)?"
        rf"(?(pre{i})|\s*(?P<post{i}>[NSEW])?)"
    )


_PAIR = re.compile(rf"^\s*\(?\s*{_angle(1)}\s*[,;]?\s*{_angle(2)}\s*\)?\s*$", re.IGNORECASE)
_NUMBER = r"-?\d+(?:\.\d+)?"
_OSM_MAP = re.compile(rf"#map=\d+(?:\.\d+)?/({_NUMBER})/({_NUMBER})")
_OSM_MARKER = re.compile(rf"[?&]mlat=({_NUMBER})&(?:amp;)?mlon=({_NUMBER})")
_OSM_LATLON = re.compile(rf"[?&]lat=({_NUMBER})&(?:amp;)?lon=({_NUMBER})")
_GOOGLE_AT = re.compile(rf"@({_NUMBER}),({_NUMBER})(?:,|\b)")
_GOOGLE_DATA = re.compile(rf"!3d({_NUMBER})!4d({_NUMBER})")


def _in_range(lat: float, lon: float) -> tuple[float, float] | None:
    return (lat, lon) if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 else None


def _value(match: re.Match, i: int) -> tuple[float, str | None] | None:
    """Signed decimal degrees of one angle, and its hemisphere letter if any."""
    deg = float(match.group(f"d{i}"))
    minutes = match.group(f"m{i}")
    seconds = match.group(f"s{i}")
    minutes_f = float(minutes) if minutes else 0.0
    seconds_f = float(seconds) if seconds else 0.0
    if minutes_f >= 60.0 or seconds_f >= 60.0:
        return None
    value = deg + minutes_f / 60.0 + seconds_f / 3600.0
    pre, post = match.group(f"pre{i}"), match.group(f"post{i}")
    letter = (pre or post or "").upper() or None
    sign = match.group(f"sign{i}")
    if letter and sign:
        return None  # "-47 S" is contradictory
    negative = sign == "-" or letter in ("S", "W")
    return (-value if negative else value), letter


def _parse_pair(text: str) -> tuple[float, float] | None:
    text = re.sub(r"\s+", " ", text)  # runs of whitespace make the pair regex backtrack without bound
    m = _PAIR.match(text)
    if not m:
        return None
    first, second = _value(m, 1), _value(m, 2)
    if first is None or second is None:
        return None
    (a, la), (b, lb) = first, second
    if la is None and lb is None:
        return _in_range(a, b)
    if la is None or lb is None:
        return None  # letters on one angle only
    if la in "NS" and lb in "EW":
        return _in_range(a, b)
    if la in "EW" and lb in "NS":
        return _in_range(b, a)
    return None  # two latitudes or two longitudes


def parse_coordinates(text: str) -> tuple[float, float] | None:
    """Latitude and longitude in degrees from pasted text, or ``None`` (see the module docstring)."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not text or len(text) > 2000:
        return None
    if "://" in text or text.lower().startswith(("www.", "maps.", "goo.gl")):
        text = urllib.parse.unquote(text)
        for pattern in (_OSM_MARKER, _OSM_LATLON, _OSM_MAP, _GOOGLE_DATA, _GOOGLE_AT):
            m = pattern.search(text)
            if m:
                return _in_range(float(m.group(1)), float(m.group(2)))
        return None
    return _parse_pair(text)
