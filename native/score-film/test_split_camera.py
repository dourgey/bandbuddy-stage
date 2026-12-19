"""Split-screen planning and safe framing without loading the GL assets."""

from unittest import TestCase, main

import numpy as np

from camera import SPECS, _CYMBALS, _HEADS, _stop
from concert import Concert, settings


def scene(**changes):
    bars = [dict(start=2 * i, end=2 * i + 2, bpm=120) for i in range(10)]
    tracks = []
    for kind in ("guitar", "guitar", "bass", "drums"):
        notes = []
        for t in range(20):
            n = dict(start=t, end=t + 1)
            if kind == "drums":
                n.update(target="Hat" if t % 2 else "Snare")
            else:
                n.update(string=1, fret=0 if t % 2 else 19)
            notes.append(n)
        tracks.append(dict(kind=kind, program=30, capo=0, notes=notes, measures=bars))
    song = dict(tracks=tracks)
    cfg = dict(settings(song), mode="split", motion=125)
    cfg.update(changes)
    return Concert(song, cfg)


def extent(lens, point):
    p = lens.vp @ [*point, 1]
    return np.max(np.abs(p[:2] / p[3])) if p[3] > 0 else np.inf


class SplitCameraTest(TestCase):
    def test_opening_priority_and_staggered_orbits(self):
        d = scene(first=3, track=1)
        director = d.split_director
        self.assertEqual([director.view_at(i, 4) for i in d.visible], ["hero", "hero", "hero", "neck"])
        self.assertEqual(director.view_at(1, 6.2), "follow")
        self.assertEqual(director.view_at(0, 6.2), "hero")
        moves = [s.start for path in director.paths.values() for s in path[1:]]
        self.assertEqual(len(moves), len(set(moves)))
        for track in (0, 1, 2):
            self.assertIn("follow", [s.view for s in director.paths[track]])

    def test_continuous_cues_and_repeatable_seek(self):
        d = scene(cuts={"4": [1, "fixed"], "6": [1, "macro"], "8": [0, "neck"]})
        director = d.split_director
        self.assertEqual(director.view_at(1, 6), "fixed")
        self.assertEqual(director.view_at(1, 10), "macro")
        for i in d.visible:
            def at(t):
                return director.camera(i, t, 3.08).vp

            expected = at(11.3)
            for start, duration in zip(director._starts[i][1:], director._durations[i][1:]):
                for t in (start, start + duration):
                    np.testing.assert_allclose(at(t - 1e-7), at(t + 1e-7), atol=0.001)
            np.testing.assert_array_equal(expected, at(11.3))

    def test_explicit_views_and_manual_override_are_local(self):
        cuts = {"3": [1, "neck"], "5": [2, "macro"], "7": [3, "body"]}
        d = scene(view="fixed", visible=[0, 2, 3], cuts=cuts)
        director = d.split_director
        self.assertEqual(tuple(director.paths), (0, 2, 3))
        self.assertEqual(director.view_at(2, 8), "macro")
        self.assertEqual(director.view_at(3, 12), "body")
        np.testing.assert_array_equal(director.camera(2, 0, 4).vp, director.camera(2, 14, 4).vp)
        for t in (1, 5, 8, 11, 13, 19):
            np.testing.assert_array_equal(director.camera(0, 0, 4).vp, director.camera(0, t, 4).vp)

    def test_fretted_notes_survive_pushes_and_sudden_open_strings(self):
        d = scene(cuts={"4": [0, "macro"], "6": [2, "neck"]})
        for aspect in (0.25, 0.7, 1, 1.78, 3.15, 5.8):
            for i in (0, 2):
                length = SPECS[d.cfg["models"][i]][0]
                for t in np.arange(0, d.duration, 0.2):
                    lens = d.split_director.camera(i, t, aspect)
                    x = _stop(d.parts[i].notes[int(t)]["fret"]) * length
                    for y in (-30, 30):
                        self.assertLess(extent(lens, [x, y, 4]), 0.98)

    def test_shared_score_is_not_reserved_twice(self):
        d = scene(view="follow")
        director = d.split_director
        model = d.cfg["models"][0]
        vp = director.camera(0, 3, 3.2).vp
        d.cfg["tab"] = True
        np.testing.assert_array_equal(vp, director.camera(0, 3, 3.2).vp)
        d.cfg["models"][0] = "jem" if model == "lp" else "lp"
        self.assertFalse(np.array_equal(vp, director.camera(0, 3, 3.2).vp))

    def test_all_kit_contacts_visible_in_automatic_angles(self):
        for view in ("neck", "follow", "hero"):
            director = scene(view=view).split_director
            for aspect in (0.5, 0.73, 1.01, 1.56, 3.8):
                for t in (0, 3, 7, 13, 19):
                    lens = director.camera(3, t, aspect)
                    for point in (*_CYMBALS.values(), *_HEADS.values()):
                        self.assertLess(extent(lens, point), 0.98)


if __name__ == "__main__":
    main()
