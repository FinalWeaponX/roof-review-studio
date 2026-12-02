"""Open Roof Review Studio or index a local image and binary-mask collection."""
import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import zipfile

from whu_pair_source import WHUPairSource, build_index


APP_NAME = "Roof Review Studio"
DEMO_ASSETS = Path(__file__).resolve().parent / "demo_assets"
SOURCE_ERRORS = (ValueError, OSError, KeyError, sqlite3.Error, zipfile.BadZipFile)


def project_home():
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "RoofReviewStudio" / "Projects"


def source_project(source):
    fingerprint = hashlib.sha256(os.fsencode(source.resolve())).hexdigest()[:12]
    return project_home() / f"{source.stem}-{fingerprint}"


def prepare_project(project=None, source=None):
    """Create a local index or verify the source identity of an existing project."""
    if source is not None:
        source = Path(source).resolve()
        if not source.exists():
            raise FileNotFoundError(f"Source does not exist: {source}")
    is_demo = project is None and source is None
    if project is None:
        project = project_home() / "Demo" if is_demo else source_project(source)
    project = Path(project).resolve()
    if project.name == "source.sqlite":
        project = project.parent
    if is_demo:
        source = DEMO_ASSETS
    if WHUPairSource.is_project(project):
        with WHUPairSource(project) as catalog:
            if source is not None and (not is_demo or catalog.source_path != source):
                catalog.relocate(source)
            if not catalog.available():
                raise FileNotFoundError(
                    "The indexed imagery has moved. Reopen this project with --source and "
                    "the new path to the original archive or extracted tiles."
                )
    elif source is not None:
        name = "Roof Review Studio synthetic demo" if is_demo else None
        build_index(source, project, expected=None, dataset_name=name)
    else:
        raise FileNotFoundError(
            f"No image index in {project}. Select a source folder or ZIP using --source."
        )
    return project


def choose_project(window):
    """Let the user open an existing review or start a separate one."""
    import tkinter as tk
    from tkinter import filedialog

    dialog = tk.Toplevel(window)
    dialog.title("Open a project")
    dialog.resizable(False, False)
    choice = []

    def select(kind):
        options = {"parent": dialog}
        if kind == "index":
            path = filedialog.askopenfilename(title="Open source index", filetypes=[("Source index", "source.sqlite")], **options)
        elif kind == "archive":
            path = filedialog.askopenfilename(title="Open paired image and mask archive", filetypes=[("ZIP archive", "*.zip")], **options)
        else:
            path = filedialog.askdirectory(title="Open paired image and mask folder", **options)
        if path:
            choice.append((Path(path), None) if kind == "index" else (None, Path(path)))
            dialog.destroy()

    for kind, label in (("index", "Open an existing project"), ("archive", "Open a dataset ZIP"),
                        ("directory", "Open a dataset folder")):
        tk.Button(dialog, text=label, width=32, pady=6, command=lambda k=kind: select(k)).pack(padx=14, pady=6)
    dialog.wait_window()
    return choice[0] if choice else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="With no arguments, open the three built-in demo tiles.")
    parser.add_argument("--project", type=Path, help="Writable review project folder or an existing source.sqlite.")
    parser.add_argument("--source", type=Path, help="Folder or ZIP containing train, val or test image/label pairs.")
    parser.add_argument("--open", action="store_true", help="Choose an existing index, source ZIP or folder in a dialog.")
    parser.add_argument("--index-only", action="store_true", help="Prepare the local index and exit without opening a window.")
    args = parser.parse_args(argv)
    if args.open and (args.project or args.source or args.index_only):
        parser.error("--open is used by itself")
    project, source = args.project, args.source
    if args.index_only:
        try:
            print(prepare_project(project, source))
        except SOURCE_ERRORS as exc:
            parser.exit(1, f"{APP_NAME}: {exc}\n")
        return 0

    import tkinter as tk
    from tkinter import messagebox
    from whu_editor_ui import open_whu_editor
    from whu_ui_theme import enable_dpi_awareness
    # Real pixels at 125 % and 150 % display scale: crisp text instead of a stretched bitmap.
    enable_dpi_awareness()
    window = tk.Tk()
    if sys.platform == "win32":
        icon = Path(__file__).resolve().parent / "assets" / "brand" / "studio.ico"
        if icon.is_file():
            window.iconbitmap(default=str(icon))
    window.withdraw()
    if args.open:
        selection = choose_project(window)
        if selection is None:
            window.destroy()
            return 0
        project, source = selection
    try:
        project = prepare_project(project, source)
        open_whu_editor(window, project, en=True)
    except SOURCE_ERRORS as exc:
        messagebox.showerror(APP_NAME, str(exc), parent=window)
        window.destroy()
        return 1
    window.deiconify()
    window.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
