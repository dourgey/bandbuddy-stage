"""Create a tiny actual GP file. No third-party scores are required."""

import os
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase, skipUnless

from PIL import Image
import numpy as np

from concert import ASSETS, Concert, executable, load_project, read_score, save_project, settings
from floating_score import engrave
from original_score import draw_original, page_for, playback_cursor
from stage_fonts import FACE

GENERATOR = r"""
import fs from 'node:fs'
const a = await import(process.argv[1])
const reader = new a.importer.AlphaTexImporter()
reader.initFromString(
  '\\title "Study" \\tempo 120 . \\instrument 29 \\ts 4 4 :8 3.1{b(0 4)} 4.1 5.1 7.1 :4 r 3.2 | :2 5.2 r |',
  new a.Settings())
const gp = new a.exporter.Gp7Exporter().export(reader.readScore())
fs.writeFileSync(process.argv[2], gp)
"""


class OriginalScoreTest(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.source = Path(tmp.name) / "含推弦和休止符.gp"
        module = (ASSETS / "vendor" / "alphaTab.js").as_uri()
        subprocess.run(
            [executable("node"), "--input-type=module", "-e", GENERATOR, module, cls.source], check=True
        )
        cls.song = read_score(cls.source)
        cls.scene = Concert(cls.song, settings(cls.song))
        cls.part = cls.scene.parts[0]

    def test_roundtrip_keeps_the_written_rest_and_bend(self):
        self.assertEqual(self.scene.cfg["notation"], "original")
        bar = self.part.bars[0]
        beats = bar["engraving"]["beats"]
        self.assertEqual([b["start"] for b in beats], [0, 0.25, 0.5, 0.75, 1, 1.5])
        self.assertEqual(len(self.part.onsets(0, 2)), 5)
        tab = page_for(self.part, bar, "original")
        combined = page_for(self.part, bar, "standard")
        self.assertGreater(combined["height"], tab["height"])
        for style in ("original", "standard"):
            self.assertIn("&#58597;", page_for(self.part, bar, style)["svg"])  # quarter rest
            self.assertIn("&#58596;", page_for(self.part, self.part.bars[1], style)["svg"])  # half rest
        for sheet in (tab, combined):
            self.assertIn(">full</text>", sheet["svg"])
            self.assertIn("Bravura", sheet["svg"])
            self.assertIn("MiSans", sheet["svg"])
            self.assertEqual(set(sheet["points"]), {str(beat["id"]) for beat in beats})
            for shift in (0, 23):
                played = dict(
                    bar,
                    start=shift,
                    end=shift + 2,
                    engraving={
                        "beats": [dict(b, start=b["start"] + shift, end=b["end"] + shift) for b in beats]
                    },
                )
                cursor = playback_cursor(played, sheet, 0.0, 1.0)
                for beat in beats:
                    x = sheet["points"][str(beat["id"])]
                    self.assertAlmostEqual(cursor(shift + beat["start"]), x / sheet["width"])
                self.assertAlmostEqual(cursor(shift + 2), sheet["right"] / sheet["width"])

    def test_float_and_pinned_rasters(self):
        for style in ("original", "standard"):
            image, cursor = engrave(self.part, 0, 0, (1120, 220), FACE, style)
            alpha = np.asarray(image)[:, :, 3]
            self.assertGreater((alpha == 0).mean(), 0.72)
            self.assertGreater((alpha[:, 250:] > 100).sum(), 2300)
            self.assertLess(cursor(0.25), cursor(1.25))
            hud = Image.new("RGBA", (1920, 330))
            pointer = draw_original(hud, self.part, 0, 2, style)
            self.assertLess(pointer(2), 0.5)
            a = np.asarray(hud)[:, :, 3]
            self.assertGreater(a[:, 150:960].max(), a[:, 960:].max())
            self.assertGreater(a[:, 960:].max(), 120)
            self.assertEqual(np.count_nonzero(a[:75]), 0)

    def test_project_stores_style_but_does_not_duplicate_notation(self):
        path = self.source.with_suffix(".bbstage")
        save_project(path, self.source, dict(self.scene.cfg, notation="standard", tab=True))
        self.assertNotIn("svg", path.read_text("utf-8"))
        _, song, cfg = load_project(path)
        self.assertTrue(song["engraved"])
        self.assertEqual(cfg["notation"], "standard")
        self.assertTrue(cfg["tab"])

    def test_preview_and_successive_qthread_exports_use_separate_renderers(self):
        from studio import Background

        for style in ("original", "standard"):

            def raster(width):
                img, _ = engrave(self.part, 0, 0, (width, 160), FACE, style)
                return img.getbbox()

            # Different sizes force real SVG rendering on every thread. Reusing
            # the same raster here would hide a thread-affinity regression.
            self.assertIsNotNone(raster(641))
            for width in (1139, 1287):
                worker = Background(lambda progress: raster(width), None)
                worker.start()
                self.assertTrue(worker.wait(10000))
                self.assertIsNone(worker.error, worker.error)
                self.assertIsNotNone(worker.result)
            self.assertIsNotNone(raster(643))

    def test_fallback_to_simplified(self):
        self.assertIsNone(page_for(self.part, self.part.bars[0], "simple"))
        self.assertIsNone(page_for(self.part, {"number": 400}, "original"))
        demo = read_score(None)
        d = Concert(demo, dict(settings(demo), notation="standard"))
        self.assertEqual(d.cfg["notation"], "simple")

    @skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_recompute_on_style_change_without_seeking(self):
        from optics import Engine

        engine = Engine((960, 540), "preview")
        self.addCleanup(engine.close)
        for mode in ("single", "split", "stage"):
            d = Concert(self.song, dict(settings(self.song), tab=True, mode=mode, reader=-1))
            frames = []
            for style in ("original", "standard", "simple", "original"):
                d.cfg["notation"] = style
                frames.append(hash(engine.frame(d, 0.45)))
            self.assertEqual(frames[0], frames[3])
            self.assertEqual(len(set(frames)), 3)
            self.assertEqual(engine.ctx.error, "GL_NO_ERROR")
