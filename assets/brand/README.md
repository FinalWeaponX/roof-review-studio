# Roof Review Studio mark

The mark shows the product's moment of judgment: three steps of binary mask pixels and the one straight edge a reviewer accepts across them, with its two vertices. It is original to this project and is generated from a single geometry in `tools/make_brand.py`, which the desktop editor also uses.

| File | Use |
| --- | --- |
| `mark-dark.svg`, `mark-light.svg` | Editable masters on the graphite and the light tile (128-unit grid, named layers). |
| `glyph-dark.svg`, `glyph-light.svg` | The stairs and edge without a tile, for lockups and the film. |
| `mark-{dark,light}-{16…1024}.png` | Transparent PNGs. `mark-dark-64.png` is the window icon and in-app mark. |
| `glyph-{dark,light}-1024.png` | Transparent glyph PNGs. |
| `studio.ico` | Windows icon with 16, 20, 24, 32, 40, 48, 64, 128 and 256 px frames, used by the window and the launcher EXE. |
| `studio-mark.svg` | Same as `mark-dark.svg`, kept for existing links. |

Regenerate everything with `python tools/make_brand.py`. Colours: graphite `#20262c` → `#0c0f12`, stairs `#e9eef1`, edge jade `#5ff0b4` (light variant `#0fa36b`). The wordmark in the film is set in Inter Display SemiBold (SIL Open Font License 1.1); the app uses Segoe UI on Windows.
