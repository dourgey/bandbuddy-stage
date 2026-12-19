"""Transparent score rendering on the shared timeline."""

import os
from itertools import combinations
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np

from concert import Concert, read_score, settings
from ensemble_layout import panels
from floating_score import FloatingScores, engrave, score_areas


class FloatingTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.song = read_score(None)
        face = Path("C:/Windows/Fonts/msyhbd.ttc")
        cls.face = str(face) if face.exists() else "DejaVuSans.ttf"

    def scene(self, **changes):
        cfg = dict(settings(self.song), mode="split", tab=True, reader=-1)
        cfg.update(changes)
        return Concert(self.song, cfg)

    def test_only_ink_has_alpha_and_cursors_advance(self):
        d = self.scene()
        for i, part in enumerate(d.parts):
            img, cursor = engrave(part, i, 0, (960, 150), self.face)
            alpha = np.asarray(img)[:, :, 3]
            self.assertEqual(alpha.max(), 255)
            self.assertGreater(np.mean(alpha == 0), 0.77)
            self.assertFalse(alpha[:, :10].any())
            self.assertFalse(alpha[:3].any())
            x = np.array([cursor(t) for t in np.linspace(0, d.times[1], 81)])
            self.assertTrue(np.all(np.diff(x) > 0))
            self.assertTrue(0 < x.min() < x.max() < 1)
            if part.kind != "drums":
                column = alpha[:, -55]
                rows = np.count_nonzero(np.diff((column > 0).astype(int)) == 1)
                self.assertEqual(rows, len(part.data["tuning"]))

    def test_layout_is_stable_and_fits_every_track(self):
        for shape, size in (("wide", (1920, 1080)), ("tall", (1080, 1920))):
            for tracks in ([0], [1, 3], [0, 2, 3], [0, 1, 2, 3]):
                d = self.scene(shape=shape, visible=tracks)
                for tiles in (panels(d, size), {}):
                    areas = score_areas(d, size, tiles)
                    self.assertEqual(set(tracks), set(areas))
                    for track, (x, y, w, h) in areas.items():
                        left, top, width, height = tiles.get(track, (0, 0, *size))
                        self.assertGreater(w / h, 4)
                        self.assertTrue(left <= x < x + w <= left + width)
                        self.assertTrue(top < y < y + h <= top + height)
                    for (x, y, w, h), (a, b, c, r) in combinations(areas.values(), 2):
                        self.assertTrue(x + w <= a or a + c <= x or y + h <= b or b + r <= y)

    @skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_transparent_gpu_layers_and_seek(self):
        from optics import Engine
        from gpu_frames import FrameStream

        e = Engine((960, 540), "preview")
        self.addCleanup(e.close)
        d = self.scene(cuts={"3": [1, "hero"]}, cut_modes={"3": "stage"}, markers="scale")

        def pixels(t):
            return np.frombuffer(e.frame(d, t), dtype=np.uint8).reshape(540, 960, 4)

        for t in (1.15, 6.3):
            with patch.object(FloatingScores, "draw"):
                background = pixels(t)
            frame = pixels(t)
            self.assertEqual(set(e.score_regions), set(d.visible))
            for i, (x, y, w, h) in e.score_regions.items():
                self.assertEqual(e.pick((x + w / 2) / 960, (y + h / 2) / 540), i)
                roi = np.s_[y : y + h, x : x + w]
                # A dark panel or a full-window tint would change all of these pixels.
                diff = np.any(background[roi] != frame[roi], axis=2)
                self.assertGreater(diff.mean(), 0.01)
                self.assertLess(diff.mean(), 0.65)
            self.assertEqual(e.ctx.viewport, (0, 0, 960, 540))
        with FrameStream(e, True) as stream:
            stream.draw(d, 2.49, 30)
            self.assertTrue(all(page[0][1] == 0 for page in e.floating.pages.values()))
            stream.draw(d, 2.5, 30)
            self.assertTrue(all(page[0][1] == 1 for page in e.floating.pages.values()))
        d.cfg.update(visible=[0, 2])
        d.direct_shots()
        pixels(2.5)
        self.assertEqual(set(e.floating.pages), {0, 2})
        d.cfg["reader"] = 2
        pixels(2.5)
        self.assertIsNone(e.floating)
        self.assertFalse(e.score_regions)
        self.assertEqual(e.strip.key[1], 2)
        self.assertEqual(e.ctx.error, "GL_NO_ERROR")
