"""Offscreen WGL render graph. No window, browser, canvas capture or display resolution dependency."""

import os
from pathlib import Path
import moderngl as gl
from PIL import Image, ImageDraw, ImageFont

from camera import camera
from concert import ASSETS
from stage import Stage, FLOOR, foot

VERT = """#version 330
out vec2 uv;
void main(){
    vec2 p = vec2(gl_VertexID==1 ? 2.:0., gl_VertexID==2 ? 2.:0.);
    uv=vec2(p.x,1.-p.y);
    gl_Position=vec4(p*2.-1.,0.,1.);
}
"""
POST = (
    """#version 330
in vec2 uv;
uniform sampler2D lens, zbuf, strip;
uniform vec4 optics;
uniform vec2 screen;
uniform float seed, panel, cursor;
uniform int taps;
uniform float floorAmount;
"""
    + FLOOR
    + """
out vec4 outColor;

float hash(vec2 p){
    vec3 p3=fract(vec3(p.xyx)*.1031);
    p3+=dot(p3,p3.yzx+33.33);
    return fract((p3.x+p3.y)*p3.z);
}
float coc(vec2 pos){
    float d=textureLod(zbuf,pos,0.).r;
    if(d>.99999) return 0.;
    float z=optics.x*optics.y/(optics.y-d*(optics.y-optics.x));
    return clamp(abs(optics.z*(1.-optics.w/z)),0.,1.);
}
void main(){
    float f=coc(uv);
    vec3 c=textureLod(lens,uv,0.).rgb;
    float noise=hash(gl_FragCoord.xy);
    float edge=min(screen.x,screen.y);
    float radius=edge*.014*f;
    if (radius>.62) {
        vec2 rot=vec2(cos(noise*6.28318),sin(noise*6.28318));
        c*=c;
        float weight=1.;
        for(int i=0;i<taps;i++){
            float r=sqrt((float(i)+.45)/float(taps));
            vec2 q=uv+rot*radius*r/screen;
            float w=.035+.965*smoothstep(-.09,.05,coc(q)-r*f);
            vec3 b=textureLod(lens,q,0.).rgb;
            c+=b*b*w;
            weight+=w;
            rot=mat2(-.737369,-.67549,.67549,-.737369)*rot;
        }
        c=sqrt(c/weight);
    }
    // A wide, soft halation around specular highlights, with a restrained toe.
    if (floorAmount>0.) c=ground(c,uv,floorAmount);
    float lv=log2(max(3.,edge*.009));
    vec3 haze=textureLod(lens,uv,lv).rgb;
    vec3 glow=textureLod(lens,uv,lv+1.73).rgb;
    c+=.16*max(haze-.4,vec3(0.))+.134*max(glow-.235,vec3(0.));
    vec2 q=uv-.5;
    c*=1.-.49*dot(q,q);
    c=(c-.36)*1.048+.36+.007;
    c+=.0055*(hash(gl_FragCoord.xy+seed)-.5);
    c=clamp(c,.0,1.);
    if(panel>0. && uv.y<panel){
        float y=1.-uv.y/panel;
        vec4 hud=texture(strip, vec2(uv.x,y));
        float dx=(uv.x-cursor)*screen.x;
        float mask=smoothstep(.225,.31,y)*(1.-smoothstep(.86,.93,y));
        c=mix(c,vec3(.022,.027,.039),smoothstep(.0,.30,y)*.88);
        c+=vec3(.23,.155,.064)*exp(-abs(dx)*64./edge)*mask;
        c=mix(c,hud.rgb,hud.a);
        c=mix(c,vec3(1.,.805,.434),mask*(1.-smoothstep(.0007,.002,abs(dx)/edge))*.86);
    }
    outColor=vec4(c,1.);
}
"""
)


