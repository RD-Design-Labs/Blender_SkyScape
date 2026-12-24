---
status: idea
source: owner review of the Task 21 render matrix (2026-12-12)
---
# Visual refinement after the Task 21 review

The owner's first look at `Docs/renders/task21/` (small 384x216 sheets, so provisional):

- *Size done 2026-12-23 (round dots of 0.03 degrees, see `[equirect-pole]` in `04_LessonsLearned.md`).* **Stars and planets are too large and maybe too bright.** Reduce star and planet apparent size (and check the magnitude-to-brightness curve). Look in `sky/night_nodes.py` (star map, planet discs).
- **Milky Way looks good.** Leave it.
- **Daylight renders are a bit bright.** Review the sky and cloud ambient levels and the sun scale against the AgX default; this is separate from exposure, which SkyScape does not do.
- **Cloud forms look good, but are probably too soft and round.** Try a second, smaller, tiling detail field (fractal noise) superimposed on the density in `sky/cloud_nodes.py` to add crisp edges and internal detail. Mind the Draft cost: see the viewport benchmark in `Docs/05_Testing.md`; the detail layer must be switched off cheaply (Detail 0) in Draft.
- **Re-render at a larger size** (about 1280x720) before judging; the small sheets hide cloud detail.

Done when the owner signs off a fresh matrix (`scripts/render_validation_matrix.py`).
