"""All of SkyScape's network use: the place lookup (Open-Meteo geocoding) and ``download_file`` for the Milky Way map. Both
run only when the user asks; the add-on is fully usable without them.

Privacy: a request carries only what the user typed (a place name) or the coordinates being looked up. The User-Agent
is generic and no identifier, account or other setting is sent. Every failure becomes an :class:`OnlineError` with a
message fit to show in the UI; nothing here lets a network error escape as another exception type.

The transport is injectable (``Transport = Callable[[str], bytes]``) so tests never touch the network.
"""

import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from .cities import City

Transport = Callable[[str], bytes]

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"  # used only for its elevation and timezone fields
TIMEOUT_SECONDS = 5
USER_AGENT = "SkyScape-Blender-Addon"
_MAX_RESPONSE_BYTES = 1_000_000
_MAX_QUERY_CHARS = 100
_MAX_DOWNLOAD_BYTES = 200_000_000
_CHUNK_BYTES = 1 << 18
_DOWNLOAD_TIMEOUT_SECONDS = 30  # without a byte arriving


class OnlineError(Exception):
    """A lookup failed; ``str(error)`` is a sentence a user can read."""


def default_transport(url: str) -> bytes:
    """GET ``url`` (https only) with a 5 second timeout and a generic User-Agent."""
    if not url.lower().startswith("https://"):
        raise OnlineError("Refusing a non-https address.")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read(_MAX_RESPONSE_BYTES)


def _fetch_json(url: str, transport: Transport) -> dict:
    try:
        raw = transport(url)
    except OnlineError:
        raise
    except (OSError, urllib.error.URLError, TimeoutError, http.client.HTTPException) as exc:
        raise OnlineError("Could not reach the lookup service. Check your internet connection, or pick the place from the offline list.") from exc
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:  # includes UnicodeDecodeError and JSONDecodeError
        raise OnlineError("The lookup service sent a reply SkyScape could not read.") from exc
    if not isinstance(data, dict):
        raise OnlineError("The lookup service sent a reply SkyScape could not read.")
    return data


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def lookup_place(query: str, limit: int = 8, transport: Transport = default_transport) -> list[City]:
    """Cities named like ``query``, from the online service. An empty query makes no request and returns ``[]``."""
    query = query.strip()[:_MAX_QUERY_CHARS]
    if not query or limit <= 0:
        return []
    params = urllib.parse.urlencode({"name": query, "count": min(limit, 100), "language": "en", "format": "json"})
    data = _fetch_json(f"{GEOCODING_URL}?{params}", transport)
    results = data.get("results", [])
    if not isinstance(results, list):
        raise OnlineError("The lookup service sent a reply SkyScape could not read.")
    cities = []
    for item in results:
        if not isinstance(item, dict):
            continue
        name, zone = item.get("name"), item.get("timezone")
        lat, lon = _number(item.get("latitude")), _number(item.get("longitude"))
        if not isinstance(name, str) or not isinstance(zone, str) or lat is None or lon is None:
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            continue
        elevation = _number(item.get("elevation"))
        population = _number(item.get("population"))
        cities.append(City(
            name=name,
            admin1=item["admin1"] if isinstance(item.get("admin1"), str) else "",
            country=item["country_code"] if isinstance(item.get("country_code"), str) else "",
            lat_deg=lat,
            lon_deg=lon,
            elevation_m=0.0 if elevation is None else elevation,
            tz_name=zone,
            population=0 if population is None else int(population),
        ))
    return cities[:limit]


def lookup_elevation_tz(lat_deg: float, lon_deg: float, transport: Transport = default_transport) -> tuple[float, str] | None:
    """``(elevation_m, iana_timezone)`` for a point, or ``None`` if the service has no answer or the point is invalid."""
    if not (-90.0 <= lat_deg <= 90.0 and -180.0 <= lon_deg <= 180.0):
        return None
    params = urllib.parse.urlencode({"latitude": f"{lat_deg:g}", "longitude": f"{lon_deg:g}", "timezone": "auto", "current": "temperature_2m"})
    data = _fetch_json(f"{FORECAST_URL}?{params}", transport)
    elevation, zone = _number(data.get("elevation")), data.get("timezone")
    if elevation is None or not isinstance(zone, str):
        return None
    return elevation, zone


def download_file(
    url: str, path: str, progress: Callable[[int, int], None], cancelled: Callable[[], bool], opener: Callable = urllib.request.urlopen
) -> bool:
    """Fetch ``url`` (https only) into ``path``, reporting ``progress(bytes so far, bytes in all)``. False when ``cancelled()``.

    Raises :class:`OnlineError` for anything else that goes wrong. A file that did not arrive whole is deleted."""
    if not url.lower().startswith("https://"):
        raise OnlineError("Refusing a non-https address.")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    done = False
    try:
        with opener(request, timeout=_DOWNLOAD_TIMEOUT_SECONDS) as response:
            if not response.geturl().lower().startswith("https://"):
                raise OnlineError("Refusing a non-https address.")
            total = int(response.headers.get("Content-Length") or 0)
            if not 0 < total <= _MAX_DOWNLOAD_BYTES:
                raise OnlineError("The server did not offer the expected file.")
            got = 0
            with open(path, "wb") as out:
                while got < total:
                    if cancelled():
                        return False
                    piece = response.read(_CHUNK_BYTES)
                    if not piece:
                        raise OnlineError("The connection was lost before the download finished. Try again.")
                    out.write(piece)
                    got += len(piece)
                    progress(got, total)
        done = True
        return True
    except (OSError, ValueError, http.client.HTTPException) as exc:  # URLError and a timeout are OSErrors, as is a full disk
        raise OnlineError("The download failed. Check your internet connection and free disk space, then try again.") from exc
    finally:
        if not done and os.path.exists(path):
            os.remove(path)
