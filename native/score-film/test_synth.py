"""Small GP7 fixtures covering keyboard routing, project migration and live edits."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import studio
from concert import ASSETS, Concert, executable, load_project, read_score, save_project, settings
from finishes import FINISHES
from synth_keys import contact, key_motion
from test_playback import BlankEngine

GENERATOR = r"""
import fs from 'node:fs'
const a = await import(process.argv[1])
const reader = new a.importer.AlphaTexImporter()
const lead = '\\track "Lead 1" \\instrument 81 \\ts 4 4 :4 c#5 c#4 d4 g#4 | :2 a4 r |'
for (const [i, parts] of [
  [
    '\\track "Guitar" \\instrument 29 \\ts 4 4 :2 2.3 4.3 | :1 5.2 |',
    lead,
    '\\track "Bass" \\instrument 33 \\ts 4 4 :2 0.4 2.4 | :1 3.4 |',
    '\\track "合成器" \\instrument 27 \\ts 4 4 :4 14.2 11.4 12.4 13.3 | :2 14.3 r |',
  ],
  [lead],
].entries()) {
  reader.initFromString('\\title "Band" \\tempo 120 . ' + parts.join(' '), new a.Settings())
  const score = reader.readScore()
  fs.writeFileSync(process.argv[2+i], new a.exporter.Gp7Exporter().export(score))
}
"""


class SynthTests(TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.source = Path(folder.name) / "合奏.gp"
        keys = cls.source.with_name("独奏.gp")
        module = (ASSETS / "vendor" / "alphaTab.js").as_uri()
        subprocess.run(
            [executable("node"), "--input-type=module", "-e", GENERATOR, module, cls.source, keys],
            check=True,
        )
        cls.song = read_score(cls.source)
        cls.keys = read_score(keys)

    def test_name_overrides_guitar_program_and_new_parts_append_last(self):
        tracks = self.song["tracks"]
        self.assertEqual(
            [(t["id"], t["kind"]) for t in tracks],
            [(0, "guitar"), (3, "synth"), (2, "bass"), (1, "synth")],
        )
        self.assertEqual((tracks[1]["name"], tracks[1]["program"]), ("合成器", 27))
        self.assertEqual([t["kind"] for t in self.keys["tracks"]], ["synth"])
        self.assertEqual(self.keys["omitted"], [])
        for song in (self.keys, self.song):
            scene = Concert(song, settings(song))
            for i, part in enumerate(scene.parts):
                if part.kind == "synth":
                    self.assertEqual(scene.cfg["models"][i], "nord")
                    self.assertEqual(scene.audio_parts()[i]["drive"], 0)
                    self.assertEqual([n["midi"] for n in part.notes], [73, 61, 62, 68, 69])

    def test_old_tab_project_keeps_cues_and_existing_track_slots(self):
        old = dict(
            settings(self.song),
            models=["lp", "prs", "bass"],
            drives=[54, 90, 16],
            finishes=[{"lp": "cherry"}, {"prs": "whale"}, {"bass": "surf"}],
            visible=[0, 1, 2],
            track=1,
            reader=1,
            mix="solo",
            cuts={"1": [1, "macro"], "2": [2, "body"]},
        )
        path = self.source.with_suffix(".bbstage")
        for paints in (True, False):
            if not paints:
                old.pop("finishes")
            save_project(path, self.source, old)
            _, song, cfg = load_project(path)
            self.assertEqual(cfg["models"], ["lp", "nord", "bass", "nord"])
            self.assertEqual(cfg["drives"], [54, 0, 16, 0])
            expected = [{"lp": "cherry"}, {}, {"bass": "surf"}, {}] if paints else [{}] * 4
            self.assertEqual(cfg["finishes"], expected)
            for field in ("visible", "track", "reader", "cuts"):
                self.assertEqual(cfg[field], old[field])
            self.assertEqual(Concert(song, cfg).audio_parts()[0]["name"], "合成器")

    def test_model_switch_keeps_audio_and_round_trips_each_panel(self):
        app = QApplication.instance() or QApplication([])
        errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda _, e, tb: errors.append(e)))
        self.enterContext(patch.object(studio, "Engine", BlankEngine))
        window = studio.Studio()
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.editor.setEnabled(True)
        scene = Concert(self.song, dict(settings(self.song), track=1))
        window.install((self.source, scene))
        app.processEvents()
        sound = window.sound_id()
        audio = scene.audio_parts()
        self.assertFalse(window.drive.isEnabled())
        self.assertEqual(window.model.currentData(), "nord")
        self.assertTrue(window.model.isEnabled())
        for model, color in (("nord", "wine"), ("synth", "night")):
            window.model.setCurrentIndex(window.model.findData(model))
            self.assertEqual(scene.cfg["models"][1], model)
            self.assertEqual(window.finish_label.text(), "面板配色")
            window.paints[list(FINISHES[model]).index(color)].click()
            self.assertEqual(window.finish_name.text(), FINISHES[model][color])
            self.assertEqual(window.sound_id(), sound)
            self.assertEqual(scene.audio_parts(), audio)
        path = self.source.with_suffix(".bbstage")
        save_project(path, self.source, scene.cfg)
        _, _, cfg = load_project(path)
        self.assertEqual(cfg["models"][1], "synth")
        self.assertEqual(cfg["finishes"][1], {"nord": "wine", "synth": "night"})
        window.model.setCurrentIndex(window.model.findData("nord"))
        self.assertEqual(window.finish_name.text(), FINISHES["nord"]["wine"])
        self.assertFalse(errors, errors)

    def test_key_press_release_and_retrigger_are_seekable(self):
        notes = [dict(midi=k, start=1, end=1.3) for k in (60, 61)]
        for model in ("nord", "synth"):
            self.assertFalse(key_motion(0.97, notes, model))
            pressed = key_motion(1.02, notes, model)
            self.assertEqual(set(pressed), {60, 61})
            for key, (angle, glow) in pressed.items():
                self.assertLess(contact(key, angle, model)[2], contact(key, 0, model)[2])
                self.assertGreater(glow, key_motion(1.25, notes, model)[key][1])
            self.assertFalse(key_motion(1.42, notes, model))
            replay = notes + [dict(midi=60, start=1.3, end=1.6)]
            self.assertGreater(key_motion(1.34, replay, model)[60][1], 0.5)
            self.assertEqual(key_motion(1.02, replay, model), pressed)
