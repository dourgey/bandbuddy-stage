"""Coverage for the direct texture and the piped export path."""

import io
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import moderngl as gl
import numpy as np

from gpu_frames import FrameError, FrameStream, _write_all


class WriteTest(unittest.TestCase):
    def test_short_writes(self):
        class ShortPipe(io.BytesIO):
            def write(self, pixels):
                return super().write(pixels[:3])

        stream = ShortPipe()
        _write_all(stream, b"01234567")
        self.assertEqual(stream.getvalue(), b"01234567")
        with self.assertRaises(BrokenPipeError):
            _write_all(SimpleNamespace(write=lambda _: 0), b"abc")


@unittest.skipUnless(os.getenv("BB_STAGE_TEST_GL") == "1", "requires WGL")
class FrameStreamTests(unittest.TestCase):
    def setUp(self):
        self.ctx = gl.create_standalone_context(require=330)
        self.addCleanup(self.ctx.release)
        self.size = (256, 256)
        out = self.ctx.simple_framebuffer(self.size, components=4)
        self.addCleanup(out.release)
        self.calls = []
        self.engine = SimpleNamespace(ctx=self.ctx, out=out, size=self.size, draw=self.draw)
        self.scene = SimpleNamespace(shot_at=lambda t: SimpleNamespace(end=2))
        self.samples = np.indices(self.size, dtype=np.uint8)

    def draw(self, scene, t, target, score_time):
        self.calls.append((t, score_time))
        sample = self.samples[int(t > score_time)] + int(score_time * 10)
        target.color_attachments[0].write(np.repeat(sample, 4))

    def test_texture_only_and_exact_rounding_at_cut(self):
        with FrameStream(self.engine, True) as stream:
            t = 1.99
            with (
                patch.object(stream.target, "read", side_effect=AssertionError),
                patch.object(stream.target, "read_into", side_effect=AssertionError),
            ):
                output = stream.draw(self.scene, t, 30)
            self.assertIsNone(stream.writer)
            self.assertIsInstance(output.color_attachments[0], gl.Texture)
            self.assertEqual(self.calls, [(t, t), (2 - 1e-7, t)])
            expected = ((self.samples + 19).sum(axis=0) + 1) // 2
            self.assertEqual(output.read(components=4), np.repeat(expected.astype("u1"), 4).tobytes())
        self.assertEqual(self.ctx.error, "GL_NO_ERROR")

    def test_pipe_order_and_small_tail(self):
        with FrameStream(self.engine, False) as stream:
            pipe = io.BytesIO()
            expected = bytearray()
            for i in range(11):
                stream.draw(self.scene, i / 10, 30)
                stream.send(pipe)
                expected.extend(np.repeat(self.samples[0] + i, 4))
            stream.finish()
            self.assertEqual(pipe.getvalue(), expected)
        self.assertFalse(pipe.closed)
        self.assertEqual(self.ctx.error, "GL_NO_ERROR")

    def test_no_pbos_and_broken_pipe(self):
        with FrameStream(self.engine, False) as stream:
            pipe = io.BytesIO()
            frame = stream.draw(self.scene, 0, 30)
            with patch.object(self.ctx, "buffer", side_effect=gl.Error):
                stream.send(pipe)
            stream.finish()
            self.assertEqual(frame.read(components=4), pipe.getvalue())
        with self.assertRaises(BrokenPipeError):
            with FrameStream(self.engine, False) as stream:
                stream.draw(self.scene, 0, 30)
                stream.send(SimpleNamespace(write=lambda _: 0))
                stream.finish()
        self.assertEqual(self.ctx.error, "GL_NO_ERROR")

    def test_memory_pressure_requests_legacy_path(self):
        with patch.object(self.ctx, "texture", side_effect=MemoryError):
            with self.assertRaises(FrameError):
                with FrameStream(self.engine, True):
                    self.fail("Expected a fallback to the legacy exporter")
        self.assertEqual(self.ctx.error, "GL_NO_ERROR")
