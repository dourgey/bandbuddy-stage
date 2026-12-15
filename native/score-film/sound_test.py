"""Run with: python sound_test.py path/to/bank. No real song is required."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

from soundtrack import RATE, render

BANK = Path(__file__).with_name("bank")


class SoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (BANK / "index.json").exists():
            raise unittest.SkipTest("Pass a prepared bank directory to sound_test.py")

    def audio(self, tracks, start=0, end=1.8):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "audio.wav"
            progress = []
            render(tracks, start, end, BANK, output, progress.append)
            self.assertEqual(progress, sorted(progress))
            self.assertEqual((progress[0], progress[-1]), (0, 1))
            self.assertEqual(sf.info(output).subtype, "PCM_16")
            x, rate = sf.read(output, dtype="float32")
            self.assertEqual(rate, RATE)
            self.assertEqual(x.shape, (round((end - start) * RATE), 2))
            self.assertLess(np.max(np.abs(x)), 0.51)
            return x

    def test_pitch_bend_and_drive(self):
        note = dict(midi=69, start=0.2, end=1.6, string=1, fret=5, sourceId=2)
        note["bend"] = [dict(at=t, semitones=s) for t, s in [(0, 0), (0.3, 0), (0.6, 2), (1, 2)]]
        guitar = dict(kind="guitar", notes=[note], drive=0)
        clean = self.audio([guitar])
        guitar["drive"] = 0.8
        driven = self.audio([guitar])
        self.assertGreater(np.std(clean - driven), 0.01)
        for x in (clean, driven):
            self.assertFalse(np.any(x[: round(0.2 * RATE)]))
            for second, hz in ((0.28, 440), (1.19, 493.88)):
                y = x[round(second * RATE) : round((second + 0.26) * RATE), 0]
                spectrum = np.abs(np.fft.rfft(y * np.hanning(len(y)), n=RATE))
                self.assertAlmostEqual(float(np.argmax(spectrum)), hz, delta=3)

    def test_carry_across_seek_and_chunk(self):
        tracks = [
            dict(kind="guitar", notes=[dict(midi=61, start=0.1, end=12, vibrato=True)]),
            dict(kind="bass", notes=[dict(midi=37, start=9.42, end=11)]),
            dict(
                kind="drums",
                notes=[
                    dict(midi=m, start=t, end=t + 0.1)
                    for m, t in [(46, 9.77), (42, 9.94), (36, 10), (38, 10.2)]
                ],
            ),
        ]
        x = self.audio(tracks, 0, 12)
        start, end = 9.123, 11.351
        y = self.audio(tracks, start, end)
        delta = y - x[round(start * RATE) : round(end * RATE)]
        self.assertLess(np.max(np.abs(delta[64:-4320])), 2 / 32768)
        self.assertGreater(y.std(), 0.02)

    def test_silence(self):
        self.assertFalse(np.any(self.audio([], 0.9, 1.012345)))

    def test_cancel(self):
        def cancel(value):
            if value > 0:
                raise InterruptedError

        with TemporaryDirectory() as folder:
            with self.assertRaises(InterruptedError):
                render([], 0, 22, BANK, Path(folder) / "cancel.wav", cancel)


if __name__ == "__main__":
    BANK = Path(sys.argv.pop(1))
    if not (BANK / "index.json").exists():
        sys.exit(f"Missing bank at {BANK}")
    unittest.main()
