"""Build the Stage 3 Compact with 73 semi-weighted keys and physical drawbars."""

from math import cos, pi, sin
from pathlib import Path
import sys


# Layout measured in the manufacturer's top view, mapped to keyboard millimetres.
def x(u):
    return -143.5 + (u - 33) * 43 * 23.5 / 1018


def y(v):
    return -8 - (v - 171) * 1.1


def zone(left, r, t, b):
    return x(left), x(r), y(b), y(t)


PANEL = zone(22, 1062, 23, 166)
SECTIONS = [
    (186, 380, 32, 159, "ORGAN"),
    (381, 451, 32, 159, "PIANO"),
    (452, 581, 32, 60, "MORPH ASSIGN"),
    (452, 581, 109, 133, "PROGRAM"),
    (584, 818, 32, 159, "SYNTH"),
    (820, 845, 32, 159, "EXTERN"),
    (846, 875, 32, 159, "EFFECT 1"),
    (876, 906, 32, 159, "EFFECT 2"),
    (907, 951, 32, 159, "DELAY"),
    (953, 1009, 32, 159, "AMP SIM / EQ"),
    (1010, 1042, 32, 81, "COMPRESSOR"),
    (1010, 1042, 83, 159, "REVERB"),
]
DRAWS = [
    (229 + i * 17.6, v, c)
    for i, (v, c) in enumerate(zip([131, 127, 98, 123, 112, 123, 95, 126, 116], "bbwkwkwkw"))
]
KNOBS = [
    (169, 50, "MASTER LEVEL"),
    (169, 87, "RATE"),
    (203, 51, "LEVEL"),
    (400, 51, "LEVEL"),
    (564, 76, "PROGRAM"),
    (603, 51, "LEVEL"),
    (604, 128, "TYPE"),
    (641, 82, "RATE"),
    (641, 105, "AMOUNT"),
    (641, 130, "RATE"),
    (695, 53, "WAVE"),
    (761, 53, "ATTACK"),
    (775, 91, "DECAY"),
    (802, 78, "FREQ"),
    (802, 106, "RES"),
    (802, 132, "ENV"),
    (670, 116, "OSC 1"),
    (695, 116, "OSC 2"),
    (719, 116, "MIX"),
    (719, 143, "PITCH"),
    (858, 53, "RATE"),
    (858, 82, "AMOUNT"),
    (889, 53, "RATE"),
    (889, 82, "AMOUNT"),
    (939, 53, "TEMPO"),
    (939, 88, "FEEDBACK"),
    (929, 116, "DRY / WET"),
    (969, 54, "DRIVE"),
    (996, 54, "TREBLE"),
    (996, 82, "MID"),
    (995, 116, "BASS"),
    (1025, 55, "AMOUNT"),
    (1025, 96, "DRY / WET"),
]
BUTTONS = []


def buttons(xs, ys, labels):
    for i, (a, b) in enumerate((a, b) for b in ys for a in xs):
        BUTTONS.append((a, b, labels[i % len(labels)]))


buttons([169], [111, 130, 147], ["ROTARY", "SLOW", "STOP"])
buttons([203], [82, 98, 129, 147], ["OCTAVE", "KB ZONE", "SHIFT", "ON"])
buttons(
    [242, 274, 325, 366], [53, 67], ["MODEL", "VIBRATO", "PERC", "FAST", "ON", "CHORUS", "SOFT", "THIRD"]
)
buttons([401], [81, 97, 128, 147], ["OCTAVE", "SPLIT", "PEDAL", "ON"])
buttons([436], [55, 85, 111, 147], ["TYPE", "PIANO", "KB TOUCH", "TIMBRE"])
buttons([465], [73, 93, 123], ["STORE", "ORGAN", "SHIFT"])
buttons([482, 501, 520, 539, 558], [123], ["1", "2", "3", "4", "5"])
buttons([498, 518, 568], [149], ["A", "B", "MONITOR"])
buttons([519, 541, 566], [50], ["WHEEL", "PEDAL", "AT"])
buttons([603], [82, 97, 148], ["OCTAVE", "KB ZONE", "ON"])
buttons([642, 674, 718, 799], [55], ["USER", "OSC", "WAVE", "TYPE"])
buttons([748, 775], [96, 145], ["ATTACK", "AMP", "DECAY", "FILTER"])
buttons([830], [54, 75, 97, 126, 147], ["BANK", "MIDI", "SEND", "LEVEL", "ON"])
buttons([858, 889], [107, 123, 147], ["TYPE", "SOURCE", "SYNC", "CTRL", "ON", "ON"])
buttons([918, 940], [55, 94, 147], ["PING", "SYNC", "TAP", "FILTER", "ON", "TEMPO"])
buttons([968, 983], [85, 148], ["CAB", "EQ", "ON", "MODEL"])
buttons([1024], [72, 127, 148], ["FAST", "TYPE", "ON"])