class ScoreStrip:
    """A cached bar plate. Only the cursor needs updating between note onsets."""

    def __init__(self, ctx, size):
        self.w, self.h = size
        self.height = int(min(size) * (0.305 if self.w > self.h else 0.39))
        self.tex = ctx.texture((self.w, self.height), 4)
        self.tex.repeat_x = self.tex.repeat_y = False
        self.key = None
        fonts = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
        self.face = next(
            (str(fonts / f) for f in ("msyhbd.ttc", "segoeuib.ttf", "arialbd.ttf") if (fonts / f).exists()),
            "DejaVuSans.ttf",
        )

    def update(self, concert, shot, t):
        idx = concert.bar_at(t)
        part = concert.parts[shot.track]
        count = min(2 if self.w > self.h else 1, concert.cfg["last"] - idx)
        bar = part.bars[idx]
        left, width = 0.066, 0.868 / count
        position = left + 0.02 + (width - 0.04) * (t - bar["start"]) / max(0.001, bar["end"] - bar["start"])
        key = (id(concert.song), shot.track, idx, count)
        drums = part.kind == "drums"
        if self.key == key:
            return self.staff_cursor(t) if drums else position
        w, h = self.w, self.height
        img = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(img)
        caption = ImageFont.truetype(self.face, max(10, int(h * 0.067)))
        label = f"{part.data['name'][:35]}     /     {bar['bpm']} BPM"
        d.text((w * left, h * 0.173), label, font=caption, anchor="lm", fill="#efe9dc")
        d.text(
            (w * (1 - left), h * 0.173),
            f"{idx + 1:03d}    /    {len(part.bars):03d}",
            font=caption,
            anchor="rm",
            fill="#ffce87",
        )
        if drums:
            from drum_staff import draw_staff

            self.staff_cursor = draw_staff(img, part, idx, count, self.face)
            self.tex.write(img.tobytes())
            self.key = key
            return self.staff_cursor(t)
        rows = len(part.data["tuning"])
        gap = h * 0.475 / (rows - 1)
        top = h * 0.36
        thickness = max(1, int(h * 0.004))
        for j in range(count):
            b = part.bars[idx + j]
            x0 = (left + width * j) * w
            x1 = x0 + width * w
            line = (230, 235, 255, 109 if not j else 65)
            for r in range(rows):
                y = top + r * gap
                d.line((x0, y, x1, y), fill=line, width=thickness)
            for x in (x0, x1):
                d.line((x, top, x, top + (rows - 1) * gap), fill=line, width=thickness)
            ns = part.onsets(b["start"], b["end"])
            steps = len(set(n["start"] for n in ns))
            font = ImageFont.truetype(
                self.face, max(9, int(min(gap * 1.01, (x1 - x0) * 0.615 / max(steps, 1))))
            )
            for n in ns:
                x = (
                    x0
                    + 0.02 * w
                    + (width - 0.04) * w * (n["start"] - b["start"]) / max(0.001, b["end"] - b["start"])
                )
                y = top + gap * (n["string"] - 1)
                col = "#f5f4f3" if not j else "#9ba3b3"
                mark = "×" if n.get("dead") else str(n["fret"])
                d.text(
                    (x, y),
                    mark,
                    anchor="mm",
                    font=font,
                    stroke_width=2 * thickness,
                    stroke_fill="#090b12",
                    fill=col,
                )
        self.tex.write(img.tobytes())
        self.key = key
        return position


