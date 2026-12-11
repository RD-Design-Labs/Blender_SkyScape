# Testing

> Standard: **Blender 5.1 locally**, Blender 5.0 LTS as the minimum supported version. Same pattern as the
> TreeGen add-on (`C:\ClaudeProjects\VegitationSimulation\TreeGen\Docs\05_Testing.md` has the long history).

## Which command

| Goal | Command |
|------|---------|
| Sign-off run (the only one that may claim "passed") | `.\run_tests_local.ps1` |
| One file | `.\run_tests_local.ps1 tests/test_x.py` |
| Minimum-version check | `.\run_tests_local.ps1 -Version 5.0` |
| Fast loop, pure-Python modules only | `python -m pytest tests/ -q` |
| Lint gate | `python -m ruff check .` |
| Extension manifest check | `blender --factory-startup --background --command extension validate skyscape` |

## Installs (this machine)

| Blender | Bundled Python | User-site for pytest/ruff |
|---------|----------------|---------------------------|
| 5.0 | 3.11 | `%APPDATA%\Python\Python311\site-packages` |
| 5.1 | 3.13 | `%APPDATA%\Python\Python313\site-packages` |

pytest, pytest-cov, coverage and ruff are installed in both. To (re)install for one Blender:
```powershell
& "C:\Program Files\Blender Foundation\Blender 5.1\5.1\python\bin\python.exe" -m pip install --user --no-warn-script-location pytest pytest-cov coverage ruff
```
System Python 3.11 has ruff and pytest too, which is what the fast loop uses.

## The two flags (raw `blender` calls only)

- `--factory-startup` keeps Blender from auto-loading any installed copy of the extension, so the checkout under test is the one tested.
- `--python-use-system-env` lets Blender see pytest in its user-site. Without it you get `No module named 'pytest'`.

The wrapper supplies both and derives `PYTHONPATH` from the chosen Blender's own interpreter. It also runs the
native call under `$ErrorActionPreference = "Continue"`: under `Stop`, PowerShell 5.1 turns the first harmless
stderr line into a terminating error and kills Blender mid-run (TreeGen lost weeks to this).

## No junction needed for tests

`tests/conftest.py` inserts the repo root on `sys.path` and imports `skyscape` directly. Nothing is installed into
Blender's add-on folders to run tests, so there is no stale-copy trap.

## Live Blender dev loop (not set up yet)

To see edits in an open Blender, junction `skyscape/` into the user extensions repo, e.g.
`%APPDATA%\Blender Foundation\Blender\5.1\extensions\user_default\skyscape`, then restart Blender (never call
`bpy.ops.script.reload()`; it also reloads the MCP add-on and kills the socket). This modifies the owner's
Blender profile, so ask before doing it.

## Conventions for writing tests
See `CLAUDE.md` § Tests. Short version: one file per module, negative-control every new check, reference data from
independent sources with provenance in `tests/data/`, and render-and-look for anything visual.
