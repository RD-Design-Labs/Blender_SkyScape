"""Run the SkyScape test suite inside Blender's Python.

Usage
-----
Run everything:
    blender --factory-startup --python-use-system-env --background --python run_tests.py

Run one file:
    blender ... --python run_tests.py -- tests/test_package.py

Prefer ``run_tests_local.ps1``, which supplies the flags and the PYTHONPATH.
"""

import os
import sys

import bpy  # noqa: F401  (must be imported first so mathutils and friends resolve)

# Project root first and as the working directory, so the checkout under test is
# the one imported. That ordering is load-bearing, not boilerplate.
_project_root = os.path.dirname(os.path.abspath(__file__))
os.chdir(_project_root)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)


def main() -> None:
    # Blender passes its own argv; everything after "--" is ours.
    try:
        user_args = sys.argv[sys.argv.index("--") + 1 :]
    except ValueError:
        user_args = []

    import pytest

    # Collection is delegated to pytest. There is no hand-maintained file list to drift.
    targets = [a for a in user_args if not a.startswith("-")] or ["tests/"]

    print("=" * 70)
    print("  SKYSCAPE TEST SUITE")
    print("=" * 70)
    print(f"  Running: {' '.join(targets)}\n")

    sys.exit(pytest.main(["-v", "--tb=short", *targets]))


if __name__ == "__main__":
    main()
