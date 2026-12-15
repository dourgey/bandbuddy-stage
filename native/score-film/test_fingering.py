"""Regression checks for local fingering guides in the native renderer."""

from collections import Counter
from unittest import TestCase, main

from concert import Part
from fingering import key_notes


def phrase(*bars, capo=0, tuning=(63, 58, 54, 49, 44, 39)):
    notes = []
    measures = []
    for j, stops in enumerate(bars):
        measures.append(dict(start=j * 2, end=j * 2 + 2, bpm=120, key="C"))
        for i, (string, fret) in enumerate(stops):
            start = j * 2 + 2 * i / len(stops)
            notes.append(
                dict(
                    start=start,
                    end=start + 0.2,
                    string=string,
                    fret=fret,
                    midi=tuning[string - 1] + fret + capo,
                )
            )
    return Part(
        dict(
            kind="bass" if len(tuning) == 4 else "guitar",
            capo=capo,
            tuning=tuning,
            notes=notes,
            measures=measures,
        )
    )


class LocalGuidesTest(TestCase):
    HIGH = [(1, 12), (1, 15), (2, 15), (2, 12), (3, 14), (3, 12), (4, 14), (1, 12)]
    LOW = [(4, 2), (4, 5), (5, 2), (6, 3), (6, 5), (6, 2)]

    def test_detuned_local_notes_and_density(self):
        part = phrase(self.HIGH, self.HIGH, self.HIGH)
        shape = part.fingerings.shape(1, 22)
        self.assertEqual((shape.key, shape.first), ("Ebm", 12))
        self.assertLessEqual(len(shape.marks), 8)
        self.assertEqual({s for s, f, a in shape.marks}, {1, 2, 3, 4})
        self.assertLessEqual(max(Counter(s for s, f, a in shape.marks).values()), 2)
        for s, f, a in shape.marks:
            self.assertTrue(12 <= f <= 15)
            self.assertIn((part.data["tuning"][s - 1] + f) % 12, key_notes("Ebm")[1])

    def test_rests_use_only_immediate_neighbours(self):
        fingerings = phrase([], self.HIGH, [], [], [], self.LOW, []).fingerings
        for i in (0, 2):
            self.assertEqual(fingerings.shape(i, 22).first, 12)
        self.assertEqual(fingerings.shape(3, 22).marks, ())
        for i in (4, 6):
            self.assertEqual(fingerings.shape(i, 22).first, 2)

    def test_current_bar_dominates_surrounding_fast_notes_and_open_strings(self):
        f = phrase(self.LOW * 4, [(1, 12), (1, 15)] + [(6, 0)] * 3, self.LOW * 4).fingerings
        self.assertEqual(f.shape(1, 22).first, 12)
        self.assertEqual({s for s, _, _ in f.shape(1, 22).marks}, {1, 2})

    def test_transition_does_not_layer_two_shapes_or_depend_on_seek_order(self):
        f = phrase(self.HIGH, self.HIGH, self.LOW).fingerings
        before = f.visible(1, 22, 3.93)
        self.assertTrue(before.marks and all(0 < a < 0.5 for s, fr, a in before.marks))
        self.assertTrue(all(a == 0 for s, fr, a in f.visible(2, 22, 4.0).marks))
        self.assertEqual(f.visible(2, 22, 4.2), f.shape(2, 22))
        self.assertEqual(f.visible(0, 22, 1.99), f.shape(0, 22))
        self.assertEqual(f.visible(1, 22, 3.93), before)

    def test_capo_and_bass(self):
        part = phrase([(4, 0), (4, 3), (3, 2), (3, 3)], capo=2, tuning=(43, 38, 33, 28))
        shape = part.fingerings.shape(0, 20)
        self.assertIn((4, 5), [(s, fr) for s, fr, a in shape.marks])
        self.assertTrue(all(2 <= s <= 4 and 2 <= fr <= 20 for s, fr, a in shape.marks))

    def test_hold_across_bars_keeps_the_sounding_position(self):
        part = phrase([(2, 15)], [], [], self.LOW)
        part.notes[0]["end"] = 6
        part = Part(part.data)
        self.assertGreaterEqual(part.fingerings.shape(2, 22).first, 12)
        self.assertEqual(part.fingerings.shape(3, 22).first, 2)

    def test_dead_notes_do_not_define_a_box(self):
        part = phrase([(2, 18)])
        part.notes[0]["dead"] = True
        self.assertEqual(part.fingerings.shape(0, 22).marks, ())


if __name__ == "__main__":
    main()
