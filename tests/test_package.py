"""Tests for ``skyscape/__init__.py`` and ``skyscape/blender_manifest.toml``."""

import os
import tomllib

import pytest

import skyscape

_MANIFEST = os.path.join(os.path.dirname(skyscape.__file__), "blender_manifest.toml")


def _manifest() -> dict:
    with open(_MANIFEST, "rb") as fh:
        return tomllib.load(fh)


def test_manifest_identity():
    m = _manifest()
    assert m["id"] == "skyscape"
    assert m["type"] == "add-on"


def test_manifest_requires_blender_5():
    assert _manifest()["blender_version_min"].startswith("5.")


def test_manifest_license_is_gpl():
    assert "SPDX:GPL-3.0-or-later" in _manifest()["license"]


def test_manifest_tagline_fits_extensions_rules():
    tagline = _manifest()["tagline"]
    assert len(tagline) <= 64
    assert not tagline.endswith(".")


def test_package_has_no_bl_info():
    # Extensions take metadata from the manifest; a stale bl_info would drift out of sync with it.
    assert not hasattr(skyscape, "bl_info")


@pytest.mark.blender
def test_register_unregister_roundtrip():
    skyscape.register()
    skyscape.unregister()
    skyscape.register()
    skyscape.unregister()
