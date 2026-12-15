"""Small notation tests independent of any user score or GPU."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main

from PIL import Image

from drum_staff import draw_staff, _beats, _groups


def bar(events, start=0):
    return dict(
        start=start,
        end=start + 4,
        numerator=4,
        denominator=4,
        drumBeats=[
            dict(start=start + t, offset=t, voice=0, duration=length, keys=keys)
            for t, length, keys in events
        ],
    )


def render(*bars):
    part = SimpleNamespace(
        bars=bars,
        notes=[dict(midi=36, step=7, symbol="●"), dict(midi=42, step=-1, symbol="×")],
    )
    image = Image.new("RGBA", (960, 165))
    face = Path("C:/Windows/Fonts/msyhbd.ttc")
    cursor = draw_staff(image, part, 0, len(bars), str(face) if face.exists() else "DejaVuSans.ttf")
    return image.getchannel("A"), cursor


class DrumStaffTests(TestCase):
    def test_beams_do_not_bridge_rests_or_pulses(self):
        b = bar(
            [(0, 8, [42]), (0.5, 16, [42]), (0.75, 16, [42]), (1, 8, [42]), (1.5, 8, [0]), (2, 4, [36])]
        )
        events = _beats(b)
        self.assertEqual(events[4]["keys"], [])
        self.assertEqual([len(section) for section in _groups(events, 1)], [3, 1, 1, 1])
        self.assertEqual(b["drumBeats"][4]["keys"], [0])

    def test_engraved_positions_and_swing(self):
        b = bar([(0, 8, [42]), (0.5, 8, [36]), (1, 4, [36]), (2, 2, [])])
        plain, f = render(b, b)
        swung = deepcopy(b)
        swung["drumBeats"][1]["start"] = 2 / 3
        img, g = render(swung, b)
        self.assertEqual(img.tobytes(), plain.tobytes())
        self.assertAlmostEqual(g(2 / 3), f(0.5))
        self.assertLess(g(0.5), f(0.5))
        # The lower voice head at a swung attack follows the alternate clock.
        x, y = round(g(2 / 3) * img.width), round(0.762 * img.height)
        self.assertGreater(img.getpixel((x, y)), 220)
        self.assertAlmostEqual(g(b["end"]), 0.5)

    def test_empty_measure_and_dense_run(self):
        rest, _ = render(bar([]))
        x = round(0.83 * rest.width)
        occupied = [y for y in range(rest.height) if rest.getpixel((x, y)) > 0]
        self.assertEqual(1 + sum(v - u > 1 for u, v in zip(occupied, occupied[1:])), 5)
        b = bar([(j / 8, 32, [36]) for j in range(32)])
        img, g = render(b, b)
        self.assertLess(img.getbbox()[3], img.height)
        self.assertGreater(img.getbbox()[1], img.height * 0.22)
        onsets = [g(beat["start"]) for beat in b["drumBeats"]]
        self.assertTrue(all(x < y for x, y in zip(onsets, onsets[1:])))


if __name__ == "__main__":
    main()
