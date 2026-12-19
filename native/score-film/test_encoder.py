"""Export route selection, recovery, timestamps and frame transport."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main, skipUnless
from unittest.mock import patch, MagicMock
import io
import os
import subprocess

import encoder
from concert import HIDE, executable
from gpu_frames import FrameError
from nvenc_bridge import DirectError, DirectEncoder, available


class ExportTest(TestCase):
    def setUp(self):
        self.scene = SimpleNamespace(
            cfg=dict(shape="wide", height=1080, quality="max", fps=30, mix="band", mode="single", track=0)
        )
        self.engine = MagicMock(gpu="NVIDIA GeForce")
        self.enterContext(patch.object(encoder, "Engine", return_value=self.engine))
        self.enterContext(patch.object(encoder, "executable", return_value="ffmpeg"))
        self.probe = self.enterContext(patch.object(encoder, "_supported", return_value=True))
        self.attempt = self.enterContext(patch.object(encoder, "_attempt"))
        self.enterContext(patch.object(encoder, "available", return_value=True))

    def run_export(self):
        encoder.encode(self.scene, "stage.mp4", None, MagicMock(), None)
        self.engine.close.assert_called_once()
        return [(a.args[2][1] if a.args[2] else "direct", a.args[-1]) for a in self.attempt.call_args_list]

    def test_direct_takes_priority(self):
        self.assertEqual(self.run_export(), [("direct", False)])
        self.probe.assert_not_called()

    def test_fallback_does_not_depend_on_manufacturer_alone(self):
        self.attempt.side_effect = [DirectError(), FrameError(), encoder.CodecError(), None]
        self.probe.side_effect = [True, False, False]
        self.assertEqual(
            self.run_export(),
            [("direct", False), ("h264_nvenc", False), ("h264_nvenc", True), ("libx264", True)],
        )

    def test_adapter_preference_and_real_codec_probe(self):
        for gpu, expected in (("Intel UHD Graphics", "h264_qsv"), ("Radeon RX", "h264_amf")):
            first = next(encoder._codecs("ffmpeg", gpu, (2160, 3840), 60, True))
            self.assertEqual(first[1], expected)
            self.assertEqual(self.probe.call_args.args[1:3], ((2160, 3840), 60))

    def test_cancel_keeps_the_original_output(self):
        self.scene.cfg["mix"] = "mute"
        self.attempt.side_effect = InterruptedError()
        with TemporaryDirectory() as td:
            file = Path(td) / "test.mp4"
            file.write_bytes(b"original")
            with self.assertRaises(InterruptedError):
                encoder.export(self.scene, file, MagicMock())
            self.assertEqual(file.read_bytes(), b"original")
        self.assertEqual(self.attempt.call_count, 1)
        self.engine.close.assert_called_once()

    def test_cancel_during_mux(self):
        self.scene.cfg["mix"] = "mute"

        def cancel(fraction, _):
            if fraction >= 0.999:
                raise InterruptedError()

        with TemporaryDirectory() as td:
            file = Path(td) / "test.mp4"
            file.write_bytes(b"old")

            def completed(*args):
                args[5].write_bytes(b"new")

            self.attempt.side_effect = completed
            with self.assertRaises(InterruptedError):
                encoder.export(self.scene, file, cancel)
            self.assertEqual(file.read_bytes(), b"old")
            self.assertEqual(list(Path(td).iterdir()), [file])

    def test_shared_band_audio_and_independent_solos(self):
        jobs = [(self.scene, "a"), (self.scene, "b")]
        with patch.object(encoder, "export") as export, patch.object(encoder, "audio") as audio:
            encoder.export_jobs(jobs, MagicMock())
            self.assertEqual(audio.call_count, 1)
            self.assertEqual(export.call_count, 2)
            self.assertEqual(export.call_args_list[0].args[3], audio.call_args.args[1])
            self.assertEqual(export.call_args_list[1].args[3], audio.call_args.args[1])
            self.scene.cfg["mix"] = "solo"
            encoder.export_jobs(jobs, MagicMock(), Path("unused.wav"))
            self.assertIsNone(export.call_args.args[3])


@skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
class DriverTest(TestCase):
    def test_nvenc_transfer_no_host_pixels_and_flush(self):
        from optics import Engine
        import moderngl as gl
        import numpy as np

        e = Engine((320, 180), "high")
        self.addCleanup(e.close)
        if not available(e):
            self.skipTest("NVIDIA WGL context and CUDA bridge required")
        tex = e.ctx.texture(e.size, 4)
        self.addCleanup(tex.release)
        frame = e.ctx.framebuffer(tex)
        self.addCleanup(frame.release)
        colors = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1), (0, 0, 0), (0.5, 0.5, 0.5)]
        for count in [1, 6]:
            bits = io.BytesIO()
            with (
                patch.object(gl.Framebuffer, "read", side_effect=AssertionError("host readback")),
                patch.object(gl.Framebuffer, "read_into", side_effect=AssertionError("host buffer")),
                DirectEncoder(e, 30, True) as enc,
            ):
                for col in colors[:count]:
                    frame.clear(*col, 1)
                    enc.submit(frame, bits)
                enc.finish(bits)
                self.assertEqual(enc.packets, count)
            cmd = [
                executable("ffmpeg"),
                "-v",
                "error",
                "-f",
                "h264",
                "-i",
                "pipe:0",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
            result = subprocess.run(
                cmd, input=bits.getvalue(), capture_output=True, check=True, creationflags=HIDE
            )
            rgb = np.frombuffer(result.stdout, dtype="u1").reshape(count, 180, 320, 3)
            np.testing.assert_allclose(rgb.mean(axis=(1, 2)), np.array(colors[:count]) * 255, atol=4)
        self.assertEqual(e.ctx.error, "GL_NO_ERROR")


if __name__ == "__main__":
    main()
