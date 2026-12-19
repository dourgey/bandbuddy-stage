"""Native stage instruments. All dimensions are in millimetres.

This loader deliberately targets the embedded JPEG / triangle subset emitted
by scripts/guitar-models. Nothing in a score supplies a path to a 3D asset.
Drawing and animation are functions of score time, including after a seek.
"""

from __future__ import annotations

import io
import json
import math
import struct
from pathlib import Path

import moderngl as gl
import numpy as np
from PIL import Image

from finishes import PAINTED, burst_mask, paint_values
from lighting import PRESETS
from synth_keys import contact, key_motion
from instrument_surface import (
    PULSE_FS,
    PULSE_VS,
    RUG_FS,
    RUG_VS,
    SHADOW_FS,
    SHADOW_VS,
    SURFACE_FS,
    SURFACE_VS,
)


# Scale length, fingerboard radius, nut spacing, bridge spacing
SPEC = {
    "lp": (628, 390, 35, 52),
    "tele": (648, 320, 35, 52),
    "prs": (635, 254, 35, 52),
    "jem": (648, 400, 35, 54),
    "bass": (864, 241, 33, 57),
}
# TAMA contact points use the local axes of each individual drum or cymbal.
CONTACT = {
    "Kick": (0, 25, 2),
    "Snare": (-17, -14, 4),
    "High": (0, -15, 3),
    "Low": (0, -15, 3),
    "Floor": (0, -19, 4),
    "Hat": (78, -83, -18),
    "Crash": (89, -131, -32),
    "China": (-80, -146, -35),
    "Ride": (-134, -97, -34),
}
CYMBALS = {"Hat", "Crash", "China", "Ride"}
HEAD_RADIUS = {"Snare": 177.8, "High": 127.0, "Low": 152.4, "Floor": 203.2, "Kick": 279.4}
SAMPLES = 320
SIDES = 12
IDENTITY = np.eye(4)


def _unit(v):
    return v / np.linalg.norm(v)


def _smooth(t):
    t = min(max(0.0, t), 1.0)
    return t * t * (3 - 2 * t)


def _rebound(t, note, notes):
    """Signed displacement after a repeat attack, independent of render order."""
    age = t - note["start"]
    if not 0 <= age < 0.24:
        return 0.0

    # A chord is one attack. Look for the string in the immediately preceding
    # onset of this voice, so an arpeggio that returns to it is not a repeat.
    previous = None
    for n in reversed(notes):
        start = n["start"]
        if start >= note["start"] - 1e-5 or n.get("voice") != note.get("voice"):
            continue
        if previous is None:
            previous = start
        if start < previous - 1e-5:
            break
        if n.get("string") != note["string"]:
            continue
        interval = note["start"] - start
        rest = note["start"] - n["end"]
        if interval > 1.1 or rest > min(0.28, 0.55 * interval):
            break
        # Ties are already merged in the importer. A fretting-hand
        # continuation is not another pick attack either.
        if rest < 0.025 and note["fret"] in (n.get("hammerTo"), n.get("slideTo")):
            break

        # Expand, recoil and settle over 170–240 ms. Cap the frequency
        # and soften rapid picking, keeping the pin of light legible.
        u = age / min(0.24, max(0.17, 1.2 * interval))
        gain = 0.55 + 0.45 * _smooth(interval / 0.135)
        return gain * math.exp(-2.9 * u) * math.sin(10.2 * u + 0.24) * _smooth(5 * (1 - u))
    return 0.0


def _pose(node):
    """Convert a glTF node's (x,y,z,w) quaternion and translation."""
    x, y, z, w = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    m = np.eye(4)
    m[:3, :3] = (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )
    m[:3, 3] = node.get("translation", (0, 0, 0))
    return m


def _tilt(x, y=0.0):
    cx, sx, cy, sy = math.cos(x), math.sin(x), math.cos(y), math.sin(y)
    return np.array([[cy, 0, sy, 0], [sx * sy, cx, -sx * cy, 0], [-cx * sy, sx, cx * cy, 0], [0, 0, 0, 1]])


def _write_mat(uniform, matrix):
    uniform.write(matrix.T.astype("f4", order="C"))


