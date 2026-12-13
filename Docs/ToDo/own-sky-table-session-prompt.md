---
status: todo
source: owner approved the own sky table plan (2026-12-12) and asked for a fresh-session prompt, subagent-driven
---
# Prompt for the own sky table session

Paste everything below the line into a new Claude Code session opened in `C:\ClaudeProjects\BlenderSkyScape`.

---

You are continuing **SkyScape**, a free GPL Blender 5.x Extension for realistic Earth skies (repo `C:\ClaudeProjects\BlenderSkyScape`,
`main` is published at https://github.com/RD-Design-Labs/Blender_SkyScape). Your job is to execute the approved plan
`Docs/superpowers/plans/2026-12-12-own-sky-table.md` with **superpowers:subagent-driven-development**: a fresh implementer subagent per
task, a fresh reviewer per task before the next one starts, and a whole-branch review at the end. The owner has approved the plan and
the execution method; do not ask again.

## Read first (in this order)
1. `CLAUDE.md` (rules, test commands, verification standard).
2. `Docs/00_Index.md`.
3. `Docs/Ideas/own-sky-table.md`: the spike report the plan implements, with the measured numbers.
4. The plan itself, then `scripts/spike_own_sky/spike_sky.py` (working table bake and lookup world to learn from).
5. `Docs/04_LessonsLearned.md`, tags `[performance]` (the last three entries matter most) and `[world-shader]`, `[sun-light]`.

## What the previous session established (do not re-derive)
- Every world update regenerates the whole world shader's code (about 330 ms with the cloud graph on the laptop, whatever changed),
  and every Nishita node recomputes its sky texture on each world update. That is why time must stop editing the world.
- A View Layer Attribute reading a **raw Scene custom property** set from Python redraws the Rendered viewport for about 43 ms with
  clouds and regenerates nothing. The world light probe does **not** re-bake on that; only `world.update_tag()` re-bakes it
  (`scene.update_tag()` does not, and costs 358 ms in the viewport).
- In an **animation render**, a value written by a frame handler reaches the render only if the handler also calls
  `scene.update_tag()`; then frames match fresh stills exactly, lighting included. A registered PropertyGroup property set from
  Python does not reach the render without the tag either.
- EEVEE bakes Nishita `sun_rotation` into the shader source (fixed already: the azimuth goes in `texture_mapping`). Socket
  `default_value`s are uniforms; node *properties* may be shader constants: diff the dumped source
  (`--debug-gpu-shader-source`) before animating any node property.
- The test scene (`scratch/Tester_001_copy.blend`, 1,516 objects) costs about 240 ms per bare frame change by itself; Simplify with
  max subdivision 0 saves about 65 ms per timelapse frame (the lamp re-shadows the subdivided tree).
- An intermittent ~70 s viewport stall happens in about 1 in 5 GUI benchmark runs (frame 2 after the sky is built or its nodes
  change); it never appeared with shader logging on. If a benchmark run stalls, rerun it; do not chase it unless it reproduces.
- In background mode, EEVEE rendered black (alpha 0) for one scratch scene with a fresh 40 km ground and a far clip; Cycles was fine.
  Save renders with `color_mode = "RGB"` and check pixel values, not just that a file exists.

## Rules for this session
- Branch `feature/own-sky-table` from `main`; small commits with conventional prefixes, each ending with the
  `Co-Authored-By` line the harness gives. Merge with `--no-ff` **only after the owner signs off the Task 7 sheets**; push only when
  the owner asks (a Git Credential Manager sign-in may pop up on the owner's screen; you cannot complete it).
- Stop and ask the owner at the plan's stop points: multiple scattering missing its tolerance (Task 2), a spec disagreement, a table
  build far over 5 s, or anything that would change the look without a render to show it.
- The live Blender connected over MCP is the owner's working session: inspect only, never modify or save it. Spike, benchmark and
  render in separate Blender processes on copies under `scratch/`. Stop only Blender processes you started (by PID).
- Downloads need the owner's yes. Reading Blender's `intern/sky` source on projects.blender.org is reading, not downloading; do not
  clone the Blender repository.
- Tests: `.\run_tests_local.ps1` (full, Blender 5.1) is the only sign-off; `.\run_tests_local.ps1 -Version 5.0` once at the end;
  `python -m pytest tests/ -q` is the fast loop for `skymodel`/`skytable`; `python -m ruff check .` must be clean (no `noqa` or
  config ignores without asking). Every new check gets a negative control: break what it watches, see it go red, confirm the break
  landed, restore.
- Reference data comes from Blender's own node (Task 2's dev script), never from the port under test.
- GUI benchmarks: `bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP")` inside a `temp_override` of the 3D view, shading RENDERED, run
  from an `app.timers` callback, `PYTHONUNBUFFERED=1`, a `timeout` around each Blender run. `scratch/probe9.py` (frame split) and
  `scripts/spike_own_sky/cost_probe.py` are working examples.

## Report at the end
What was built, the before/after numbers (Task 7), the render sheets (paths), rulings as
`Ruling: <what> - <why> - <cost if wrong>`, and a "Deferred minors" list. Then ask the owner for visual sign-off before merging.
