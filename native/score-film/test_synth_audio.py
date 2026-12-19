"""Offline synth checks. No sound device or external scores."""

from io import BytesIO
import unittest

import numpy as np
import soundfile as sf

from concert import BANK
from soundtrack import RATE, _events, _track, render


def synth(notes, **settings):
    track = dict(kind="synth", notes=notes, **settings)
    return _track(None, track, "synth", _events(track), 0, RATE)


class SynthAudioTests(unittest.TestCase):
    def test_polyphonic_pitch_and_width(self):
        notes = [dict(midi=midi, start=0.0, end=0.8) for midi in (60, 64, 67)]
        stereo = synth(notes, program=27)
        self.assertGreater(stereo[:480].std(), 0.04)  # audible within 10 ms
        self.assertGreater((stereo[:, 0] - stereo[:, 1]).std(), 0.008)
        mono = stereo.mean(axis=1)
        self.assertGreater(mono.std(), stereo.std() * 0.75)
        power = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
        for hz in (262, 330, 392):
            self.assertGreater(power[hz - 2 : hz + 3].max(), power.max() * 0.32)
        np.testing.assert_allclose(stereo, sum(synth([n]) for n in notes), atol=2e-7)

    def test_articulation_and_mix_controls(self):
        n = dict(midi=69, start=0.125, end=0.32, dyn=4)
        x = synth([n], drive=0.0)
        self.assertFalse(x[: RATE // 8].any())
        self.assertGreater(x[6500:7800].std(), 1.6 * x[13500:15000].std())
        self.assertGreater(x[22000:24000].std(), 0.001)  # delay survives release
        self.assertFalse(x[40000:].any())
        np.testing.assert_array_equal(x, synth([n], drive=1.0))
        np.testing.assert_allclose(x * 0.5, synth([n], volume=0.25))
        self.assertFalse(synth([n], pan=-1)[:, 1].any())
        self.assertFalse(synth([dict(n, velocity=0)]).any())
        self.assertLess(synth([dict(n, dyn=1)]).std(), x.std())
        self.assertGreater(synth([dict(n, velocity=1)]).std(), x.std())

    def test_program_changes_and_fast_retriggers(self):
        notes = [
            dict(midi=64, start=i * 0.055, end=i * 0.055 + 0.041, program=p)
            for i, p in enumerate((0, 7, 27, 80, 81, 87, 88, 95, 96, 103))
        ]
        x = synth(notes, measures=[dict(bpm=135)])
        self.assertTrue(np.isfinite(x).all())
        self.assertLess(np.abs(np.diff(x, axis=0)).max(), 0.1)
        for n in notes:
            i = round(n["start"] * RATE)
            self.assertGreater(x[i + 450 : i + 1620].std(), 0.01)
        n = dict(midi=69, start=0.0, end=0.5)
        self.assertLess(synth([n], program=88)[:480].std(), 0.2 * synth([n], program=27)[:480].std())

    @unittest.skipUnless((BANK / "index.json").is_file(), "Set BB_STAGE_BANK to a prepared sample bank")
    def test_seek_across_chunk_and_offline_band_mix(self):
        def wav(tracks, start, end):
            buf = BytesIO()
            render(tracks, start, end, BANK, buf)
            buf.seek(0)
            x, rate = sf.read(buf, dtype="float32")
            self.assertEqual(rate, RATE)
            self.assertEqual(x.shape, (round((end - start) * RATE), 2))
            self.assertLess(np.abs(x).max(), 0.51)
            return x

        keys = dict(
            kind="synth",
            program=27,
            notes=[
                dict(midi=64, start=0.0, end=10.04),
                dict(midi=67, start=9.83, end=10.04),
                dict(midi=69, start=10.0, end=10.28),
            ],
        )
        drums = dict(kind="drums", notes=[dict(midi=38, start=10.02, end=10.12)])
        full = wav([keys], 0, 11)
        start, end = 9.748, 10.81
        solo = wav([keys], start, end)
        ref = full[round(start * RATE) : round(end * RATE)]
        np.testing.assert_allclose(solo[64:-4320], ref[64:-4320], atol=2 / 32768)
        band = wav([keys, drums], start, end)
        self.assertGreater((band - solo).std(), 0.01)
        self.assertGreater((band - wav([drums], start, end)).std(), 0.01)


if __name__ == "__main__":
    unittest.main()
