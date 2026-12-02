# Third-party notices

## Windows package

The portable ZIP includes the following components under their upstream terms. Paths below start in the extracted `RoofReviewStudio` folder.

| Component | License information in the ZIP |
| --- | --- |
| CPython and its bundled libraries | `runtime/LICENSE.txt` includes the Python licenses, notices for bundled libraries, and the additional conditions for the Windows binary build. |
| Tcl and Tk | `runtime/LICENSE.txt` includes both notices. The Tk distribution also includes `runtime/tcl/tk8.6/license.terms`. |
| Microsoft Visual C++ runtime | `vcruntime140.dll` and `vcruntime140_1.dll` in `runtime/` are Microsoft components. See the Windows binary conditions in `runtime/LICENSE.txt` and [Microsoft's redistribution terms](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files). |
| Pillow and its bundled libraries | `runtime/licenses/Pillow/LICENSE` contains the Pillow license and notices for the font and image codecs included in the Windows wheel. |

This software is based in part on the work of the Independent JPEG Group and the FreeType Team. The TIFF codec includes software developed by the University of California, Berkeley.

## Launch film

The film uses original illustrative roof tiles, editor captures, synthesized music and sound effects. Narration uses the `af_heart` voice from [Kokoro-82M v1.0](https://huggingface.co/hexgrad/Kokoro-82M) (Apache-2.0 model weights), rendered with [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) (MIT). The on-screen type uses [Inter and Inter Display](https://rsms.me/inter/) and [JetBrains Mono](https://www.jetbrains.com/lp/mono/), both under the SIL Open Font License 1.1.
