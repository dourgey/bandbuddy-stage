"""Build a 61-key polyphonic synthesizer with independent hinge nodes in Blender."""

from math import pi, cos, sin
from pathlib import Path
import sys

import bpy

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[1] / "native/score-film")]
from keyboard_build import export_keyboard  # noqa: E402
from synth_panel import BUTTONS, KNOBS, PANEL, SLIDERS, SCREEN, X, Y, STEP  # noqa: E402
import shapes as s  # noqa: E402
from geometry import Surface, batches, box, cyl, lathe  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
s.RECT.update({"se-panel": PANEL, "se-screen": SCREEN, "se-grille": (X(201), X(989), Y(88), 192)})
panel = Surface("SE panel", "se-panel", 0.37, 0.21)
display = Surface("TouchView", "se-screen", 0.32, 0.04)
mesh = Surface("Perforated vent", "se-grille", 0.31, 0.63)
wood = Surface("Charcoal end cap", (50, 45, 44), 0.33)
shell = Surface("Graphite chassis", (31, 32, 37), 0.33, 0.32)
tray = Surface("Key well", (11, 11, 15), 0.57)
rubber = Surface("Knurled rubber", (27, 28, 32), 0.55)
alloy = Surface("Turned aluminum", (171, 175, 180), 0.27, 0.86)
satin = Surface("Satin titanium", (79, 82, 92), 0.31, 0.52)
cap = Surface("Pot caps", (46, 47, 52), 0.28, 0.26)
ivory = Surface("Ivory paint", (231, 225, 214), 0.42)
lamp = Surface("Status lamps", (254, 74, 30), 0.2)
led = Surface("White diodes", (248, 251, 254), 0.18)
red = Surface("Burgundy fascia", (151, 27, 30), 0.33, 0.18)
felt = Surface("Damper felt", (112, 26, 29), 0.9)


def rect(mat, bounds, z, h, r=1, b=0.47):
    left, u, a, c = bounds
    box(mat, (left + u) / 2, (a + c) / 2, z, u - left, c - a, h, r, b)


def zone(left, r, top, bottom):
    return X(left), X(r), Y(bottom), Y(top)


rect(panel, PANEL, -4, 4, 1.2, 0.61)
rect(red, zone(518, 676, 88, 213), -0.01, 0.55)
rect(tray, zone(528, 666, 98, 204), 0.55, 0.6)
rect(shell, zone(530, 664, 99, 202), 1.15, 1.4)
rect(display, SCREEN, 2.56, 0.41)
# TouchView bezel with an angled outer edge.
for x in (528, 665):
    box(red, X(x), Y(151), 0.45, 2, 135, 1.1, 0.75, 0.42)
for v in (98, 203):
    box(red, X(596.5), Y(v), 0.55, 176, 1.7, 0.94, 0.67, 0.47)
for i, (u, v, name, r) in enumerate(KNOBS):
    x, y = X(u), Y(v)
    a = pi * (1.25 - 1.5 * ((i * 37 + 63) % 100) / 100)
    lathe(tray, x, y, [(0, r + 0.6), (1, r + 0.6), (1.7, r - 0.2)], 24)
    lathe(rubber, x, y, [(1.1, r - 0.15), (11, r - 0.45), (12.7, r - 1)], 32)
    for j in range(20):
        t = j * pi / 10
        cyl(cap, x + (r - 0.42) * cos(t), y + (r - 0.42) * sin(t), 2, 0.28, 9.6, 5, 0.1)
    cyl(cap, x, y, 12.6, r - 1, 0.57, 28, 0.33)
    box(ivory, x + 0.59 * r * cos(a), y + 0.59 * r * sin(a), 13.12, r * 0.56, 0.73, 0.25, 0.23, 0.13, a, 3)
for i, u in enumerate(SLIDERS):
    x = X(u)
    y = Y(186 if i != 8 else 184)
    box(tray, x, Y(185), 0, 2.9, 40, 0.44, 0.93)
    box(alloy, x, y, 0.44, 1.85, 4, 5, 0.48)
    box(rubber, x, y, 5.44, 15, 7.84, 4.92, 1.25, 0.9)
    box(satin, x, y, 10.32, 14.3, 5.6, 0.75, 0.9)
    box(ivory, x, y, 11, 13.9, 0.66, 0.26, 0.22)
    for offset in (-2.03, 2.03):
        box(cap, x, y + offset, 11, 13, 0.65, 0.36, 0.3)
for u, v, w, title in BUTTONS:
    x, y = X(u), Y(v)
    box(tray, x, y, 0.04, w * STEP + 1, 6.35, 1.3, 0.95)
    box(cap, x, y, 1.27, w * STEP, 5.14, 2.4, 0.87, 0.58)
    box(satin, x, y + 0.94, 3.68, w * STEP - 0.75, 1.3, 0.12, 0.3)
    if v == 132 and u == 701 or u == 314 and v == 133 or u == 835 and v == 191 or u == 810 and v == 132:
        box(led, x, y + 0.95, 3.81, w * STEP - 0.9, 1.25, 0.09, 0.17)
    if v >= 156 and 730 < u < 780:
        # Light inlaid legends on the number pad.
        segments = {
            "0": "abcdef",
            "1": "bc",
            "2": "abged",
            "3": "abgcd",
            "4": "fgbc",
            "5": "afgcd",
            "6": "afgecd",
            "7": "abc",
            "8": "abcdefg",
            "9": "abfgcd",
            "−": "g",
            ".": "c",
        }
        for seg, dx, dy in (
            ("a", 0, 1.35),
            ("b", 0.82, 0.68),
            ("c", 0.82, -0.68),
            ("d", 0, -1.35),
            ("e", -0.82, -0.68),
            ("f", -0.82, 0.68),
            ("g", 0, 0),
        ):
            if seg in segments.get(title, ""):
                box(
                    ivory,
                    x + dx,
                    y + dy,
                    3.85,
                    0.26 if dx else 1.65,
                    1.3 if dx else 0.26,
                    0.12,
                    0.08,
                    0.04,
                    0,
                    2,
                )
