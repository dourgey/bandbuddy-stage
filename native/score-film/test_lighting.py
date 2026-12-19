"""Project compatibility and rendered stage lighting across camera layouts."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np

from concert import LIGHTS, Concert, load_project, read_score, save_project, settings


class LightingTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.song = read_score(None)

    def test_preset_round_trip_and_legacy_default(self):
        presets = {"amber", "blue", "rose", "duo", "aurora", "sunset", "violet", "silver"}
        self.assertTrue(presets <= LIGHTS.keys())
        with TemporaryDirectory() as td, patch("concert.read_score", return_value=self.song):
            path = Path(td) / "灯光.bbstage"
            cfg = settings(self.song)
            for style in LIGHTS:
                with self.subTest(style=style):
                    cfg["style"] = style
                    save_project(path, None, cfg)
                    self.assertEqual(load_project(path)[2]["style"], style)
            del cfg["style"]
            save_project(path, None, cfg)
            self.assertEqual(load_project(path)[2]["style"], "amber")

    @skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_lights_are_distinct_and_seekable(self):
        from optics import Engine

        engine = Engine((384, 216), "high")
        self.addCleanup(engine.close)
        scene = Concert(self.song, dict(settings(self.song), track=0, view="fixed"))

        def image(style, t):
            scene.cfg["style"] = style
            frame = engine.frame(scene, t, stage_only=True)
            return np.frombuffer(frame, "u1").reshape(216, 384, 4)[:, :, :3].astype("f4")

        stills = {}
        for style in LIGHTS:
            with self.subTest(style=style):
                still = stills[style] = image(style, 1.33)
                self.assertGreater(still.std(), 3)
                # No cut or note attack between these two exposure samples.
                following = image(style, 1.33 + 1 / 120)
                self.assertLess(np.abs(following - still).mean(), 8)
        self.assertEqual(len({im.tobytes() for im in stills.values()}), len(LIGHTS))
        for style, still in stills.items():
            np.testing.assert_array_equal(image(style, 1.33), still)
        self.assertEqual(engine.ctx.error, "GL_NO_ERROR")

    @skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_duo_is_blue_left_and_pink_right_across_the_whole_frame(self):
        from optics import Engine

        engine = Engine((384, 216), "preview")
        self.addCleanup(engine.close)
        for shape, w, h in (("wide", 384, 216), ("tall", 216, 384)):
            engine.resize((w, h))
            for mode in ("single", "split", "stage"):
                with self.subTest(shape=shape, mode=mode):
                    cfg = dict(settings(self.song), mode=mode, shape=shape, style="duo")
                    scene = Concert(self.song, cfg)
                    for t in (1.33, 6.35):
                        frame = engine.frame(scene, t, stage_only=True)
                        rgb = np.frombuffer(frame, "u1").reshape(h, w, 4)[:, :, :3]
                        left = rgb[:, : w // 3].mean(axis=(0, 1))
                        right = rgb[:, -(w // 3) :].mean(axis=(0, 1))
                        self.assertGreater(left[2], max(left[0], left[1]))
                        self.assertGreater(right[0], right[2])
                        self.assertGreater(right[2], right[1])
        self.assertEqual(engine.ctx.error, "GL_NO_ERROR")