def _light_projection(direction, drums):
    center = (60, 370, 633) if drums else (350, 0, -21)
    width, height, depth = (2270, 2050, 2850) if drums else (1290, 784, 1320)
    z = _unit(np.array(direction))
    x = _unit(np.cross([0.0, 1.0, 0.0], z))
    y = np.cross(z, x)
    view = np.eye(4)
    view[:3, :3] = np.array([x * 2 / width, y * 2 / height, -z * 2 / depth])
    view[:3, 3] = -view[:3, :3] @ center
    return view


def _read_glb(path):
    raw = Path(path).read_bytes()
    magic, ver, _, size = struct.unpack_from("<4I", raw)
    if magic != 0x46546C67 or ver != 2:
        raise ValueError(f"Invalid GLB: {path}")
    data = json.loads(raw[20 : 20 + size])
    blob = memoryview(raw)[28 + size :]

    def view(i):
        v = data["bufferViews"][i]
        first = v.get("byteOffset", 0)
        return blob[first : first + v["byteLength"]]

    def array(i):
        a = data["accessors"][i]
        dims = {"VEC3": 3, "VEC2": 2, "SCALAR": 1}[a["type"]]
        dtype = {5126: "<f4", 5123: "<u2", 5125: "<u4"}[a["componentType"]]
        return np.frombuffer(
            view(a["bufferView"]), dtype=dtype, count=a["count"] * dims, offset=a.get("byteOffset", 0)
        ).reshape(-1, dims)

    return data, view, array


def _material(m):
    name = m["name"]
    pbr = m["pbrMetallicRoughness"]
    tint = pbr.get("baseColorFactor", (1.0, 1.0, 1.0, 1.0))
    if name == "Rosewood and pearloid":
        tint = (0.73, 0.73, 0.72, 1.0)
    metal = pbr.get("metallicFactor", 1.0)
    rough = pbr.get("roughnessFactor", 1.0)
    if "metallicRoughnessTexture" in pbr:
        polish = {
            "Chrome plating": 0.118,
            "Oxidized nickel": 0.179,
            "Nickel covers": 0.094,
            "Stamped steel": 0.149,
        }.get(name)
        if polish is not None:
            rough = polish / 0.205
    coat = {
        "Amber": 1.0,
        "Bronze powder nitro": 0.44,
        "Butterscotch ash": 0.46,
        "Bakelite guard": 0.34,
        "Birch Green": 0.62,
        "Dark cherry sunburst": 0.81,
        "WH gloss": 0.61,
        "OceanRipple": 0.69,
        "Pearloid": 0.36,
        "Peghead": 0.42,
        "Rosewood head veneer": 0.52,
    }.get(name, 0.0)
    relief = {
        "Bronze": 0.53,
        "Nickel covers": 0.054,
        "Chrome plating": 0.035,
        "Rosewood and pearloid": 0.078,
        "Brazilian rosewood and shell": 0.063,
        "Worn maple and phenolic": 0.038,
        "Tree of Life": 0.034,
    }.get(name, 0.0)
    return tuple(tint), (metal, rough, coat, relief)


