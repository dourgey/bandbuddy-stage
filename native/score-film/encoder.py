"""Hardware-adaptive offline export. The score clock drives every attempt, including retries."""

from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import os
import subprocess
import time
import uuid

from concert import BANK, HIDE, executable, resolution, timecode
from gpu_frames import FrameStream, FrameError
from nvenc_bridge import DirectEncoder, DirectError, available
from optics import Engine


def audio(concert, path, progress):
    import soundtrack

    progress(0.0, "正在准备乐器音源")
    soundtrack.render(
        concert.audio_parts(),
        concert.start,
        concert.end,
        BANK,
        Path(path),
        lambda f: progress(f, f"正在合成乐谱  {min(100, int(f * 100))}%"),
    )


def export(concert, out, progress, audio_cache=None):
    out = Path(out)
    if out.suffix.lower() != ".mp4":
        raise ValueError("导出文件需要使用 .mp4 后缀")
    out.parent.mkdir(parents=True, exist_ok=True)
    temp_out = out.with_name(".stage-" + uuid.uuid4().hex + ".mp4")
    try:
        with TemporaryDirectory(prefix="BandBuddyStage-") as td:
            wav = None
            if concert.cfg["mix"] != "mute":
                if audio_cache and Path(audio_cache).exists():
                    wav = audio_cache
                else:
                    wav = Path(td) / "mix.wav"
                    audio(concert, wav, lambda f, label: progress(0.17 * f, label))
            encode(concert, temp_out, wav, progress, Path(td) / "ffmpeg.log")
        # A cancellation during the MP4 fast-start pass must preserve the destination.
        progress(0.999, "正在保存视频")
        os.replace(temp_out, out)
    finally:
        temp_out.unlink(missing_ok=True)


def export_jobs(jobs, progress, cached=None):
    """An identical band mix is shared by every shot in a per-track batch."""
    with TemporaryDirectory(prefix="StageBatch-") as td:
        first = jobs[0][0]
        batch = len(jobs) > 1
        share = batch and first.cfg["mix"] == "band"
        start = 0.0
        if share and not (cached and Path(cached).is_file()):
            cached = Path(td) / "band.wav"
            start = 0.17 / len(jobs)
            audio(first, cached, lambda f, label: progress(start * f, label))
        for i, (scene, out) in enumerate(jobs):
            prefix = f"轨道 {i + 1}/{len(jobs)}   " if batch else ""
            export(
                scene,
                out,
                lambda f, label: progress(start + (1 - start) * (i + f) / len(jobs), prefix + label),
                cached if share or not batch else None,
            )
    return jobs[0][1]


def _supported(ffmpeg, size, fps, codec):
    # A codec listed by FFmpeg may have no usable device, driver or free sessions.
    w, h = size
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-f",
        "lavfi",
        "-i",
        f"color=s={w}x{h}:r={fps}",
        "-vf",
        "format=nv12",
        "-frames:v",
        "2",
        *codec,
        "-f",
        "null",
        "-",
    ]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=10, creationflags=HIDE).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def _codecs(ffmpeg, gpu, size, fps, fine):
    q = "15" if fine else "17"
    candidates = {
        "NVIDIA": ["h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr", "-cq", q, "-b:v", "0"],
        "INTEL": ["h264_qsv", "-preset", "slow", "-global_quality", q, "-look_ahead", "0"],
        "AMD": ["h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", q, "-qp_p", q, "-qp_b", q],
    }
    name = gpu.upper().replace("RADEON", "AMD")
    for vendor in sorted(candidates, key=lambda k: k not in name):
        args = ["-c:v", *candidates[vendor]]
        if _supported(ffmpeg, size, fps, args):
            yield args
    yield ["-c:v", "libx264", "-preset", "medium" if fine else "fast", "-crf", q]


def _command(ffmpeg, size, fps, codec, wav, target, legacy_fine):
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    if codec is None:
        # No B frames in the native encoder. Timestamp each access unit in source time base.
        cmd += ["-f", "h264", "-r", str(fps), "-i", "pipe:0"]
        video = ["-c:v", "copy", "-bsf:v", "setts=pts=N:dts=N:duration=1"]
    else:
        w, h = size
        cmd += [
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            f"{w}x{h}",
            "-r",
            str(fps * (2 if legacy_fine else 1)),
            "-i",
            "pipe:0",
        ]
        filters = f"tmix=frames=2,select='mod(n,2)',setpts=N/({fps}*TB)," if legacy_fine else ""
        fmt = "nv12" if codec[1] in ("h264_amf", "h264_qsv") else "yuv420p"
        filters += f"scale=out_color_matrix=bt709:in_range=pc:out_range=tv,format={fmt}"
        video = [
            "-vf",
            filters,
            "-r",
            str(fps),
            *codec,
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
        ]
    if wav:
        cmd += ["-i", str(wav), "-c:a", "aac", "-b:a", "256k", "-ar", "48000"]
    return cmd + video + ["-movflags", "+faststart", str(target)]


