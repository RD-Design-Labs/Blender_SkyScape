"""pytest bootstrap for SkyScape.

Two ways to run the suite:

* **Under Blender** (``run_tests_local.ps1`` / ``blender --background --python run_tests.py``):
  ``bpy`` is available, every test runs, and this is the *only* run that may claim the suite passed.
* **Under plain Python** (``python -m pytest tests/``): a fast loop for the pure-Python astronomy,
  geo and sky-model code. Tests marked ``@pytest.mark.blender`` are skipped, and the header and footer
  say so loudly so a partial run is never mistaken for a full one.

The repo root is *inserted* at the front of ``sys.path`` so the checkout under test is always the one
imported, never an installed copy of the extension.
"""

import os
import sys

import pytest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

try:
    import bpy

    HAS_BPY = True
except ImportError:
    bpy = None
    HAS_BPY = False


def pytest_report_header(config):
    if HAS_BPY:
        return [f"skyscape: Blender {'.'.join(str(v) for v in bpy.app.version)} (full run)"]
    return ["skyscape: bpy MISSING, tests marked 'blender' will SKIP (NOT a full run)"]


def pytest_collection_modifyitems(config, items):
    if HAS_BPY:
        return
    skip = pytest.mark.skip(reason="needs bpy (run under Blender)")
    for item in items:
        if "blender" in item.keywords:
            item.add_marker(skip)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if not HAS_BPY:
        terminalreporter.write_sep("=", "INCOMPLETE RUN: no bpy, Blender tests skipped", red=True)


if HAS_BPY:

    @pytest.fixture
    def addon():
        """SkyScape registered for the test, unregistered afterwards."""
        import skyscape

        skyscape.register()
        yield skyscape
        skyscape.unregister()

    @pytest.fixture
    def ui_scene(addon):
        """A fresh scene made active for operators, with its sky (if any) removed afterwards."""
        import types

        from skyscape.sky.scene_setup import find_owned, remove_sky

        scene = bpy.data.scenes.new("UI test scene")
        with bpy.context.temp_override(scene=scene):
            yield scene
        context = types.SimpleNamespace(scene=scene, window=None)
        if find_owned(context) is not None:
            remove_sky(context)
        bpy.data.scenes.remove(scene)
