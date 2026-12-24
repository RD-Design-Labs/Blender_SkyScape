# Time panel and high-resolution Milky Way: plan

Spec: `../specs/2026-12-23-time-panel-and-milky-way-design.md`. Run natively (one session), each task test-first and seen red.

**Constraints:** Blender 5.0 to 5.3; network only in `geo/online.py`; tests never touch the network or the user's folders; nothing not ours is changed.

- [x] **1. Time model.** `driver.timelapse_spec` from date + clock fields + `tl_end_minutes`; `driver.SPAN_ITEMS`, `driver.span_times(settings, name) -> (start, end) | None`;
  `driver.migrate_time(settings)` from the hidden old fields, called by `load_post`; `moment_utc` without solar.
- [x] **2. Time panel.** Operator `skyscape.apply_span`, `clock_dial(target="START"|"END")`, panel layout, `end_hour12/end_minute/end_meridiem` views of `tl_end_minutes`.
- [x] **3. Map store.** `sky/milkyway_map.py`: `data_dir`, `source_path`, `convert(size, compression)`, `map_image(size, compression)`, `apply_map(world, settings)`; called from `build_sky`, `refresh_sky` and undo.
- [x] **4. Download.** `online.download_file(url, path, progress, cancelled, opener)`; `milkyway_download.py`: thread + timer, operators download / cancel / remove; panel rows; manifest reason; README credit.
- [x] **5. Verify.** Full suite in 5.0 and 5.1; the real 8K map rendered against the bundled one; the panel seen in the GUI; docs, changelog; relink check in 5.2 and 5.3.

## Review focus
- End before start across midnight and daylight-saving changes; equal times.
- A Milky Way window that starts after midnight: the date must not creep forward when the preset is pressed twice.
- Cancelled, truncated or offline downloads leave no half file that looks finished.
- A .blend made with the map opened where it was never downloaded.
- An add-on disabled or a file loaded while the download runs.