def bake(dest):
    from functools import lru_cache
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    dest.mkdir(exist_ok=True, parents=True)
    rng = np.random.default_rng(73)
    s = 6
    width, height = 1040 * s, 143 * s
    noise = rng.normal(0, 2.9, (height, width)).astype("f4")
    c = noise[:, :, None] + np.array([184, 13, 39], "f4")
    panel = Image.fromarray(np.uint8(np.clip(c, 0, 255)))
    d = ImageDraw.Draw(panel)

    @lru_cache(maxsize=90)
    def font(sz, b):
        return ImageFont.truetype("arialbd.ttf" if b else "arial.ttf", int(sz * s))

    def point(u, v):
        return round((u - 22) * s), round((v - 23) * s)

    def text(u, v, name, sz=1.8, b=True, col="#fffcf4"):
        d.text(point(u, v), name, font=font(sz, b), anchor="mm", fill=col)

    def line(u, v, a, b, w=0.35, c="#f3f4ef"):
        d.line([point(u, v), point(a, b)], fill=c, width=max(1, round(w * s)))

    def panelbox(left, r, t, b, c, rad=2):
        d.rounded_rectangle(
            [point(left, t), point(r, b)], radius=rad * s, fill=c, outline="#211e25", width=2
        )

    for left, r, t, b, name in SECTIONS:
        color = "#384655" if left in (186, 381, 584) else "#444854" if left >= 846 else "#3c3f4b"
        panelbox(left + 1, r, t, b, color, 4)
        text((left + r) / 2, t + 3, name, 2.9 if r - left > 50 else 2)
        line(left + 5, t + 5, r - 5, t + 5, 0.26, "#82929f")
    for u in (203, 400, 603):
        panelbox(u - 16, u + 16, 33, 89, "#a0a7b1", 6)
        panelbox(u - 14, u + 14, 62, 87, "#b5bbc1")
        text(u, 71, "LEVEL", 2.3, True, "#35343a")
    panelbox(820, 843, 37, 157, "#930f24")
    text(88, 143, "nord stage 3", 19.3, False)
    text(88, 157, "C    O    M    P    A    C    T", 5.3)
    text(95, 28, "PITCH STICK               MOD WHEEL", 2.3)
    for i, (u, v, name) in enumerate(KNOBS):
        r = 10 if u in (203, 400, 603) and v == 51 else 7
        text(u, v - r - 2.4, name, 2)
        for j in range(13):
            a = pi * (0.72 + j * 1.56 / 12)
            z = r + 1.3
            line(u + z * cos(a), v + z * sin(a), u + (z + 1) * cos(a), v + (z + 1) * sin(a), 0.42)
    for u, v, label in BUTTONS:
        text(u, v - 5.4, label)
    for i, (u, v, hue) in enumerate(DRAWS):
        panelbox(u - 5.8, u + 5.8, 82, 151, "#171921", 1)
        for j in range(9):
            text(u, 86 + j * 7.1, str(8 - j), 3.9)
        text(u, 154, ["16’", "5⅓’", "8’", "4’", "2⅔’", "2’", "1⅗’", "1⅓’", "1’"][i], 2.6)
    for u, v, labels in [
        (297, 45, ["B3", "VOX", "FARF"]),
        (434, 123, ["SOFT", "BRIGHT", "DYNO"]),
        (989, 126, ["LOW", "MID", "HIGH"]),
        (751, 65, ["AMP", "LFO", "MOD"]),
        (1032, 112, ["ROOM", "STAGE", "HALL"]),
        (436, 62, ["GRAND", "UPRIGHT", "E.PIANO"]),
        (868, 90, ["PAN", "WAH", "AUTO"]),
    ]:
        for i, name in enumerate(labels):
            text(u, v + 4.1 * i, name, 1.95)
            d.ellipse(
                [point(u - 8, v + i * 4.1 - 0.84), point(u - 6.32, v + i * 4.1 + 0.84)],
                "#db3540" if i == 1 else "#14151a",
            )
    for u, name in (
        (207, "HEADPHONES"),
        (245, "CH 1"),
        (294, "CH 2"),
        (325, "CH 3"),
        (359, "CH 4"),
        (416, "MONITOR"),
        (493, "ROTOR"),
        (553, "SUSTAIN"),
        (625, "PEDAL"),
        (768, "MIDI"),
        (940, "USB"),
    ):
        text(u, 29, name, 1.74)
    for u in range(196, 1038, 82):
        line(u, 159, u + 49, 159, 0.27, "#90959c")
    panel.save(dest / "nord-panel.jpg", quality=96, subsampling=0)
    for name, lines in (
        ("main", ["A:01       135.0", "Glass Motion", "Nord Stage 3   A", "Split  /   Layer"]),
        ("wave", ["1:01 Air Pad", "Wave   Analog", "Osc     Detune", "Shape    2.0"]),
    ):
        img = Image.new("RGB", (750, 342), "#0c1823")
        d = ImageDraw.Draw(img)
        for i, txt in enumerate(lines):
            d.text(
                (30, 8 + 78 * i),
                txt,
                font=ImageFont.truetype("consola.ttf", 64 if i == 1 else 54),
                fill="#e1f5ff",
            )
        d.line([(0, 78), (749, 78)], fill="#aadced", width=5)
        img.save(dest / ("nord-" + name + ".jpg"), quality=96, subsampling=0)


