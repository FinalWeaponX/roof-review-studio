# Example roof tiles

These three fictional sites are original illustrations drawn for Roof Review Studio. Each 512 × 512 RGB tile has a registered mask at the same size. White pixels mark the roof footprint. Black pixels mark the background, including an open courtyard. The photographs, raster labels and reference coordinates of real sites were never inputs to the generator.

| Assembly hall | Storage tanks | Courtyard |
| --- | --- | --- |
| ![A slanted industrial hall with a stepped east wall](train/image/01-assembly-hall.png) | ![Three circular tanks and a small service building](val/image/02-storage-tanks.png) | ![A rectangular building with an open planted courtyard](test/image/03-courtyard.png) |
| [Binary mask](train/label/01-assembly-hall.png) | [Binary mask](val/label/02-storage-tanks.png) | [Binary mask](test/label/03-courtyard.png) |
| Compare the pixel steps along the diagonal with the eight proposed straight edges. | Inspect the three circular outlines. Each uses four arcs with ordered intermediate points. | Select the proposal and inspect its inner boundary. The courtyard remains open. |

The three directories exercise the training, validation and test split names supported by the importer. The samples can be used in local demonstrations, screenshots and film shoots for this project. Each label was rendered from the same plan as its illustration, independently of the editor's automatic tracing.

## Rebuild the samples

With Pillow installed, run the following command from the repository root.

```bash
python demo_assets/generate.py
```

The script uses fixed seeds and draws all ground textures, foliage, vehicle marks, roof reflections and footprint polygons. Each PNG in an `image` folder has a same-named PNG under `label`. The upper-left image boundary is the coordinate origin, x increases to the right, and y increases downward.

For research with real aerial imagery, obtain the imagery and labels from the original publisher. [WHU Building Dataset, Wuhan University](https://gpcv.whu.edu.cn/data/building_dataset.html)
