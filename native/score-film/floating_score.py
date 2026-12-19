"""Transparent per-track notation. Engrave once per bar, animate the cursor on the GPU."""

from functools import lru_cache
from math import ceil, sqrt

import moderngl as gl
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from drum_staff import draw_staff
from original_score import draw_original, draw_roll


def score_areas(concert, size, tiles):
    """Return top-down pixel rectangles without removing any of the stage."""
    w, h = size
    unit = min(size)
    areas = {}
    style = concert.cfg["notation"]
    detailed = style != "simple"
    if tiles:
        for i, (x, y, width, height) in tiles.items():
            kit = concert.parts[i].kind == "drums"
            band = min(height * 0.345, unit * (0.21 if kit else 0.165), width * 0.24)
            if detailed:
                double = style == "standard" and not kit
                band = min(
                    height * (0.50 if double else 0.417), unit * 0.29, width * (0.35 if double else 0.25)
                )
            band = max(1, round(band))
            areas[i] = (x, y + height - band, width, band)
        return areas

    tracks = concert.visible
    n = len(tracks)
    # Portrait keeps one music stand per row until the notation would become
    # too small. Wide stages fit two columns for the usual four-piece band.
    cols = max(1, min(n, round(sqrt(n * w / (1.72 * h)))))
    rows = ceil(n / cols)
    band = max(1, round(min(0.31 * h / rows, 0.17 * unit, w / (4.5 * cols))))
    if detailed:
        band = max(
            1, round(min((0.42 if style == "standard" else 0.34) * h / rows, 0.24 * unit, w / (3 * cols)))
        )
    for j, track in enumerate(tracks):
        row, col = divmod(j, cols)
        count = min(cols, n - row * cols)
        width = w // cols
        x = (w - count * width) // 2 + col * width
        areas[track] = (x, h - (rows - row) * band, width, band)
    return areas


def lift_camera(cam, band, height):
    """Fit an off-axis projection above the music, keeping the full background."""
    if band:
        ratio = band / height
        cam.vp[1] = (1 - ratio) * cam.vp[1] + ratio * cam.vp[3]


@lru_cache(maxsize=48)
def _font(face, size):
    return ImageFont.truetype(face, max(6, round(size)))


def _tab(image, part, index, face):
    w, h = image.size
    bar = part.bars[index]
    strings = len(part.data["tuning"]) or (4 if part.kind == "bass" else 6)
    draw = ImageDraw.Draw(image)
    gap = h * (0.19 if strings == 4 else 0.665 / max(1, strings - 1))
    top = h * 0.48 - (strings - 1) * gap / 2
    left, right = round(0.10 * w), round(0.96 * w)
    weight = max(1, round(gap * 0.061))
    for row in range(strings):
        y = round(top + row * gap)
        draw.line((left, y, right, y), fill=(239, 243, 250, 155), width=weight)
    bottom = round(top + (strings - 1) * gap)
    for x in (left, right):
        draw.line((x, round(top), x, bottom), fill=(249, 248, 245, 215), width=weight)

    notes = part.onsets(bar["start"], bar["end"])
    # Stretch tightly packed attacks just enough to separate two-digit frets.
    # The cursor uses the same anchors, including silence and the end of the bar.
    times = sorted({bar["start"], bar["end"], *(max(bar["start"], n["start"]) for n in notes)})
    intervals = np.diff(times)
    # Identical widths have aligned downbeats, including four-string bass.
    pad = min(0.045 * w, h * 0.22)
    length = right - left - pad * 2
    size = min(gap * 1.15, length / max(1, len(intervals)) * 0.69)
    gaps = intervals / intervals.sum() * length
    minimum = min(size * 1.53, length / len(intervals))
    if gaps.min() < minimum:
        extra = np.maximum(0, gaps - minimum)
        gaps = minimum + extra * max(0, length - len(gaps) * minimum) / max(1e-6, extra.sum())
    anchors = left + pad + np.r_[0, gaps.cumsum()]
    pos = dict(zip(times, anchors))
    font = _font(face, size)
    stroke = max(1, round(size * 0.09))
    for n in notes:
        row = n["string"] - 1
        if 0 <= row < strings:
            x = pos[max(bar["start"], n["start"])]
            mark = "×" if n.get("dead") else str(n["fret"])
            draw.text(
                (round(x), round(top + row * gap)),
                mark,
                anchor="mm",
                font=font,
                fill="#fffdf7",
                stroke_width=stroke,
                stroke_fill=(14, 15, 22, 228),
            )
    return lambda t: float(np.interp(t, times, anchors)) / w


