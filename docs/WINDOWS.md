# Roof Review Studio for Windows

Extract the complete ZIP into a folder, then open **RoofReviewStudio.exe**. The x64 package runs offline and includes its own Python, Tcl/Tk and Pillow. The three 512 × 512 scenes and their paired masks are original synthetic examples.

Use the arrows beside the tile name at the top left to switch scenes. Choose **Overlay** in the top bar to compare an image with its mask at the same zoom level. Tools are in the icon rail on the left; press **?** for all shortcuts and **Ctrl+Tab** to move the keyboard focus ring across the controls. With Windows "Show animations in Windows" turned off, the selection and zoom jump instead of easing. Press **A** to inspect mask-based suggestions and adopt individual buildings after checking the edges. Use **P** to draw a polygon and **Enter** to close it. For a curve, click the start, intermediate points and end, then press **Esc** or right-click to finish. Press **Ctrl+E** to export reviewed annotations as JSON.

The default demo project saves to `%LOCALAPPDATA%\RoofReviewStudio\Projects\Demo`. Close the editor before copying that project folder for backup. To work with another collection, launch `RoofReviewStudio.exe --open` and choose a paired image/mask folder, ZIP or existing project.

## Rebuild from source

On Windows x64, install the standard python.org CPython 3.13 x64 distribution with Tcl/Tk and the Python standard library. The build also uses the C# compiler supplied with the Windows .NET Framework 4.x installation. From the repository root, run these commands in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\build_windows.py
```

The result is `dist\RoofReviewStudio-Windows-x64.zip`. Pass `--output-dir PATH` to put it elsewhere. The build copies only the runtime, the editor modules, the language catalog and the six demo PNGs. User projects, annotation databases and development files stay on the build machine.

The editable logo masters (SVG), transparent PNGs and the multi-resolution `studio.ico` are in `assets/brand/`; regenerate them with `python tools\make_brand.py`. Runtime notices are included with the corresponding components under `runtime/`.
