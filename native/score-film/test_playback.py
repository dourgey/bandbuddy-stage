"""Hidden Qt playback regression tests. BB_STAGE_TEST_GL=1 enables real WGL frames."""

import os
import sys
import time
import traceback
import unittest
from functools import partial
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtMultimedia import QAudioSink
from PySide6.QtWidgets import QApplication

import studio
from concert import BANK, LIGHTS


class MutedSink(QAudioSink):
    """Mute only this player's own output, even when the window changes mixes."""

    def start(self, *args):
        self.setVolume(0.0)
        return super().start(*args)


class BlankEngine:
    gpu = "Test frame buffer"

    def warm_preview(self, concert):
        pass

    def __init__(self, size, quality):
        self.resize(size)

    def resize(self, size):
        self.size = size
        self.pixels = bytes(4 * size[0] * size[1])

    def frame(self, concert, t):
        return self.pixels

    def close(self):
        pass


class PlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.errors = []
        self.enterContext(patch.object(studio, "QAudioSink", MutedSink))
        if os.getenv("BB_STAGE_TEST_GL") != "1":
            self.enterContext(patch.object(studio, "Engine", BlankEngine))
        self.enterContext(
            patch.object(
                sys,
                "excepthook",
                lambda *exc: self.errors.append("".join(traceback.format_exception(*exc))),
            )
        )
        w = self.w = studio.Studio()
        w.error = self.errors.append  # Never block an unattended run with an error dialog.
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        self.addCleanup(self.shutdown)
        w.load(None)
        self.wait_for(lambda: w.job is None)
        self.assertEqual(w.d.song["title"], "Midnight Drive")
        w.last.setValue(8)
        w.goto(2)  # A reset to the beginning would be visible even before the first tick.

    def shutdown(self):
        if not self.w.close():
            self.wait_for(lambda: self.w.job is None)
            self.w.close()
        self.w.deleteLater()
        self.app.processEvents()
        self.assertFalse(self.errors, self.errors)

    def wait_for(self, condition, timeout=20):
        until = time.monotonic() + timeout
        while True:
            self.app.processEvents()
            self.assertFalse(self.errors, self.errors)
            if condition():
                return
            self.assertLess(time.monotonic(), until, self.w.status.text())
            time.sleep(0.005)

    def select(self, box, value):
        index = box.findData(value)
        self.assertGreaterEqual(index, 0, value)
        box.setCurrentIndex(index)
        self.assertEqual(box.currentData(), value)

    def start(self):
        w = self.w
        before = w.t
        w.play()
        self.wait_for(lambda: w.timer.isActive() and w.t > before)
        if w.d.cfg["mix"] != "mute" and not studio.QMediaDevices.defaultAudioOutput().isNull():
            self.assertIsInstance(w.sink, MutedSink)
            self.assertEqual(w.sink.volume(), 0.0)
        self.timer_id = w.timer.timerId()

    def check_running(self, before):
        w = self.w
        self.assertTrue(w.timer.isActive())
        self.assertEqual(w.timer.timerId(), self.timer_id)
        self.assertGreaterEqual(w.t, before)
        self.wait_for(lambda: w.t > before, timeout=2)
        self.assertTrue(w.timer.isActive())

    def visuals(self):
        w = self.w
        for key, value in (
            ("track", 1),
            ("view", "follow"),
            *(("style", style) for style in LIGHTS),
            ("period", 1),
            ("markers", "off"),
            ("markers", "scale"),
            ("markers", "glow"),
            ("shape", "tall"),
            ("shape", "wide"),
        ):
            yield f"{key}={value}", partial(self.select, w.opts[key], value)
        yield "motion", lambda: w.motion.setValue(42)
        yield "tab", w.tab.toggle
        yield "model", lambda: self.select(w.model, "jem")
        yield "jem-paint", w.paints[2].click
        yield "drums", lambda: self.select(w.opts["track"], 3)
        yield "drum-paint", w.paints[3].click

    def test_independent_finish_memory_without_audio_changes(self):
        w = self.w
        key = w.sound_id()
        self.select(w.opts["track"], 0)
        initial = w.model.currentData()
        w.paints[1].click()
        first = w.finish_name.text()
        self.select(w.model, "jem")
        self.assertTrue(w.paints[0].isChecked())
        w.paints[2].click()
        self.select(w.opts["track"], 1)
        self.select(w.model, "jem")
        self.assertTrue(w.paints[0].isChecked())
        self.select(w.opts["track"], 0)
        self.assertTrue(w.paints[2].isChecked())
        self.select(w.model, initial)
        self.assertEqual(first, w.finish_name.text())
        self.assertTrue(w.paints[1].isChecked())
        self.assertEqual(w.sound_id(), key)

    @unittest.skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
    def test_scale_labels_are_sharp_across_film_exposures(self):
        w = self.w
        self.select(w.opts["track"], 0)
        self.select(w.opts["view"], "follow")
        self.select(w.opts["markers"], "scale")
        t = 0.17
        w.engine.frame(w.d, t, score_time=t)
        overlay = w.engine.scale
        self.assertGreater(overlay._count, 0)
        labels = overlay.buf.read()
        w.engine.frame(w.d, t + 1 / 60, score_time=t)
        self.assertEqual(overlay.buf.read(), labels)
        w.engine.frame(w.d, t + 1 / 30, score_time=t + 1 / 30)
        self.assertNotEqual(overlay.buf.read(), labels)
        self.assertEqual(w.engine.ctx.error, "GL_NO_ERROR")

    def test_live_visuals_preserve_audio_and_clock(self):
        w = self.w
        if not (BANK / "index.json").exists():
            self.select(w.opts["mix"], "mute")
        self.start()
        origin, anchor, sink = w.origin, w.anchor, w.sink
        played = sink.processedUSecs() if sink else 0
        for name, change in self.visuals():
            with self.subTest(setting=name):
                before = w.t
                change()
                self.check_running(before)
                self.assertEqual((w.origin, w.anchor), (origin, anchor))
                self.assertIs(w.sink, sink)
        if sink:
            self.assertGreater(sink.processedUSecs(), played)

    def test_manual_cut_selection_preserves_transport_state(self):
        w = self.w
        if not (BANK / "index.json").exists():
            self.select(w.opts["mix"], "mute")
        w.d.cfg["cuts"] = {"3": [1, "neck"], "5": [0, "body"]}
        w.recut()

        def select_cue(bar):
            self.select(w.cues, bar)
            w.cues.activated.emit(w.cues.currentIndex())
            self.app.processEvents()
            self.assertEqual(w.d.bar_at(w.t), bar - 1)

        select_cue(3)
        self.assertFalse(w.timer.isActive())
        self.start()
        for bar in (5, 3):
            select_cue(bar)
            self.assertTrue(w.timer.isActive())
            landed = w.t
            self.wait_for(lambda: w.t > landed, timeout=2)
            self.assertEqual(w.d.bar_at(w.t), bar - 1)

    def test_paused_edits_stay_paused(self):
        w = self.w
        self.select(w.opts["mix"], "mute")
        self.start()
        w.pause()
        before = w.t
        for name, change in self.visuals():
            with self.subTest(setting=name):
                change()
                self.app.processEvents()
                self.assertFalse(w.timer.isActive())
                self.assertEqual(w.t, before)

    @unittest.skipUnless((BANK / "index.json").exists(), "Set BB_STAGE_BANK to a prepared sample bank")
    def test_mix_drive_and_solo_track_keep_playing(self):
        w = self.w
        self.start()
        original = studio.audio
        completed = []

        def render(snapshot, path, progress):
            original(snapshot, path, progress)
            completed.append([(p["name"], p["drive"]) for p in snapshot.audio_parts()])

        self.enterContext(patch.object(studio, "audio", render))
        for key, value in (("mix", "solo"), ("track", 1), ("drive", 38), ("mix", "mute"), ("mix", "band")):
            with self.subTest(setting=key, value=value):
                before = w.t
                if key == "drive":
                    w.drive.setValue(value)
                else:
                    self.select(w.opts[key], value)
                self.check_running(before)
                if value == "solo":
                    # Queue a track change after synthesis completes, but before the
                    # GUI has processed its finished signal. The old solo must not
                    # be cached under the newly selected track.
                    self.wait_for(lambda: w.remix is not None)
                    self.assertTrue(w.remix.wait(10000))
                elif key in ("track", "drive") or value == "band":
                    self.wait_for(lambda: w.remix is None and not w.mix_delay.isActive())
                    self.assertTrue(w.timer.isActive())
                    self.assertEqual(w.audio_key, w.sound_id())
                    self.assertTrue(completed)
                    self.assertEqual(completed[-1], [(p["name"], p["drive"]) for p in w.d.audio_parts()])
                    if not studio.QMediaDevices.defaultAudioOutput().isNull():
                        self.assertIsInstance(w.sink, MutedSink)
                elif value == "mute":
                    self.assertIsNone(w.sink)


if __name__ == "__main__":
    unittest.main()