class Instrument:
    """One context-bound instrument with reusable geometry and shadow maps."""

    def __init__(self, ctx, model_path):
        self.ctx = ctx
        self.model = Path(model_path).stem
        self.kit = self.model == "tama"
        self.keyboard = self.model in ("synth", "nord")
        self._resources = []
        self._poses = {}
        self._vibration = {}
        self._parts = []
        self._maps_ready = False
        self._wires = None
        self.played = []
        try:
            self._surface = self._keep(ctx.program(vertex_shader=SURFACE_VS, fragment_shader=SURFACE_FS))
            self._shadow = self._keep(ctx.program(vertex_shader=SHADOW_VS, fragment_shader=SHADOW_FS))
            self._pulse = self._keep(ctx.program(vertex_shader=PULSE_VS, fragment_shader=PULSE_FS))
            self._billboard = self._keep(ctx.vertex_array(self._pulse, []))
            self._white = self._keep(ctx.texture((1, 1), 3, b"\xff\xff\xff"))
            self._body_mask = self._white
            self._load(model_path)
            self._setup_lighting()
            if self.kit:
                rug = self._keep(ctx.program(vertex_shader=RUG_VS, fragment_shader=RUG_FS))
                self._rug = self._keep(ctx.vertex_array(rug, []))
                for i, name in enumerate(("key", "bounce")):
                    rug[name + "Map"].value = 2 + i
                    _write_mat(rug[name + "VP"], self._maps[i][0])
            elif not self.keyboard:
                self._setup_strings()
        except Exception:
            self.release()
            raise

    def _keep(self, resource):
        self._resources.append(resource)
        return resource

    def release(self):
        for item in reversed(self._resources):
            item.release()
        self._resources.clear()

    def _geometry(self, vertices, indices, casts=True):
        vbo = self._keep(self.ctx.buffer(np.ascontiguousarray(vertices, dtype="f4")))
        ibo = self._keep(self.ctx.buffer(np.ascontiguousarray(indices)))
        content = (vbo, "3f 3f 2f", "vertex", "normal", "uv")
        vao = self._keep(self.ctx.vertex_array(self._surface, [content], ibo, indices.itemsize))
        if not casts:
            return vao, None
        depth = self._keep(
            self.ctx.vertex_array(self._shadow, [(vbo, "3f 20x", "vertex")], ibo, indices.itemsize)
        )
        return vao, depth

    def _load(self, path):
        data, view, array = _read_glb(path)
        images = {}

        def texture(m, name):
            pbr = m["pbrMetallicRoughness"]
            if name not in pbr:
                return self._white
            idx = data["textures"][pbr[name]["index"]]["source"]
            if idx not in images:
                src = data["images"][idx]
                with Image.open(io.BytesIO(view(src["bufferView"]))) as im:
                    # GLB UVs use the top-left JPEG origin. No vertical flip.
                    fmt = 0x8C41 if name == "baseColorTexture" else 0x8051  # SRGB8 / RGB8
                    tex = self._keep(
                        self.ctx.texture(im.size, 3, im.convert("RGB").tobytes(), internal_format=fmt)
                    )
                    tex.build_mipmaps()
                    tex.filter = gl.LINEAR_MIPMAP_LINEAR, gl.LINEAR
                    tex.anisotropy = min(8.0, self.ctx.max_anisotropy)
                    images[idx] = tex
            return images[idx]

        def visit(idx, group=None, offset=IDENTITY):
            node = data["nodes"][idx]
            if group is None:
                group = node["name"]
                self._poses[group] = _pose(node)
            else:
                offset = offset @ _pose(node)
            for child in node.get("children", []):
                visit(child, group, offset)
            if "mesh" not in node:
                return
            for p in data["meshes"][node["mesh"]]["primitives"]:
                a = p["attributes"]
                pos = array(a["POSITION"])
                normal = array(a["NORMAL"])
                uv = array(a["TEXCOORD_0"]) if "TEXCOORD_0" in a else np.zeros((len(pos), 2), "f4")
                vertices = np.column_stack((pos, normal, uv))
                m = data["materials"][p["material"]]
                tint, finish = _material(m)
                indices = array(p["indices"])
                paint = PAINTED[self.model].get(m["name"], 0)
                if paint in (1, 2, 7):
                    mask = burst_mask(pos, indices)
                    self._body_mask = self._keep(self.ctx.texture(mask.size, 2, mask.tobytes()))
                    self._body_mask.build_mipmaps()
                vao, depth = self._geometry(vertices, indices, tint[3] >= 1.0)
                self._parts.append(
                    (
                        group,
                        offset,
                        vao,
                        depth,
                        tint,
                        finish,
                        texture(m, "baseColorTexture"),
                        texture(m, "metallicRoughnessTexture"),
                        m["name"] in {"Bronze", "Clear", "Coated", "BassBatter"},
                        paint,
                    )
                )

        for root in data["scenes"][data.get("scene", 0)]["nodes"]:
            visit(root)
        self._parts.sort(key=lambda part: part[4][3] < 1.0)

    def _setup_lighting(self):
        prog = self._surface
        prog["kit"].value = self.kit
        for unit, name in enumerate(("colorTex", "surfaceTex", "keyMap", "bounceMap", "wires", "bodyMask")):
            prog[name].value = unit
        key = _unit(np.array((-0.62, -0.91, 1.65) if self.kit else (-0.575, 0.51, 1.0)))
        prog["keyDir"].value = tuple(key)
        prog["shadowScale"].value = 2.3 if self.kit else 1.0
        self._maps = []
        for i, (lamp, axis) in enumerate((("key", key), ("bounce", (0.81, -0.37, 0.77)))):
            vp = _light_projection(axis, self.kit)
            _write_mat(prog[lamp + "VP"], vp)
            size = (3072, 3072) if self.kit else (4096, 2048)
            tex = self._keep(self.ctx.depth_texture(tuple(d >> i for d in size)))
            tex.repeat_x = tex.repeat_y = False
            tex.compare_func = "<="
            tex.filter = gl.LINEAR, gl.LINEAR
            self._maps.append((vp, tex, self._keep(self.ctx.framebuffer(depth_attachment=tex))))

    def _depth_passes(self, matrices):
        if self._maps_ready and not (self.kit or self.keyboard):
            return
        target, viewport = self.ctx.fbo, self.ctx.viewport
        try:
            for vp, tex, fbo in self._maps:
                fbo.use()
                fbo.clear(depth=1.0)
                for matrix, part in zip(matrices, self._parts):
                    depth = part[3]
                    if depth is not None:
                        _write_mat(self._shadow["mvp"], vp @ matrix)
                        depth.render()
            self._maps_ready = True
        finally:
            target.use()
            self.ctx.viewport = viewport

    def _setup_strings(self):
        self._scale, _, nut, bridge = SPEC[self.model]
        gauges = (1.14, 1.65, 2.16, 2.66) if self.model == "bass" else (0.31, 0.39, 0.49, 0.68, 0.92, 1.17)
        count = len(gauges)
        self._u = u = np.linspace(0, 1, SAMPLES, dtype="f4")
        self._straight = np.linspace(0.5, -0.5, count, dtype="f4")[:, None] * (nut + u * (bridge - nut))
        self._lines = np.zeros((count, SAMPLES, 4), "f4")
        self._lines[:, :, 2] = np.array(gauges)[:, None] * 0.5
        self._wires = self._keep(self.ctx.texture((SAMPLES, count), 4, dtype="f4"))
        self._wires.repeat_x = self._wires.repeat_y = False
        i, j, k = np.indices((count, SAMPLES, SIDES + 1))
        phi = k * (2 * math.pi / SIDES)
        x = u[j] * self._scale
        verts = np.stack(
            [
                j,
                i,
                x,
                np.zeros_like(x),
                np.cos(phi),
                np.sin(phi),
                x / (0.22 + 0.24 * np.array(gauges)[i]),
                np.where(np.array(gauges)[i] >= 0.65, k / SIDES, -1.0),
            ],
            axis=-1,
        )
        base = np.arange(x.size).reshape(x.shape)[:, :-1, :-1, None]
        idx = base + np.array([0, 1, SIDES + 1, SIDES + 1, 1, SIDES + 2])
        self._cylinders, _ = self._geometry(verts, idx.astype("u2"), casts=False)
        self._surface["wireCount"].value = count
        self._surface["scaleLength"].value = self._scale

    def _guitar(self, t, notes, markers):
        lines, u = self._lines, self._u
        lines[:, :, 0] = self._straight
        lines[:, :, 1] = 1.7 + 2.3 * u
        lines[:, :, 3] = 0.0
        live = {}
        self.played = []
        for n in notes:
            if n["start"] <= t < n["end"] and 1 <= n.get("string", 0) <= len(lines):
                live[n["string"] - 1] = n
        board = SPEC[self.model][1]
        points = []
        for i, n in live.items():
            age = t - n["start"]
            progress = age / max(0.001, n["end"] - n["start"])
            fret = n["fret"] + n.get("capo", 0)
            if n.get("slideTo") is not None:
                fret += (n["slideTo"] - n["fret"]) * _smooth((progress - 0.4) / 0.6)
            pitch = 0.18 * math.sin(34 * age) if n.get("vibrato") else 0.0
            if n.get("bend"):
                pitch += np.interp(
                    progress, [p["at"] for p in n["bend"]], [p["semitones"] for p in n["bend"]]
                )
            pull = max(-4.0, min(4.0, pitch)) * (-4.4 if i < len(lines) / 2 else 4.4)
            stop = 1.0 - 2 ** (-max(0.0, fret) / 12)
            y = np.interp(stop, u, self._straight[i]) + pull
            lift = 1.07 + float(lines[i, 0, 2]) - y * y / (2.0 * board) if fret > 0 else 1.7
            phase = 2 * math.pi * age * (5 + (n["midi"] - 40) * 0.09)
            amp = 1.95 * math.exp(-age * (32 if n.get("dead") else 2.3))
            # Only the speaking length vibrates. The slower visual carrier
            # avoids temporal aliasing at common film frame rates.
            v = np.maximum((u - stop) / (1.0 - stop), 0.0)
            w = np.where(u < stop, u / max(0.0001, stop), 1.0 - v)
            wave = amp * (
                np.sin(math.pi * v) * math.sin(phase)
                + 0.36 * np.sin(2 * math.pi * v) * math.sin(2.02 * phase + 0.5)
            )
            lines[i, :, 0] += pull * w + wave
            lines[i, :, 1] = 1.7 + (lift - 1.7) * w + (4 - 1.7) * v + 0.12 * wave
            # Scale labels and glow share the same moving fret position.
            x = 0.5 * (2.0 - 2 ** (-fret / 12) - 2 ** ((1.0 - fret) / 12)) if fret >= 1 else -0.009
            center = (x * self._scale, y, lift + 2.0)
            midi = n["midi"] + (fret - n["fret"] - n.get("capo", 0)) + pitch
            self.played.append((center, midi, bool(n.get("dead"))))
            if markers:
                spring = _rebound(t, n, notes)
                points.append((center, 0.31 * (1.0 - math.exp(-age * 9.0)), spring))
                strength = (0.4 + 0.6 * math.exp(-age * 4)) * (1.0 + 0.65 * spring)
                lines[i, :, 3] = strength * np.exp(-np.abs(u - x) * 6.0)
        # Adjacent strings move with the one being bent at physical contact.
        for i in range(1, len(lines)):
            down = lines[i - 1, :, 0] < self._straight[i - 1]
            np.minimum(lines[i, :, 0], lines[i - 1, :, 0] - 1.8, out=lines[i, :, 0], where=down)
        for i in range(len(lines) - 2, -1, -1):
            lines[i, :, 0] = np.maximum(lines[i, :, 0], lines[i + 1, :, 0] + 1.8)
        self._wires.write(lines)
        return self._poses, points

    def draw(self, vp, eye, t, notes, style, markers, finish="original", region=(0, 0, 1, 1)):
        ctx = self.ctx
        ctx.enable_only(gl.DEPTH_TEST)
        ctx.depth_func = "<="
        target = ctx.fbo
        target.depth_mask = True
        if self.keyboard:
            poses, points = self._keys(t, notes, markers)
        else:
            poses, points = (self._drums if self.kit else self._guitar)(t, notes, markers)
        matrices = [poses[p[0]] @ p[1] for p in self._parts]
        self._depth_passes(matrices)
        width, height = ctx.viewport[2:]
        slope = 2.0 / (height * np.linalg.norm(vp[1, :3]))
        rim, kick, cue = PRESETS[style].instrument
        prog = self._surface
        _write_mat(prog["vp"], vp)
        prog["eye"].value = tuple(eye)
        prog["pixelSlope"].value = slope
        prog["time"].value = t
        prog["rimColor"].value = rim
        prog["kickColor"].value = kick
        prog["lightField"].value = (region[0], region[2] / width) if style == "duo" else (0, 0)
        if style == "duo":
            prog["screenRight"].value = tuple(vp[0, :3] / np.linalg.norm(vp[0, :3]))
        prog["cue"].value = cue
        paint = paint_values(self.model, finish)
        if paint:
            for name, value in zip(("paintCenter", "paintMid", "paintEdge", "paintParams"), paint):
                prog[name].value = value
        self._body_mask.use(5)
        prog["stringMesh"].value = False
        prog["markerCount"].value = len(points)
        if points:
            data = np.zeros((10, 4), "f4")
            for i, (pos, phase, spring) in enumerate(points):
                data[i] = (*pos, (1.0 - phase) * (1.0 + 0.38 * spring))
            prog["pulses"].write(data)
        self._maps[0][1].use(2)
        self._maps[1][1].use(3)
        (self._wires or self._white).use(4)
        if self.kit:
            # The soft edge blends into the stage. Keep it out of the
            # depth buffer to preserve the backdrop's independent bokeh.
            ctx.enable(gl.BLEND)
            ctx.blend_func = gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA
            target.depth_mask = False
            _write_mat(self._rug.program["vp"], vp)
            self._rug.program["rim"].value = rim
            self._rug.program["kick"].value = kick
            self._rug.render(mode=gl.TRIANGLE_STRIP, vertices=4)
            target.depth_mask = True
            ctx.disable(gl.BLEND)
        for mat, (group, _, vao, _, tint, surface, albedo, orm, membrane, kind) in zip(
            matrices, self._parts
        ):
            if tint[3] < 1.0:
                ctx.enable(gl.BLEND)
                ctx.blend_func = gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA
                target.depth_mask = False
            _write_mat(prog["model"], mat)
            prog["tint"].value = tint
            if self.keyboard:
                prog["keyLight"].value = self._lamps.get(group, (0.0, 0.0))
            prog["finish"].value = surface
            prog["paintKind"].value = kind if paint else 0
            prog["membrane"].value = membrane
            prog["vibration"].value = self._vibration.get(group, (0.0, 0.0)) if membrane else (0.0, 0.0)
            albedo.use(0)
            orm.use(1)
            vao.render()
        ctx.disable(gl.BLEND)
        target.depth_mask = True
        if self._wires is not None:
            _write_mat(prog["model"], IDENTITY)
            prog["stringMesh"].value = True
            prog["paintKind"].value = 0
            prog["tint"].value = (0.86, 0.81, 0.71, 1.0)
            prog["finish"].value = (0.68, 0.245, 0.0, 0.0)
            self._white.use(0)
            self._white.use(1)
            self._cylinders.render()
        if points and not self.kit:
            # The emissive halo is additive. Retain actual surface depths
            # so the camera's depth-of-field pass can defocus distant notes.
            ctx.enable(gl.BLEND)
            ctx.blend_func = gl.ONE, gl.ONE
            target.depth_mask = False
            prog = self._pulse
            _write_mat(prog["vp"], vp)
            prog["aspect"].value = width / height
            prog["pixelSlope"].value = slope
            prog["size"].value = (7.1, 8.0)
            prog["cue"].value = cue
            for pos, phase, spring in points:
                # The glow is a camera-facing sprite. Bias only its depth
                # so the back half of a ring cannot clip into a tilted fret.
                prog["center"].value = tuple(pos + _unit(np.subtract(eye, pos)) * 4.5)
                prog["phase"].value = phase
                prog["spring"].value = spring
                self._billboard.render(mode=gl.TRIANGLE_STRIP, vertices=4)
            target.depth_mask = True
            ctx.disable(gl.BLEND)
        ctx.depth_func = "<"

    def _keys(self, t, notes, markers):
        poses = dict(self._poses)
        self._lamps = {
            "TouchView": (0.0, 0.98),
            "Wave display": (0.0, 0.98),
            "Status lamps": (0.0, 2.1),
            "White diodes": (0.0, 1.12),
        }
        self.played = []
        for pitch, (angle, strength) in key_motion(t, notes, self.model).items():
            group = f"Key{pitch}"
            poses[group] = poses[group] @ _tilt(angle)
            if strength > 0:
                self.played.append((contact(pitch, angle, self.model), pitch, False))
                if markers:
                    self._lamps[group] = (strength, 0.0)
        return poses, []

    def _drums(self, t, notes, markers):
        poses = dict(self._poses)
        prev, upcoming, hands = {}, {}, [[], []]
        for n in notes:
            key = n.get("target")
            if key not in CONTACT:
                continue
            if n["start"] <= t:
                prev[key] = n
            else:
                upcoming.setdefault(key, n)
            if key == "Kick" or n["midi"] == 44:
                continue
            hand = n.get("hand", int(key not in ("Snare", "High", "Crash")))
            if not hands[hand] or hands[hand][-1]["start"] != n["start"]:
                hands[hand].append(n)

        def point(h, side=None):
            key = h["target"]
            x, y, z = CONTACT[key]
            if key == "Ride" and h["midi"] == 53:
                x, y, z = -42, -25, -16
            if key == "Snare" and h["midi"] == 37:
                x, y, z = -99, -129, 9
            if side is not None and key not in CYMBALS:
                x += 20 if side else -12
            return (poses[key] @ (x, y, z, 1))[:3]

        points = []
        self._vibration.clear()
        for key in CONTACT:
            hit, future = prev.get(key), upcoming.get(key)
            age = t - hit["start"] if hit else math.inf
            until = future["start"] - t if future else math.inf
            if key == "Kick":
                poses["Beater"] = poses["Beater"] @ _tilt(-0.59 * math.exp(-19 * min(age, until)))
            if key in HEAD_RADIUS and age < 0.32:
                radius = HEAD_RADIUS[key]
                # Slow the oscillation for 24–60 fps display. Larger heads
                # ring longer and lower. Each displacement is in mm.
                rate = 8.6 * math.sqrt(178.0 / radius)
                amplitude = -2.7 * hit.get("velocity", 0.85) * math.exp(-2.3 * rate * age)
                self._vibration[key] = (amplitude * math.cos(math.tau * rate * age), 1.0 / radius)
            if key in CYMBALS:
                tilt = 0.0
                if age < 1.5:
                    strength = 0.55 + 0.45 * hit.get("velocity", 0.85)
                    tilt = strength * (0.025 if key == "Hat" else 0.095)
                    tilt *= math.exp(-age * (18.0 if key == "Hat" else 3.6))
                phase = age if tilt else 0.0
                poses[key] = poses[key] @ _tilt(
                    tilt * math.sin(41 * phase), 0.63 * tilt * math.sin(37 * phase)
                )
                if key == "Hat":
                    gap = 24 if not hit or hit["midi"] == 46 else 15 * _smooth((age - 0.14) / 0.16)
                    raised = 24 if future and future["midi"] == 46 else 0
                    poses[key][2, 3] += raised + (gap - raised) * _smooth(until / min(0.085, age + until))
            if markers and age < 0.29:
                points.append((point(hit, hit.get("hand")), age / 0.29, 0.0))
        for i, strokes in enumerate(hands):
            last = next((h for h in reversed(strokes) if h["start"] <= t), None)
            nxt = next((h for h in strokes if h["start"] > t), None)
            since = t - last["start"] if last else math.inf
            until = nxt["start"] - t if nxt else math.inf
            gap = since + until
            tip = np.array([116.0 if i else -112.0, 117.0, 819.0 if i else 789.0])
            if gap <= 0.58:
                phase = since / gap
                tip += (point(last, i) - tip) * (1.0 - _smooth(phase)) + (point(nxt, i) - tip) * _smooth(
                    phase
                )
                tip[2] += (
                    math.sin(phase * math.pi)
                    * min(188.0, 620 * gap)
                    * (0.58 + 0.5 * last.get("velocity", 0.85))
                )
            elif min(since, until) < 0.28:
                # For separated hits, blend smoothly through the raised rest
                # position, even if the next attack changes the target drum.
                dt = min(since, until)
                u = dt / min(0.28, gap * 0.5)
                h = last if since <= until else nxt
                tip += (point(h, i) - tip) * (1.0 - _smooth(u))
                tip[2] += 128.0 * math.sin(math.pi * math.sqrt(u)) * (0.58 + 0.5 * h.get("velocity", 0.85))
            cross = max(0.0, min(1.0, -tip[0] / 410.0)) if i else 0.0
            grip = np.array(
                [
                    (237.0 if i else -242.0) + 0.22 * tip[0],
                    -473.0,
                    max(tip[2] - 208, 719.0 + i * 35 + cross * 70),
                ]
            )
            z = _unit(tip - grip)
            x = _unit(np.cross(z, (0.0, 0.0, 1.0)))
            pose = np.eye(4)
            pose[:3, :3] = np.column_stack((x, np.cross(z, x), z))
            pose[:3, 3] = tip
            poses[("StickL", "StickR")[i]] = pose
        return poses, points
