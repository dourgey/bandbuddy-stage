"""Regression checks against the bundled four-part étude. Requires Node."""

from pathlib import Path
import tempfile
from unittest import TestCase, main
import numpy as np

from camera import camera
from concert import Concert, VIEWS, load_project, read_score, save_project, settings, resolution


class SequenceTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.song = read_score(None)

    def scene(self, **changes):
        c = settings(self.song)
        c.update(changes)
        return Concert(self.song, c)

    def test_verbatim_score(self):
        scene = self.scene()
        self.assertEqual(scene.duration, 40)
        self.assertEqual([p.kind for p in scene.parts], ["guitar", "guitar", "bass", "drums"])
        self.assertEqual(scene.parts[0].notes[0]["midi"], 62)
        self.assertEqual(scene.parts[0].notes[0]["bend"][-1]["semitones"], 2)
        self.assertTrue(all("target" in n for n in scene.parts[3].notes))

    def test_cues_and_range(self):
        scene = self.scene(first=2, last=14, period=4, cuts={"5": [3, "neck"], "11": [2, "body"]})
        self.assertEqual((scene.start, scene.end), (2.5, 35))
        self.assertEqual(scene.shots[0].start, scene.start)
        self.assertEqual(scene.shots[-1].end, scene.end)
        self.assertEqual(scene.shot_at(10).track, 3)
        self.assertEqual(scene.shot_at(24.999).view, "neck")
        self.assertEqual(scene.shot_at(25).track, 2)
        for a, b in zip(scene.shots, scene.shots[1:]):
            self.assertEqual(a.end, b.start)
        self.assertEqual(sum(s.custom for s in scene.shots), 2)

    def test_camera_at_random_seek(self):
        for track in (0, 2, 3):
            for view in VIEWS:
                scene = self.scene(view=view, track=track)
                for aspect in (16 / 9, 9 / 16):

                    def at(t):
                        return camera(scene, scene.shot_at(t), scene.cfg["models"][track], t, aspect).vp

                    first = at(11)
                    self.assertTrue(np.isfinite(first).all())
                    last = at(39)
                    np.testing.assert_equal(first, at(11))
                    if view == "fixed":
                        np.testing.assert_equal(first, last)

    def test_independent_sound_and_output(self):
        scene = self.scene(track=1, drives=[22, 78, 0, 0], mix="solo", shape="tall", height=2160)
        self.assertEqual(len(scene.audio_parts()), 1)
        self.assertEqual(scene.audio_parts()[0]["drive"], 0.78)
        self.assertEqual(resolution(scene.cfg), (2160, 3840))
        self.assertFalse(self.scene(mix="mute").audio_parts())

    def test_project_marker_modes(self):
        with tempfile.TemporaryDirectory() as td:
            filename = Path(td) / "markers.bbstage"
            for stored, expected in ((True, "glow"), (False, "off"), ("scale", "scale")):
                save_project(filename, None, dict(settings(self.song), markers=stored))
                self.assertEqual(load_project(filename)[2]["markers"], expected)
        with self.assertRaises(ValueError):
            self.scene(markers="invalid")

    def test_finish_compatibility(self):
        scene = self.scene()
        with tempfile.TemporaryDirectory() as td:
            filename = Path(td) / "涂装.bbstage"
            legacy = scene.cfg.copy()
            legacy.pop("finishes")
            save_project(filename, None, legacy)
            self.assertEqual(load_project(filename)[2]["finishes"], [{} for _ in scene.parts])
            paints = scene.cfg["finishes"]
            paints[0].update(lp="cherry", prs="whale")
            paints[2]["bass"] = "surf"
            paints[3]["tama"] = "piano"
            save_project(filename, None, scene.cfg)
            self.assertEqual(load_project(filename)[2]["finishes"], paints)
            paints[2]["lp"] = "cherry"
            with self.assertRaises(ValueError):
                self.scene(finishes=paints)

    def test_project_round_trip(self):
        scene = self.scene(cuts={"1": [1, "follow"], "9": [0, "hero"]})
        with tempfile.TemporaryDirectory() as td:
            filename = Path(td) / "乐队 · 第一次.bbstage"
            save_project(filename, None, scene.cfg)
            _, song, cfg = load_project(filename)
            self.assertEqual(Concert(song, cfg).shots, scene.shots)
        with self.assertRaises(ValueError):
            self.scene(cuts={"1": [-1, "follow"]})
        with self.assertRaises(ValueError):
            self.scene(first=7, last=3)


if __name__ == "__main__":
    main()
