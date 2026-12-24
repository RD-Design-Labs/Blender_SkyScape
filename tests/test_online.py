"""Tests for skyscape.geo.online with a fake transport (no network is ever touched)."""

import json
import urllib.parse

import pytest

from skyscape.geo import online
from skyscape.geo.online import OnlineError

SEATTLE_JSON = json.dumps({
    "results": [
        {"id": 5809844, "name": "Seattle", "latitude": 47.60621, "longitude": -122.33207, "elevation": 56.0,
         "country_code": "US", "timezone": "America/Los_Angeles", "population": 780995,
         "admin1": "Washington", "country": "United States"},
        {"id": 13400065, "name": "Seattle", "latitude": 20.71951, "longitude": -103.37311, "elevation": 1537.0,
         "country_code": "MX", "timezone": "America/Mexico_City", "admin1": "Jalisco"},
    ],
    "generationtime_ms": 0.2,
}).encode()


class Recorder:
    def __init__(self, payload=b"{}"):
        self.payload, self.urls = payload, []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        return self.payload


def test_lookup_parses_name_elevation_timezone():
    cities = online.lookup_place("Seattle", transport=Recorder(SEATTLE_JSON))
    assert [c.name for c in cities] == ["Seattle", "Seattle"]
    first = cities[0]
    assert (first.lat_deg, first.lon_deg, first.elevation_m) == (47.60621, -122.33207, 56.0)
    assert first.tz_name == "America/Los_Angeles" and first.country == "US" and first.admin1 == "Washington"
    assert first.population == 780995
    assert cities[1].population == 0 and cities[1].country == "MX"  # population is optional in the reply


def test_network_failure_raises_online_error_with_message():
    def down(url):
        raise OSError("connection refused")

    with pytest.raises(OnlineError, match=r"(?i)internet|network|reach"):
        online.lookup_place("Seattle", transport=down)
    with pytest.raises(OnlineError):
        online.lookup_elevation_tz(47.6, -122.3, transport=down)


def test_timeout_is_an_online_error():
    def slow(url):
        raise TimeoutError("timed out")

    with pytest.raises(OnlineError):
        online.lookup_place("Seattle", transport=slow)


@pytest.mark.parametrize("junk", [b"", b"not json", b"[1, 2]", b'{"results": "oops"}', b'{"results": [1, "a"]}', b"\xff\xfe"])
def test_malformed_json_raises_online_error(junk):
    result_or_error = None
    try:
        result_or_error = online.lookup_place("Seattle", transport=lambda url: junk)
    except OnlineError as exc:
        assert str(exc)  # a human-readable message
        return
    # Entries that are not objects are skipped rather than crashing; the call must still return a list.
    assert result_or_error == []


def test_junk_from_the_transport_is_seen_by_the_error_path():
    # Negative control for the test above: valid input from the same transport is NOT an error.
    assert len(online.lookup_place("Seattle", transport=Recorder(SEATTLE_JSON))) == 2
    with pytest.raises(OnlineError):
        online.lookup_place("Seattle", transport=Recorder(b"<html>502 Bad Gateway</html>"))


def test_no_results_returns_empty_list():
    assert online.lookup_place("zzzzqqq", transport=Recorder(b'{"generationtime_ms": 0.1}')) == []
    assert online.lookup_place("zzzzqqq", transport=Recorder(b'{"results": []}')) == []


def test_entries_without_usable_fields_are_skipped():
    payload = json.dumps({"results": [
        {"name": "NoZone", "latitude": 1.0, "longitude": 2.0},
        {"name": "BadLat", "latitude": 95.0, "longitude": 2.0, "timezone": "UTC"},
        {"latitude": 1.0, "longitude": 2.0, "timezone": "UTC"},
        {"name": "Fine", "latitude": 1.0, "longitude": 2.0, "timezone": "Etc/UTC"},
    ]}).encode()
    assert [c.name for c in online.lookup_place("x", transport=Recorder(payload))] == ["Fine"]


def test_empty_query_makes_no_request():
    rec = Recorder(SEATTLE_JSON)
    assert online.lookup_place("   ", transport=rec) == []
    assert rec.urls == []


