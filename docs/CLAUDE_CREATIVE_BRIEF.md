# Roof Review Studio | Desktop redesign and launch film

Roof Review Studio helps a reviewer turn a building mask into editable roof outlines. At high zoom, the white pixels along a slanted roof look like stairs. The reviewer needs to see where the roof actually changes direction, how a curve was fitted, and where to correct it. Design the application and film around that moment of judgment.

## The desktop experience

Launch the current editor with the supplied demo tiles before designing. The working client uses Python, Tkinter Canvas, Pillow and SQLite. Follow the repository's build instructions. Make the design changes in the client that opens on Windows. Supply runnable code, an updated portable build or reproducible build instructions, and screenshots from the running application. Use English for public copy, assets, documentation and film titles. Preserve any language-switching capability present on the branch.

- Give the canvas most of the window. Keep the image, mask and combined view controls together. Make it obvious which image, tool and layer are active. Keep infrequent actions out of the drawing area. Use short, legible labels and show shortcuts on demand.
- Develop an original glass material for the controls. On a bright roof and on a black mask, test the translucent tint, thin highlight and selected state. Keep the data beneath the cursor legible. Let the selection indicator travel between views while the underlying roof stays anchored. Respect Windows reduced-motion preferences and maintain a clear keyboard focus indicator.
- Design an original logo that reads at 16 pixels. Deliver an editable SVG, light and dark variants, transparent PNGs and a multiresolution Windows ICO. Integrate the mark into the desktop window, launcher and film end card. Aim for the restraint of a hardware launch. Use your own visual identity, sound and typography.

## Editing behavior to preserve

Image, Mask and the combined overlay must share the same pan, zoom and native pixel coordinates. Apply glass blur and refraction only to the controls. Keep binary mask pixels available for inspection and keep source image and mask files intact. Route the revised controls through the existing selection, history and annotation logic.

The automatic outline is a proposal that the reviewer can accept. Preserve straight edges, curve endpoints, ordered intermediate points and interior holes. A straight line takes two clicks. A curve takes a start point, one or more intermediate points and an endpoint. Esc or right-click commits the curve at the final left-click position. Keep manual polygon closure, magnetic lasso, phase contrast, undo, redo, persistence and JSON export working.

## The English film

Produce an actual playable 45–60 second launch film in 1920 × 1080, with a broadly playable H.264 MP4 master. Use the repository's three original demonstration tiles for public footage. Identify them as illustrative in the credits. Capture the redesigned editor for all feature shots. Compose the logo reveal and titles separately so they stay editable. Capture the pointer at a natural scale and leave each important action on screen long enough to read it.

| Time | Picture and action | Suggested English narration |
| --- | --- | --- |
| 0–8 s | Open tight on a diagonal mask edge. Hold long enough to see its pixel steps, then reveal the same roof in the combined view. | “Zoom in on a roof mask. A straight edge becomes a staircase of pixels.” |
| 8–18 s | Turn on the outline proposal. Select a straight segment. Hold its two endpoints over the original image. | “Roof Review Studio traces the mask into an outline you can inspect, one edge at a time.” |
| 18–31 s | Cut to the round roof. Select a curved edge. Reveal its intermediate points in order, then show a reviewer completing a manual curve. | “On a curved roof, intermediate points show where the boundary turns. You choose where the curve ends.” |
| 31–45 s | On the courtyard tile, switch to combined view. Show the interior opening. Toggle phase contrast, then place magnetic-lasso anchors along a visible boundary. | “Compare the outline with the image. Follow a difficult edge, and keep the courtyard inside it open.” |
| 45–55 s | Accept a reviewed outline, show a real export, then resolve to the original mark and product name. | “Save the outline you've reviewed. Export its vertices and line types. Roof Review Studio.” |

Adjust the shot lengths or script to fit the actual footage. Deliver the MP4, an English SRT with timings matched to the final cut, a poster frame, the final shot list and an editable timeline or render project. Include the assets and commands needed to render it again. Use original or suitably licensed audio, fonts and other third-party assets and record their sources and terms. Private WHU research tiles and the earlier private film require separate clearance for public reuse.

## Handoff checks

1. Open the updated editor from a clean checkout or a freshly unpacked Windows build. Check the canvas on a bright roof and a dark mask at ordinary and high zoom.
2. On the three demo tiles, inspect a diagonal edge, a curve with intermediate points and an interior hole. Switch views at high zoom and verify that the same vertex stays on the same feature.
3. Exercise magnetic lasso, phase contrast, both ways to finish a curve, undo/redo and JSON export. Close and reopen the project, then check the saved geometry and source image dimensions.
4. Play the exported film from start to finish. Check English captions against the narration, listen to the mix, and check the legibility of the controls at 1080p. Identify anything you could not verify and provide the exact reproduction command.
