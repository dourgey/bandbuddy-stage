"""Screen print and controls for the KRONOS SE, authored on a top-view layout."""

from math import cos, pi, sin
from pathlib import Path

STEP = 846 / 659


def X(u):
    return -26 + (u - 313) * STEP


def Y(v):
    return -8 + (219 - v) * STEP


PANEL = (X(201), X(989), Y(213), Y(88))
SCREEN = (X(534), X(660), Y(198), Y(102))
KNOBS = [(292, 127, "MAIN", 6.5), (860, 178, "TEMPO", 5)] + [
    (339 + i * 17.45, 127, name, 5.7)
    for i, name in enumerate(("PAN", "CUTOFF", "RES", "EG INT", "RELEASE", "USER 1", "USER 2", "USER 3"))
]
SLIDERS = [340 + i * 17.45 for i in range(9)] + [502]
BUTTONS = [
    (292, y, 9, t)
    for y, t in zip([144, 155, 166, 177, 190], ["INPUT", "AUDIO", "EXTERNAL", "RT CTRL", "TONE"])
]
BUTTONS += [
    (314, y, 9, t)
    for y, t in zip([133, 144, 155, 166, 177, 190], ["MIX", "MUTE", "SOLO", "KARMA", "LINK", "BANK"])
]
BUTTONS += [(479, y, 10, t) for y, t in [(144, "MIX"), (156, "BANK")]] + [
    (503, 133, 8, "ENTER"),
    (503, 146, 8, "EXIT"),
]
BUTTONS += [(x, y, 16, "") for x in SLIDERS[:8] for y in (144, 156)]
BUTTONS += [(701, 132, 17, "SET LIST"), (701, 191, 17, "EXIT")]
BUTTONS += [
    (x, y, 8, t)
    for i, x in enumerate([810 + 12.6 * i for i in range(7)])
    for y, t in [(132, "ABCDEFG"[i]), (144, "A B C D E F G".split()[i])]
]
BUTTONS += [(782, 132, 9, "DISK"), (782, 144, 9, "SAMPLING"), (782, 191, 17, "ENTER")]
BUTTONS += [
    (x, y, 8, t)
    for x, t in zip((810, 823, 835, 884), ("LOCATE", "REC", "START", "REC"))
    for y in (178, 191)
]
BUTTONS += [(860, 191, 8, "TAP")]
BUTTONS += [(x, 132, 16, t) for x, t in zip((731, 748, 765), ("COMBI", "PROG", "SEQ"))]
BUTTONS += [
    (x, y, 16, t)
    for r, y in enumerate((144, 156, 168, 180, 191))
    for x, t in zip((731, 748, 765), ("▲ ▼ ●", "7 8 9", "4 5 6", "1 2 3", "− 0 .")[r].split())
]


