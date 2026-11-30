"""Synthesize the narration lines in project.json with Kokoro-82M (Apache-2.0).

    pip install kokoro-onnx soundfile
    # model files: https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
    python film/vo.py --model kokoro-v1.0.onnx --voices voices-v1.0.bin [--only n3]
"""
import argparse
import json
from pathlib import Path

import soundfile as sf
from kokoro_onnx import Kokoro

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True)
    parser.add_argument("--voices", required=True)
    parser.add_argument("--only", action="append", help="synthesize only these line ids")
    args = parser.parse_args()
    project = json.loads((HERE / "project.json").read_text(encoding="utf8"))
    voice = project["voice"]
    kokoro = Kokoro(args.model, args.voices)
    for line in project["narration"]:
        if args.only and line["id"] not in args.only:
            continue
        samples, rate = kokoro.create(line["text"], voice=voice["voice"], speed=voice["speed"], lang="en-us")
        target = HERE / line["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        sf.write(target, samples, rate, subtype="PCM_16")
        print(target, f"{len(samples) / rate:.2f}s")
