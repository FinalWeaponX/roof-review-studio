# Launch film

A 58-second English launch film for Roof Review Studio, cut from real screen captures of the redesigned desktop editor.

| File | What it is |
| --- | --- |
| `release/RoofReviewStudio-LaunchFilm-1080p.mp4` | 1920 × 1080, 30 fps, H.264 High 4.1 + AAC 48 kHz stereo, −16 LUFS, with a soft English subtitle track (mov_text). |
| `release/RoofReviewStudio-LaunchFilm-1080p.en.srt` | English subtitles, timed to the narration in the final cut. |
| `release/RoofReviewStudio-LaunchFilm-1080p-poster.jpg` | Poster frame at 8.6 s: the stepped mask with its accepted straight edge. |
| `release/SHOT_LIST.md` | Final shot list and narration timings, written by the renderer. |
| `project.json` | The editable timeline: capture in/out points, card durations, narration cues and captions, score settings, poster time. |
| `captures/` | The three raw 1080p editor takes with action timestamps, and the JSON the editor exported during the courtyard take. |
| `cards.py`, `score.py`, `render.py`, `vo.py` | Title and export cards, the original score, the renderer and the narration synthesizer. |

`render.py` also writes a version with burned-in captions and the final audio mix; those are not committed.

## Render again

Requirements: Python 3.11+ with Pillow and NumPy, ffmpeg with libx264 and libass, the Inter and JetBrains Mono fonts installed for fontconfig (`fonts-inter`, `fonts-jetbrains-mono` on Debian and Ubuntu).

```bash
python film/render.py --out film/out
```

Edit `project.json` to retime a shot, change a caption or move a narration line, then render again. To change what is said, edit the `text` of a line and run `film/vo.py` (needs `kokoro-onnx`, `soundfile` and the Kokoro v1.0 model files) before rendering.

## Record the editor again

The takes are recorded on Linux under Xvfb. The editor runs in-process; a second thread drives it with real X11 pointer and key events through `xdotool`, so every action goes through the application's own bindings and saved state. Run from the repository root:

```bash
sudo apt install xvfb xdotool xcursorgen ffmpeg python3-tk
python tools/film/make_cursors.py --out /tmp/icons/RRS-Capture
xvfb-run -s "-screen 0 1920x1080x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture XCURSOR_SIZE=24 \
    python tools/film/takes.py --out film/captures
```

Timings move by a few tenths of a second between runs, so check each take's `<take>.json` marks against the in/out points in `project.json`. The captures show the Linux Tk build of the same client, so text is set in Inter rather than Segoe UI. Recapture on Windows if the film must show the Windows font rendering.

## Sources and licences

| Element | Source | Terms |
| --- | --- | --- |
| Roof imagery and masks | The three original demonstration tiles in `demo_assets/`, drawn procedurally for this project. Identified as illustrative in the end credits. | Project asset |
| Editor footage | Screen captures of this repository's editor, recorded with `tools/film/takes.py`. | Project asset |
| Mouse pointer | Original cursor theme drawn by `tools/film/make_cursors.py`. | Project asset |
| Logo and cards | `tools/make_brand.py` and `film/cards.py`. | Project asset |
| Music and chimes | Synthesized from scratch by `film/score.py` (additive pads, low pulse, two glass chimes, algorithmic reverb). No samples. | Project asset |
| Narration | Synthetic voice, Kokoro-82M v1.0, voice `af_heart`, via `kokoro-onnx`. | Model weights Apache-2.0; kokoro-onnx MIT |
| Fonts | Inter and Inter Display (titles, captions), JetBrains Mono (export card). | SIL Open Font License 1.1 |

No WHU imagery, earlier private film material or third-party recordings are used.
