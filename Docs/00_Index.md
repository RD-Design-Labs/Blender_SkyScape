# SkyScape Docs Index

## Active threads
| Thread | Doc | Status |
|--------|-----|--------|
| v1 implementation | `superpowers/plans/2026-12-11-skyscape-implementation.md` | Tasks 0-2 done (Background Set works, Sky scene stays default; time/coords utilities), Task 3 (sun position) next |

## Documents
| File | What it is |
|------|------------|
| `superpowers/specs/2026-12-11-skyscape-design.md` | Approved v1 design: goals, non-goals, anti-goals, decisions |
| `superpowers/plans/2026-12-11-skyscape-implementation.md` | Task-by-task implementation plan |
| `05_Testing.md` | How to run the tests, and why the flags matter |
| `04_LessonsLearned.md` | Tagged Blender surprises. grep by symptom or `[tag]` |
| `Ideas/`, `ToDo/`, `Done/` | Idea conveyor (see the `idea` skill) |

## Codebase map
```
skyscape/                 the extension (zip root for Blender Extensions)
  __init__.py             register/unregister only
  astro/                  pure-Python astronomy: timeutil.py (JD, delta T, sidereal), coords.py
  blender_manifest.toml   extension metadata and permissions
tests/                    one test file per skyscape/ module, flat
run_tests.py              runs pytest inside Blender
run_tests_local.ps1       Windows wrapper that supplies the mandatory Blender flags
```
Planned subpackages (see the plan's file map): `astro/`, `geo/`, `sky/`, `data/`.
