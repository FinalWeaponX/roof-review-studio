# Launch film

A three-minute English launch film for Roof Review Studio v0.3.0, cut from real screen captures of the redesigned desktop editor, and a one-minute before-and-after clip of the same edit in v0.2.0 and v0.3.0.

| File | What it is |
| --- | --- |
| `release/RoofReviewStudio-LaunchFilm-1080p.mp4` | 1920 × 1080, 30 fps, H.264 High 4.1 + AAC 48 kHz stereo, −16 LUFS, with a soft English subtitle track (mov_text). |
| `release/RoofReviewStudio-LaunchFilm-1080p.en.srt` | English subtitles, timed to the narration as placed in the cut. |
| `release/RoofReviewStudio-LaunchFilm-1080p-poster.jpg` | Poster frame: the tank's curved edge with its ordered points. |
| `release/RoofReviewStudio-BeforeAfter-1080p.mp4` | The same edit in v0.2.0 and v0.3.0: one after the other, side by side in sync, then 100 % details of the top bar, tool rail and a curve being drawn. |
| `release/SHOT_LIST.md` | Final shot list with timings, sources and narration, written by the renderer. |
| `project.json` | The editable edit list: shots written against each take's action marks, holds, camera moves, narration lines and captions, score chords, mix levels, poster frame. |
| `captures/` | Eight editor takes with their action marks and click times, and the JSON the editor exported during the courtyard take. |
| `compare/` | The two before-and-after takes and their marks. |
| `render.py`, `cards.py`, `sound.py`, `vo.py`, `compare.py` | Renderer, title / logo / credits / export card, sound effects and score, narration synthesizer, before-and-after cut. |
| `vo/` | The twenty-one narration lines as WAV. |

`render.py` also writes a master with burned-in captions and the final audio mix; those are not committed.

## The cut

1. **From above.** Black, then the assembly hall from above in Image view with every control hidden, coming into focus. "Every map of a city is drawn from its roofs."
2. **The model's outline.** The mask dissolves in as the Overlay: a light tint and a fine boundary line on the roof.
3. **The staircase.** A slow push to the roof's north-west wall, assembled from stills the editor drew at thirteen scales along one path, so the picture is never enlarged by more than a few per cent. At 718 % the mask's boundary reads as a fine staircase against the real wall, under a shallow depth of field that keeps only the edge sharp.
4. **The line.** One clean line draws along the wall, revealed along its length from the frames before and after the reviewer accepts it, with a soft bloom at its head.
5. **The editor.** The controls return and the editor's own zoom pulls back to the whole roof in Overlay.
6. **Title.** The frame softens; the mark and the name arrive and clear.
7. **The bridge.** The camera dives along the accepted edge; the line bends into the storage tank's curve and the tank arrives beneath it.
8. **The curve.** The reviewer selects the tank's curved edge: its start, end and seven intermediate points appear in order, one note each. Enter accepts it: the solid line sweeps the outline, the corners lock and the roof glows once.
9. **By hand.** The Curve tool springs out of the rail as an amber flag; seven clicks, each point tightening onto the line with a ring and a numbered tag.
10. **Flat roofs, hard edges.** The view glides down to the flat roof: the Polygon tool, a jade flag, four clicks and Enter. Phase contrast turns the image into light edges, and the Magnetic lasso, a violet flag, follows the small tank's rim from anchor to anchor.
11. **Views.** Image to Overlay at 700 %, then a close-up of the view control recorded at twice the size: the selection glides while the roof stays anchored. Phase contrast.
12. **Glass.** Bright roof, trees and the dark margin slide under the controls; the glass turns light or dark with what is beneath it.
13. **The courtyard.** Trace, select an inner-ring edge, accept the roof with its hole, undo, redo, export; a glass card rises with lines from the real exported JSON and settles away.
14. **Keys.** The shortcuts sheet in glass; F6 turns every label to Chinese and back; the controls step aside and return.
15. **The three tiles.** The courtyard shrinks into a row beside the hall and the tanks as the film left them.
16. **The mark.** Three mask steps rise, the accepted edge draws across them, its two vertices land, the tile forms with a glass sheen and the name settles. Credits.

