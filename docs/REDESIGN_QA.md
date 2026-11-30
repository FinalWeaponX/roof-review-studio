# Redesign: what was verified

All checks below ran on Linux (Ubuntu 24.04, Python 3.12.3, Tk 8.6, Pillow 12) under Xvfb at 1920 × 1080. None ran on Windows.

## Automated

- `python -m unittest discover -s tests`: 28 tests, all pass (one skipped by the suite itself, as before). Includes the new `tests/test_brand.py`.
- `tools/qa/ui_workflows.py`: 34 checks, all pass. It drives the visible window with real X11 pointer and key events (xdotool) and asserts on the editor's saved state, the exported JSON and a reopened project. The log is `docs/screenshots/qa-log.txt` and the screenshots sit beside it.
  - Mask, Image and Overlay keep the same scale, centre and on-screen position for a native vertex at 11.6× zoom; the pointer readout reports the native pixel.
  - Trace proposal: straight hall edge selected and adopted (one polygon, eight straight edges); tank arc selected as a curve with seven ordered intermediate points; courtyard inner ring selectable and adopted with its hole.
  - Line tool (two clicks), polygon tool (Enter closes), curve tool finished with Esc and with right-click (both commit at the last left-click), magnetic lasso closed with Enter, phase contrast.
  - Ctrl+Z / Ctrl+Y and the undo and redo buttons; shortcut sheet; Ctrl+Tab focus ring and Enter; F6 to Chinese and back.
  - Ctrl+E export: hole kept with its building, curve start / relays / end, 512 × 512 native pixels. After closing and reopening, the saved shape counts per tile and the 512 × 512 source dimensions are unchanged.

## Not verified

- Windows: the window on Windows, Segoe UI rendering, the "Show animations" reduced-motion query, `iconbitmap` with the new ICO, and `tools/build_windows.py` (it needs Windows CPython 3.13 and csc.exe). Reduced motion was only exercised through the `ROOF_REVIEW_REDUCED_MOTION=1` override.
- The save dialog: the QA and film runs replace `asksaveasfilename` with a fixed path, so the export code path is real but the dialog was not shown.
