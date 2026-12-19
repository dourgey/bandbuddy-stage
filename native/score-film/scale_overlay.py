"""Diatonic positions in instrument space. Draw upright labels after depth of field."""

from math import floor

import moderngl as gl
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from camera import SPECS
from instruments import SPEC

from fingering import LETTERS, key_notes
from synth_keys import RANGES, contact, key_pitch

GLYPHS = tuple(letter + acc for letter in LETTERS for acc in ("", "#", "b")) + ("×",)


def positions(model, tuning, shape):
    """Place the sparse fingering hints at the centres of the projected fret spaces."""
    length, radius, nut, bridge = SPEC[model]
    strings = 4 if model == "bass" else 6
    tonic, notes = key_notes(shape.key)
    rows = []
    for string, fret, opacity in shape.marks:
        u = 1 - (1 + 2 ** (1 / 12)) * 0.5 * 2 ** (-fret / 12) if fret else -0.009
        step = (nut + (bridge - nut) * u) / (strings - 1)
        pc = (tuning[string - 1] + fret) % 12
        y = ((strings + 1) * 0.5 - string) * step
        rows.append(
            (
                u * length,
                y,
                2.0 - y * y / (2 * radius),
                step,
                GLYPHS.index(notes[pc]),
                int(pc == tonic),
                opacity,
            )
        )
    return np.asarray(rows, dtype="f4").reshape(-1, 7)


VERT = """#version 330
uniform vec2 screen;
in vec2 center;
in float radius;
in float glyph;
in float kind;
in float weight;
out vec2 xy;
flat out float code, mode, pixels, strength;
void main(){
    vec2 p=vec2((gl_VertexID & 1)*2-1,(gl_VertexID >> 1)*2-1);
    xy=p*1.19;
    gl_Position=vec4(center*vec2(1.,-1.) + xy*radius*2./screen,0.,1.);
    code=glyph; mode=kind; pixels=radius; strength=weight;
}
"""
FRAG = """#version 330
uniform sampler2D labels;
uniform float cutoff;
in vec2 xy;
flat in float code, mode, pixels, strength;
out vec4 outColor;
void main(){
    float r=length(xy);
    float edge=.66/pixels;
    float cut=1.-smoothstep(cutoff-10.,cutoff,gl_FragCoord.y);
    float alpha=(1.-smoothstep(.97-edge,.97+edge,r))*cut;
    bool root=mode>.5;
    bool hit=mode>1.5;
    float show=smoothstep(4.2,7.8,pixels);
    vec3 ink=root?vec3(1.,.78,.39):vec3(.48,.91,.87);
    vec3 fill=root?vec3(.29,.16,.047):vec3(.035,.118,.16);
    if(hit){fill=vec3(1.,.846,.47);ink=vec3(1.,.995,.935);}
    fill=mix(hit?fill:ink,fill,show);
    vec3 color=mix(fill,ink,smoothstep(.82-edge,.82+edge,r));
    vec2 pos=clamp(.5+xy*.47,vec2(.012),vec2(.988));
    vec2 cell=vec2(mod(code,8.),floor(code/8.));
    float text=texture(labels,(cell+pos)/vec2(8.,3.)).r*show;
    color=mix(color,hit?vec3(.08,.045,.02):(root?vec3(1.,.86,.56):vec3(.91,1.,1.)),text);
    outColor=vec4(color,alpha*strength);
}
"""