def engrave(part, track, index, size, face, notation="simple"):
    """Only ink has opacity. The rest of the texture is fully transparent."""
    img = Image.new("RGBA", size)
    cursor = draw_original(img, part, index, 1, notation, floating=True)
    if cursor is None:
        if part.kind == "drums":
            cursor = draw_staff(img, part, index, 1, face, floating=True)
        elif part.kind == "synth":
            cursor = draw_roll(img, part, index, 1, face, floating=True)
        else:
            cursor = _tab(img, part, index, face)
    w, h = size
    text = ImageDraw.Draw(img)
    em = min(0.178 * h, 0.025 * w)
    legend = {"guitar": "GTR", "bass": "BASS", "drums": "DRUM", "synth": "SYN"}[part.kind]
    opts = dict(anchor="mm", stroke_width=max(1, round(0.05 * em)), stroke_fill=(12, 13, 19, 190))
    text.text(
        (w * 0.056, h * 0.48 - em * 0.45), f"{track + 1:02d}", fill="#ffce88", font=_font(face, em), **opts
    )
    text.text(
        (w * 0.056, h * 0.48 + em * 0.58), legend, fill="#f1f3f8", font=_font(face, em * 0.60), **opts
    )
    return img, cursor


_VERTEX = """#version 330
out vec2 uv;
void main(){
    vec2 p=vec2(gl_VertexID==1 ? 2.:0.,gl_VertexID==2 ? 2.:0.);
    uv=p;
    gl_Position=vec4(p*2.-1.,0.,1.);
}
"""

_FRAGMENT = """#version 330
in vec2 uv;
uniform sampler2D score;
uniform float cursor;
out vec4 color;
void main(){
    vec2 size=vec2(textureSize(score,0));
    vec4 ink=texture(score,uv);
    // A local keyline, never a solid plate, keeps thin staff lines readable
    // against bright cymbals, maple fretboards and moving lights.
    float unit=max(1.,min(size.x*.0013,size.y*.011));
    vec2 dx=vec2(unit/size.x,0.);
    vec2 dy=vec2(0.,unit/size.y);
    float edge=max(max(texture(score,uv+dy).a,texture(score,uv-dy).a),
                   max(texture(score,uv+dx).a,texture(score,uv-dx).a));
    float x=abs(uv.x-cursor)*size.x/unit;
    float fade=smoothstep(.035,.125,uv.y)*(1.-smoothstep(.85,.955,uv.y));
    float beam=(1.-smoothstep(.38,1.15,x))*fade;
    float glow=.39*exp(-x*.18)*fade;
    float a=max(beam,glow);
    vec4 light=vec4(vec3(1.,.71,.30)*a,a);
    light+=vec4(.015,.018,.023,1.)*(1.-a)*edge*.74;
    color=ink+light*(1.-ink.a);
}
"""


class FloatingScores:
    """One shared program and one bar-sized premultiplied texture per visible track."""

    def __init__(self, ctx, face):
        self.ctx = ctx
        self.face = face
        self.program = ctx.program(vertex_shader=_VERTEX, fragment_shader=_FRAGMENT)
        self.program["score"].value = 0
        self.vao = ctx.vertex_array(self.program, [])
        self.pages = {}

    def draw(self, concert, t, areas):
        ctx = self.ctx
        idx = concert.bar_at(t)
        for track in self.pages.keys() - areas.keys():
            self.pages.pop(track)[1].release()
        ctx.enable_only(gl.BLEND)
        ctx.blend_func = gl.ONE, gl.ONE_MINUS_SRC_ALPHA
        for track, rect in areas.items():
            size = rect[2:]
            part = concert.parts[track]
            notation = concert.cfg["notation"]
            key = (part, idx, size, notation)
            page = self.pages.get(track)
            if page is None or page[0] != key:
                image, cursor = engrave(part, track, idx, size, self.face, notation)
                if page is None or page[1].size != size:
                    if page is not None:
                        page[1].release()
                    tex = ctx.texture(size, 4)
                    tex.repeat_x = tex.repeat_y = False
                else:
                    tex = page[1]
                tex.write(image.convert("RGBa").tobytes())
                self.pages[track] = (key, tex, cursor)
            _, tex, cursor = self.pages[track]
            ctx.viewport = rect
            tex.use(0)
            self.program["cursor"].value = cursor(t)
            self.vao.render(vertices=3)
        ctx.enable_only(0)

    def release(self):
        for _, tex, _ in self.pages.values():
            tex.release()
        self.pages.clear()
        self.vao.release()
        self.program.release()
