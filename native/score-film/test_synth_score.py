"""Keyboard notation and piano-roll previews from two equivalent GP parts."""

from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import numpy as np

from concert import ASSETS, Part, executable, read_score
from floating_score import engrave
from original_score import page_for
from stage_fonts import FACE

GENERATOR = r"""
import fs from 'node:fs'
const a = await import(process.argv[1])
const examples = [
  '\\instrument 27 \\ts 4 4 :4 14.2 11.4 12.4 13.3 | :2 14.3 r |',
  '\\instrument 81 \\ts 4 4 :4 c#5 c#4 d4 g#4 | :2 a4 r |'
]
for (const [i, notes] of examples.entries()) {
  const reader = new a.importer.AlphaTexImporter()
  reader.initFromString('\\title "Lead" \\tempo 120 . ' + notes, new a.Settings())
  const score = reader.readScore()
  score.tracks[0].name = 'Synth'
  score.tracks[0].staves[0].showTablature = false
  fs.writeFileSync(process.argv[2+i], new a.exporter.Gp7Exporter().export(score))
}
"""


class KeyboardScoreTest(TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            files = [Path(folder) / name for name in ("frets.gp", "keys.gp")]
            module = (ASSETS / "vendor" / "alphaTab.js").as_uri()
            subprocess.run(
                [executable("node"), "--input-type=module", "-e", GENERATOR, module, *files], check=True
            )
            cls.frets, cls.keys = [Part(read_score(file)["tracks"][0]) for file in files]

    def test_same_concert_pitch_for_guitar_patch_and_keyboard(self):
        positions = []
        for part in (self.frets, self.keys):
            self.assertEqual(part.kind, "synth")
            self.assertEqual([n["midi"] for n in part.notes], [73, 61, 62, 68, 69])
            page = page_for(part, part.bars[0], "original")
            self.assertIn("&#57424;", page["svg"])  # treble clef
            self.assertNotIn("&#57453;", page["svg"])  # TAB clef
            heads = re.findall(r'translate\([\d.]+ ([\d.]+)\)"[^>]*><text [^>]*>&#57508;', page["svg"])
            self.assertEqual(len(heads), 4)
            positions.append([round(float(y) - page["top"], 1) for y in heads])
            alt = page_for(part, part.bars[0], "standard")
            if part is self.frets:
                self.assertIn("&#57453;", alt["svg"])
                self.assertIn(">14</text>", alt["svg"])
            else:
                self.assertIs(alt, page)
        self.assertEqual(*positions)

    def test_floating_roll_fallback_tracks_pitch_and_note_length(self):
        part = Part(dict(self.keys.data, tuning=[], engraved={}))
        roll, at = engrave(part, 0, 0, (960, 160), FACE, "original")
        simple, _ = engrave(part, 0, 0, (960, 160), FACE, "simple")
        self.assertEqual(roll.tobytes(), simple.tobytes())
        alpha = np.asarray(roll)[:, :, 3]
        self.assertGreater((alpha == 0).mean(), 0.75)
        self.assertLess(at(0), at(1))
        self.assertAlmostEqual(at(1), (at(0) + at(2)) / 2)
        rows = [np.flatnonzero(alpha[:, round(at(t) * 960)] > 220) for t in (0.25, 0.75)]
        self.assertTrue(all(len(r) for r in rows))
        self.assertLess(rows[0].max(), rows[1].min())
        rest, at = engrave(part, 0, 1, (960, 160), FACE)
        alpha = np.asarray(rest)[:, :, 3]
        self.assertGreater(alpha[:, round(at(2.8) * 960)].max(), 220)
        self.assertLess(alpha[:, round(at(3.2) * 960)].max(), 120)

    def test_pinned_roll_keeps_sustained_chords_across_bar_line(self):
        from optics import ScoreStrip

        notes = [dict(start=1.5, end=2.6, midi=k) for k in (60, 64, 67)]
        part = Part(dict(self.keys.data, notes=notes, tuning=[]))
        scene = SimpleNamespace(
            parts=[part], cfg={"notation": "simple", "last": 2}, song={}, bar_at=lambda t: int(t // 2)
        )
        strip = ScoreStrip(Mock(), (1280, 720))
        shot = SimpleNamespace(track=0)
        self.assertLess(strip.update(scene, shot, 1.8), 0.5)
        x = strip.update(scene, shot, 2.25)
        self.assertLess(x, strip.update(scene, shot, 2.6))
        self.assertEqual(strip.tex.write.call_count, 2)
        frame = np.frombuffer(strip.tex.write.call_args.args[0], np.uint8).reshape(strip.height, 1280, 4)
        notes = frame[round(strip.height * 0.3) :, round(x * 1280), 3] > 220
        self.assertEqual(np.count_nonzero(np.diff(notes.astype(int)) == 1), 3)
