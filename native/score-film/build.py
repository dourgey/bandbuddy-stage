"""Assemble an x64 Windows portable directory. Keep bundled runtimes replaceable."""

from argparse import ArgumentParser
from importlib import metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
from PIL import Image

root = Path(__file__).resolve().parent
repo = root.parents[1]
site = repo / "site"
module = site / "guitar"


def copy(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def build():
    p = ArgumentParser()
    p.add_argument("--bank", required=True, type=Path)
    p.add_argument("--licenses", required=True, type=Path)
    p.add_argument("--ffmpeg", required=True, type=Path)
    p.add_argument("--node", type=Path, default=shutil.which("node"))
    p.add_argument("--misans", type=Path, help="Path to Xiaomi MiSans-Regular.otf")
    p.add_argument("--out", type=Path, default=root / "dist")
    p.add_argument("--bridge", type=Path, help="Directory with precompiled stage_nvenc.dll and its license")
    opt = p.parse_args()
    from stage_fonts import MISANS

    misans = opt.misans or MISANS
    if not misans or not misans.is_file():
        raise FileNotFoundError(
            "Provide --misans MiSans-Regular.otf from https://hyperos.mi.com/font/zh/download"
        )
    temp = opt.out.resolve() / "build"
    temp.mkdir(exist_ok=True, parents=True)
    bridge = opt.bridge or temp / "bridge"
    if not opt.bridge:
        subprocess.run([sys.executable, str(root / "build_nvenc.py"), str(bridge)], check=True)
    icon = temp / "stage.ico"
    Image.open(site / "assets" / "icon.png").convert("RGBA").save(icon)
    if not (opt.bank / "index.json").is_file():
        raise FileNotFoundError("Run prepare_bank.py first")
    for f in ("node-LICENSE.txt", "GPL-3.0.txt", "LGPL-3.0.txt"):
        if not (opt.licenses / f).is_file():
            raise FileNotFoundError(opt.licenses / f)
    # Only the generated output below --out is rebuilt by PyInstaller.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--name",
            "BandBuddyStage",
            "--noconfirm",
            "--windowed",
            "--noupx",
            "--onedir",
            "--specpath",
            str(temp),
            "--workpath",
            str(temp),
            "--distpath",
            str(opt.out.resolve()),
            "--icon",
            str(icon),
            "--hidden-import",
            "glcontext.wgl",
            "--hidden-import",
            "_soundfile_data",
            "--copy-metadata",
            "resvg",
            "--exclude-module",
            "scipy",
            "--exclude-module",
            "tkinter",
            "--log-level",
            "WARN",
            str(root / "main.py"),
        ],
        check=True,
    )
    target = opt.out.resolve() / "BandBuddyStage"
    data = target / "_internal"
    licenses = target / "Licenses"
    # These optional Qt plugins are collected by the generic Qt hook. Stage uses
    # desktop keyboard input and raster artwork and has no PDF viewer.
    for name in (
        "plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
        "Qt6VirtualKeyboard.dll",
        "plugins/imageformats/qpdf.dll",
        "Qt6Pdf.dll",
    ):
        (data / "PySide6" / name).unlink(missing_ok=True)
    copy(opt.node, data / "bin" / "node.exe")
    copy(opt.ffmpeg, data / "bin" / "ffmpeg.exe")
    copy(bridge / "stage_nvenc.dll", data / "bin" / "stage_nvenc.dll")
    copy(bridge / "nvEncodeAPI-LICENSE.txt", licenses / "nvEncodeAPI-LICENSE.txt")
    copy(site / "assets" / "icon.png", data / "icon.png")
    copy(root / "import.mjs", data / "import.mjs")
    copy(root / "engrave.mjs", data / "engrave.mjs")
    copy(misans, data / "fonts" / "MiSans-Regular.otf")
    for f in (
        "demo.js",
        "music.js",
        "score.js",
        "legacy-gtp.js",
        "vendor/alphaTab.js",
        "vendor/alphatab-LICENSE.txt",
        "vendor/Bravura.otf",
        "vendor/Bravura-OFL.txt",
    ):
        copy(module / f, data / "guitar" / f)
    (data / "guitar" / "package.json").write_text(json.dumps({"type": "module"}), "utf-8")
    for asset in (module / "models").glob("*.glb"):
        copy(asset, data / "guitar" / "models" / asset.name)
    shutil.copytree(opt.bank, data / "bank", dirs_exist_ok=True)
    for f in ("node-LICENSE.txt", "GPL-3.0.txt", "LGPL-3.0.txt"):
        copy(opt.licenses / f, licenses / f)
    copy(repo / "LICENSE", licenses / "BandBuddy.txt")
    copy(root / "NOTICE.txt", licenses / "NOTICE.txt")
    details = subprocess.check_output([str(opt.ffmpeg), "-version"], encoding="utf-8", errors="replace")
    (licenses / "ffmpeg-build.txt").write_text(details, "utf-8")
    copy(root / "使用说明.txt", target / "使用说明.txt")
    for name in (
        "numpy",
        "pillow",
        "resvg",
        "moderngl",
        "glcontext",
        "soundfile",
        "pyinstaller",
        "cffi",
        "pycparser",
    ):
        dist = metadata.distribution(name)
        for path in dist.files or []:
            if path.name.upper().startswith(("LICENSE", "COPYING")):
                filename = path.name if path.name.lower().endswith(".txt") else path.name + ".txt"
                copy(dist.locate_file(path), licenses / (name + "-" + filename))
    for f in ("LICENSE_PYTHON.txt", "LICENSE.txt", "LICENSE"):
        if (Path(sys.base_prefix) / f).is_file():
            copy(Path(sys.base_prefix) / f, licenses / "Python.txt")
            break
    import _soundfile_data

    copy(Path(_soundfile_data.__file__).parent / "COPYING", licenses / "libsndfile.txt")
    print(target)


if __name__ == "__main__":
    build()
