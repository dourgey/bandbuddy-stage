"""App-private fonts shared by the native editor and offline score renderer."""

from functools import lru_cache
import os
from pathlib import Path

from concert import ASSETS, BASE

WINDOWS_FONTS = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
MUSIC = ASSETS / "vendor" / "Bravura.otf"
MISANS = next(
    (
        p
        for p in (
            BASE / "fonts" / "MiSans-Regular.otf",
            Path(os.getenv("BB_STAGE_MISANS") or WINDOWS_FONTS / "MiSans-Regular.otf"),
            Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts/MiSans-Regular.otf",
        )
        if p.is_file()
    ),
    None,
)
FACE = str(
    MISANS
    or next(
        (
            WINDOWS_FONTS / f
            for f in ("msyh.ttc", "segoeui.ttf", "arial.ttf")
            if (WINDOWS_FONTS / f).exists()
        ),
        "DejaVuSans.ttf",
    )
)


@lru_cache(maxsize=1)
def register_font():
    from PySide6.QtGui import QFontDatabase

    if MISANS:
        font_id = QFontDatabase.addApplicationFont(str(MISANS))
        if font_id >= 0:
            return QFontDatabase.applicationFontFamilies(font_id)[0]
    return "Microsoft YaHei UI"
