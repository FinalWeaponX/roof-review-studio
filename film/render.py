"""Render the Roof Review Studio launch film from project.json.

    python film/render.py --out film/out

Inputs: the screen captures in film/captures (tools/film/takes.py), narration WAVs in
film/vo (film/vo.py), fonts Inter and JetBrains Mono (fontconfig), ffmpeg with libx264
and libass. Outputs: a 1920 x 1080 H.264/AAC MP4 with a soft English subtitle track,
a second MP4 with burned-in captions, the English SRT, the poster frame, the mixed
audio and a shot list with final timings.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import wave

import numpy as np

import cards
import score

HERE = Path(__file__).resolve().parent
NAME = "RoofReviewStudio-LaunchFilm-1080p"


def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *map(str, args)], check=True)


def encode_args(fps):
    return ["-an", "-r", str(fps), "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-level", "4.1"]


def read_wav(path):
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64) / 32768
        data = data.reshape(-1, w.getnchannels())
    return data


def write_wav(path, data):
    data = np.clip(data, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(data.shape[1]); w.setsampwidth(2); w.setframerate(score.SR)
        w.writeframes((data * 32767).astype(np.int16).tobytes())


def stamp(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=HERE / "out")
    parser.add_argument("--project", type=Path, default=HERE / "project.json")
    args = parser.parse_args()
    project = json.loads(args.project.read_text(encoding="utf8"))
    fps = project["fps"]
    out = args.out.resolve(); work = out / "work"
    shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    captures = (args.project.parent / project["captures"]).resolve()

    # 1. Picture: cut capture segments and render cards, then join them.
    parts, cursor, shots = [], 0.0, []
    for i, shot in enumerate(project["timeline"]):
        clip = work / f"{i:02d}-{shot['id']}.mp4"
        if "source" in shot:
            length = shot["out"] - shot["in"]
            vf = [f"fps={fps}", "format=yuv420p"]
            if shot.get("fade_in"):
                vf.append(f"fade=t=in:st=0:d={shot['fade_in']}")
            ff("-ss", shot["in"], "-i", captures / f"{shot['source']}.mp4", "-t", length, "-vf", ",".join(vf),
               *encode_args(fps), clip)
            parts.append(clip)
            if shot.get("card") == "export":
                still = work / f"{shot['id']}-last.png"
                ff("-sseof", "-0.05", "-i", clip, "-frames:v", "1", "-update", "1", still)
                frames = work / f"{shot['id']}-card"
                cards.export_frames(frames, still, captures / "courtyard-export.json", shot["hold"], fps)
                card = work / f"{i:02d}-{shot['id']}-card.mp4"
                ff("-framerate", fps, "-i", frames / "%04d.png", *encode_args(fps), card)
                parts.append(card)
                length += shot["hold"]
        else:
            length = shot["duration"]
            frames = work / f"{shot['id']}-logo"
            cards.logo_frames(frames, length, fps)
            vf = f"fade=t=out:st={length - shot.get('fade_out', 0):.3f}:d={shot.get('fade_out', 0)},format=yuv420p"
            ff("-framerate", fps, "-i", frames / "%04d.png", "-vf", vf, *encode_args(fps), clip)
            parts.append(clip)
        shots.append((shot, cursor, cursor + length))
        cursor += length
    duration = cursor
    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf8")
    picture = work / "picture.mp4"
    ff("-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", picture)

    # 2. Sound: narration, original score ducked under the voice, loudness to -16 LUFS.
    total = int(duration * score.SR)
    voice = np.zeros((total, 2)); active = np.zeros(total)
    cues = []
    for line in project["narration"]:
        resampled = work / (Path(line["file"]).stem + "-48k.wav")
        ff("-i", HERE / line["file"], "-ar", score.SR, "-ac", "1", "-af", "highpass=f=70", resampled)
        data = read_wav(resampled)[:, 0]
        s0 = int(line["at"] * score.SR); n = min(len(data), total - s0)
        voice[s0:s0 + n] += data[:n, None] * 10 ** (project["voice"]["gain_db"] / 20)
        active[s0:s0 + n] = 1
        cues.append((line, line["at"], line["at"] + len(data) / score.SR))
    chimes = [(7.1, "A", 5, .22), (7.1, "D", 6, .10), (53.75, "D", 5, .26), (53.75, "A", 5, .12)]
    music = score.generate(duration, chimes, seed=project["score"]["seed"]) * 10 ** (project["score"]["gain_db"] / 20)
    k = int(.25 * score.SR)
    smooth = np.convolve(active, np.hanning(2 * k) / np.hanning(2 * k).sum(), mode="same")
    duck = 10 ** (project["score"]["duck_db"] * np.clip(smooth * 1.4, 0, 1) / 20)
    mix = music * duck[:, None] + voice * .9
    raw = work / "mix-raw.wav"; write_wav(raw, mix)
    audio = out / f"{NAME}-mix.wav"
    target = "I=-16:TP=-1.5:LRA=11"
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(raw), "-af", f"loudnorm={target}:print_format=json",
                            "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    m = json.loads(probe[probe.rindex("{"):probe.rindex("}") + 1])
    ff("-i", raw, "-af", f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
       f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true",
       "-ar", score.SR, audio)

    # 3. English subtitles timed to the narration as placed in the final cut.
    srt = out / f"{NAME}.en.srt"
    blocks = []
    for n, (line, start, end) in enumerate(cues, 1):
        blocks.append(f"{n}\n{stamp(start)} --> {stamp(end + .3)}\n" + "\n".join(line["caption"]) + "\n")
    srt.write_text("\n".join(blocks), encoding="utf8")

    # 4. Masters.
    master = out / f"{NAME}.mp4"
    ff("-i", picture, "-i", audio, "-i", srt, "-map", "0:v", "-map", "1:a", "-map", "2:s",
       "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
       "-metadata:s:s:0", "language=eng", "-metadata:s:a:0", "language=eng",
       "-metadata", "title=Roof Review Studio", "-movflags", "+faststart", master)
    style = ("FontName=Inter,FontSize=14,PrimaryColour=&H00F8F6F3,OutlineColour=&H80000000,BackColour=&H26101010,"
             "BorderStyle=4,Outline=0,Shadow=0,MarginV=44")
    captioned = out / f"{NAME}-captioned.mp4"
    ff("-i", picture, "-i", audio, "-vf", f"subtitles={srt}:force_style='{style}'",
       "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", captioned)
    poster = out / f"{NAME}-poster.png"
    ff("-ss", project["poster"]["at"], "-i", picture, "-frames:v", "1", "-update", "1", poster)
    ff("-i", poster, "-q:v", "2", poster.with_suffix(".jpg"))

    # 5. Shot list with the final timings.
    rows = ["| Shot | Time | Source | Picture |", "| --- | --- | --- | --- |"]
    for shot, a, b in shots:
        src = f"{shot['source']}.mp4 {shot['in']:.1f}–{shot['out']:.1f} s" if "source" in shot else "cards.py"
        if shot.get("card"):
            src += f" + {shot['card']} card"
        rows.append(f"| {shot['id']} | {a:05.2f}–{b:05.2f} | {src} | {shot['picture']} |")
    rows += ["", "| Narration | Time | Line |", "| --- | --- | --- |"]
    rows += [f"| {n} | {a:05.2f}–{b:05.2f} | {line['text']} |" for n, (line, a, b) in enumerate(cues, 1)]
    (out / "SHOT_LIST.md").write_text("# Final shot list\n\nDuration " + f"{duration:.2f} s at {fps} fps, 1920 × 1080.\n\n"
                                      + "\n".join(rows) + "\n", encoding="utf8")
    print(master, f"{duration:.2f}s")


if __name__ == "__main__":
    main()
