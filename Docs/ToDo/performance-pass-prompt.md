---
status: built on `feature/perf-pass` (2026-12-23), waiting for the owner to approve the look (`Docs/renders/perf-pass/`) and for a run on the RTX desktop
source: owner request after 0.1.0 (2026-12-12): the Rendered viewport is slow even on an RTX 3080 desktop
---
# Prompt for a performance session

Paste everything below the line into a new Claude Code session opened in `C:\ClaudeProjects\BlenderSkyScape`.

---

You are continuing **SkyScape**, a free GPL Blender 5.x Extension for realistic Earth skies (repo `C:\ClaudeProjects\BlenderSkyScape`, `main` is published at https://github.com/RD-Design-Labs/Blender_SkyScape, version 0.1.0). Read `CLAUDE.md`, `Docs/00_Index.md`, `Docs/05_Testing.md` (section "Performance: Task 20 viewport benchmark") and `Docs/04_LessonsLearned.md` (tags `[performance]`, `[handlers]`, `[validation]`) first.

## Goal
Make the **Rendered viewport in EEVEE** fast enough to use, on the owner's **RTX 3080 desktop** (it is slow there too, so this is not only a weak-GPU problem) and on an integrated Radeon laptop. Targets: **Standard at 30 fps or better on the RTX 3080** while the sky animates (timelapse scrubbing) and while idle; **Draft at 30 fps on the integrated Radeon**; High is not constrained. Keep the look: do not make clouds, stars or light visibly worse without saying so, and render before/after comparisons you can look at (Cycles for sheets, `scripts/render_tier_compare.py`, `scripts/render_validation_matrix.py`).

## What is already known (measured on the laptop, AMD Radeon integrated, Blender 5.1.1)
- Scene alone 56 ms per redraw; with the Draft Nishita world only 49 ms; **adding the cloud layers costs about 1 s per redraw**; the cloud shadow plane adds a few hundred ms more. Tiers today: Draft 686 ms, Standard 1075 ms, High 1538 ms per redraw while the sky changes every frame (a still sky redraws at scene speed).
- Why: `skyscape/sky/cloud_nodes.py` builds, per cloud layer, a node group with 7 `Cloud Density` evaluations (1 here + 6 toward-sun samples), each = 1 warp noise + 1 4D FBM noise. With 3 layers that is 42 noise evaluations **per pixel** and per world-probe face, every time the world changes. The GPU evaluates every node whether "switched off" or not, and tiers must keep **identical topology** (a Task 16 test pins that), so a disabled sample only gets Detail 0 today. Expect the same shaders on the 3080 to be a few times faster, not 20 times.
- `World.probe_resolution` is tiered (128 / 256 / 512) in `world_nodes.py`; EEVEE re-bakes the world light probe whenever any world node value changes, which is every timelapse frame.
- Per-frame Python cost is about 15 ms: each socket `default_value` write into the 118-node world tree costs about 0.27 ms and about 40 are written per frame (`handlers.py`, `driver.update_sky_time`, `world_nodes.update_world_time`, `cloud_nodes.update_clouds_time`). `nodebuilder.set_value` already skips unchanged writes.
- EEVEE **background** (`--background`) renders of the Sky scene were 90 to 190 s per frame on the laptop while the Rendered viewport redraws in about 0.7 s and Cycles takes 5 s. Cause not isolated; worth a short look because it hints at something pathological (world probe bake, shadow plane, Background Set scene mode).

## Tools you have
- `scripts/benchmark_viewport.py` (run in a GUI Blender on a COPY of a scene, e.g. `scratch/Tester_001_copy.blend`): times real Rendered-viewport redraws per tier, prints the GPU, supports tier names `none`, `draft-world`, `draft-clouds` for partial skies. Extend it (e.g. a "still sky" mode, a per-component breakdown, resolution control) rather than starting over. `--background` mode is a regression check only.
- `scripts/render_tier_compare.py`, `scripts/render_validation_matrix.py`, `scripts/safety_check.py`, `scripts/smoke_installed.py`.
- Test runner: `powershell.exe -NoProfile -File ./run_tests_local.ps1 [tests/x.py]` (Blender 5.1 is the standard; `-Version 5.0` is the minimum and has never been run: do it once at the end). `python -m ruff check .` must be clean. Baseline: 717 passed.

## Directions worth trying (rank them by measurement, do not assume)
1. **Stop evaluating clouds when they cannot matter**: gate the cloud layers behind a cheap test (e.g. Light Path "Is Camera Ray" for the visible sky, and a much cheaper or constant colour for the diffuse/lighting rays that feed the world probe), and skip layers whose coverage is 0 or whose direction is below the horizon.
2. **Bake the clouds to a texture** (an equirect or octahedral cloud image, density and shade, regenerated only when the cloud state changes or every N timelapse frames, with the wind advanced by a UV offset), so the world shader samples an image instead of running 42 noises per pixel. Compare quality and the cost of re-baking; this likely gives the biggest win.
3. **Fewer density evaluations**: reuse one density sample for lighting instead of 6 toward-sun samples (Standard 2 or 3 real samples), share the warp noise across samples, drop the warp in Draft. If topology identity blocks this, propose changing the topology rule to "same node *graph* per tier" with a reasoned ruling and update the Task 16 test deliberately.
4. **Shadow plane**: it renders its own copy of the cloud density; consider baking or sharing the cloud texture (direction 2) or making it optional/cheaper in Draft.
5. **World probe policy**: lower resolution for animation, full resolution when idle; avoid probe rebakes for changes that do not alter the light (e.g. cloud-only motion at distance).
6. **Per-frame writes**: RGB/vector holder nodes so a vector is one write, reuse nodes (cloud sun direction already reuses the world's), move constant values out of the per-frame path.
7. Investigate the EEVEE-background 90 to 190 s per frame oddity.

## Rules of this project (non-negotiable)
- Read `CLAUDE.md`. Branch per task (`feature/perf-<what>` or `fix/...`), TDD with a **negative control** for every guard (break what the test watches, see it go red, restore), merge to `main` with `--no-ff` when the Blender suite and ruff are green. No PRs. Commit messages end with the attribution line your session instructions give.
- **Never touch what SkyScape did not create** (`skyscape_owned` tag plus the `SkyScape` name prefix). Real-world units; radians only at the Blender boundary. SkyScape outputs physical light and does no exposure. No `noqa` or lint-config ignores without asking.
- **The live Blender (MCP) is the owner's working session: inspect only.** Do spike work in separate Blender processes on scratch copies under `scratch/` (git-ignored). Do not stop Blender processes you did not start.
- **Ask before any download** (state file, source, size) and wait for a yes. No network use beyond what the add-on already has.
- A green suite is not enough for anything visible: render before and after, look at the PNGs, and say what changed. **Visual sign-off belongs to the owner**: flag it, never claim it.
- Record every plan-level decision as `Ruling: <what> - <why> - <cost if wrong>` in a new ledger section of your notes and in your final message, and list "Deferred minors".
- Pushing to `origin` is allowed only when the owner says so in this session.

## First steps
1. Ask the owner to run `scripts/benchmark_viewport.py` on the **RTX 3080 desktop** (GUI Blender, a copy of any scene with a few objects, `-- 30 draft,standard,high` plus `none` for the scene alone) and paste the GPU line and the TIER lines. Those numbers, not the laptop's, set the baseline and decide which directions matter. If the desktop result differs a lot from the laptop's ratios, find out why before optimizing.
2. Extend the benchmark with a component breakdown (world only, + clouds, + shadow plane, + night/moon, still vs animating) and record the table in `Docs/05_Testing.md`.
3. Pick the direction with the best measured win per risk, write a short plan (files, tests, how you will verify the look), get the owner's nod, then implement.

Report: what you measured, what you changed, before/after numbers on both machines where available, renders to look at, rulings, deferred minors.