def test_request_url_contains_only_the_query():
    rec = Recorder(SEATTLE_JSON)
    online.lookup_place("São Paulo & more", limit=5, transport=rec)
    (url,) = rec.urls
    parts = urllib.parse.urlsplit(url)
    assert parts.scheme == "https" and parts.netloc == "geocoding-api.open-meteo.com"
    params = urllib.parse.parse_qs(parts.query)
    assert params["name"] == ["São Paulo & more"]
    assert set(params) == {"name", "count", "language", "format"}  # nothing else about the user
    assert params["count"] == ["5"]


def test_elevation_tz_request_has_only_coordinates():
    rec = Recorder(b'{"timezone": "America/Los_Angeles", "elevation": 93.0}')
    assert online.lookup_elevation_tz(47.6, -122.3, transport=rec) == (93.0, "America/Los_Angeles")
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(rec.urls[0]).query)
    assert set(params) == {"latitude", "longitude", "timezone", "current"}
    assert params["latitude"] == ["47.6"] and params["longitude"] == ["-122.3"]


def test_elevation_tz_returns_none_when_reply_lacks_fields():
    assert online.lookup_elevation_tz(47.6, -122.3, transport=Recorder(b'{"timezone": "UTC"}')) is None
    assert online.lookup_elevation_tz(95.0, 0.0, transport=Recorder(b"{}")) is None


def test_default_transport_sets_timeout_and_generic_agent(monkeypatch):
    seen = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n=-1):
            return b"{}"

    def fake_urlopen(request, timeout=None):
        seen["timeout"], seen["agent"], seen["url"] = timeout, request.get_header("User-agent"), request.full_url
        return FakeResponse()

    monkeypatch.setattr(online.urllib.request, "urlopen", fake_urlopen)
    assert online.default_transport("https://geocoding-api.open-meteo.com/v1/search?name=x") == b"{}"
    assert seen["timeout"] == 5
    assert seen["agent"] and "@" not in seen["agent"] and "SkyScape" in seen["agent"]


def test_default_transport_refuses_non_https():
    with pytest.raises(OnlineError):
        online.default_transport("file:///etc/passwd")


@pytest.mark.parametrize("error", [__import__("http.client").client.IncompleteRead(b"x"), __import__("http.client").client.BadStatusLine("x")])
def test_http_protocol_errors_degrade_to_a_message(error):
    """Review finding: http.client errors escaped as raw exceptions instead of OnlineError."""

    def broken(_url):
        raise error

    with pytest.raises(OnlineError):
        online.lookup_place("Seattle", transport=broken)
    with pytest.raises(OnlineError):
        online.lookup_elevation_tz(47.6, -122.3, transport=broken)


class Reply:
    """A fake HTTP reply: ``data`` in pieces, claiming ``length`` bytes."""

    def __init__(self, data=b"abcdefgh", length=None, url="https://example.org/file"):
        self.data, self.url = data, url
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def read(self, _size):
        piece, self.data = self.data[:3], self.data[3:]
        return piece

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _download(path, reply, cancelled=lambda: False, url="https://example.org/file"):
    seen = []
    done = online.download_file(url, str(path), lambda got, total: seen.append((got, total)), cancelled, opener=lambda *_a, **_k: reply)
    return done, seen


def test_download_writes_the_file_and_reports_progress(tmp_path):
    done, seen = _download(tmp_path / "f", Reply())
    assert done and (tmp_path / "f").read_bytes() == b"abcdefgh" and seen[-1] == (8, 8)


@pytest.mark.parametrize("reply", [Reply(length=100), Reply(url="http://example.org/file"), Reply(length=10**10)], ids=["cut short", "sent to http", "far too big"])
def test_a_bad_download_is_an_error_and_leaves_no_file(tmp_path, reply):
    with pytest.raises(OnlineError):
        _download(tmp_path / "f", reply)
    assert list(tmp_path.iterdir()) == []


def test_a_cancelled_download_leaves_no_file(tmp_path):
    assert _download(tmp_path / "f", Reply(), cancelled=lambda: True)[0] is False
    assert list(tmp_path.iterdir()) == []


def test_download_refuses_http_and_explains_a_lost_connection(tmp_path):
    with pytest.raises(OnlineError):
        _download(tmp_path / "f", Reply(), url="http://example.org/file")

    def lost(*_a, **_k):
        raise OSError("unplugged")

    with pytest.raises(OnlineError, match="connection"):
        online.download_file("https://example.org/file", str(tmp_path / "f"), lambda *_: None, lambda: False, opener=lost)
