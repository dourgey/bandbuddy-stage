"""Regression tests for the shared timeline, multi-camera layout and GPU targets."""

import os
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np

from concert import Concert, load_project, read_score, save_project, settings
from encoder import export_jobs, split_jobs
from ensemble_layout import panels


class EnsembleTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.song = read_score(None)

    def scene(self, mode="split", **updates):
        return Concert(self.song, dict(settings(self.song), mode=mode, **updates))

    def test_project_round_trip_and_legacy_defaults(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "合奏.bbstage"
            scene = self.scene(
                visible=[1, 3],
                reader=2,
                solo_track=0,
                track=3,
                cuts={"2": [3, "hero"]},
                cut_modes={"2": "stage"},
            )
            save_project(path, None, scene.cfg)
            _, song, restored = load_project(path)
            self.assertEqual(scene.cfg, restored)
            self.assertEqual(Concert(song, restored).mode_at(2.5), "stage")
            for key in ("mode", "visible", "reader", "cut_modes", "solo_track"):
                restored.pop(key)
            save_project(path, None, restored)
            old = load_project(path)[2]
            self.assertEqual(old["mode"], "single")
            self.assertEqual(old["visible"], [0, 1, 2, 3])
            self.assertEqual(old["reader"], 0)

    def test_bad_layouts(self):
        for args in (
            dict(mode="unknown"),
            dict(visible=[]),
            dict(visible=[-1]),
            dict(visible=[1, 1]),
            dict(visible=[4]),
            dict(visible=[False]),
            dict(reader=4),
            dict(solo_track=-2),
            dict(cut_modes={"1": "stage"}),
            dict(cuts={"1": [1, "hero"]}, cut_modes={"1": "single"}),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.scene(**args)

    def test_split_batch_keeps_timing_names_and_existing_files(self):
        d = self.scene(visible=[2, 0], first=2, last=4, fps=60, shape="tall", mix="mute", tab=True)
        with TemporaryDirectory() as td, patch.dict(d.parts[0].data, name='Gtr: /?*<lead>|'):
            master = Path(td) / "现场.mp4"
            old = Path(td) / "现场-分轨"
            old.mkdir()
            (old / "保留.mp4").write_bytes(b"old")
            jobs = split_jobs(d, master)
            self.assertEqual(len(jobs), 3)
            self.assertEqual(jobs[1][1].parent, Path(td) / "现场-分轨-2")
            self.assertEqual(jobs[1][1].name, "01-Gtr- -lead-lp.mp4")
            for i, (scene, path) in zip((0, 2), jobs[1:]):
                self.assertEqual((scene.start, scene.end), (d.start, d.end))
                self.assertTrue(all(shot.track == i for shot in scene.shots))
                self.assertEqual(scene.audio_parts(), [])
                self.assertTrue(path.name.startswith(f"{i + 1:02}-"))
                for key in ("fps", "quality", "height", "shape", "motion", "tab", "notation"):
                    self.assertEqual(scene.cfg[key], d.cfg[key])

            def write(scene, tmp, wav, progress, log):
                self.assertIsNone(wav)
                tmp.write_bytes(b"rendered")

            def cancel(fraction, label):
                if label.startswith("3/3"):
                    raise InterruptedError()

            with patch("encoder.encode", side_effect=write), self.assertRaises(InterruptedError):
                export_jobs(jobs, cancel)
            self.assertEqual(master.read_bytes(), b"rendered")
            self.assertEqual(jobs[1][1].read_bytes(), b"rendered")
            self.assertFalse(jobs[2][1].exists())
            self.assertEqual((old / "保留.mp4").read_bytes(), b"old")

    def test_include_tracks_only_for_split_video(self):
        for mode, path in (("stage", "a.mp4"), ("single", "b.mp4"), ("split", "c.png")):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                split_jobs(self.scene(mode), Path(path))

    def test_focus_visibility_and_audio_are_independent(self):
        d = self.scene(visible=[2, 3], reader=1, solo_track=0, track=2, cuts={"2": [1, "follow"]})
        self.assertEqual({s.track for s in d.shots}, {2})
        self.assertEqual(len(d.audio_parts()), 4)
        d.cfg.update(mix="solo", track=3)
        d.direct_shots()
        self.assertEqual(d.audio_parts()[0]["name"], d.parts[0].data["name"])
        d.cfg.update(mode="single")
        d.direct_shots()
        self.assertEqual(d.audio_parts()[0]["name"], d.parts[3].data["name"])
        self.assertEqual(d.shot_at(2.5).track, 1)
        self.assertIsNone(d.split_director)
        d.cfg.update(mode="split", track=-1, visible=[1])
        d.direct_shots()
        self.assertEqual({s.track for s in d.shots}, {1})

    def test_ensemble_cut_sequence_and_hidden_cues(self):
        d = self.scene(
            "stage", cuts={"3": [2, "neck"], "5": [0, "hero"]}, cut_modes={"3": "split", "5": "stage"}
        )
        self.assertIsNotNone(d.split_director)
        self.assertEqual(
            [d.mode_at(t) for t in (9.9, 10, 0, 4.99, 5)], ["split", "stage", "stage", "stage", "split"]
        )
        d.cfg.update(visible=[0, 1, 3])
        d.direct_shots()
        self.assertEqual(d.mode_at(6), "stage")
        self.assertNotIn(2, (s.track for s in d.shots))
        d.cfg["mode"] = "single"
        d.direct_shots()
        self.assertEqual(d.mode_at(6), "single")

    def test_panels_no_overlaps_or_dropped_parts(self):
        for n in (1, 2, 3, 4, 5, 7, 10, 16):
            for drums in (0, 1, n // 2, n):
                song = dict(
                    tracks=[self.song["tracks"][0]] * (n - drums) + [self.song["tracks"][3]] * drums
                )
                for shape, w, h in (("wide", 1280, 547), ("tall", 720, 1280)):
                    d = Concert(song, dict(settings(song), mode="split", shape=shape))
                    tiles = panels(d, (w, h))
                    self.assertEqual(set(tiles), set(range(n)))
                    for x, y, dx, dy in tiles.values():
                        self.assertTrue(0 <= x < x + dx <= w and 0 <= y < y + dy <= h)
                    for a, b in combinations(tiles.values(), 2):
                        x, y, dx, dy = a
                        u, v, du, dv = b
                        self.assertTrue(x + dx <= u or u + du <= x or y + dy <= v or v + dv <= y)
                    self.assertGreater(sum(dx * dy for _, _, dx, dy in tiles.values()), w * h * 0.93)

    @skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_gpu_composition_seek_and_repeated_models(self):
        from optics import Engine
        from gpu_frames import FrameStream

        d = self.scene(
            models=["prs", "prs", "bass", "tama"],
            markers="scale",
            tab=True,
            reader=3,
            track=1,
            cuts={"3": [1, "hero"], "5": [2, "follow"]},
            cut_modes={"3": "stage"},
        )
        e = Engine((640, 360), "preview")
        self.addCleanup(e.close)
        with FrameStream(e, True) as stream:

            def frame(t):
                fbo = stream.draw(d, t, 30)
                self.assertEqual(e.ctx.error, "GL_NO_ERROR")
                self.assertEqual(e.pick(0.5, 0.98), None)
                self.assertEqual(e.strip.key[1], 3)
                self.assertEqual(set(e.regions), set(range(4)))
                pixels = np.frombuffer(fbo.read(components=4), dtype="u1").reshape(360, 640, 4)
                for i, (left, a, right, b) in e.regions.items():
                    self.assertEqual(e.pick((left + right) / 2, (a + b) / 2), i)
                    crop = pixels[int(a * 360) : int(b * 360), int(left * 640) : int(right * 640), :3]
                    self.assertGreater(crop.std(), 8)
                return pixels

            first = frame(4.99)
            frame(5.0)
            frame(10.1)
            np.testing.assert_array_equal(first, frame(4.99))
        self.assertEqual(len(e.loaded), 3)
        e.resize((360, 640))
        d.cfg.update(shape="tall", mode="single", tab=False)
        d.direct_shots()
        self.assertEqual(len(e.frame(d, 3.1)), 360 * 640 * 4)
        self.assertEqual(e.ctx.error, "GL_NO_ERROR")
        self.assertFalse(e.regions)
