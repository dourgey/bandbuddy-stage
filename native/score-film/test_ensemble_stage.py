"""Geometric checks for the shared stage without creating an OpenGL context."""

from itertools import combinations
from types import SimpleNamespace
from unittest import TestCase, main

import numpy as np

from camera import SPECS
from concert import Shot
from ensemble_stage import stage_bounds, stage_camera


def scene(models, visible=None, motion=125, view="hero"):
    tracks = tuple(range(len(models))) if visible is None else visible
    a = Shot(2, 10, tracks[0], view, 1)
    b = Shot(10, 180, tracks[-1], view, 5)
    return SimpleNamespace(
        cfg=dict(models=models, motion=motion),
        visible=tracks,
        start=2,
        duration=178,
        shot_at=lambda t: a if t < 10 else b,
    )


class StageCameraTest(TestCase):
    def test_common_lineup(self):
        models = ["prs", "lp", "bass", "tama"]
        d = scene(models)
        for aspect in (16 / 9, 16 / 9 / 0.76, 9 / 16, 9 / (16 - 9 * 0.39)):
            lens, worlds = stage_camera(d, 8, aspect)
            boxes = stage_bounds(lens, worlds, models)
            self.assertLess(boxes[0][2], boxes[1][0])
            self.assertLess(boxes[1][2], boxes[2][0])
            if aspect > 1:
                self.assertLess(boxes[2][2], boxes[3][0])
                self.assertGreater(boxes[3][2] - boxes[3][0], 0.31)
            else:
                self.assertLess(max(boxes[i][3] for i in range(3)), boxes[3][1])
                self.assertGreater(boxes[3][2] - boxes[3][0], 0.5)

    def test_extreme_travel_and_duplicate_assets(self):
        for models in (
            ["bass"],
            ["lp", "lp"],
            ["tama", "tama"],
            ["tama", *SPECS],
            ["jem", "tama", "tama", "tama", "lp"],
            [*SPECS, "tama"] * 3,
        ):
            d = scene(models)
            for aspect in (16 / 9, 2.34, 9 / 16, 0.72):
                for t in (2, 10, 12, 28, 64, 93, 105, 149, 178):
                    lens, worlds = stage_camera(d, t, aspect)
                    boxes = stage_bounds(lens, worlds, models)
                    self.assertEqual(tuple(boxes), d.visible)
                    for i, (left, top, right, bottom) in boxes.items():
                        self.assertTrue(0.019 < left < right < 0.981)
                        self.assertTrue(0.019 < top < bottom < 0.981)
                        # Test actual nut/bridge and drum strike centres as
                        # well as the pick boxes. Local axes differ by model.
                        if models[i] == "tama":
                            samples = [(-515, 54, 834), (584, 266, 822), (-177, 129, 692)]
                        else:
                            samples = [(0, 0, 0), (SPECS[models[i]][0], 0, 0)]
                        for point in samples:
                            x, y, z, w = lens.vp @ worlds[i] @ (*point, 1)
                            self.assertTrue(-w < z < w)
                            self.assertTrue(left < 0.5 + 0.5 * x / w < right)
                            self.assertTrue(top < 0.5 - 0.5 * y / w < bottom)
                    for (x1, y1, x2, y2), (x3, y3, x4, y4) in combinations(boxes.values(), 2):
                        self.assertTrue(x2 < x3 or x4 < x1 or y2 < y3 or y4 < y1)

    def test_hidden_tracks_and_random_seek(self):
        d = scene(["lp", "tama", "tele", "jem", "bass"], (1, 3, 4))
        before, worlds = stage_camera(d, 10 - 1e-6, 16 / 9)
        self.assertEqual(tuple(worlds), (1, 3, 4))
        after, _ = stage_camera(d, 10, 16 / 9)
        np.testing.assert_allclose(before.eye, after.eye, atol=0.001)
        later, new_worlds = stage_camera(d, 17, 16 / 9)
        self.assertGreater(np.linalg.norm(after.eye - later.eye), 10)
        for i in d.visible:
            np.testing.assert_array_equal(worlds[i], new_worlds[i])
        replay, _ = stage_camera(d, 10, 16 / 9)
        np.testing.assert_array_equal(after.vp, replay.vp)

    def test_stationary_options(self):
        for options in (dict(motion=0), dict(view="fixed")):
            d = scene(["prs", "tama"], **options)
            a, _ = stage_camera(d, 4, 9 / 16)
            b, _ = stage_camera(d, 25, 9 / 16)
            np.testing.assert_array_equal(a.vp, b.vp)
            self.assertEqual(a.motion, (0, 0, 0))


if __name__ == "__main__":
    main()