class Engine:
    def __init__(self, size, quality="high"):
        self.ctx = ctx = gl.create_standalone_context(require=330)
        self.gpu = ctx.info["GL_RENDERER"]
        self.size = None
        self.preview = quality == "preview"
        self.loaded = {}
        self.stage = Stage(ctx)
        self.p = ctx.program(vertex_shader=VERT, fragment_shader=POST)
        self.vao = ctx.vertex_array(self.p, [])
        self.scale = None
        self.video_mark = None
        for name, val in dict(
            lens=0,
            zbuf=1,
            strip=2,
            taps=10 if self.preview else 48 if quality == "max" else 28,
        ).items():
            self.p[name].value = val
        self.resize(size)

    def begin_video(self, concert):
        from video_mark import VideoMark

        self.video_mark = VideoMark(self, concert)

    def targets(self):
        return self.strip.tex, self.resolve, self.color, self.depth, self.ms, self.out

    def resize(self, size):
        """Change aspect without evicting the scene, shaders or GLB meshes."""
        if self.size == size:
            return
        old = self.targets() if self.size is not None else ()
        ctx = self.ctx
        self.size = size
        self.color = ctx.texture(size, 4)
        self.depth = ctx.depth_texture(size)
        self.depth.compare_func = ""
        self.depth.filter = gl.NEAREST, gl.NEAREST
        for tex in (self.color, self.depth):
            tex.repeat_x = tex.repeat_y = False
        self.resolve = ctx.framebuffer(self.color, self.depth)
        samples = min(ctx.max_samples, 2 if self.preview else 4)
        self.ms = ctx.simple_framebuffer(size, components=4, samples=samples)
        self.out = ctx.simple_framebuffer(size, components=4)
        self.strip = ScoreStrip(ctx, size)
        self.p["screen"].value = size
        # ModernGL restores the previously bound framebuffer when creating a
        # new one. Keep it alive until the new render target is current.
        self.ms.use()
        for obj in old:
            obj.release()

    def prepare(self, model):
        if model not in self.loaded:
            from instruments import Instrument

            self.loaded[model] = Instrument(self.ctx, ASSETS / "models" / (model + ".glb"))
            if self.preview:
                # Prime the silhouette as well as the meshes before playback.
                from stage import _hull

                if model != "tama":
                    _hull(model)

    def warm_preview(self, concert):
        for model in set(concert.cfg["models"]):
            self.prepare(model)
        if any(part.kind == "guitar" for part in concert.parts):
            for model in ("lp", "tele", "prs", "jem"):
                self.prepare(model)

    def frame(self, concert, t, stage_only=False, score_time=None):
        self.draw(concert, t, self.out, stage_only=stage_only, score_time=score_time)
        return self.out.read(components=4, alignment=1)

    def draw(self, concert, t, target, stage_only=False, score_time=None):
        """Render directly into a same-size framebuffer on the current GL context."""
        ctx = self.ctx
        w, h = self.size
        shot = concert.shot_at(t)
        c = concert.cfg
        part = concert.parts[shot.track]
        model = c["models"][shot.track]
        cam = camera(concert, shot, model, t, w / h)
        if not stage_only:
            self.prepare(model)
        self.ms.use()
        self.ms.depth_mask = True
        ctx.viewport = (0, 0, w, h)
        self.ms.clear(0.0, 0.0, 0.0, 1.0, depth=1.0)
        self.stage.draw(t, w / h, c["style"], concert.pulse(t, part), cam.motion, self.size)
        if not stage_only:
            ctx.enable(gl.DEPTH_TEST)
            notes = part.around(t)
            finish = c["finishes"][shot.track].get(model, "original")
            self.loaded[model].draw(cam.vp, cam.eye, t, notes, c["style"], c["markers"] == "glow", finish)
        ctx.enable_only(0)
        ctx.copy_framebuffer(self.resolve, self.ms)
        self.color.build_mipmaps()
        target.use()
        self.p["optics"].value = cam.near, cam.far, cam.aperture, cam.focus
        floor = not (stage_only or c["tab"] or model == "tama") and shot.view in ("hero", "fixed")
        self.p["floorAmount"].value = float(floor)
        self.p["foot"].value = foot(model, cam.vp) if floor else (0.5, 0.0)
        self.p["seed"].value = t * 11.77
        self.p["panel"].value = self.strip.height / h if c["tab"] else 0
        self.p["cursor"].value = (
            self.strip.update(concert, shot, t if score_time is None else score_time) if c["tab"] else 0
        )
        self.color.use(0)
        self.depth.use(1)
        self.strip.tex.use(2)
        self.vao.render(vertices=3)
        if not stage_only and c["markers"] == "scale" and part.kind != "drums":
            if self.scale is None:
                from scale_overlay import ScaleOverlay

                self.scale = ScaleOverlay(ctx, self.strip.face)
            self.scale.draw(
                cam.vp,
                self.size,
                model,
                part,
                concert.bar_at(t),
                t,
                self.loaded[model].played,
                self.strip.height if c["tab"] else 0,
                score_time,
            )
        if self.video_mark is not None:
            self.video_mark.draw(t if score_time is None else score_time)

    def close(self):
        if self.video_mark is not None:
            self.video_mark.release()
        if self.scale:
            self.scale.release()
        for item in self.loaded.values():
            item.release()
        self.stage.release()
        for obj in self.targets():
            obj.release()
        self.vao.release()
        self.p.release()
        self.ctx.release()
