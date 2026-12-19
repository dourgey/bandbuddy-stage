"""Camera and layout checks using physical key positions and a six-part band."""

from itertools import combinations, product
from unittest import TestCase

import numpy as np

from camera import _fingers, camera
from concert import Concert, Shot, settings
from ensemble_layout import panels
from ensemble_stage import stage_bounds, stage_camera
from synth_keys import contact, key_pitch, key_x


BOUNDS = {
    "synth": ((-188, 860), (-172, 192), (-63, 51)),
    "nord": ((-174, 895), (-168, 168), (-61, 55)),
}


def band(mode="single", **changes):
    bars = [dict(start=t, end=t + 2, bpm=120) for t in range(0, 20, 2)]
    tracks = []
    for kind in ("guitar", "guitar", "guitar", "synth", "bass", "drums"):
        notes = []
        if kind == "synth":
            for t, pitch in ((0, 28), (1.5, 108), (2, 37), (6, 24), (6, 100), (6, 61), (8, 90), (9, 40)):
                notes.append(dict(start=t, end=t + 0.4, midi=pitch))
            for i in range(40):
                t = 10 + 0.25 * i
                notes.append(dict(start=t, end=t + 0.25, midi=(61, 73, 69, 62)[i % 4]))
        tracks.append(dict(kind=kind, notes=notes, measures=bars, program=81, capo=0))
    song = dict(tracks=tracks)
    cfg = dict(settings(song), mode=mode, motion=125, tab=True, reader=-1, track=3)
    cfg.update(changes)
    return Concert(song, cfg)


class SynthCameraTest(TestCase):
    def test_full_case_stays_inside_hero_frame(self):
        d = band()
        for model, aspect in product(BOUNDS, (9 / 16, 16 / 9, 3.65)):
            corners = np.array([(*point, 1) for point in product(*BOUNDS[model])]).T
            for view in ("hero", "fixed"):
                shot = Shot(0, 20, 3, view, 1)
                for t in np.linspace(0, 20, 25):
                    cam = camera(d, shot, model, t, aspect)
                    clip = cam.vp @ corners
                    x, y = clip[:2] / clip[3]
                    self.assertLess(np.abs(x).max(), 0.96)
                    self.assertLess(y.max(), 0.98)
                    self.assertGreater(y.min(), -0.55 if aspect < 1 else -0.4)

    def test_key_contacts_above_score_and_static_option(self):
        d = band()
        for model, aspect in product(BOUNDS, (16 / 9, 9 / 16)):
            for view in ("follow", "macro", "body", "neck", "hero", "fixed"):
                shot = Shot(0, 20, 3, view, 1)
                for note in d.parts[3].notes:
                    point = contact(key_pitch(note["midi"], model), 0.064, model)
                    cam = camera(d, shot, model, note["start"], aspect)
                    x, y, z, w = cam.vp @ [*point, 1]
                    self.assertTrue(-w < z < w)
                    self.assertLess(abs(x / w), 0.98)
                    self.assertGreater(y / w, -0.55 if aspect < 1 else -0.40)
                    self.assertLess(y / w, 0.98)
            fixed = Shot(0, 20, 3, "fixed", 1)
            first = camera(d, fixed, model, 0, aspect)
            np.testing.assert_array_equal(first.vp, camera(d, fixed, model, 8.0, aspect).vp)

    def test_register_updates_on_live_model_change(self):
        d = band("split", view="macro")
        part = d.parts[3]
        self.assertEqual(d.cfg["models"][3], "nord")
        self.assertEqual(key_x(28, "nord"), -131.75)
        self.assertEqual(key_x(100, "nord"), 855.25)
        original = d.split_director.camera(3, 0, 2.15)
        d.cfg["models"][3] = "synth"
        kronos = d.split_director.camera(3, 0, 2.15)
        self.assertGreater(kronos.eye[0] - original.eye[0], 140)
        d.cfg["models"][3] = "nord"
        np.testing.assert_array_equal(original.vp, d.split_director.camera(3, 0, 2.15).vp)
        for model in BOUNDS:
            center, reach = _fingers(part, 0, 1, model)
            self.assertAlmostEqual(center - reach / 2, key_x(28, model), delta=0.1)

    def test_split_track_follows_register_across_camera_changes(self):
        d = band("split", cuts={"3": [3, "macro"], "5": [3, "neck"], "7": [3, "follow"]})
        director = d.split_director
        for model, aspect in product(BOUNDS, (0.73, 1.78, 3.2, 5.4)):
            d.cfg["models"][3] = model

            def at(t):
                return director.camera(3, t, aspect).vp

            expected = at(4.35)
            for note in d.parts[3].notes:
                point = contact(key_pitch(note["midi"], model), 0.064, model)
                p = at(note["start"]) @ [*point, 1]
                self.assertLess(np.max(np.abs(p[:2] / p[3])), 0.98)
            for start, duration in zip(director._starts[3][1:], director._durations[3][1:]):
                for t in (start, start + duration):
                    np.testing.assert_allclose(at(t - 1e-7), at(t + 1e-7), atol=0.001)
            np.testing.assert_array_equal(expected, at(4.35))

    def test_keyboard_panel_separate_from_kit(self):
        for shape, size in (("wide", (1920, 1080)), ("tall", (1080, 1920))):
            for visible in ([3], [3, 5], [0, 1, 3, 4], list(range(6))):
                d = band("split", shape=shape, visible=visible)
                tiles = panels(d, size)
                self.assertEqual(set(tiles), set(visible))
                for (x, y, w, h), (a, b, c, r) in combinations(tiles.values(), 2):
                    self.assertTrue(x + w <= a or a + c <= x or y + h <= b or b + r <= y)
                if shape == "wide" and len(visible) == 6:
                    self.assertEqual(tiles[3][0], tiles[5][0])
                    self.assertGreater(tiles[3][1], tiles[5][1])
                    self.assertEqual(tiles[3][1], tiles[4][1])
                    self.assertGreater(tiles[3][2], tiles[3][3])

    def test_stage_orientation_and_separation_at_full_travel(self):
        for visible in ([3], [3, 5], [0, 1, 3, 4], list(range(6))):
            d = band("stage", visible=visible)
            for model, aspect in product(BOUNDS, (9 / 16, 0.72, 16 / 9, 2.34, 3.15)):
                d.cfg["models"][3] = model
                for t in (0, 1, 4, 8, 12, 14, 19):
                    cam, worlds = stage_camera(d, t, aspect)
                    self.assertEqual(set(worlds), set(visible))
                    boxes = stage_bounds(cam, worlds, d.cfg["models"])
                    for left, top, right, bottom in boxes.values():
                        self.assertTrue(0.019 < left < right < 0.981)
                        self.assertTrue(0.019 < top < bottom < 0.981)
                    for (x, y, u, v), (left, a, r, b) in combinations(boxes.values(), 2):
                        self.assertTrue(u < left or r < x or v < a or b < y)
                    # Left-to-right keys, with the player edge closer to the audience.
                    x, y, u, v = boxes[3]
                    self.assertGreater((u - x) * aspect, 1.85 * (v - y))
                    self.assertGreater(worlds[3][0, 0], 0)
                    self.assertLess(worlds[3][2, 1], 0)