class CodecError(RuntimeError):
    pass


@contextmanager
def _pipe(cmd, log):
    with log.open("wb") as err:
        p = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, creationflags=HIDE
        )
        try:
            yield p.stdin
            p.stdin.close()
            if p.wait(timeout=240):
                raise BrokenPipeError()
        except (BrokenPipeError, subprocess.TimeoutExpired, OSError) as exc:
            if isinstance(exc, InterruptedError):
                raise
            detail = log.read_text("utf-8", errors="replace").strip()
            if "No space left" in detail or "Permission denied" in detail:
                raise RuntimeError(detail[-720:]) from exc
            raise CodecError("视频封装失败  " + (detail[-720:] or str(exc))) from exc
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            if not p.stdin.closed:
                try:
                    p.stdin.close()
                except OSError:
                    pass


def _attempt(engine, concert, codec, ffmpeg, wav, target, log, progress, legacy=False):
    fps = concert.cfg["fps"]
    fine = concert.cfg["quality"] == "max"
    frames = max(1, math.ceil(concert.duration * fps - 1e-6))
    name = "NVENC · 显存直连" if codec is None else codec[1]
    cmd = _command(ffmpeg, engine.size, fps, codec, wav, target, legacy and fine)
    buffers = nullcontext() if legacy else FrameStream(engine, fine)
    bridge = DirectEncoder(engine, fps, fine) if codec is None else nullcontext()
    with buffers as stream, bridge as direct, _pipe(cmd, log) as pipe:
        then = tick = time.perf_counter()
        for i in range(frames):
            instant = concert.start + i / fps
            if legacy:
                end = concert.shot_at(instant).end
                for j in range(2 if fine else 1):
                    t = min(instant + j * 0.5 / fps, end - 1e-7)
                    pipe.write(engine.frame(concert, t, score_time=instant))
            else:
                fbo = stream.draw(concert, instant, fps)
                if direct:
                    direct.submit(fbo, pipe)
                else:
                    stream.send(pipe)
            now = time.perf_counter()
            if i == 0 or now - tick > 0.22:
                tick = now
                rate = (i + 1) / max(0.01, now - then)
                eta = timecode((frames - i - 1) / rate)
                label = f"{name}    {i + 1} / {frames} 帧    {rate:.1f} fps    剩余约 {eta}"
                progress(0.17 + 0.82 * (i + 1) / frames, label)
        if direct:
            direct.finish(pipe)
        if stream:
            stream.finish()
        progress(0.99, f"{name}    封装 MP4")


def encode(concert, temp_out, wav, progress, log):
    size = resolution(concert.cfg)
    fps = concert.cfg["fps"]
    fine = concert.cfg["quality"] == "max"
    ffmpeg = executable("ffmpeg")
    progress(0.17, "正在匹配显卡与视频编码器")
    engine = Engine(size, concert.cfg["quality"])
    try:
        engine.begin_video(concert)

        def attempt(codec, legacy=False):
            _attempt(engine, concert, codec, ffmpeg, wav, temp_out, log, progress, legacy)

        # Try actual GL interop, session creation and encoding on the rendering device.
        # Never append to a failed file. Each retry starts at the exact same score time.
        if available(engine):
            try:
                return attempt(None)
            except (DirectError, CodecError, FrameError):
                engine.ctx.clear_errors()
                progress(0.17, "显存直连不可用，正在切换传输方式")
        legacy = False
        for codec in _codecs(ffmpeg, engine.gpu, size, fps, fine):
            try:
                if not legacy:
                    try:
                        return attempt(codec)
                    except FrameError:
                        legacy = True
                        engine.ctx.clear_errors()
                        progress(0.17, "正在切换低显存路径")
                return attempt(codec, True)
            except CodecError:
                if codec[1] == "libx264":
                    raise
                progress(0.17, "正在切换兼容编码器")
    finally:
        engine.close()
