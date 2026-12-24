# SkyScape: Claude Quick Ref (2026)

Free GPL Blender add-on (Extensions format, Blender 5.x+) for realistic **Earth** skies: pick a place,
date and time and get sun, sky, clouds, moon, stars and matching light, animated for timelapses.
Guiding test: **"Ultra Dynamic Sky look, Blender-simple."**

## Start / Finish Ritual

**At session start**
1. Read `Docs/00_Index.md`: orientation, active threads, codebase map.
2. The design is `Docs/superpowers/specs/2026-12-11-skyscape-design.md` (approved). The task list is
   `Docs/superpowers/plans/2026-12-11-skyscape-implementation.md`. Follow the plan; if reality disagrees
   with the spec, stop and ask, never silently deviate.
3. Hit a bug or surprise? grep `Docs/04_LessonsLearned.md` for the symptom or `[tag]`.

**At session end / after a meaningful change**
- Update `Docs/00_Index.md` if a file, module or decision was added.
- Add a tagged entry to `Docs/04_LessonsLearned.md` for any Blender surprise.
- Tick the task's checkboxes in the plan.

Ideas, to-dos and finished work follow the `idea` skill's conveyor: `Docs/Ideas/` then `Docs/ToDo/` then `Docs/Done/`.

## Core Rules
- **Never touch what we did not create.** Every datablock SkyScape makes carries the `skyscape_owned`
  custom property and the `SkyScape` name prefix. Create, change and remove act only on those. This is
  anti-goal #1 of the spec ("breaking scenes").
- Real-world units everywhere in the model and UI: metres, kilometres, m/s, degrees, W/m², lux, kelvin.
  **Radians to Blender APIs.** Convert at the boundary and say so in the name (`elevation_deg`).
- Astronomy is deterministic and pure Python (`skyscape/astro/`, no `bpy` import). The random seed only
  varies weather-like parameters, never astronomy.
- Never declare a manifest permission the code does not use. Network use is limited to the optional
  online city lookup, the map picker and the Milky Way download (approved 2026-12-23), and the add-on must be fully usable offline.
- Bundled data stays small (a few MB). If it nears tens of MB, stop and ask. Credit every data source in the README.

## Working Style & Git
- Conventional prefixes: `feat:`, `fix:`, `refactor:`, `chore:`, `docs:`, `test:`. Small, working commits.
- Branches: `feature/<desc>`, `bugfix/<issue>`, `experiment/<idea>`. Primary branch is `main`; never force-push it.
- **Solo workflow: branch, verify, merge to `main`. No PRs** unless someone else needs to read the change.
- Ask clarifying questions before large changes; list the plan first for multi-file features.

## Tests

```powershell
.\run_tests_local.ps1                      # full suite under Blender 5.1 (local standard)
.\run_tests_local.ps1 tests/test_x.py      # one file
.\run_tests_local.ps1 -Version 5.0         # the minimum supported version
```
```bash
python -m pytest tests/ -q                 # fast loop, plain Python: astro/geo/sky-model only
python -m ruff check .                     # lint gate; must be clean
```

- **Only the Blender app can claim the suite passed.** Plain Python skips `@pytest.mark.blender` tests
  and prints an `INCOMPLETE RUN` banner. Use it for the fast loop, not for sign-off.
- `--factory-startup` and `--python-use-system-env` are mandatory with a raw `blender` call; the wrapper supplies them.
- One test file per `skyscape/` module, flat. Never group by adjective.
- **A check you have never seen fail is not evidence.** Break what a test watches, confirm it goes red, and
  confirm the break actually landed before citing the test.
- **Reference data comes from independent sources** (NOAA, JPL Horizons, a dev-only skyfield run), never from
  the function under test. Reference JSON lives in `tests/data/` with its source and generation date.
- Probabilistic paths are forced by construction, never by seed-hunting.

## Lint
`python -m ruff check .` is the gate (config in `pyproject.toml`, identical to TreeGen). **`ruff format` is not
applied.** Read what a finding says before silencing it; prefix unused unpacked names with `_`; do not add
config ignores or `# noqa` for one-offs without asking.

## Verification Standard
A green suite is necessary but **not sufficient for anything you can see**. For sky, cloud, light or shader
changes, render it and look: a row of variants (the parameter swept across its range, same seed), plus a
comparison to a real reference photo for the condition. Use `render_viewport_to_path` and read the PNG.
Do not declare a visual change verified from numbers alone. If in-Blender verification is not possible, say so.

## Blender MCP (live Blender)
The connected Blender is the owner's working session. Inspect before acting, never modify or save their open
scenes without asking, and do spike work in a new scene or a scratch `.blend` under `scratch/`.

## Code Conventions
Type-annotate public functions. Pure functions where possible. Module and function docstrings state units.