def build():
    import bpy

    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parents[1] / "native/score-film")]
    import shapes
    from geometry import Surface, box, cyl, lathe, batches
    from keyboard_build import export_keyboard

    bpy.ops.wm.read_factory_settings(use_empty=True)
    shapes.RECT.update(
        {"nord-panel": PANEL, "nord-main": zone(480, 538, 68, 99), "nord-wave": zone(666, 723, 65, 97)}
    )
    red = Surface("Nord lacquer", (190, 16, 42), 0.32, 0.14)
    panel = Surface("Nord panel", "nord-panel", 0.42, 0.13)
    rubber = Surface("Grip", (26, 25, 31), 0.53)
    base = Surface("Bed", (15, 16, 19), 0.72)
    cap = Surface("Selector", (47, 48, 54), 0.34, 0.12)
    cream = Surface("Drawbar ivory", (238, 230, 217), 0.3)
    brown = Surface("Drawbar brown", (72, 47, 36), 0.35)
    stick = Surface("Birch stick", (202, 137, 64), 0.36)
    silver = Surface("Control rim", (151, 150, 153), 0.29, 0.6)
    diode = Surface("Status lamps", (253, 30, 15), 0.21)
    for tex in ("nord-main", "nord-wave"):
        oled = Surface("TouchView" if tex == "nord-main" else "Wave display", tex, 0.27)
        left, r, a, b = shapes.RECT[tex]
        box(base, (left + r) / 2, (a + b) / 2, 0, r - left + 4, b - a + 4, 1.6, 1.57)
        box(oled, (left + r) / 2, (a + b) / 2, 1.6, r - left, b - a, 0.47)
    left, r, a, b = PANEL
    box(panel, (left + r) / 2, (a + b) / 2, -4, r - left, b - a, 4, 1.4, 0.58)
    for i, (u, v, name) in enumerate(KNOBS):
        xx, yy = x(u), y(v)
        large = u in (203, 400, 603) and v == 51
        rad = 9.9 if large else 6.2
        lathe(base, xx, yy, [(0, rad + 1), (1.3, rad + 1), (2.2, rad)], 28)
        lathe(rubber, xx, yy, [(2, rad - 0.36), (10, rad - 0.51), (12.8, rad - 1.36)], 28)
        cyl(cap, xx, yy, 12.7, rad - 1.45, 0.33, 24, 0.24)
        t = (1.24 - 1.48 * ((i * 23 + 57) % 100) / 100) * pi
        box(
            cream,
            xx + rad * 0.54 * cos(t),
            yy + rad * 0.54 * sin(t),
            13,
            rad * 0.62,
            0.94,
            0.4,
            0.35,
            0.22,
            t,
        )
        for j in range(16):
            ang = j * pi / 8
            cyl(cap, xx + (rad - 0.58) * cos(ang), yy + (rad - 0.58) * sin(ang), 2, 0.38, 8, 5, 0.16)
        if large:
            for j in range(15):
                ang = (1.25 - j * 1.5 / 14) * pi
                cyl(
                    diode if j <= 9 else base,
                    xx + 11.36 * cos(ang),
                    yy + 11.36 * sin(ang),
                    0,
                    0.72,
                    0.82,
                    10,
                    0.25,
                )
    for i, (u, v, name) in enumerate(BUTTONS):
        xx, yy = x(u), y(v)
        box(base, xx, yy, 0, 15.7, 8.8, 1.26, 1.4)
        box(cream if i in (6, 15, 17) else cap, xx, yy, 1.2, 14.6, 7.55, 3.97, 1.49, 1.14)
        for a in (-1, 1):
            box(rubber, xx, yy + a * 1.4, 5.17, 10, 0.41, 0.24, 0.19)
        if i % 3 == 0:
            cyl(diode, xx - 5.6, yy, 5.25, 0.87, 0.24, 10, 0.1)
    for i, (u, v, hue) in enumerate(DRAWS):
        xx, yy = x(u), y(v)
        box(base, xx, yy, 0, 4.8, 12, 6, 1)
        mat = {"w": cream, "k": rubber, "b": brown}[hue]
        box(mat, xx, yy, 6, 13.85, 25.6, 10, 1.5, 1.43)
        box(mat, xx, yy - 10.3, 13, 13.8, 5.39, 6, 1.3, 1.08)
        for j in range(3):
            box(mat, xx, yy + 4 + j * 2.1, 16, 11, 0.88, 0.46, 0.32)
    # Birch pitch stick, narrow metal modulation wheel and rear ventilation slots.
    box(base, x(80), y(43), 0, 30, 14, 1.63, 1.5, angle=0.22)
    box(stick, x(80), y(43), 1.6, 22, 11, 13, 3.8, 2.5, 0.22)
    box(base, x(113), y(78), 0, 9.3, 55, 1.28, 1.1, angle=0.225)
    for i in range(-10, 11):
        t = i * pi / 42
        box(
            silver,
            x(113) - 9.3 * sin(t),
            y(78) + 41 * sin(t),
            -30 + 42 * cos(t),
            5.45,
            4.7,
            4.6,
            1.28,
            0.92,
            0.225,
        )
    for mat in batches:
        mat.verts = [(xx, yy, z + 5 + 0.123 * yy) for xx, yy, z in mat.verts]
    mid = (left + r) / 2
    box(red, mid, 0, -55, r - left, 334, 24, 3.6, 1)
    start = len(red.verts)
    box(red, mid, 80, -36, r - left, 166, 38, 2, 0.74)
    for i in range(start, len(red.verts)):
        xx, yy, z = red.verts[i]
        if z > 0:
            red.verts[i] = (xx, yy, z + 0.123 * yy + 1.3)
    box(red, mid, 159, -22, r - left, 18.7, 47, 7.1, 6.3)
    for j in range(20):
        box(base, x(635 + j * 6.32), 157, 25, 3.31, 11.41, 0.37, 1.49, 0.18)
    for u in (40, 209, 238, 263, 282, 302, 336, 375, 456, 496, 539, 653, 722, 766, 879, 1048):
        cyl(rubber, x(u), 165, 24.78, 2.44, 1.85, 14, 0.45)
    for xx in (left - 8.78, r + 8.78):
        start = len(red.verts)
        box(red, xx, 0, -56, 17.55, 337, 84, 6.8, 5.42, n=9)
        for i in range(start, len(red.verts)):
            xx, yy, z = red.verts[i]
            red.verts[i] = (xx, yy, z if z < 0 else z - 20 + 0.13 * max(0, yy))
    box(base, mid, -84, -32, r - left, 166, 6, 1.8)
    box(base, mid, -163, -39, r - left, 7, 19, 1.7)
    for xx in (left + 4.9, r - 4.9):
        box(red, xx, -83, -32, 9.9, 165, 35, 2.41, 1.22)
        for yy in (143, -144):
            cyl(rubber, xx, yy, -61, 5.3, 6, 16, 0.44)
    box(red, mid, -4, -6, r - left, 7, 10, 1.6, 0.87)
    for mat in batches:
        mat.realize()
    export_keyboard("nord")


if __name__ == "__main__":
    if "bpy" in sys.modules:
        build()
    else:
        bake(Path(sys.argv[1]))
