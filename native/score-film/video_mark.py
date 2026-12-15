from contextlib import ExitStack
from math import ceil
from random import SystemRandom

import moderngl as gl
from PIL import Image, ImageDraw, ImageFilter, ImageFont

TEXT = "Powered by Bandbuddy Stage."

VERT = """#version 330
uniform vec4 rect;
out vec2 uv;
void main() {
    uv = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    gl_Position = vec4(2.0 * (rect.xy + uv * rect.zw) - 1.0, 0.0, 1.0);
}
"""

FRAG = """#version 330
uniform sampler2D ink;
uniform float opacity;
in vec2 uv;
out vec4 color;
void main() {
    vec2 m = texture(ink, uv).rg;
    float shadow = m.g * (1.0 - m.r);
    color = opacity * vec4(m.r * vec3(1., .98, .94), m.r + shadow);
}
"""


def placement(count, fps):
    rng = SystemRandom()
    span = max(1, min(round(rng.uniform(3.8, 6.0) * fps), round(count * rng.uniform(0.24, 0.38))))
    margin = min((count - span) // 2, ceil(count * 0.21))
    start = rng.randint(margin, count - span - margin)
    return start, span, rng.choice((False, True))


def _image(face, size):
    font = ImageFont.truetype(face, size)
    x, y, r, b = font.getbbox(TEXT)
    pad = max(4, size // 3)
    mask = Image.new("L", (r - x + 2 * pad, b - y + 2 * pad))
    ImageDraw.Draw(mask).text((pad - x, pad - y), TEXT, font=font, fill=255)
    shadow = mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(size * 0.085))
    return Image.merge("LA", (mask, shadow))


class VideoMark:
    def __init__(self, engine, concert):
        self.start = concert.start
        self.fps = concert.cfg["fps"]
        count = max(1, ceil(concert.duration * self.fps - 1e-6))
        self.first, self.span, right = placement(count, self.fps)
        self.fade = min(round(0.38 * self.fps), self.span // 4)
        self.ctx = ctx = engine.ctx
        w, h = engine.size
        image = _image(engine.strip.face, max(14, round(min(w, h) * 0.022)))
        dx, dy = round(w * 0.034), round(h * 0.04)
        left = w - dx - image.width if right else dx
        with ExitStack() as resources:
            self.tex = ctx.texture(image.size, 2, image.tobytes(), alignment=1)
            resources.callback(self.tex.release)
            self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
            resources.callback(self.prog.release)
            self.prog["rect"].value = (left / w, dy / h, image.width / w, image.height / h)
            self.prog["ink"].value = 0
            self.vao = ctx.vertex_array(self.prog, [])
            resources.callback(self.vao.release)
            self.resources = resources.pop_all()

    def draw(self, time):
        frame = round((time - self.start) * self.fps) - self.first
        if not 0 <= frame < self.span:
            return
        u = min(1.0, min(frame + 1, self.span - frame) / (self.fade + 1))
        self.prog["opacity"].value = 0.80 * u * u * (3 - 2 * u)
        self.tex.use(0)
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func = gl.ONE, gl.ONE_MINUS_SRC_ALPHA
        self.vao.render(mode=gl.TRIANGLE_STRIP, vertices=4)
        self.ctx.disable(gl.BLEND)

    def release(self):
        self.resources.close()
