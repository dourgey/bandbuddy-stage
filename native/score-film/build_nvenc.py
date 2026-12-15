"""Compile the optional x64 driver bridge. No build toolchain is needed on the player's PC."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import urllib.request

HEADER_URL = (
    "https://raw.githubusercontent.com/FFmpeg/nv-codec-headers/n12.1.14.0/include/ffnvcodec/nvEncodeAPI.h"
)
HEADER_HASH = "dbdaa8bcbc2b9325bd24bc68b36170a8432411518040e8d4c8421608cf217425"


def toolchain():
    if shutil.which("cl.exe") and os.environ.get("VSCMD_ARG_TGT_ARCH") == "x64":
        return
    base = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    where = base / "Microsoft Visual Studio/Installer/vswhere.exe"
    vs = subprocess.check_output(
        [
            str(where),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
            "-utf8",
        ],
        encoding="utf8",
    ).strip()
    kit = base / "Windows Kits/10"
    versions = Path(vs) / "VC/Tools/MSVC"
    vc = max(p for p in versions.iterdir() if (p / "bin/Hostx64/x64/cl.exe").is_file())
    sdk = max(p.name for p in (kit / "Lib").iterdir() if (p / "um/x64").is_dir())
    includes = [vc / "include"] + [kit / "Include" / sdk / i for i in ("shared", "ucrt", "um")]
    libs = [vc / "lib/x64"] + [kit / "Lib" / sdk / i / "x64" for i in ("ucrt", "um")]
    os.environ["PATH"] = str(vc / "bin/Hostx64/x64") + os.pathsep + os.environ["PATH"]
    os.environ["INCLUDE"] = os.pathsep.join(map(str, includes))
    os.environ["LIB"] = os.pathsep.join(map(str, libs))


def compile_bridge(temp):
    cuda = Path(os.environ["CUDA_PATH"])
    temp = Path(temp).resolve()
    temp.mkdir(parents=True, exist_ok=True)
    toolchain()
    path = temp / "nvEncodeAPI.h"
    if not path.exists():
        with urllib.request.urlopen(HEADER_URL, timeout=30) as response:
            path.write_bytes(response.read())
    if hashlib.sha256(path.read_bytes()).hexdigest() != HEADER_HASH:
        raise ValueError("Unexpected nvEncodeAPI.h hash")
    result = temp / "stage_nvenc.dll"
    subprocess.run(
        [
            "cl.exe",
            "/nologo",
            "/O2",
            "/LD",
            "/MT",
            "/EHsc",
            "/W3",
            "/std:c++17",
            "/utf-8",
            f"/I{cuda / 'include'}",
            f"/I{temp}",
            str(Path(__file__).resolve().with_name("stage_nvenc.cpp")),
            "/link",
            f"/OUT:{result}",
            str(cuda / "lib/x64/cuda.lib"),
        ],
        cwd=temp,
        check=True,
    )
    (temp / "nvEncodeAPI-LICENSE.txt").write_text(path.read_text("utf8").split("*/")[0] + "*/\n", "utf8")
    return result


if __name__ == "__main__":
    import sys

    print(compile_bridge(Path(sys.argv[1])))
