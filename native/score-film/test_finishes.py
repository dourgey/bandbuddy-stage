"""Regression checks for per-material stage lacquers on the shipped models."""

import os
import unittest

import numpy as np

from concert import ASSETS, MODELS, Concert, read_score, settings
from finishes import FINISHES, PAINTED, SWATCHES, paint_values, swatch_colors
from instruments import _read_glb


class PaintTests(unittest.TestCase):
    def test_model_palettes_and_swatch_stops(self):
        self.assertEqual(MODELS.keys(), FINISHES.keys())
        for model, palette in FINISHES.items():
            self.assertEqual(next(iter(palette)), "original")
            self.assertEqual(list(palette), list(SWATCHES[model]))
            self.assertGreaterEqual(len(palette), 6)
            for key in palette:
                stops = swatch_colors(model, key)
                self.assertEqual(stops[0], SWATCHES[model][key])
                for color in stops:
                    self.assertRegex(color, r"^#[0-9a-fA-F]{6}$")
                self.assertEqual(paint_values(model, key) is None, key == "original")

    def test_material_ids_exist_on_real_meshes(self):
        for model, names in PAINTED.items():
            gltf, _, _ = _read_glb(ASSETS / "models" / (model + ".glb"))
            used = {
                gltf["materials"][p["material"]]["name"]
                for mesh in gltf["meshes"]
                for p in mesh["primitives"]
            }
            self.assertTrue(names.keys() <= used)
        self.assertEqual(list(PAINTED["tama"]), ["OceanRipple"])
        self.assertNotIn("Pearloid", PAINTED["jem"])

    @unittest.skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_original_survives_changes_and_headstock_does_not_repaint(self):
        from optics import Engine

        engine = Engine((640, 360), "high")
        self.addCleanup(engine.close)
        song = read_score(None)
        # The demo has no keyboard. Reuse its written melody on a synth track
        # so both keyboard finishes exercise their own mesh and camera.
        keys = len(song["tracks"])
        song["tracks"].append(dict(song["tracks"][0], kind="synth", program=81, tuning=[]))
        for model, palette in FINISHES.items():
            with self.subTest(model=model):
                track = {"bass": 2, "tama": 3, "synth": keys, "nord": keys}.get(model, 0)
                cfg = settings(song)
                cfg.update(track=track, view="fixed", markers="off")
                cfg["models"][track] = model
                concert = Concert(song, cfg)

                def snapshot(key):
                    cfg["finishes"][track][model] = key
                    pixels = engine.frame(concert, 6.35)
                    return np.frombuffer(pixels, "u1").reshape(360, 640, 4)

                original = snapshot("original")
                changed = snapshot(list(palette)[1])
                self.assertGreater(np.max(np.abs(original.astype(int) - changed)), 30)
                if concert.parts[track].kind in ("guitar", "bass"):
                    np.testing.assert_array_equal(original[:, :240], changed[:, :240])
                np.testing.assert_array_equal(original, snapshot("original"))
                self.assertEqual(engine.ctx.error, "GL_NO_ERROR")
