from contextlib import ExitStack
from math import ceil
from random import SystemRandom

import moderngl as gl
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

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
    vec3 m = texture(ink, uv).rgb;
    float alpha = m.r + m.b;
    float shadow = m.g * (1.0 - alpha);
    vec3 white = vec3(242., 244., 247.) / 255.;
    vec3 gold = vec3(250., 193., 124.) / 255.;
    color = opacity * vec4(m.r * white + m.b * gold, alpha + shadow);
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


def _brand(face, short_side):
    """Rasterize the editor wordmark once at export resolution, with no background rectangle."""
    scale = short_side / 864
    size = round(178 * scale), round(31 * scale)
    ss = 4
    k = scale * ss

    def run(text, em, x, y, tracking, weight):
        mask = Image.new("L", (size[0] * ss, size[1] * ss))
        draw = ImageDraw.Draw(mask)
        font = ImageFont.truetype(face, round(em * k))
        left, top, _, _ = font.getbbox(text)
        stroke = max(1, round(weight * k))
        pos = x * k - left
        for char in text:
            draw.text((round(pos), round(y * k) - top), char, 255, font=font, stroke_width=stroke)
            pos += font.getlength(char) + tracking * k
        return mask.resize(size, Image.Resampling.LANCZOS)

    title = run("BandBuddy", 19, 6, 6, 0.44, 0.38)
    badge = run("STAGE", 12, 124, 8, 2, 0.25)
    shadow = ImageChops.lighter(title, badge).filter(ImageFilter.GaussianBlur(1.6 * scale))
    return Image.merge("RGB", (title, shadow, badge))


class VideoMark:
    def __init__(self, engine, concert):
        self.start = concert.start
        self.fps = concert.cfg["fps"]
        count = max(1, ceil(concert.duration * self.fps - 1e-6))
        self.first, self.span, right = placement(count, self.fps)
        self.fade = min(round(0.38 * self.fps), self.span // 4)
        self.ctx = ctx = engine.ctx
        w, h = engine.size
        brand = _brand(engine.strip.face, min(w, h))
        image = _image(engine.strip.face, max(14, round(min(w, h) * 0.022)))
        margin = round(min(w, h) * 0.018)
        dx, dy = round(w * 0.034), round(h * 0.04)
        left = w - dx - image.width if right else margin
        if not right:
            dy = margin + brand.height
        with ExitStack() as resources:
            self.brand = ctx.texture(brand.size, 3, brand.tobytes(), alignment=1)
            resources.callback(self.brand.release)
            self.brand_rect = (margin / w, margin / h, brand.width / w, brand.height / h)
            self.tex = ctx.texture(image.size, 2, image.tobytes(), alignment=1)
            resources.callback(self.tex.release)
            self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
            resources.callback(self.prog.release)
            self.rect = (left / w, dy / h, image.width / w, image.height / h)
            self.prog["ink"].value = 0
            self.vao = ctx.vertex_array(self.prog, [])
            resources.callback(self.vao.release)
            self.resources = resources.pop_all()

    def _layer(self, texture, rect, opacity):
        self.prog["rect"].value = rect
        self.prog["opacity"].value = opacity
        texture.use(0)
        self.vao.render(mode=gl.TRIANGLE_STRIP, vertices=4)

    def draw(self, time):
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func = gl.ONE, gl.ONE_MINUS_SRC_ALPHA
        self._layer(self.brand, self.brand_rect, 0.96)
        frame = round((time - self.start) * self.fps) - self.first
        if 0 <= frame < self.span:
            u = min(1.0, min(frame + 1, self.span - frame) / (self.fade + 1))
            self._layer(self.tex, self.rect, 0.80 * u * u * (3 - 2 * u))
        self.ctx.disable(gl.BLEND)

    def release(self):
        self.resources.close()
