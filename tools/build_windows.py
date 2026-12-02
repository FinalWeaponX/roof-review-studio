"""Build the offline Windows x64 edition from a python.org CPython installation."""
import argparse
from importlib import metadata
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

import PIL


ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "RoofReviewStudio"
APP_MODULES = (
    "roof_review", "whu_editor_ui", "whu_ui_theme", "whu_annotations", "whu_auto_trace",
    "whu_edge_tools", "whu_pair_source", "whu_draft_cache", "whu_preprocess", "workflow",
)
SAMPLES = {
    "train": "01-assembly-hall",
    "val": "02-storage-tanks",
    "test": "03-courtyard",
}


def install_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def install_runtime(target):
    base = Path(sys.base_prefix)
    tag = f"python{sys.version_info.major}{sys.version_info.minor}"
    for name in ("python.exe", "pythonw.exe", "python3.dll", tag + ".dll", "LICENSE.txt",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        install_file(base / name, target / name)
    for binary in (base / "DLLs").iterdir():
        if binary.suffix.lower() in {".dll", ".pyd"} and "_test" not in binary.stem:
            install_file(binary, target / "DLLs" / binary.name)
    for name in ("tcl8.6", "tk8.6", "tcl8", "reg1.3"):
        shutil.copytree(base / "tcl" / name, target / "tcl" / name)
    shutil.copytree(Path(PIL.__file__).parent, target / "PIL",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    pillow = metadata.distribution("Pillow")
    notices = [p for p in pillow.files or ()
               if "licenses" in p.parts or p.name.lower() in {"license", "license.txt", "copying"}]
    if not notices:
        raise ValueError("Install a Pillow wheel containing its bundled license notices.")
    for entry in notices:
        name = (Path(*entry.parts[entry.parts.index("licenses") + 1:])
                if "licenses" in entry.parts else Path(entry.name))
        install_file(pillow.locate_file(entry), target / "licenses" / "Pillow" / name)
    # Only collect modules shipped by CPython. Local packages and sitecustomize
    # are deliberately outside this application's embedded search path.
    lib = base / "Lib"
    excluded = {"__pycache__", "test", "tests", "idlelib", "ensurepip", "turtledemo", "venv"}
    with zipfile.ZipFile(target / (tag + ".zip"), "w", zipfile.ZIP_DEFLATED) as standard_library:
        for name in sorted(sys.stdlib_module_names - excluded):
            module = lib / (name + ".py")
            if module.is_file():
                standard_library.write(module, module.name)
            for member in sorted((lib / name).rglob("*.py")):
                relative = member.relative_to(lib)
                if not excluded.intersection(relative.parts):
                    standard_library.write(member, relative.as_posix())
    (target / (tag + "._pth")).write_text(f".\n..\nDLLs\n{tag}.zip\n", encoding="ascii")


def build(output):
    if (sys.platform != "win32" or platform.machine().upper() not in {"AMD64", "X86_64"}
            or sys.maxsize < 2**32 or sys.version_info[:2] != (3, 13)):
        raise SystemExit("Build with python.org CPython 3.13 x64 for Windows.")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    archive = output / (APP_NAME + "-Windows-x64.zip")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        staging = Path(tmp)
        app = staging / APP_NAME
        install_runtime(app / "runtime")
        for module in APP_MODULES:
            install_file(ROOT / (module + ".py"), app / (module + ".py"))
        install_file(ROOT / "locales" / "zh.json", app / "locales" / "zh.json")
        for split, name in SAMPLES.items():
            for layer in ("image", "label"):
                path = Path("demo_assets") / split / layer / (name + ".png")
                install_file(ROOT / path, app / path)
        install_file(ROOT / "demo_assets" / "README.md", app / "demo_assets" / "README.md")
        install_file(ROOT / "demo_assets" / "generate.py", app / "demo_assets" / "generate.py")
        for name in ("studio.ico", "mark-dark-64.png"):
            install_file(ROOT / "assets" / "brand" / name, app / "assets" / "brand" / name)
        install_file(ROOT / "README.md", app / "START.md")
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            install_file(ROOT / name, app / name)
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                        "/reference:System.Windows.Forms.dll", "/win32icon:" + str(ROOT / "assets" / "brand" / "studio.ico"),
                        "/out:" + str(app / (APP_NAME + ".exe")), str(ROOT / "tools" / "windows_launcher.cs")],
                       check=True)
        candidate = staging / archive.name
        with zipfile.ZipFile(candidate, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as compressed:
            for member in sorted(app.rglob("*")):
                if member.is_file():
                    compressed.write(member, member.relative_to(staging).as_posix())
        with zipfile.ZipFile(candidate) as compressed:
            failed = compressed.testzip()
            if failed:
                raise ValueError(f"ZIP member failed its CRC check: {failed}")
        candidate.replace(archive)
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist",
                        help="Folder for the finished portable ZIP (default: dist).")
    build(parser.parse_args().output_dir)
