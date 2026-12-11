"""Time zones and daylight saving, independent of any system tz database. Pure Python, no bpy.

Windows has no system IANA database and Blender's Python ships no ``tzdata``, so compiled zone files
are bundled in ``skyscape/data/zoneinfo/`` (built by ``scripts/bundle_zoneinfo.py``). Bundled files are
read directly with ``ZoneInfo.from_file``, so this module never touches the global ``zoneinfo`` search
path and behaves the same on every machine.

Units: datetimes are civil time; offsets are hours in labels.
"""

import os
import zoneinfo
from datetime import UTC, datetime, tzinfo

_BUNDLED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "zoneinfo")
_cache: dict[str, tzinfo] = {}


def get_tz(name: str) -> tzinfo:
    """Return the IANA zone ``name`` (e.g. ``"Europe/London"``).

    Looks in the bundled data first, then the system database. Raises ``KeyError`` naming the zone
    if it is unknown.
    """
    if name in _cache:
        return _cache[name]
    zone: tzinfo | None = None
    parts = name.split("/")
    safe = bool(name) and all(p and p not in (".", "..") and "\\" not in p and ":" not in p for p in parts)
    if safe:
        path = os.path.join(_BUNDLED_DIR, *parts)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                zone = zoneinfo.ZoneInfo.from_file(f, key=name)
        else:
            try:
                zone = zoneinfo.ZoneInfo(name)
            except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
                zone = None
    if zone is None:
        raise KeyError(f"Unknown time zone {name!r}: use an IANA name such as 'Europe/London'")
    _cache[name] = zone
    return zone


def local_to_utc(local_naive: datetime, tz: tzinfo) -> datetime:
    """Convert a naive civil time in ``tz`` to an aware UTC datetime.

    A time that does not exist (spring-forward gap) is read with the offset in force before the
    change, so it lands forward by the gap (02:30 becomes 03:30). A time that happens twice
    (fall-back overlap) resolves to the first occurrence.
    """
    if local_naive.tzinfo is not None:
        raise ValueError("local_to_utc needs a naive datetime")
    return local_naive.replace(tzinfo=tz, fold=0).astimezone(UTC)


def offset_label(dt: datetime) -> str:
    """Label an aware datetime's offset, e.g. ``"UTC-8 (PST)"`` or ``"UTC+5:30 (IST)"``."""
    offset = dt.utcoffset()
    if offset is None:
        raise ValueError("offset_label needs an aware datetime")
    minutes = round(offset.total_seconds() / 60)
    sign = "+" if minutes >= 0 else "-"
    hours, mins = divmod(abs(minutes), 60)
    text = f"UTC{sign}{hours}" + (f":{mins:02d}" if mins else "")
    abbr = dt.tzname()
    return f"{text} ({abbr})" if abbr else text