def bake(dest):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from functools import lru_cache

    dest.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(61)
    s = 7
    w, h = 788 * s, 125 * s
    u = np.arange(w, dtype="f4") / s + 201
    v = np.arange(h, dtype="f4")[:, None] / s
    t = np.clip(np.minimum((u - 214) / 165, (982 - u) / 165), 0, 1)
    t = t * t * (3 - 2 * t)
    red = (0.94 + 0.06 * np.cos(v / 35)) * (1 - 0.13 * np.exp(-(((u - 596) / 99) ** 2)))
    tone = np.array([24, 23, 26], "f4") + np.array([182, 19, 18], "f4") * (red * t)[..., None]
    noise = rng.normal(0, 3, (h, w)).astype("f4") + rng.normal(0, 1.4, (h, 1))
    panel = Image.fromarray(np.clip(tone + noise[..., None], 0, 255).astype("u1"))
    d = ImageDraw.Draw(panel)

    @lru_cache(maxsize=64)
    def face(size, bold):
        return ImageFont.truetype(("arial.ttf", "arialbd.ttf", "ariblk.ttf")[bold], int(size * s))

    def pos(x, y):
        return (round((x - 201) * s), round((y - 88) * s))

    def label(x, y, text, size=1.7, bold=1, color="#fff9ee"):
        d.text(pos(x, y), text, font=face(size, bold), fill=color, anchor="mm")

    def line(x, y, x2, y2, width=0.23, color="#f8e2cf"):
        d.line([pos(x, y), pos(x2, y2)], color, max(1, round(width * s)))

    label(916, 100, "KRONOS", 8.6, 2)
    label(961, 100, "KORG", 8.9, 2)
    label(909, 107, "MUSIC WORKSTATION", 2.1)
    label(915, 111, "SPECIAL   EDITION", 2.1, 1, "#ddd4cc")
    label(677 + 20, 207, "TouchView", 2.8)
    for x, y, r in [(292, 127, 8), (860, 178, 7), (258, 181, 14)]:
        for i in range(15):
            a = (0.75 + 1.5 * i / 14) * pi
            line(x + cos(a) * r, y + sin(a) * r, x + cos(a) * (r + 1.3), y + sin(a) * (r + 1.3))
    for x, y, name, r in KNOBS:
        label(x, y - r - 4, name, 2.05)
        label(x, y - r - 1.75, "1    •    2")
    for n, (x, y, width, title) in enumerate(BUTTONS):
        if y >= 156 and 730 < x < 780:
            continue
        if title:
            label(x, y - 4.65, title, 1.8)
    for i, x in enumerate(SLIDERS):
        for j in range(9):
            line(x - 4.2, 170 + j * 3.7, x - 2.5, 170 + j * 3.7, 0.16, "#e88f8d")
        label(x, 204, "MASTER" if i == 8 else "VALUE" if i == 9 else str(i + 1), 2.4)
    for x, y, text in [
        (400, 138, "MIX   PLAY / MUTE      /      KARMA   SCENES"),
        (400, 163, "MIX   CHANNEL SELECT     /     KARMA   SWITCHES"),
        (398, 151, "KARMA    •    1 – 8     /     9 – 16"),
        (340, 114, "REALTIME CONTROLS"),
        (277, 142, "KARMA"),
        (847, 126, "BANK SELECT"),
        (816, 171, "SEQUENCER"),
        (883, 171, "SAMPLING"),
        (747, 126, "MODE"),
        (295, 115, "VOLUME"),
    ]:
        label(x, y, text, 2.2)
    for x, txt in [
        (245, "AUDIO OUT"),
        (263, "L/MONO"),
        (274, "R"),
        (288, "AUDIO IN"),
        (308, "S/P DIF"),
        (326, "PEDAL"),
        (346, "DAMPER"),
        (361, "USB"),
        (382, "MIDI  IN     OUT    THRU"),
        (407, "LAN"),
        (504, "PHONES"),
        (770, "POWER"),
    ]:
        label(x, 92, txt, 1.65)
    line(387, 109, 454, 109, 0.25)
    panel.save(dest / "se-panel.jpg", quality=96, subsampling=0)
    screen = Image.new("RGB", (1260, 960), "#0c0c10")
    d = ImageDraw.Draw(screen)

    def txt(x, y, text, sz=30, c="#efefed", b=1):
        d.text((x, y), text, font=face(sz / s, b), fill=c, anchor="lm")

    txt(22, 38, "SET LIST     /     000     •     Keyboard Favorites", 28)
    txt(940, 38, "♩  135.00     4 / 4", 26)
    d.rectangle((15, 79, 1245, 127), "#e4bd62")
    txt(33, 103, "01     Glass Motion     EXi     /     Polyphonic Synthesizer", 34, "#141418")
    txt(
        25,
        157,
        "Set List       000 – 015        Combi      I-A 001       Synth Lead      /      Arpeggio",
        24,
    )
    txt(
        27,
        203,
        "Keyboard     C2 – C7          SW 1   Octave Down           SW 2   Portamento",
        22,
        "#a5b9c9",
    )
    labels = [
        "Glass Motion",
        "Berlin Grand",
        "Dyno Tines",
        "Warm Rhodes",
        "Solo Strings",
        "Vintage Lead",
        "Wave Pad",
        "Soft Brass",
        "Analog Bass",
        "Slow Swell",
        "Pulse Keys",
        "Bright Synth",
        "Perfect Saw",
        "Vox Choir",
        "Cathedral",
        "Octave Stack",
    ]
    for i, name in enumerate(labels):
        x = 20 + i % 4 * 307
        y = 251 + i // 4 * 130
        col = (
            "#8f3534",
            "#913e46",
            "#40516c",
            "#52678c",
            "#976d30",
            "#88752e",
            "#383477",
            "#454666",
            "#546b43",
            "#365c45",
            "#4e5043",
            "#65482d",
        )[(i // 4 * 3 + i % 3) % 12]
        d.rectangle((x, y, x + 299, y + 122), col, "#fff3ae" if not i else "#838389", 6 if not i else 2)
        txt(x + 12, y + 24, f"{i:03}   PROG", 20)
        txt(x + 12, y + 62, name, 30)
        txt(x + 12, y + 99, f"INT-A     {i * 5:03}", 19, "#cccddd")
    for i, name in enumerate(("◀", "000 – 015", "Play", "Edit", "Mixer", "EQ", "▶")):
        x = 16 + i * 176
        d.rectangle((x, 794, x + 170, 873), "#e2e2cc" if i == 2 else "#24242b", "#585860", 2)
        txt(x + 18, 834, name, 25, "#111115" if i == 2 else "#d8d8d3")
    txt(21, 915, "Set List      /      Play", 23)
    screen.save(dest / "se-screen.jpg", quality=96, subsampling=0)
    # Staggered holes in the crown of the rear grille.
    y, x = np.mgrid[:224, :7200]
    dist = (x - 8 * (y // 14 % 2)) % 16 - 8
    grate = np.where(dist**2 + (y % 14 - 7) ** 2 < 24, 12, 69 + 10 * np.sin(y / 12))
    Image.fromarray(np.uint8(grate)).convert("RGB").save(dest / "se-grille.jpg", quality=96)


if __name__ == "__main__":
    import sys

    bake(Path(sys.argv[1]))
