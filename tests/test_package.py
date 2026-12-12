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


def _network_modules() -> set[str]:
    """Package modules that import a networking library."""
    root = os.path.dirname(skyscape.__file__)
    found = set()
    for folder, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    text = fh.read()
                if any(f"import {lib}" in text or f"from {lib}" in text for lib in ("urllib.request", "http.client", "socket", "requests")):
                    found.add(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
    return found


def test_network_permission_declared_exactly_because_code_uses_it():
    permissions = _manifest().get("permissions", {})
    assert _network_modules() == {"geo/online.py"}  # only the optional lookup touches the network
    assert "network" in permissions
    assert 0 < len(permissions["network"]) <= 64
    # clipboard: the Paste Coordinates operator reads window_manager.clipboard. Nothing else (files, camera, microphone) is declared.
    assert set(permissions) == {"network", "clipboard"}
    assert 0 < len(permissions["clipboard"]) <= 64


def test_every_bundled_dataset_is_credited_in_readme():
    """Each file or folder shipped under skyscape/data must be named in the README's credits (CLAUDE.md: credit every data source)."""
    root = os.path.dirname(skyscape.__file__)
    readme_path = os.path.join(os.path.dirname(root), "README.md")
    with open(readme_path, encoding="utf-8") as fh:
        readme = fh.read()
    missing = [name for name in sorted(os.listdir(os.path.join(root, "data"))) if name not in readme]
    assert not missing, f"not credited in README.md: {missing}"


@pytest.mark.blender
def test_extension_zip_size_under_budget(tmp_path):
    """Build the extension with Blender's own command and keep it under 10 MB (the spec's 'a few MB')."""
    import subprocess

    import bpy

    source = os.path.dirname(skyscape.__file__)
    result = subprocess.run(
        [bpy.app.binary_path, "--factory-startup", "--background", "--command", "extension", "build",
         "--source-dir", source, "--output-dir", str(tmp_path)],
        capture_output=True, text=True, timeout=300, check=False,
    )
    zips = list(tmp_path.glob("*.zip"))
    assert result.returncode == 0 and len(zips) == 1, result.stdout + result.stderr
    size_mb = zips[0].stat().st_size / 1e6
    print(f"EXTENSION ZIP {zips[0].name}: {size_mb:.2f} MB")
    assert size_mb < 10.0


@pytest.mark.blender
def test_extension_zip_leaves_out_caches_and_dev_files(tmp_path):
    import subprocess
    import zipfile

    import bpy

    source = os.path.dirname(skyscape.__file__)
    subprocess.run(
        [bpy.app.binary_path, "--factory-startup", "--background", "--command", "extension", "build",
         "--source-dir", source, "--output-dir", str(tmp_path)],
        capture_output=True, text=True, timeout=300, check=True,
    )
    names = zipfile.ZipFile(next(tmp_path.glob("*.zip"))).namelist()
    assert "blender_manifest.toml" in names
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]
