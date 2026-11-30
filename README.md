# Roof Review Studio

A Windows desktop editor for turning raster building masks into roof outlines that a human can inspect, correct and export. Zoom in on a diagonal roof: the mask shows every pixel step, while the proposed outline shows the fitted segments. Review each building against its image before accepting it.

![The reference desktop editor reviewing a curved edge on an original, fictional tank roof](assets/editor-preview.jpg)

## Download for Windows

[Download the Windows x64 portable app](https://github.com/FinalWeaponX/roof-review-studio/releases/latest/download/RoofReviewStudio-Windows-x64.zip). Extract the entire ZIP and open `RoofReviewStudio.exe`. The app includes its runtime and three demo tiles for offline review. [Release notes](https://github.com/FinalWeaponX/roof-review-studio/releases/latest)

## Run the three-tile demo

With 64-bit Python 3.13 and Tk installed, open a terminal in the repository and run:

```powershell
py -3.13 -m pip install -r requirements.txt
py -3.13 roof_review.py
```

The default project opens three original 512 × 512 illustrations in a canvas-first window. The top bar answers the reviewer's questions in order: which tile is open (with its position in the set), what you are looking at (Image, Mask or Overlay, with phase contrast beside them), and what you can do with the result (undo and redo, export, shortcuts, language). The tool rail on the left shows the active tool as a coloured flag with its name and key. A moment bar at the bottom changes with the task: it explains a selected proposal and offers to accept it, counts the points of a curve in progress, or offers to delete a selection. The controls are liquid glass that turns light over bright imagery and dark over the black mask, keeping labels legible. Press **\\** to hide every control and review the image alone, **?** for every shortcut. The readout at the lower right shows the native pixel under the pointer. Start with the assembly hall to compare stepped pixels and fitted straight edges. Try the round storage tanks to inspect the ordered points on a curve, then the courtyard to check the inner ring. Each illustration has a matching binary mask.

## Review a roof

| Task | Control |
| --- | --- |
| Compare the source and mask | Switch between Image, Mask and the combined overlay. Pan and zoom stay aligned across all three views. |
| Inspect a proposed outline | Press **A**, select a building or edge, then accept it with **Adopt roof** or **Enter** once you have checked it. |
| Draw a polygon | Click the corners in sequence. Press **Enter** to close. |
| Draw a line | For a straight line, click its two endpoints. For a curve, click the start, intermediate points and end, then press **Esc** or right-click. |
| Check a difficult boundary | Press **G** for magnetic lasso or **H** for phase contrast. Move around the boundary with successive lasso anchors, then press **Enter** to close. |
| Save and export | Completed labels are saved in the project's SQLite database. **Ctrl+Z** undoes, **Ctrl+Y** redoes, and **Ctrl+E** exports JSON. |
| Navigate | **+** and **−** zoom, **F** fits the tile, **Space**-drag or the middle button pans, **Tab** cycles the views. **\\** hides the controls and brings them back. |
| Use the keyboard | **Ctrl+Tab** moves a visible focus ring across the controls and **Enter** activates it. **?** lists every shortcut. **F6** switches between English and Chinese. Motion follows the Windows "Show animations" setting. The chrome follows the Windows display scale (100 % to 300 %). |

The exported geometry uses source-image pixel coordinates. Exterior rings and holes remain associated with their building. Each edge carries its line type, endpoints and any intermediate points. Automatic outlines remain proposals until accepted.

## Bring your own data

The editor reads paired tiles from a ZIP or an extracted folder with matching image and label basenames. Use split and layer folders such as `train/image` and `train/label`. Give each dataset its own project directory.

```powershell
py -3.13 roof_review.py --project my-review --source "C:\Data\aerial-tiles.zip"
py -3.13 roof_review.py --project my-review
```

The [WHU Building Dataset](https://gpcv.whu.edu.cn/data/building_dataset.html) is a supported external data source. The bundled [demo images and masks](demo_assets/) were drawn for this project.

## Build and verify

```powershell
py -3.13 -m unittest discover -s tests -v
py -3.13 tools/build_windows.py
```

The Windows builder produces a portable ZIP with an executable, runtime and the three demo tiles. Extract the entire ZIP before opening `RoofReviewStudio.exe`. See the [Windows build notes](docs/WINDOWS.md) for prerequisites and output locations.

## Design and film

The v0.3.0 redesign is described, with what was and was not verified, in [docs/REDESIGN_QA.md](docs/REDESIGN_QA.md). The [launch film project](film/) holds the three-minute English film, its subtitles, poster and shot list, a before-and-after clip of the same edit in v0.2.0 and v0.3.0, the raw editor captures and the scripts that record and render everything again. The [logo masters](assets/brand/) are generated by `tools/make_brand.py`. [Screenshots](docs/screenshots/) of the editor come from the automated UI check in `tools/qa/ui_workflows.py`; `tools/qa/windows_smoke.py` opens each Windows build on a GitHub Windows runner and photographs it. The brief for the earlier pass is in [docs/CLAUDE_CREATIVE_BRIEF.md](docs/CLAUDE_CREATIVE_BRIEF.md).
