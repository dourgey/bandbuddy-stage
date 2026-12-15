"""Direct WGL -> CUDA -> NVENC. This module never reads uncompressed pixels to the host."""

from contextlib import ExitStack
import ctypes as ct
import os
from pathlib import Path

import moderngl as gl

from concert import BASE, FROZEN
from optics import VERT

# Four consecutive bytes per RGBA texel. NV12 = Y rows followed by interleaved
# half-resolution CbCr rows. Linear positions in this target are in file order.
PACK = """#version 330
uniform sampler2D rgba;
out vec4 packedColor;
const vec3 luma = vec3(.2126, .7152, .0722);
float y(ivec2 p) {return 16. + 219.*dot(texelFetch(rgba,p,0).rgb, luma);}
vec2 uv(ivec2 p) {
    vec3 c = (texelFetch(rgba,p,0).rgb + texelFetch(rgba,p+ivec2(1,0),0).rgb
            + texelFetch(rgba,p+ivec2(0,1),0).rgb + texelFetch(rgba,p+ivec2(1,1),0).rgb)*.25;
    return 128. + (112. / vec2(.9278,.7874)) * (c.br - dot(c,luma));
}
void main(){
    ivec2 p = ivec2(gl_FragCoord.xy);
    p.x *= 4;
    int h = textureSize(rgba,0).y;
    if (p.y < h) {
        packedColor = vec4(y(p), y(p+ivec2(1,0)), y(p+ivec2(2,0)), y(p+ivec2(3,0))) / 255.;
    } else {
        p.y = (p.y - h)*2;
        packedColor = vec4(uv(p), uv(p+ivec2(2,0))) / 255.;
    }
}
"""


class DirectError(RuntimeError):
    """The active adapter/driver cannot sustain this export."""


def library_path():
    if FROZEN:
        return BASE / "bin" / "stage_nvenc.dll"
    return Path(os.environ.get("BB_STAGE_NVENC", BASE / "dist" / "bridge" / "stage_nvenc.dll"))


def available(engine):
    return os.name == "nt" and "NVIDIA" in engine.gpu.upper() and library_path().is_file()


def _load():
    lib = ct.CDLL(str(library_path().resolve()), winmode=0x800)  # driver dependencies only from System32
    lib.stage_open.argtypes = [ct.c_uint] * 5 + [ct.c_char_p]
    lib.stage_open.restype = ct.c_void_p
    lib.stage_packet.argtypes = [ct.c_void_p, ct.c_int, ct.POINTER(ct.c_void_p), ct.c_char_p]
    lib.stage_packet.restype = ct.c_int
    lib.stage_close.argtypes = [ct.c_void_p]
    lib.stage_close.restype = None
    return lib


class DirectEncoder:
    def __init__(self, engine, fps, fine):
        self.ctx = engine.ctx
        self.engine = engine
        self.fps = fps
        self.quality = 15 if fine else 17
        self.cleanup = ExitStack()
        self.error = ct.create_string_buffer(320)
        self.frames = self.packets = 0

    def _keep(self, obj):
        self.cleanup.callback(obj.release)
        return obj

    def __enter__(self):
        w, h = self.engine.size
        if w % 4 or h % 2:
            raise DirectError("NV12 alignment")
        try:
            self.lib = _load()
            texture = self._keep(self.ctx.texture((w // 4, h * 3 // 2), 4, dtype="f1"))
            self.target = self._keep(self.ctx.framebuffer(texture))
            p = self._keep(self.ctx.program(vertex_shader=VERT, fragment_shader=PACK))
            p["rgba"].value = 0
            self.vao = self._keep(self.ctx.vertex_array(p, []))
            self.session = self.lib.stage_open(texture.glo, w, h, self.fps, self.quality, self.error)
            if not self.session:
                raise DirectError(self.error.value.decode(errors="replace"))
            self.cleanup.callback(self.lib.stage_close, self.session)
        except (OSError, AttributeError, gl.Error, DirectError, MemoryError) as e:
            self.cleanup.close()
            raise DirectError(str(e)) from e
        return self

    def _pump(self, stream, flush):
        data = ct.c_void_p()
        size = self.lib.stage_packet(self.session, flush, ct.byref(data), self.error)
        if size < 0:
            raise DirectError(self.error.value.decode(errors="replace"))
        if size:
            stream.write(ct.string_at(data, size))
            self.packets += 1
        return size

    def submit(self, fbo, stream):
        self.target.use()
        self.ctx.enable_only(0)
        fbo.color_attachments[0].use(0)
        self.vao.render(vertices=3)
        err = self.ctx.error
        if err != "GL_NO_ERROR":
            raise DirectError(err)
        self._pump(stream, False)
        self.frames += 1

    def finish(self, stream):
        while self._pump(stream, True):
            pass
        if not self.frames or self.frames != self.packets:
            raise DirectError(f"NVENC returned {self.packets}/{self.frames} frames")

    def __exit__(self, *args):
        try:
            self.engine.out.use()
        finally:
            self.cleanup.close()