Sound effects are placed on the takes' recorded action times and clicks (and, for the tank's points and the glass, on changes detected in the frames), panned to where each action happens on screen. Every effect is soft by design: low taps for clicks, felt-mallet notes on the D-major pentatonic for points and anchors, low bells for accepted outlines, and moving air kept below the upper midrange; the effects bus is low-passed as a whole. The score is synthesized: the D-major chord voicings and arpeggio notes of the first cut, arranged for three minutes with a warm pad, a felt-mallet arpeggio that thins and thickens with the picture, a string ensemble and a round bass through the middle, and a soft kick only where the film builds, resolving on the logo.

## Render again

Requirements: Python 3.11+ with Pillow and NumPy, ffmpeg with libx264 and libass, the Inter and JetBrains Mono fonts installed for fontconfig (`fonts-inter`, `fonts-jetbrains-mono` on Debian and Ubuntu).

```bash
python film/render.py --out film/out                         # film, subtitles, poster, shot list
python film/render.py --out /tmp/look --only 3 --preview      # one shot, quick look
python film/compare.py --takes film/compare --out film/out    # before-and-after clip
```

Edit `project.json` to retime a shot, hold a frame, change a camera move, move or rewrite a narration line or change the mix, then render again. To change what is said, edit the `text` (and `caption`) of a line and run `film/vo.py` (needs `kokoro-onnx`, `soundfile` and the Kokoro v1.0 model files) before rendering.

## Record the editor again

The takes are recorded on Linux under Xvfb. The editor runs in-process; a second thread drives it with real X11 pointer and key events through `xdotool`, so every action goes through the application's own bindings and saved state. The editor is drawn at 125 %, the most common Windows laptop setting.

A software-rendered X server on a shared machine cannot redraw every frame of every animation in real time. The takes therefore run the editor with `ROOF_REVIEW_ANIMATION_SPEED=0.5` (a "slow animations" setting: every animation, and every gesture of the driver, at half speed) and keep every second frame, so the footage plays at the editor's real timing with a new picture on every frame. The 2× close-up of the view control and the opening (its stills and its pull-back) use a quarter speed. The before-and-after takes run both versions under the same slowed clock.

```bash
sudo apt install xvfb xdotool xcursorgen ffmpeg python3-tk
python tools/film/make_cursors.py --out /tmp/icons/RRS-Capture
# see the docstring of tools/film/takes.py for the exact commands per take
python tools/film/takes.py --help
python tools/film/before_after.py --help
```

Each take writes `<take>.json` with its action marks and click times on the video's own clock (ffmpeg's first-frame time is used to remove the recorder's start-up delay). Shot timings in `project.json` refer to those marks, so a new recording lines up without editing numbers. The captures show the Linux Tk build of the same client, so text is set in Inter rather than Segoe UI Variable; the Windows rendering is shown in the runner screenshots described in `docs/REDESIGN_QA.md`.

## Sources and licences

| Element | Source | Terms |
| --- | --- | --- |
| Roof imagery and masks | The three original demonstration tiles in `demo_assets/`, drawn procedurally for this project. Identified as illustrative in the end credits. | Project asset |
| Editor footage | Screen captures of this repository's editor, recorded with `tools/film/takes.py` and `tools/film/before_after.py`. | Project asset |
| Mouse pointer | Original cursor theme drawn by `tools/film/make_cursors.py`. | Project asset |
| Logo, cards, line and bridge graphics | `tools/make_brand.py`, `film/cards.py`, `film/render.py`. | Project asset |
| Music and sound effects | Synthesized from scratch by `film/sound.py`. No samples. | Project asset |
| Narration | Synthetic voice, Kokoro-82M v1.0, voice `af_heart`, via `kokoro-onnx`. | Model weights Apache-2.0; kokoro-onnx MIT |
| Fonts | Inter and Inter Display (titles, captions), JetBrains Mono (export card). | SIL Open Font License 1.1 |

No WHU imagery, earlier private film material or third-party recordings are used.
