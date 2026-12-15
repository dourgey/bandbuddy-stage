"""Musical direction from score time, independent of the render loop."""

from unittest import TestCase, main

from concert import Concert, settings


def note(start, length=0.25, **fields):
    return dict(start=start, end=start + length, **fields)


def concert(*tracks, bars=4, **changes):
    measures = [dict(start=i * 2, end=i * 2 + 2, bpm=120, numerator=4, denominator=4) for i in range(bars)]
    song = dict(
        tracks=[
            dict(kind=kind, program=30, capo=0, notes=notes, measures=measures) for kind, notes in tracks
        ]
    )
    return Concert(song, dict(settings(song), **changes))


class DirectionTest(TestCase):
    def test_count_in_and_traded_phrases(self):
        scene = concert(
            ("guitar", [note(2, 2, fret=8)]),
            ("bass", [note(4, 4, fret=3)]),
            ("drums", [note(0, 8, target="Ride")]),
            period=4,
        )
        self.assertEqual([(s.bar, s.track) for s in scene.shots], [(1, 2), (2, 0), (3, 1)])

    def test_bends_take_priority_over_strum_size(self):
        strums = [note(i / 4, fret=3, string=s) for i in range(8) for s in range(1, 7)]
        scene = concert(
            ("guitar", strums),
            ("guitar", [note(0, 2, fret=17, bend=[dict(at=1, semitones=2)])]),
            bars=1,
        )
        self.assertEqual((scene.shots[0].track, scene.shots[0].view), (1, "follow"))

    def test_held_bend_releases_to_accompaniment(self):
        scene = concert(
            ("bass", [note(i / 2, 0.5, fret=3) for i in range(8)]),
            ("guitar", [note(0, 4, fret=15, bend=[dict(at=1, semitones=1)])]),
            ("drums", [note(i / 4, target="Hat") for i in range(16, 32)]),
            period=1,
        )
        self.assertEqual(scene.shots[0].track, 1)
        self.assertEqual(scene.shots[0].end, 4)
        self.assertEqual(scene.shot_at(4).track, 2)

    def test_fill_and_roll_have_appropriate_coverage(self):
        for target, angle in (("Snare", "macro"), ("Low", "neck")):
            with self.subTest(target=target):
                scene = concert(
                    ("guitar", [note(i / 4, fret=5) for i in range(8)]),
                    ("drums", [note(i / 8, 0.125, target=target) for i in range(16)]),
                    bars=1,
                )
                self.assertEqual((scene.shots[0].track, scene.shots[0].view), (1, angle))

    def test_cut_away_when_the_soloist_rests(self):
        scene = concert(
            ("bass", [note(i / 2, 0.5, fret=3) for i in range(16)]),
            ("guitar", [note(i, 1, fret=13, bend=[dict(at=1, semitones=2)]) for i in range(6)]),
            period=4,
        )
        self.assertEqual([(s.bar, s.track) for s in scene.shots], [(1, 1), (4, 0)])

    def test_explicit_angle_does_not_restart_its_orbit(self):
        scene = concert(("guitar", [note(i, 1, fret=3) for i in range(8)]), period=1, view="hero")
        self.assertEqual(len(scene.shots), 1)
        self.assertEqual(scene.shots[0].end, scene.end)

    def test_pinned_view_and_manual_overrides(self):
        scene = concert(
            ("guitar", []),
            ("drums", [note(0, target="Kick")]),
            track=0,
            view="fixed",
            period=1,
            cuts={"3": [1, "neck"], "4": [1, "neck"]},
        )
        self.assertEqual(
            [(s.track, s.view, s.custom) for s in scene.shots],
            [(0, "fixed", False), (1, "neck", True), (1, "neck", True)],
        )
        self.assertEqual([s.bar for s in scene.shots], [1, 3, 4])

    def test_interval_meter_changes_and_recut(self):
        scene = concert(
            ("guitar", [note(i / 4, fret=1 + i % 10) for i in range(64)]), bars=8, period=4, track=0
        )
        self.assertEqual([s.bar for s in scene.shots], [1, 5])
        for bar in scene.bars[2:]:
            bar["numerator"] = 3
        scene.direct_shots()
        self.assertEqual([s.bar for s in scene.shots], [1, 3, 7])
        shots = scene.shots.copy()
        for current, following in zip(shots, shots[1:]):
            self.assertEqual(current.end, following.start)
            self.assertNotEqual(current.view, following.view)
        for shot in reversed(shots):
            self.assertEqual(scene.shot_at(shot.start), shot)
        scene.direct_shots()
        self.assertEqual(scene.shots, shots)


if __name__ == "__main__":
    main()
