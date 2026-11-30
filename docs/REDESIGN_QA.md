# v0.3.0 redesign: what changed and what was verified

## What changed

- **Visual system** (`whu_ui_theme.py`). One palette with a tool colour per tool (Select white, Polygon and Line jade, Curve amber, Lasso violet, Trace ice). Type roles chosen per platform: Segoe UI Variable on Windows 11, Segoe UI before it, Inter elsewhere, every label measured so padding is exact. Original line icons drawn at the pixel size they are shown. Process DPI awareness is switched on before Tk starts, and the chrome follows the Windows display scale (100 % to 300 %, `ROOF_REVIEW_UI_SCALE` overrides it).
- **Liquid glass**. Each panel samples the image beneath it: rows and columns bend at the rim (refraction), the body is frosted, the rim catches light from bright content, and the panel turns light over bright imagery and dark over the black mask with hysteresis, keeping labels near 7:1 contrast. Panels are cached by what is beneath them, so a still view costs nothing.
- **Layout**. The top bar is grouped by the reviewer's questions: where am I (tile and position), what am I looking at (Image / Mask / Overlay, Phase beside them), what can I do with it (history, export, help, language). The active tool leaves the rail as a coloured flag with its name and key. A moment bar at the bottom changes with the task. On a narrow window the title shortens and the views move off-centre before anything overlaps; the window never asks for more than the screen.
- **Motion**, all on one clock and off when Windows "Show animations" is off: the view indicator glides on a spring (its leading edge is stiffer, so it stretches as it travels) while the layers crossfade and the roof stays anchored; each curve point lands with a ring that tightens onto the line, a numbered tag and a glow on the span it completes; accepting a proposal sweeps a solid line around the dashed outline, locks the corners and flashes the roof once; undo and redo run the same sweep backwards and forwards; hover lifts, press sinks, release acts; tool icons kick when chosen; toasts name what changed.
- **New interactions**. Enter accepts the selected proposal; + and − zoom; \ hides every control and brings them back with a staggered reveal.

## Verified on Linux

Ubuntu 24.04, Python 3.12, Tk 8.6, Pillow 12, Xvfb at 1920 × 1080 (1920 × 1200 and 3840 × 2400 for film capture).

- `python -m unittest discover -s tests`: 28 tests pass (1 skipped by the suite itself).
- `tools/qa/ui_workflows.py`: 34 checks pass, driving the visible window with real X11 pointer and key events and asserting on saved state, the exported JSON and a reopened project. Log and screenshots in `docs/screenshots/`.
- Visual review of the chrome at 100 %, 125 %, 150 % and 250 % over the bright aerial image and over the black mask, in a 1920 × 1080 window and in 1024 × 708 and 800 × 600 windows.
- Frame timings at 1920 × 1080 on this machine: static redraw about 8 ms, pan frame about 30 ms plus the X server's screen update, pointer move while drawing about 11 ms.

## Verified on a GitHub Windows runner

`.github/workflows/windows-release.yml` builds and tests on `windows-latest`, then `tools/qa/windows_smoke.py` unpacks the portable ZIP and:

1. starts `RoofReviewStudio.exe` exactly as a user would, finds its window and photographs the desktop;
2. runs the packaged runtime against the packaged modules at 100 % and 150 % chrome scale, drives views, zoom, trace, adopt, a three-point curve, the shortcut sheet and Chinese through the editor's own bindings, photographs each state and records timings.

Results of the last run on this branch (run 46475888485, commit 62bb21a): the launcher opened the editor window and exited cleanly at both scales; DPI awareness on; type resolved to Segoe UI Variable Text, Segoe UI Variable Text Semibold and Segoe UI Variable Display Semibold (listed by Windows as "Segoe UI Variable Display Semib"); the curve was saved; pan frame 25.7 ms (100 %) and 33.4 ms (150 %), static redraw 9.1 ms and 13.7 ms, pointer move while drawing 6.0 ms and 7.2 ms. The screenshots show light glass over the white mask and dark glass over the black mask with legible labels, and at 150 % on the 1024 × 768 desktop the window fits the screen and the top bar reflows (the tile title shortens to "02-st…") without overlap. An earlier run had shown both of those problems: the window was wider than the screen with overlapping top-bar groups, and the display type fell back to Segoe UI Semibold because Windows truncates family names to 31 characters. The runner image has animations turned off, so reduced motion was on and no motion played on Windows.

Manual runs of the workflow print the screenshots into the job log (`--log-images`) for reviewers who cannot download artifacts; every run uploads them as the `windows-smoke` artifact.

## Not verified

- The app has not been opened on a real Windows desktop by a person. The runner is Windows Server at 96 DPI with a 1024 × 768 desktop; 150 % was forced with `ROOF_REVIEW_UI_SCALE`, not set in Windows display settings, and no high-DPI monitor was involved.
- Motion on Windows: the runner image has "Show animations" off, so the editor correctly ran with reduced motion there and none of the animations were seen on Windows. All motion was reviewed on Linux.
- The save dialog: the QA, smoke and film runs replace `asksaveasfilename` with a fixed path, so the export code path is real but the dialog was not shown.
- Pen and touch input, multiple monitors with different scales, and screen readers.
