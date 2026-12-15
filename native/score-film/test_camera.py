"""Framing, movement and deterministic seeking without a GL device."""

from types import SimpleNamespace
from unittest import TestCase, main

import numpy as np

from camera import SPECS, _fingers, _move, _stop, camera
from concert import Part, Shot


def scene(notes, kind="guitar", capo=0):
    part = Part(dict(kind=kind, capo=capo, measures=[dict(start=0, end=24)], notes=notes))
    return SimpleNamespace(cfg=dict(tab=True, motion=125), parts=[part])


class CameraTest(TestCase):
    def assert_in_frame(self, lens, xyz, aspect):
        p = lens.vp @ [*xyz, 1]
        x, y = p[:2] / p[3]
        self.assertGreater(p[3], 0)
        self.assertLess(abs(x), 0.98)
        self.assertLess(y, 0.98)
        # Leave the score caption and staff free.
        self.assertGreater(y, -0.55 if aspect < 1 else -0.40)

    def test_pre_roll_rests_slides_and_seek(self):
        p = scene(
            [
                dict(start=1, end=2, string=1, fret=1),
                dict(start=6, end=8, string=2, fret=12, slideTo=17),
            ],
            capo=2,
        ).parts[0]
        first, _ = _fingers(p, 1, 1)
        self.assertAlmostEqual(first, _stop(3))
        before, _ = _fingers(p, 5.65, 1)
        self.assertGreater(before, _stop(12))
        x, width = _fingers(p, 7, 1)
        self.assertAlmostEqual(x - width / 2, _stop(14))
        self.assertAlmostEqual(x + width / 2, _stop(19))
        self.assertEqual(first, _fingers(p, 1, 1)[0])

    def test_open_to_high_fret_with_notation(self):
        for model in ("lp", "jem", "bass"):
            length, frets, _, _ = SPECS[model]
            notes = [
                dict(start=t, end=t + 0.25, string=1, fret=f)
                for t, f in ((0, 0), (1, 1), (2, frets), (2.25, 0), (2.5, frets), (5, frets), (6, 0))
            ]
            d = scene(notes, "bass" if model == "bass" else "guitar")
            for aspect in (16 / 9, 9 / 16):
                for view in ("follow", "neck", "macro"):
                    shot = Shot(0, 13, 0, view, 1)
                    for note in notes:
                        lens = camera(d, shot, model, note["start"], aspect)
                        x = length * _stop(note["fret"])
                        for y in (-24, 24):
                            self.assert_in_frame(lens, (x, y, 2), aspect)

    def test_drum_accents_and_fills(self):
        for view, points in (
            ("body", {"Ride": (529, 218, 785)}),
            ("body", {"Hat": (-472, 12, 827)}),
            ("macro", {"High": (-152, 476, 853), "Floor": (343, 75, 659)}),
        ):
            d = scene([dict(target=name, start=0, end=0.1) for name in points], "drums")
            shot = Shot(0, 24, 0, view, 3)
            for aspect in (16 / 9, 9 / 16):
                for t in np.linspace(0, 24, 13):
                    lens = camera(d, shot, "tama", t, aspect)
                    for point in points.values():
                        self.assert_in_frame(lens, point, aspect)

    def test_short_inserts_and_easing(self):
        short = Shot(0, 0.9, 0, "hero", 2)
        long = Shot(0, 5, 0, "hero", 2)
        self.assertLess(abs(_move(short, 0, 85)[0]), abs(_move(long, 0, 85)[0]))
        self.assertEqual(_move(long, 1, 0), (0, 0, 0))
        for t, dt in ((0, 0.001), (5, -0.001)):
            np.testing.assert_allclose(_move(long, t, 85), _move(long, t + dt, 85), atol=1e-6)


if __name__ == "__main__":
    main()
