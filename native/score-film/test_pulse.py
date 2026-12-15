"""Repeated-string accent checks. No OpenGL context required."""

import unittest

from concert import Part
from instruments import _rebound


def pick(start, string=2, fret=12, length=0.25, **extra):
    return dict(start=start, end=start + length, string=string, fret=fret, voice=0, **extra)


class PulseTests(unittest.TestCase):
    def test_consecutive_picks(self):
        notes = [pick(0), pick(0.25), pick(0.5, fret=14)]
        self.assertEqual(_rebound(0.025, notes[0], notes), 0)
        for n in notes[1:]:
            for fps in (24, 25, 30, 50, 60):
                frames = [_rebound(n["start"] + i / fps, n, notes) for i in range(1 + fps // 4)]
                self.assertGreater(max(frames), 0.4)
                self.assertLess(min(frames), -0.12)
            self.assertEqual(_rebound(n["start"] + 0.24, n, notes), 0)

    def test_distinguish_attacks(self):
        for notes in (
            [pick(0), pick(0.25, string=3)],
            [pick(0), pick(0.25, string=3), pick(0.5)],
            [pick(0), pick(0.75)],
            [pick(0, slideTo=15), pick(0.25, fret=15)],
            [pick(0, hammerTo=10), pick(0.25, fret=10)],
            [pick(0, length=1.0, tied=True, vibrato=True)],
        ):
            n = notes[-1]
            self.assertEqual(_rebound(n["start"] + 0.025, n, notes), 0)

    def test_chord_order_and_random_seek(self):
        attacks = [pick(i * 0.1, string=s, length=0.1) for i in range(40) for s in (2, 4)]
        part = Part(dict(kind="guitar", measures=[], notes=attacks, capo=0))
        for i in (37, 9, 17, 5, 37):
            t = i * 0.1 + 0.022
            for n in attacks[2 * i : 2 * i + 2]:
                value = _rebound(t, n, part.around(t))
                self.assertGreater(value, 0.5)
                self.assertEqual(value, _rebound(t, n, attacks))


if __name__ == "__main__":
    unittest.main()
