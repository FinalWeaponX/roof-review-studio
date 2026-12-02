# Roof Review Studio

Roof Review Studio is a Windows desktop editor for tracing roof outlines from building masks, checking them against aerial images, and exporting reviewed polygons and edges.

[Download for Windows x64](https://github.com/FinalWeaponX/roof-review-studio/releases/latest/download/RoofReviewStudio-Windows-x64.zip) · [Watch the launch film](https://github.com/FinalWeaponX/roof-review-studio/blob/main/film/release/RoofReviewStudio-LaunchFilm-1080p.mp4)

## Try the three sample tiles

Extract the entire ZIP and double-click `RoofReviewStudio.exe`. The portable app includes its runtime and opens the three original synthetic sample tiles offline. Use the arrows beside the tile name to move between the assembly hall (straight edges), the storage tanks (curves), and the courtyard (an opening inside a roof).

1. Select **Mask** to inspect the original raster label. Switch to **Overlay** to check where the mask falls on the aerial image. **Tab** cycles through Image, Mask, and Overlay at the same position and zoom.
2. Press **A** to trace candidates from the current tile’s mask. Click a suggested roof or edge and inspect the fitted outline. Check diagonal edges against the image and look for any missing courtyard openings.
3. Press **Enter** or click **Adopt roof** to save the selected roof and its edges. You can leave other candidates on the tile for later review.

## Draw and correct labels

You can draw in Image, Mask, or Overlay view. Press **?** in the editor to see all shortcuts.

| Tool | How to use it |
| --- | --- |
| Polygon | Press **P**, click at least three corners in order, then press **Enter** to close the outline. |
| Line | Click the start and end of a straight edge. The second click completes the line. |
| Curve | Click the start, each intermediate point, and the endpoint. Press **Esc** or right-click to finish at the last point you placed. |
| Magnetic lasso | Press **G**, then click anchors around the boundary. Inspect the path between anchors and press **Enter** to close it. |
| Phase contrast | Press **H** to toggle the contrast view while checking a faint edge. |

Hold **Space** and drag to pan. Use the mouse wheel to zoom and **F** to fit the tile. Use **Ctrl+Z** to undo an edit and **Ctrl+Y** to redo it.

## Open your own dataset

From PowerShell in the extracted app folder, run `.\RoofReviewStudio.exe --open`. Choose a dataset ZIP or an extracted folder. Pair each aerial tile with a binary mask of the same dimensions and filename, for example `train/image/001.tif` and `train/label/001.tif`. The editor accepts PNG and TIFF files in `train`, `val`, or `test` splits.

To prepare every tile for a later review, open the dataset once to create its project. In the extracted app folder, run the following command with the path to the project folder containing `source.sqlite`.

```powershell
.\runtime\python.exe .\whu_draft_cache.py "C:\path\to\project"
```

The command caches suggestions in `mask-proposals.sqlite` and reuses completed tiles when you run it again. Open the project and press **A** on any tile to review its suggestions.

## Save, resume, and export

Completed drawings and adopted roofs are saved automatically in `manual-annotations.sqlite` inside the project folder. On Windows, projects default to `%LOCALAPPDATA%\RoofReviewStudio\Projects`, with the samples in `Demo`. To resume a review, run `.\RoofReviewStudio.exe --open`, select **Open an existing project**, and choose its `source.sqlite`. Keep the original dataset at the path used to open it.

Press **Ctrl+E** to export the project’s saved annotations as JSON. Coordinates are in source-image pixels. Each adopted roof retains its outer ring, holes, and edge geometry, including line types, endpoints, and intermediate points. Unaccepted candidates are excluded.

## Run, test, and build from source

On Windows x64, install 64-bit Python 3.13 from python.org with Tcl/Tk. Building the portable ZIP also requires the C# compiler supplied with .NET Framework 4.x. From the repository root, run these commands in PowerShell.

```powershell
py -3.13 -m pip install -r requirements.txt
py -3.13 roof_review.py
py -3.13 -m unittest discover -s tests -v
py -3.13 tools/build_windows.py
```

The build writes `dist\RoofReviewStudio-Windows-x64.zip`.

## License

Roof Review Studio's source code is available under the [MIT License](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for the Windows runtime and launch film. External imagery and masks are subject to their publishers' terms.
