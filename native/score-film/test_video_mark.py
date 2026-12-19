from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
import os

import numpy as np

from stage_fonts import FACE
from video_mark import VideoMark, _brand, placement


class PlacementTest(TestCase):
    def test_brand_scales_with_short_side(self):
        for height in (720, 1080, 2160):
            image = _brand(FACE, height)
            # Ignore sub-5% antialiasing fringes when measuring the visible bounds.
            title, shadow, badge = image.point(lambda v: 255 if v > 12 else 0).split()
            self.assertLess(title.getbbox()[2], badge.getbbox()[0])
            self.assertLess(shadow.getbbox()[0], title.getbbox()[0])
            self.assertGreater(title.getbbox()[1], 0)
            self.assertLess(title.getbbox()[3], image.height)
            self.assertAlmostEqual(image.width / height, 178 / 864, delta=0.001)

    def test_single_interior_interval(self):
        for count in (1, 2, 3, 10, 90, 600, 72000):
            for fps in (24, 30, 60):
                for _ in range(32):
                    start, span, right = placement(count, fps)
                    self.assertIsInstance(right, bool)
                    self.assertGreaterEqual(start, 0)
                    self.assertLessEqual(start + span, count)
                    self.assertTrue(1 <= span <= 6 * fps)
                    if count >= 3:
                        self.assertTrue(0 < start < start + span < count)

    @skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_corners_and_score_offset(self):
        from optics import Engine

        engine = Engine((1280, 720))
        self.addCleanup(engine.close)
        c = SimpleNamespace(start=231.5, duration=10, cfg={"fps": 30})
        for right in (False, True):
            with patch("video_mark.placement", return_value=(60, 90, right)):
                mark = VideoMark(engine, c)
            self.addCleanup(mark.release)

            def paint(frame):
                engine.out.use()
                engine.out.clear()
                mark.draw(c.start + frame / 30)
                buf = engine.out.read(components=4)
                return np.frombuffer(buf, dtype=np.uint8).reshape(720, 1280, 4)[:, :, :3]

            brand = paint(0)
            self.assertGreater(brand[:40, :112, 2].max(), 220)
            self.assertGreater(brand[:40, 112:165, 0].max(), 210)
            self.assertLess(brand[:40, 112:165, 2].max(), 130)
            self.assertFalse(brand[:, 165:].any() or brand[40:].any())
            np.testing.assert_array_equal(brand, paint(59))
            np.testing.assert_array_equal(brand, paint(299))
            img = paint(90) - brand
            self.assertGreater(img.max(), 170)
            self.assertFalse(img[100:, :].any())
            self.assertFalse((img[:, :640] if right else img[:, 640:]).any())
            self.assertLess((paint(61) - brand).max(), img.max())
            np.testing.assert_array_equal(brand, paint(150))
            np.testing.assert_array_equal(img, paint(90) - brand)
        self.assertEqual(engine.ctx.error, "GL_NO_ERROR")
