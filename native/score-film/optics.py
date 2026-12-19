"""Offscreen WGL render graph. No window, browser, canvas capture or display resolution dependency."""

from dataclasses import replace
from math import cos, pi
import moderngl as gl
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from camera import camera
from concert import ASSETS
from stage_fonts import FACE
from ensemble_layout import panels
from floating_score import FloatingScores, lift_camera, score_areas
from original_score import draw_original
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
uniform float exposure;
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
vec3 notation(vec3 c, float edge){
    float y=1.-uv.y/panel;
    vec4 hud=texture(strip, vec2(uv.x,y));
    float dx=(uv.x-cursor)*screen.x;
    float mask=smoothstep(.225,.31,y)*(1.-smoothstep(.86,.93,y));
    c=mix(c,vec3(.022,.027,.039),panel==1. ? 1. : smoothstep(.0,.30,y)*.88);
    c+=vec3(.23,.155,.064)*exp(-abs(dx)*64./edge)*mask;
    c=mix(c,hud.rgb,hud.a);
    c=mix(c,vec3(1.,.805,.434),mask*(1.-smoothstep(.0007,.002,abs(dx)/edge))*.86);
    return c;
}
void main(){
    if(panel==1.){
        outColor=vec4(notation(vec3(0.),min(screen.x,screen.y)),1.);
        return;
    }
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
    if (uv.y<.28) {
        for(int i=0;i<footCount;i++){
            float width=feet[i].z;
            float amount=1.-smoothstep(width*.72,width,abs(uv.x-feet[i].x));
            if(amount>0.) c=ground(c,uv,amount,feet[i].xy);
        }
    }
    float lv=log2(max(3.,edge*.009));
    vec3 haze=textureLod(lens,uv,lv).rgb;
    vec3 glow=textureLod(lens,uv,lv+1.73).rgb;
    c+=.16*max(haze-.4,vec3(0.))+.134*max(glow-.235,vec3(0.));
    vec2 q=uv-.5;
    c*=1.-.49*dot(q,q);
    c=(c-.36)*1.048+.36+.007;
    c+=.0055*(hash(gl_FragCoord.xy+seed)-.5);
    c=clamp(c*exposure,.0,1.);
    if(panel>0. && uv.y<panel) c=notation(c,edge);
    outColor=vec4(c,1.);
}
"""
)


class ScoreStrip:
    """A cached bar plate. Only the cursor needs updating between note onsets."""

    def __init__(self, ctx, size, ensemble=False):
        self.w, self.h = size
        self.ensemble = ensemble
        portion = (0.24 if ensemble else 0.305) if self.w > self.h else 0.39
        self.height = max(1, int(min(size) * portion))
        self.tex = ctx.texture((self.w, self.height), 4)
        self.tex.repeat_x = self.tex.repeat_y = False
        self.key = None
        self.face = FACE

    def update(self, concert, shot, t):
        idx = concert.bar_at(t)
        part = concert.parts[shot.track]
        count = min(2 if self.w > self.h else 1, concert.cfg["last"] - idx)
        bar = part.bars[idx]
        left, width = 0.066, 0.868 / count
        position = left + 0.02 + (width - 0.04) * (t - bar["start"]) / max(0.001, bar["end"] - bar["start"])
        notation = concert.cfg["notation"]
        key = (id(concert.song), shot.track, idx, count, notation)
        drums = part.kind == "drums"
        if self.key == key:
            return self.staff_cursor(t) if self.staff_cursor else position
        w, h = self.w, self.height
        img = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(img)
        caption = ImageFont.truetype(self.face, max(10, int(h * 0.067)))
        label = f"{part.data['name'][:35]}     /     {bar['bpm']} BPM"
        d.text((w * left, h * 0.173), label, font=caption, anchor="lm", fill="#efe9dc")
        progress = f"{idx + 1:03d}    /    {len(part.bars):03d}"
        if notation != "simple" and bar.get("number", idx + 1) != idx + 1:
            progress = f"第 {bar['number']} 小节    ·    进度 {progress}"
        d.text(
            (w * (1 - left), h * 0.173),
            progress,
            font=caption,
            anchor="rm",
            fill="#ffce87",
        )
        self.staff_cursor = draw_original(img, part, idx, count, notation)
        if not self.staff_cursor and drums:
            from drum_staff import draw_staff

            self.staff_cursor = draw_staff(img, part, idx, count, self.face)
        if not self.staff_cursor and part.kind == "synth":
            from original_score import draw_roll

            self.staff_cursor = draw_roll(img, part, idx, count, self.face)
        if self.staff_cursor:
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


class _Surface:
    """A reusable lens buffer. Mipmaps and depth never cross a panel edge."""

    def __init__(self, ctx, size, preview):
        self.size = size
        self.color = ctx.texture(size, 4)
        self.depth = ctx.depth_texture(size)
        self.depth.compare_func = ""
        self.depth.filter = gl.NEAREST, gl.NEAREST
        for tex in (self.color, self.depth):
            tex.repeat_x = tex.repeat_y = False
        self.resolve = ctx.framebuffer(self.color, self.depth)
        samples = min(ctx.max_samples, 2 if preview else 4)
        self.ms = ctx.simple_framebuffer(size, components=4, samples=samples)

    def begin(self):
        self.ms.use()
        self.ms.depth_mask = True
        self.ms.clear(0, 0, 0, 1, depth=1)

    def release(self):
        for obj in (self.ms, self.resolve, self.color, self.depth):
            obj.release()


class Engine:
    def __init__(self, size, quality="high"):
        self.ctx = ctx = gl.create_standalone_context(require=330)
        self.gpu = ctx.info["GL_RENDERER"]
        self.size = None
        self.preview = quality == "preview"
        self.loaded = {}
        self.surfaces = {}
        self.regions = {}
        self.score_regions = {}
        self.floating = None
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

    def resize(self, size):
        """Change aspect without evicting meshes or shaders."""
        if self.size == size:
            return
        old = (self.strip.tex, self.out) if self.size else ()
        self.size = size
        self.out = self.ctx.simple_framebuffer(size, components=4)
        self.strip = ScoreStrip(self.ctx, size)
        self.out.use()
        self._retain_surfaces(set())
        for obj in old:
            obj.release()

    def _retain_surfaces(self, sizes):
        # Each size is used serially even when many tracks share the same model.
        for size in self.surfaces.keys() - sizes:
            self.surfaces.pop(size).release()
        for size in sizes - self.surfaces.keys():
            self.surfaces[size] = _Surface(self.ctx, size, self.preview)

    def pick(self, x, y):
        """Hit test the last frame using normalized video coordinates, top left first."""
        for track, (left, top, width, height) in self.score_regions.items():
            if left <= x * self.size[0] < left + width and top <= y * self.size[1] < top + height:
                return track
        for track, (left, top, right, bottom) in self.regions.items():
            if left <= x < right and top <= y < bottom:
                return track
        return None

    def prepare(self, model):
        if model not in self.loaded:
            from instruments import Instrument

            self.loaded[model] = Instrument(self.ctx, ASSETS / "models" / (model + ".glb"))
            if self.preview:
                # Prime the silhouette as well as the meshes before playback.
                from stage import _hull

                if model not in ("tama", "synth", "nord"):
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
        """All panes share a score instant, one WGL context and one encoder target."""
        w, h = self.size
        cfg = concert.cfg
        instant = t if score_time is None else score_time
        mode = concert.mode_at(instant)
        ensemble = mode != "single"
        shot = concert.shot_at(instant)
        target.use()
        self.ctx.viewport = (0, 0, w, h)
        self.regions = {}
        floating = ensemble and cfg["tab"] and cfg["reader"] == -1
        if cfg["tab"] and not floating and self.strip.ensemble != ensemble:
            self.strip.tex.release()
            self.strip = ScoreStrip(self.ctx, self.size, ensemble)
        reserve = self.strip.height if ensemble and cfg["tab"] and not floating else 0
        size = (w, h - reserve)
        tiles = panels(concert, size) if mode == "split" else {}
        self.score_regions = score_areas(concert, size, tiles) if floating else {}
        if mode == "split":
            self._split(concert, t, target, shot, size, stage_only, score_time, tiles)
        else:
            self._retain_surfaces({size})
            if mode == "stage":
                self._group(concert, t, target, shot, size, stage_only, score_time)
            else:
                self._single(concert, t, target, shot, stage_only, score_time)
        if floating:
            if self.floating is None:
                self.floating = FloatingScores(self.ctx, self.strip.face)
            self.floating.draw(concert, instant, self.score_regions)
        elif self.floating is not None:
            self.floating.release()
            self.floating = None
        if reserve:
            # Notation stays on the pinned track even if the next camera cue
            # belongs to a different instrument.
            self.ctx.viewport = (0, h - reserve, w, reserve)
            reader = replace(shot, track=cfg["reader"])
            self.p["screen"].value = self.size
            self.p["panel"].value = 1.0
            self.p["cursor"].value = self.strip.update(concert, reader, instant)
            self.strip.tex.use(2)
            self.ctx.enable_only(0)
            self.vao.render(vertices=3)
        self.ctx.viewport = (0, 0, w, h)
        if self.video_mark is not None:
            self.video_mark.draw(instant)

    def _play(self, concert, track, vp, eye, t, focus, region=(0, 0, 1, 1)):
        c = concert.cfg
        model = c["models"][track]
        self.prepare(model)
        finish = c["finishes"][track].get(model, "original")
        glow = c["markers"] == "glow" or (c["markers"] == "scale" and track != focus)
        item = self.loaded[model]
        item.draw(vp, eye, t, concert.parts[track].around(t), c["style"], glow, finish, region)
        # Two tracks can play the very same GLB. Capture the markers before
        # the next draw replaces the model's transient string positions.
        return item.played

    def _scale(self, concert, t, score_time, track, vp, size, played, strip=0):
        part = concert.parts[track]
        if played is None or concert.cfg["markers"] != "scale" or part.kind == "drums":
            return
        if self.scale is None:
            from scale_overlay import ScaleOverlay

            self.scale = ScaleOverlay(self.ctx, self.strip.face)
        self.scale.draw(
            vp,
            size,
            concert.cfg["models"][track],
            part,
            concert.bar_at(t),
            t,
            played,
            strip,
            score_time,
        )

    def _develop(self, surface, target, rect, cam, t, feet=(), panel=0, cursor=0, exposure=1):
        ctx = self.ctx
        ctx.enable_only(0)
        ctx.copy_framebuffer(surface.resolve, surface.ms)
        surface.color.build_mipmaps()
        target.use()
        ctx.viewport = rect
        self.p["screen"].value = surface.size
        self.p["optics"].value = cam.near, cam.far, cam.aperture, cam.focus
        self.p["footCount"].value = min(len(feet), 8)
        if feet:
            self.p["feet"].value = list(feet[:8]) + [(0, 0, 0)] * (8 - len(feet))
        self.p["exposure"].value = exposure
        self.p["seed"].value = t * 11.77
        self.p["panel"].value = panel
        self.p["cursor"].value = cursor
        surface.color.use(0)
        surface.depth.use(1)
        self.strip.tex.use(2)
        self.vao.render(vertices=3)

    def _single(self, concert, t, target, shot, stage_only, score_time):
        w, h = self.size
        c = concert.cfg
        i = shot.track
        model = c["models"][i]
        cam = camera(concert, shot, model, t, w / h)
        surface = self.surfaces[self.size]
        surface.begin()
        self.stage.draw(t, w / h, c["style"], concert.pulse(t, concert.parts[i]), cam.motion, self.size)
        played = None if stage_only else self._play(concert, i, cam.vp, cam.eye, t, i)
        floor = not (stage_only or c["tab"] or model in ("tama", "synth", "nord")) and shot.view in (
            "hero",
            "fixed",
        )
        feet = [(*foot(model, cam.vp), 2)] if floor else []
        strip = self.strip.height if c["tab"] else 0
        cursor = self.strip.update(concert, shot, t if score_time is None else score_time) if strip else 0
        self._develop(surface, target, (0, 0, w, h), cam, t, feet, strip / h, cursor)
        self._scale(concert, t, score_time, i, cam.vp, self.size, played, strip)

    def _split(self, concert, t, target, shot, size, stage_only, score_time, tiles):
        w, h = size
        self._retain_surfaces({rect[2:] for rect in tiles.values()})
        target.clear(0.018, 0.018, 0.026, 1)
        c = concert.cfg
        u = (t - concert.start) / concert.duration
        drift = 0 if c["view"] == "fixed" else c["motion"] * 0.006
        motion = (-cos(pi * u) * drift, cos(2 * pi * u) * drift * 0.22, 0.19)
        pulse = concert.pulse(t, concert.parts[shot.track])
        for i, rect in tiles.items():
            x, y, width, height = rect
            self.regions[i] = (x / w, y / self.size[1], (x + width) / w, (y + height) / self.size[1])
            band = self.score_regions[i][3] if self.score_regions else 0
            cam = concert.split_director.camera(i, t, width / (height - band))
            lift_camera(cam, band, height)
            surface = self.surfaces[(width, height)]
            surface.begin()
            # One continuous light field across all camera windows. The final
            # post pass flips GL's Y axis so the encoder sees top-down rows.
            region = (x / w, 1 - (y + height) / h, width / w, height / h)
            self.stage.draw(t, w / h, c["style"], pulse, motion, size, region)
            played = None if stage_only else self._play(concert, i, cam.vp, cam.eye, t, shot.track, region)
            level = concert.parts[i].presence(t)
            self._develop(surface, target, rect, cam, t, exposure=0.79 + 0.21 * level)
            if i == shot.track:
                self._scale(concert, t, score_time, i, cam.vp, surface.size, played, band)

    def _group(self, concert, t, target, shot, size, stage_only, score_time):
        from ensemble_stage import stage_camera, stage_bounds

        w, h = size
        c = concert.cfg
        top = min((r[1] for r in self.score_regions.values()), default=h)
        cam, worlds = stage_camera(concert, t, w / top)
        lift_camera(cam, h - top, h)
        bounds = stage_bounds(cam, worlds, c["models"])
        self.regions = {
            i: (left, top * h / self.size[1], right, bottom * h / self.size[1])
            for i, (left, top, right, bottom) in bounds.items()
        }
        surface = self.surfaces[size]
        surface.begin()
        pulse = concert.pulse(t, concert.parts[shot.track])
        self.stage.draw(t, w / h, c["style"], pulse, cam.motion, size)
        feet = []
        played = None
        if not stage_only:
            for i, world in worlds.items():
                vp = cam.vp @ world
                eye = np.linalg.solve(world, [*cam.eye, 1])[:3]
                notes = self._play(concert, i, vp, eye, t, shot.track)
                if i == shot.track:
                    played = notes
                left, _, right, bottom = bounds[i]
                model = c["models"][i]
                if bottom > 0.76 and model not in ("tama", "synth", "nord"):
                    feet.append((*foot(model, vp), (right - left) * 0.58))
        self._develop(surface, target, (0, 0, w, h), cam, t, feet)
        self._scale(concert, t, score_time, shot.track, cam.vp @ worlds[shot.track], size, played, h - top)

    def close(self):
        if self.floating:
            self.floating.release()
        if self.video_mark is not None:
            self.video_mark.release()
        if self.scale:
            self.scale.release()
        for item in self.loaded.values():
            item.release()
        self.stage.release()
        self.out.use()
        self._retain_surfaces(set())
        self.strip.tex.release()
        self.out.release()
        self.vao.release()
        self.p.release()
        self.ctx.release()
