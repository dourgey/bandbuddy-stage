"""GPU export frames. All GL calls stay on the thread owning the WGL context."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import moderngl as gl

from optics import VERT

# Reproduce FFmpeg's two-frame RGBA tmix, including rounding odd sums upwards.
# texelFetch keeps row order and pixel coordinates unchanged for both consumers.
MERGE = """#version 330
uniform sampler2D first, second;
out vec4 color;
void main(){
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec4 a = round(texelFetch(first, p, 0) * 255.);
    vec4 b = round(texelFetch(second, p, 0) * 255.);
    color = floor((a + b + 1.) * .5) / 255.;
}
"""


class FrameError(RuntimeError):
    """An export-only GPU operation failed. The caller can retry the legacy path."""


def _write_all(pipe, pixels):
    view = memoryview(pixels)
    while view:
        count = pipe.write(view)
        if not count:
            raise BrokenPipeError("编码器未接收画面")
        view = view[count:]


class FrameStream:
    """Draw once per output frame. Use the texture directly or call send() for FFmpeg."""

    def __init__(self, engine, fine):
        self.engine = engine
        self.ctx = engine.ctx
        self.fine = fine
        self.resources = ExitStack()
        self.frame_bytes = 4 * engine.size[0] * engine.size[1]
        self.capacity = max(2, min(4, (64 << 20) // self.frame_bytes))
        self.free = []
        self.pending = deque()
        self.writes = deque()
        self.writer = None
        self.pipe = None

    def _keep(self, obj):
        self.resources.callback(obj.release)
        return obj

    def _target(self):
        tex = self._keep(self.ctx.texture(self.engine.size, 4, dtype="f1"))
        return self._keep(self.ctx.framebuffer(tex))

    def _check(self):
        error = self.ctx.error
        if error != "GL_NO_ERROR":
            raise FrameError(f"导出帧缓冲异常 {error}")

    def __enter__(self):
        try:
            self.target = self._target()
            if self.fine:
                self.exposures = [self._target(), self._target()]
                program = self._keep(self.ctx.program(vertex_shader=VERT, fragment_shader=MERGE))
                program["first"].value = 0
                program["second"].value = 1
                self.merge = self._keep(self.ctx.vertex_array(program, []))
            self._check()
        except (gl.Error, MemoryError, FrameError) as exc:
            self.resources.close()
            raise FrameError("无法准备 GPU 输出缓冲") from exc
        return self

    def draw(self, concert, instant, fps):
        """Return an RGBA8 texture framebuffer, valid until the next draw. No readback."""
        if self.fine:
            end = concert.shot_at(instant).end
            for i, target in enumerate(self.exposures):
                t = min(instant + i * 0.5 / fps, end - 1e-7)
                self.engine.draw(concert, t, target, score_time=instant)
            self.target.use()
            self.ctx.enable_only(0)
            for i, target in enumerate(self.exposures):
                target.color_attachments[0].use(i)
            self.merge.render(vertices=3)
        else:
            self.engine.draw(concert, instant, self.target, score_time=instant)
        self._check()
        return self.target

    def _start_writer(self, pipe):
        # No host staging memory or worker is needed for direct GPU encoders.
        self.pipe = pipe
        self.writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="StagePipe")
        for _ in range(self.capacity):
            try:
                buffer = self._keep(self.ctx.buffer(reserve=self.frame_bytes, dynamic=True))
                self._check()
            except (gl.Error, MemoryError, FrameError):
                # An adapter may have enough space only for a smaller ring.
                # With no PBO, feed the same GPU-composited frames synchronously.
                self.ctx.clear_errors()
                break
            self.free.append(buffer)

    def _enqueue(self, pixels):
        # Bound host memory even if the encoder is slower than the renderer.
        while self.writes and (self.writes[0].done() or len(self.writes) >= self.capacity):
            self.writes.popleft().result()
        self.writes.append(self.writer.submit(_write_all, self.pipe, pixels))

    def _drain_one(self):
        buffer = self.pending.popleft()
        pixels = buffer.read()
        self._check()
        self._enqueue(pixels)
        self.free.append(buffer)

    def send(self, pipe):
        """Stage the most recent frame. FFmpeg receives one RGBA image per frame."""
        if self.writer is None:
            self._start_writer(pipe)
        if not self.free:
            self._enqueue(self.target.read(components=4, alignment=1))
            self._check()
            return
        buffer = self.free.pop()
        self.target.read_into(buffer, components=4, alignment=1)
        self._check()
        self.pending.append(buffer)
        if not self.free:
            self._drain_one()

    def finish(self):
        """Deliver the tail in order. The caller owns and closes the pipe."""
        while self.pending:
            self._drain_one()
        while self.writes:
            self.writes.popleft().result()

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.finish()
        finally:
            if self.writer:
                self.writer.shutdown(wait=False, cancel_futures=True)
            try:
                self.engine.out.use()
            finally:
                self.resources.close()
        if isinstance(exc, (gl.Error, MemoryError)):
            raise FrameError("GPU 画面传输失败") from exc