for u, v in ((856, 168), (810, 140), (503, 128), (291, 151), (827, 184)):
    cyl(lamp, X(u), Y(v), 0, 1.05, 1.03, 12, 0.4)
# Rotary data encoder and vector joystick on the left of the controls.
x, y = X(701), Y(166)
lathe(tray, x, y, [(0, 18.5), (2, 18.5), (3, 17.8)], 52)
lathe(rubber, x, y, [(3, 17.75), (8, 17.7), (9, 16.7)], 64)
cyl(cap, x, y, 9, 15.8, 0.65, 48, 0.44)
for i in range(64):
    a = i * 2 * pi / 64
    cyl(satin, x + 16 * cos(a), y + 16 * sin(a), 9, 0.26, 0.74, 6)
cyl(tray, x - 7, y - 6, 9.65, 4.72, 0.26, 24, 0.14)
cyl(rubber, x - 7, y - 6, 9.9, 3.88, 0.3, 24, 0.18)
x, y = X(257), Y(181)
lathe(shell, x, y, [(0, 14.2), (0.8, 14.2), (1.5, 12.5), (1, 9.3)], 48)
lathe(tray, x, y, [(1, 9.1), (4, 8), (6.8, 5.4)], 32)
cyl(alloy, x, y, 5, 2.4, 8, 20, 0.55)
cyl(ivory, x, y, 12.9, 2.2, 1, 20, 0.25)
for mat in batches:
    mat.verts = [(x, y, z + y * 0.135 + 5.4) for x, y, z in mat.verts]

# Full-width extruded grille, dark end cheeks, and folded sheet-metal lip.
left, r = PANEL[:2]
mid = (left + r) / 2
box(mesh, mid, 176, 4, r - left, 32, 22, 3, 2.5)
mesh.verts = [(x, y, z + 2.4 - 0.018 * (y - 169) ** 2 if z > 12 else z) for x, y, z in mesh.verts]
box(shell, mid, 10, -58, r - left, 362, 30, 3.12, 1.36)
start = len(shell.verts)
box(shell, mid, 92, -32, r - left, 200, 33, 2.5, 0.87)
for i in range(start, len(shell.verts)):
    x, y, z = shell.verts[i]
    if z > -10:
        shell.verts[i] = (x, y, z + y * 0.135 + 2.8)
box(tray, 397, -84, -29, 854, 158, 5, 1.8)
box(shell, mid, -166, -36, r - left, 11, 12, 1.65, 0.97)
box(satin, mid, -170, -24, r - left, 1.1, 0.8, 0.34, 0.17)
box(felt, 397, -7.2, -8, 848, 3.4, 11, 0.75)
box(red, 397, -3, -5, 848, 6, 10, 0.74)
box(shell, 832, -84, -31, 22, 167, 32, 1.8)
box(shell, -98.9, -84, -31, 142.55, 167, 32, 1.8)
# Pitch joystick, ribbon controller and two assignable switches.
x, y = X(258), Y(265)
lathe(shell, x, y, [(1, 26), (3.5, 26.5), (7, 24.8), (7, 22)], 52)
lathe(satin, x, y, [(5, 22), (8, 21), (7, 19)], 44)
lathe(tray, x, y, [(1, 18.8), (4, 18.5), (10, 13), (13, 8.5)], 40)
lathe(cap, x, y, [(10, 6), (22, 6.4), (27, 10), (30, 9.35), (32, 6.23)], 40)
box(rubber, x, y, 28, 19.3, 15, 5, 5.2, 1.7)
for i in range(4):
    box(shell, x, y + i * 2.4 - 3.5, 33, 12, 0.98, 0.52, 0.33)
for u in (232, 249):
    box(tray, X(u), Y(233), 1, 21, 7.5, 1.25, 1)
    box(cap, X(u), Y(233), 2, 19.6, 5.5, 2.85, 0.98)
    box(led, X(u), Y(233), 4.86, 12, 1.11, 0.2, 0.35)
box(satin, x, Y(309), 1, 105, 22, 0.52, 1.04)
box(tray, x, Y(309), 1.52, 103, 20, 0.69, 0.8)
for i in (-1, 1):
    box(shell, x + i * 50, Y(309), 2.21, 1, 20, 0.31, 0.18)
for x in (left + 27, r - 27):
    for y in (-145, 159):
        cyl(rubber, x, y, -63, 8, 6, 20, 0.75)
for x in (left - 8.55, r + 8.55):
    box(wood, x, 10, -58, 17, 364, 91, 5.7, 3.2, n=8)
wood.verts = [(x, y, z if z < 0 else z - 28.5 + 0.143 * max(0, y)) for x, y, z in wood.verts]
for mat in batches:
    mat.realize()

export_keyboard("synth")
