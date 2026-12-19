"""Hardware-adaptive offline export. The score clock drives every attempt, including retries."""

from contextlib import contextmanager, nullcontext, suppress
from copy import copy, deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import os
import re
import subprocess
import time
import uuid

from concert import BANK, HIDE, executable, resolution, timecode
from gpu_frames import FrameStream, FrameError
from nvenc_bridge import DirectEncoder, DirectError, available
from optics import Engine


# Some Windows readers hold a handle without FILE_SHARE_DELETE after the muxer exits.
_SAVE_DELAYS = (0.1, 0.2, 0.4) + (0.5,) * 18


class VideoSaveError(RuntimeError):
    """The encode completed, but Windows refused to publish the requested filename."""


def _publish(temp_out, out, progress):
    # An existing destination opened without delete sharing may report ACCESS_DENIED
    # rather than SHARING_VIOLATION. Never remove a pre-existing destination first.
    for attempt in range(len(_SAVE_DELAYS) + 1):
        if attempt:
            progress(0.999, f"等待文件解除占用    {out.name}")
            time.sleep(_SAVE_DELAYS[attempt - 1])
        progress(0.999, "正在保存视频")
        try:
            os.replace(temp_out, out)
            return
        except OSError as exc:
            locked = getattr(exc, "winerror", None) in (5, 32, 33)
            if locked and attempt < len(_SAVE_DELAYS) and not out.is_dir():
                continue
            # Keep the finished movie even when an open player pins the old destination.
            # On Windows rename never overwrites an existing file.
            saved = temp_out
            if locked and os.name == "nt":
                alternate = out.with_name(f"{out.stem}-恢复-{uuid.uuid4().hex[:8]}.mp4")
                with suppress(OSError):
                    temp_out.rename(alternate)
                    saved = alternate
            if not saved.exists():
                raise
            reason = "文件被占用或无权改名" if locked else str(exc)
            hint = "。解除占用后可将 .part 改为 .mp4" if saved == temp_out else ""
            raise VideoSaveError(
                f"{out.name} 未能保存到指定位置，{reason}。完整视频已保留在 {saved}{hint}"
            ) from exc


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
    # Keep the working file on the same volume for atomic publication, but out of
    # Windows Explorer's MP4 thumbnail/metadata pipeline until fast-start is done.
    temp_out = out.with_name(".stage-" + uuid.uuid4().hex + ".part")
    complete = False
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
            complete = True
        _publish(temp_out, out, progress)
    except BaseException as exc:
        # Cancellation discards an unpublished result. Never let a second sharing
        # violation in cleanup hide the original error or delete a finished movie.
        if not complete or isinstance(exc, InterruptedError):
            with suppress(OSError):
                temp_out.unlink(missing_ok=True)
        raise


def track_jobs(concert, folder):
    """Render full frames for each included instrument, sharing the indexed score."""
    jobs = []
    for i in concert.visible:
        scene = copy(concert)
        scene.cfg = dict(
            deepcopy(concert.cfg), mode="single", track=i, reader=i, solo_track=i, cuts={}, cut_modes={}
        )
        scene.direct_shots()
        model = scene.cfg["models"][i]
        label = ""
        if concert.cfg["mode"] == "split":
            # Score names can contain path separators, control characters or Windows wildcards.
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", scene.parts[i].data["name"])[:60].strip(" .-")
            if name:
                label = name + "-"
        jobs.append((scene, folder / f"{i + 1:02}-{label}{model}.mp4"))
    return jobs


def split_jobs(concert, out):
    """Keep the requested ensemble master first. Never reuse an earlier batch's track folder."""
    if concert.cfg["mode"] != "split" or out.suffix.lower() != ".mp4":
        raise ValueError("同时导出单轨视频需要选择分区合奏和 MP4 格式。")
    folder = out.with_name(f"{out.stem}-分轨")
    number = 1
    while folder.exists():
        number += 1
        folder = out.with_name(f"{out.stem}-分轨-{number}")
    return [(concert, out), *track_jobs(concert, folder)]


def export_jobs(jobs, progress, cached=None):
    """An identical band mix is shared by every shot in a per-track batch."""
    with TemporaryDirectory(prefix="StageBatch-") as td:
        first = jobs[0][0]
        batch = len(jobs) > 1
        combined = batch and first.cfg["mode"] == "split"
        share = batch and first.cfg["mix"] == "band"
        start = 0.0
        if share and not (cached and Path(cached).is_file()):
            cached = Path(td) / "band.wav"
            start = 0.17 / len(jobs)
            audio(first, cached, lambda f, label: progress(start * f, label))
        unsaved = []
        for i, (scene, out) in enumerate(jobs):
            prefix = ""
            if batch:
                name = "合奏" if combined and i == 0 else f"单轨 {scene.cfg['track'] + 1:02}"
                prefix = f"{i + 1}/{len(jobs)}   {name}   "
                progress(start + (1 - start) * i / len(jobs), prefix + "正在准备视频")
                if combined and i == 1:
                    # Another export may have claimed the folder while the master was encoding.
                    out.parent.mkdir(parents=True, exist_ok=False)
            try:
                export(
                    scene,
                    out,
                    lambda f, label: progress(start + (1 - start) * (i + f) / len(jobs), prefix + label),
                    cached if share or not batch else None,
                )
            except VideoSaveError as exc:
                if not batch:
                    raise
                unsaved.append(str(exc))
        if unsaved:
            if len(unsaved) > 1:
                unsaved.append(
                    f"已渲染 {len(jobs)} 条视频，{len(unsaved)} 条需要改名。展开详细信息可查看路径。"
                )
            raise VideoSaveError("\n".join(unsaved))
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
    return cmd + video + ["-movflags", "+faststart", "-f", "mp4", str(target)]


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