def atlas(face):
    cell = 96
    img = Image.new("L", (8 * cell, 3 * cell))
    draw = ImageDraw.Draw(img)
    for idx, name in enumerate(GLYPHS):
        font = ImageFont.truetype(face, 60 if len(name) == 1 else 49)
        x0, y0, x1, y1 = draw.textbbox((0, 0), name, font=font)
        x = (idx % 8 + 0.5) * cell - (x0 + x1) / 2
        y = (idx // 8 + 0.5) * cell - (y0 + y1) / 2
        draw.text((x, y), name, font=font, fill=255)
    return img


class ScaleOverlay:
    def __init__(self, ctx, face):
        self.ctx = ctx
        self.prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
        self.buf = ctx.buffer(reserve=32 * 24, dynamic=True)
        self.vao = ctx.vertex_array(
            self.prog, [(self.buf, "2f 1f 1f 1f 1f /i", "center", "radius", "glyph", "kind", "weight")]
        )
        img = atlas(face)
        self.labels = ctx.texture(img.size, 1, img.tobytes())
        self.labels.build_mipmaps()
        self.prog["labels"].value = 0
        self._sample = None
        self._count = 0

    @staticmethod
    def _project(vp, size, model, part, index, t, played):
        w, h = size
        if model in RANGES:
            low, high = RANGES[model]
            key = part.fingerings.keys[index]
            root, names = key_notes(key)
            pitches = sorted(key_pitch(n["midi"], model) for n in part.fingerings.sections[index])
            centre = pitches[len(pitches) // 2] if pitches else 60
            rows = np.asarray(
                [
                    (*contact(p, model=model), 22, GLYPHS.index(names[p % 12]), int(p % 12 == root), 0.67)
                    for p in range(max(low, centre - 6), min(high, centre + 6) + 1)
                    if p % 12 in names
                ],
                dtype="f4",
            )
        else:
            shape = part.fingerings.visible(index, SPECS[model][1], t)
            key = shape.key
            rows = positions(model, part.data["tuning"], shape)
        if played:
            # Reuse the actual string motion so slides and bends track the sounding pitch.
            _, names = key_notes(key)
            other = (
                "C Db D Eb E F Gb G Ab A Bb B" if "b" in key else "C C# D D# E F F# G G# A A# B"
            ).split()
            active = []
            for pos, midi, dead in played[:22]:
                pc = floor(midi + 0.5) % 12
                name = "×" if dead else names.get(pc, other[pc])
                active.append(
                    (
                        *pos,
                        {"bass": 11.5, "synth": 24, "nord": 24}.get(model, 9.5),
                        GLYPHS.index(name),
                        2,
                        1.0,
                    )
                )
            rows = np.vstack((rows, np.array(active, dtype="f4")))
        # Project the distance to the next string at each fret, including foreshortening.
        clip = rows[:, :3] @ vp[:, :3].T + vp[:, 3]
        q = clip[:, :2] / np.maximum(1e-5, clip[:, 3:])
        axis = (vp[:2, 1] - q * vp[3, 1]) / np.maximum(1e-5, clip[:, 3:])
        spacing = np.hypot(axis[:, 0] * w * 0.5, axis[:, 1] * h * 0.5) * rows[:, 3]
        active = rows[:, 5] == 2
        radii = np.clip(
            spacing * np.where(active, 0.49, 0.39), 2.0, min(w, h) * np.where(active, 0.024, 0.0185)
        )
        radii[active] = np.maximum(radii[active], min(w, h) * 0.007)
        use = (clip[:, 3] > 0) & (np.abs(q) < 1.12).all(axis=1)
        for i in np.flatnonzero(active):
            dist = np.hypot((q[:, 0] - q[i, 0]) * w * 0.5, (q[:, 1] - q[i, 1]) * h * 0.5)
            use &= active | (dist > 0.96 * (radii + radii[i]))
        return np.column_stack((q, radii, rows[:, 4:]))[use].astype("f4")

    def draw(self, vp, size, model, part, index, t, played, strip_height, score_time=None):
        # A film frame has two exposures. Keep text fixed to the same score
        # instant as the notation, even when a bend crosses a semitone.
        sample = (score_time, part, model, size)
        if score_time is None or sample != self._sample:
            items = self._project(vp, size, model, part, index, t, played)
            self._count = len(items)
            if self._count:
                self.buf.write(items)
            self._sample = sample
        if not self._count:
            return
        h = size[1]
        self.prog["screen"].value = size
        # gl_FragCoord includes the viewport origin even for a lower split-screen row.
        self.prog["cutoff"].value = (
            self.ctx.viewport[1] + h + (-strip_height * 0.79 if strip_height else 12)
        )
        self.labels.use(0)
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func = gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA
        self.vao.render(mode=gl.TRIANGLE_STRIP, vertices=4, instances=self._count)
        self.ctx.disable(gl.BLEND)

    def release(self):
        for obj in (self.vao, self.buf, self.labels, self.prog):
            obj.release()
