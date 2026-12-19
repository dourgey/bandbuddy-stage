"""Hidden Qt tests for the ensemble controls and score-clock transport."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

import studio
from concert import NOTATION, Concert, load_project, read_score, save_project, settings
from test_playback import BlankEngine


class EnsembleControls(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.song = read_score(None)

    def setUp(self):
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda _, exc, tb: self.errors.append(exc)))
        if os.getenv("BB_STAGE_TEST_GL") != "1":
            self.enterContext(patch.object(studio, "Engine", BlankEngine))
        w = self.w = studio.Studio()
        self.addCleanup(self.shutdown)
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.resize(1376, 870)
        w.show()
        w.editor.setEnabled(True)
        self.c = settings(self.song)
        w.install((None, Concert(self.song, self.c)))
        self.app.processEvents()

    def shutdown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()
        self.assertFalse(self.errors, self.errors)

    def select(self, key, value):
        box = self.w.opts[key]
        index = box.findData(value)
        self.assertGreaterEqual(index, 0)
        box.setCurrentIndex(index)

    def test_live_modes_do_not_reset_playback_or_reader(self):
        w = self.w
        self.select("mix", "mute")
        w.goto(3)
        w.play()
        clock = w.timer.timerId(), w.origin, w.anchor
        w.mode_buttons["split"].click()
        w.tab.setChecked(True)
        self.select("reader", 3)
        for mode in ("stage", "single", "split"):
            w.mode_buttons[mode].click()
            self.select("track", 1)
            self.assertEqual((w.timer.timerId(), w.origin, w.anchor), clock)
            self.assertEqual(self.c["reader"], 3)
            self.assertEqual(w.opts["reader"].isHidden(), mode == "single")
            self.assertEqual(w.timeline.tracks, () if mode == "single" else (0, 1, 2, 3))
        self.assertTrue(w.timer.isActive())
        w.tick()
        self.assertGreater(w.t, w.origin)

    def test_notation_follows_source_and_old_projects(self):
        w = self.w
        w.resize(w.minimumSize())
        self.app.processEvents()
        notation = w.opts["notation"]
        self.assertTrue(notation.isHidden())
        w.tab.setChecked(True)
        self.app.processEvents()
        viewport = w.tabs.widget(0).viewport()
        self.assertTrue(viewport.rect().contains(notation.mapTo(viewport, notation.rect().center())))
        self.assertFalse(notation.isHidden())
        self.assertFalse(notation.isEnabled())
        self.assertEqual(notation.count(), 1)
        self.assertEqual(notation.currentData(), "simple")
        self.assertIn("无原始谱面", notation.currentText())
        song = dict(self.song, engraved=True)
        legacy = settings(song)
        legacy.pop("notation")
        legacy["tab"] = True
        with TemporaryDirectory() as td, patch.object(w, "engine", BlankEngine(w.engine.size, "preview")):
            path = Path(td) / "旧工程.bbstage"
            save_project(path, Path(td) / "乐谱.gp3", legacy)
            with patch("concert.read_score", return_value=song):
                src, saved_song, cfg = load_project(path)
            w.install((src, Concert(saved_song, cfg)))
            self.assertTrue(notation.isEnabled())
            self.assertEqual(notation.currentData(), "original")
            self.assertEqual([notation.itemData(i) for i in range(notation.count())], list(NOTATION))
            w.install((None, Concert(self.song, self.c)))
            self.assertFalse(notation.isEnabled())
            self.assertEqual(notation.currentData(), "simple")
            self.assertEqual(notation.count(), 1)

    def test_editor_and_timeline_use_registered_font(self):
        w = self.w
        brand = w.findChild(QLabel, "brand")
        self.assertIn("小米 MiSans", brand.toolTip())
        for widget in (brand, w.title, w.timeline, w.stamp, w.opts["notation"]):
            self.assertEqual(widget.font().family(), studio.register_font())

    def test_notation_keeps_playing_and_round_trips_with_floating_scores(self):
        w = self.w
        song = dict(self.song, engraved=True)
        cfg = settings(song)
        with TemporaryDirectory() as td, patch.object(w, "engine", BlankEngine(w.engine.size, "preview")):
            w.install((Path(td) / "乐谱.gp3", Concert(song, cfg)))
            self.select("mix", "mute")
            w.play()
            clock = w.timer.timerId(), w.origin, w.anchor, w.sound_id()
            w.tab.setChecked(True)
            for mode, style in (("single", "simple"), ("split", "original"), ("stage", "standard")):
                w.mode_buttons[mode].click()
                if mode == "split":
                    self.select("reader", -1)
                self.assertFalse(w.opts["notation"].isHidden())
                self.select("notation", style)
                w.tab.setChecked(False)
                self.assertTrue(w.opts["notation"].isHidden())
                w.tab.setChecked(True)
                w.tick()
                self.assertEqual(cfg["notation"], style)
                self.assertEqual((w.timer.timerId(), w.origin, w.anchor, w.sound_id()), clock)
            self.assertTrue(w.timer.isActive())
            w.pause()
            path = Path(td) / "原谱.bbstage"
            with patch.object(w, "destination", return_value=path):
                w.save()
            self.select("notation", "simple")
            with patch("concert.read_score", return_value=song):
                src, saved_song, saved_cfg = load_project(path)
            w.install((src, Concert(saved_song, saved_cfg)))
            self.assertEqual(w.opts["notation"].currentData(), "standard")
            self.assertEqual(w.opts["reader"].currentData(), -1)

    def test_floating_scores_keep_playing_and_round_trip(self):
        w = self.w
        reader = w.opts["reader"]
        self.assertEqual([reader.itemData(i) for i in range(reader.count())], [0, 1, 2, 3, -1])
        self.select("mix", "mute")
        w.mode_buttons["split"].click()
        w.tab.setChecked(True)
        w.play()
        clock = w.timer.timerId(), w.origin, w.anchor, w.sound_id()
        for value in (-1, 2, -1):
            self.select("reader", value)
            w.tick()
            self.assertEqual(self.c["reader"], value)
            self.assertEqual((w.timer.timerId(), w.origin, w.anchor, w.sound_id()), clock)
        w.in_frame.click()
        self.assertNotIn(0, w.d.visible)
        for mode in ("single", "stage", "split"):
            w.mode_buttons[mode].click()
            self.assertEqual(reader.isHidden(), mode == "single")
            self.assertEqual(reader.currentData(), -1)
            self.assertEqual((w.timer.timerId(), w.origin, w.anchor, w.sound_id()), clock)
        w.pause()
        with TemporaryDirectory() as td:
            path = Path(td) / "多轨浮谱.bbstage"
            with patch.object(w, "destination", return_value=path):
                w.save()
            self.select("reader", 1)
            src, song, cfg = load_project(path)
            w.install((src, Concert(song, cfg)))
            self.assertTrue(w.tab.isChecked())
            self.assertEqual(reader.currentData(), -1)
            self.assertEqual(w.d.visible, (1, 2, 3))

    def test_solo_is_independent_of_framing_and_visibility(self):
        w = self.w
        self.select("track", 2)
        self.select("mix", "solo")
        key = w.sound_id()
        w.mode_buttons["stage"].click()
        w.in_frame.click()
        self.assertEqual(self.c["track"], -1)
        self.assertEqual(w.opts["track"].findData(2), -1)
        self.select("track", 3)
        self.assertEqual(w.sound_id(), key)
        self.assertEqual(w.d.audio_parts()[0]["name"], w.d.parts[2].data["name"])
        self.select("solo_track", 1)
        self.assertNotEqual(w.sound_id(), key)
        self.assertEqual(self.c["track"], 3)
        w.mode_buttons["single"].click()
        self.assertEqual(self.c["track"], 1)
        self.assertEqual(w.d.solo_track, 1)

    def test_click_letterbox_and_keep_last_visible_part(self):
        w = self.w
        w.mode_buttons["split"].click()
        self.select("shape", "tall")
        self.app.processEvents()
        with patch.object(w.engine, "pick", create=True, return_value=3) as pick:
            QTest.mouseClick(w.screen, Qt.LeftButton, Qt.NoModifier, QPoint(5, 100))
            pick.assert_not_called()
            QTest.mouseClick(w.screen, Qt.LeftButton, Qt.NoModifier, w.screen.rect().center())
            for value in pick.call_args.args:
                self.assertAlmostEqual(value, 0.5, delta=0.01)
        self.assertEqual(self.c["track"], 3)
        QTest.mouseClick(w.timeline, Qt.LeftButton, Qt.NoModifier, QPoint(28, 68))
        self.assertEqual(self.c["track"], 2)
        for index in (2, 1, 0):
            w.edit_track.setCurrentIndex(index)
            w.in_frame.click()
        w.edit_track.setCurrentIndex(3)
        self.assertFalse(w.in_frame.isEnabled())
        self.assertEqual(w.d.visible, (3,))
        self.assertEqual(len(w.d.audio_parts()), 4)
        self.assertEqual(w.d.shot_at(w.t).track, 3)

    def test_cuts_can_change_and_restore_the_ensemble_layout(self):
        w = self.w
        w.mode_buttons["split"].click()
        w.goto(3)
        dialog = studio.CutDialog(w)
        dialog.mode.setCurrentIndex(dialog.mode.findData("stage"))
        self.assertEqual(dialog.view.count(), 2)
        with (
            patch.object(studio, "CutDialog", return_value=dialog),
            patch.object(dialog, "exec", return_value=1),
        ):
            w.cut(2)
            self.assertEqual(self.c["cut_modes"], {"3": "stage"})
            self.assertEqual(self.c["cuts"]["3"], [2, "hero"])
            self.assertIn("同台全景", w.shot.text())
            self.assertIn("同台全景", w.cues.currentText())
            dialog.mode.setCurrentIndex(0)
            w.cut()
            self.assertEqual(self.c["cut_modes"], {})
            self.assertIn("分区合奏", w.shot.text())
            dialog.mode.setCurrentIndex(dialog.mode.findData("stage"))
            w.cut()
        w.remove_cut()
        self.assertEqual(self.c["cuts"], {})
        self.assertEqual(self.c["cut_modes"], {})

    def test_render_failure_is_reported_once_without_publishing_a_path(self):
        class NativeFailure(BaseException):
            pass

        w = self.w
        w.mode_buttons["split"].click()
        path = Path("合奏.mp4")
        with (
            patch.object(w, "destination", return_value=path),
            patch.object(w, "error") as error,
            patch.object(studio, "export_jobs", side_effect=[NativeFailure("renderer failed"), None, path]),
        ):
            for expected in ("renderer failed", "没有返回保存路径", None):
                w.export_btn.click()
                self.assertTrue(w.job.wait(10000))
                self.app.processEvents()
                self.assertIsNone(w.job)
                self.assertTrue(w.editor.isEnabled())
                if expected:
                    error.assert_called_once()
                    self.assertIn(expected, error.call_args.args[0])
                    self.assertIsNone(w.latest)
                    error.reset_mock()
                else:
                    error.assert_not_called()
                    self.assertEqual(w.latest, path)

    def test_split_export_adds_only_visible_tracks_and_preserves_the_ensemble(self):
        w = self.w
        w.mode_buttons["split"].click()
        self.assertFalse(w.include_tracks.isHidden())
        self.assertFalse(w.include_tracks.isChecked())
        w.edit_track.setCurrentIndex(1)
        w.in_frame.click()
        w.tab.setChecked(True)
        self.select("reader", -1)
        self.select("mix", "solo")
        self.select("solo_track", 1)
        self.c["cuts"] = {"2": [3, "hero"]}
        self.c["cut_modes"] = {"2": "stage"}
        w.recut()
        with TemporaryDirectory() as td, patch.object(w, "render_jobs") as export:
            path = Path(td) / "合奏.mp4"
            with patch.object(w, "destination", return_value=path):
                w.render()
                export.assert_called_once_with([(w.d, path)])
                w.include_tracks.click()
                w.render()
            first, *tracks = export.call_args.args[0]
            self.assertEqual(first, (w.d, path))
            self.assertEqual(self.c["cut_modes"], {"2": "stage"})
            self.assertEqual((self.c["mode"], self.c["reader"], w.d.solo_track), ("split", -1, 1))
            self.assertEqual([s.cfg["track"] for s, _ in tracks], [0, 2, 3])
            self.assertEqual(len({p for _, p in tracks}), 3)
            for scene, output in tracks:
                self.assertEqual(output.parent.parent, path.parent)
                self.assertEqual(output.suffix, ".mp4")
                self.assertEqual((scene.cfg["mode"], scene.cfg["mix"]), ("single", "solo"))
                self.assertEqual(scene.cfg["reader"], scene.cfg["track"])
                self.assertEqual(scene.solo_track, scene.cfg["track"])
                self.assertFalse(scene.cfg["cuts"] or scene.cfg["cut_modes"])

    def test_split_export_option_is_independent_and_resets_on_open(self):
        w = self.w
        w.mode_buttons["split"].click()
        w.include_tracks.click()
        with TemporaryDirectory() as td, patch.object(w, "render_jobs") as export:
            with patch.object(w, "destination", return_value=None):
                w.render()
                export.assert_not_called()
            path = Path(td) / "合奏.mp4"
            with patch.object(w, "destination", return_value=path):
                for mode in ("stage", "single"):
                    w.mode_buttons[mode].click()
                    self.assertTrue(w.include_tracks.isHidden())
                    self.assertFalse(w.separate.isChecked())
                    w.render()
                    export.assert_called_once_with([(w.d, path)])
                    export.reset_mock()
        w.mode_buttons["split"].click()
        w.include_tracks.setChecked(True)
        w.install((None, Concert(self.song, settings(self.song))))
        self.assertFalse(w.include_tracks.isChecked())

    def test_ensemble_exports_one_file_even_after_separate_was_checked(self):
        w = self.w
        w.separate.setChecked(True)
        w.mode_buttons["stage"].click()
        self.assertFalse(w.separate.isEnabled())
        self.c["cuts"] = {"2": [0, "neck"]}
        self.c["cut_modes"] = {"2": "split"}
        w.recut()
        w.goto(2)
        self.assertIn("分区合奏", w.shot.text())
        with patch.object(w, "render_jobs") as export:
            with patch.object(w, "destination", return_value=Path("band.mp4")):
                w.render()
            self.assertEqual(export.call_args.args[0], [(w.d, Path("band.mp4"))])
            w.mode_buttons["single"].click()
            self.assertTrue(w.separate.isChecked())
            with patch.object(studio.QFileDialog, "getExistingDirectory", return_value="."):
                w.render()
            scenes = [d for d, _ in export.call_args.args[0]]
            self.assertEqual([d.cfg["track"] for d in scenes], [0, 1, 2, 3])
            self.assertTrue(all(not d.cfg["cut_modes"] for d in scenes))


if __name__ == "__main__":
    main()
