"""The score is the clock. All cuts and exposure cues are reproducible on random seek."""

from functools import cached_property
import bisect
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace

from finishes import FINISHES
from lighting import PRESETS

BASE = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, "frozen", False))
ASSETS = BASE / "guitar" if FROZEN else BASE.parents[1] / "site" / "guitar"
BANK = Path(os.getenv("BB_STAGE_BANK", BASE / "bank"))
HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODELS = {
    "lp": "Gibson  •  Les Paul",
    "tele": "Fender  •  Telecaster",
    "prs": "PRS  •  Custom 24",
    "jem": "Ibanez  •  JEM7VP",
    "bass": "Fender  •  Bass",
    "tama": "TAMA  •  Studio Kit",
    "synth": "KORG  •  KRONOS 61 SE",
    "nord": "Nord  •  Stage 3 Compact",
}
VIEWS = {
    "auto": "自动运镜",
    "hero": "全景环绕",
    "follow": "跟随演奏",
    "neck": "全指板 / 鼓手视角",
    "body": "琴身 / 铜镲",
    "macro": "琴弦 / 军鼓微距",
    "fixed": "固定全景",
}
LIGHTS = {key: preset.name for key, preset in PRESETS.items()}
KEY_VIEWS = {**VIEWS, "neck": "全键盘", "body": "面板特写", "macro": "触键微距"}
MIX = {"band": "乐队合奏", "solo": "独听选定轨", "mute": "无声画面"}
MARKERS = {"glow": "发光提示", "off": "不显示", "scale": "音阶显示"}
MODES = {"single": "单镜头", "split": "分区合奏", "stage": "同台全景"}
NOTATION = {"simple": "精简谱", "original": "原谱 · 带节奏与技法", "standard": "原谱 · 五线谱与指位谱"}


def executable(name):
    if FROZEN:
        path = BASE / "bin" / (name + ".exe")
    else:
        path = Path(os.environ.get("BB_STAGE_" + name.upper()) or shutil.which(name) or "")
    if not path.is_file():
        raise RuntimeError(f"缺少 {name} 运行组件，请使用完整的程序目录。")
    return str(path)


def read_score(path):
    path = Path(path).resolve() if path else None
    if path and not path.is_file():
        raise ValueError("找不到乐谱文件，请检查路径。")
    proc = subprocess.run(
        [executable("node"), str(BASE / "import.mjs"), str(ASSETS), str(path) if path else ":demo:"],
        capture_output=True,
        creationflags=HIDE,
        timeout=90,
    )
    if proc.returncode:
        message = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise ValueError(message[-1][:250] if message else "曲谱解析失败")
    song = json.loads(proc.stdout)
    song["title"] = song["title"].strip() or path.stem
    return song


def settings(song):
    parts = song["tracks"]
    models = [
        ("lp", "prs", "jem", "tele")[i % 4]
        if p["kind"] == "guitar"
        else {"bass": "bass", "drums": "tama", "synth": "nord"}[p["kind"]]
        for i, p in enumerate(parts)
    ]
    return dict(
        mode="single",
        visible=list(range(len(parts))),
        reader=0,
        solo_track=-1,
        track=-1,
        models=models,
        finishes=[{} for _ in parts],
        drives=[0 if p["kind"] == "synth" else 62 if p["program"] in (29, 30) else 16 for p in parts],
        first=1,
        last=len(parts[0]["measures"]),
        view="auto",
        style="amber",
        motion=85,
        period=2,
        markers="glow",
        mix="band",
        tab=False,
        notation="original" if song.get("engraved") else "simple",
        shape="wide",
        height=1080,
        fps=30,
        quality="high",
        cuts={},
        cut_modes={},
    )


def load_project(filename):
    project = Path(filename).resolve()
    obj = json.loads(project.read_text("utf-8"))
    if obj.get("version") != 1:
        raise ValueError("不支持这个工程版本。")
    source = (project.parent / obj["score"]).resolve() if obj["score"] else None
    song = read_score(source)
    cfg = settings(song)
    defaults = cfg.copy()
    cfg.update(obj["settings"])
    # A named synth transcribed on TAB used to consume a guitar slot.
    # Keep that track's visibility, mix and cues when reopening the project.
    for i, track in enumerate(song["tracks"]):
        if track["kind"] != "synth":
            continue
        for field in ("models", "finishes", "drives"):
            if i == len(cfg[field]):
                cfg[field].append(defaults[field][i])
        if i < len(cfg["models"]) and cfg["models"][i] in ("lp", "prs", "jem", "tele"):
            cfg["models"][i] = "nord"
            cfg["finishes"][i] = {}
            cfg["drives"][i] = 0
    # Version 1 projects originally stored the glow checkbox as a Boolean.
    if isinstance(cfg["markers"], bool):
        cfg["markers"] = "glow" if cfg["markers"] else "off"
    Concert(song, cfg)
    return source, song, cfg


def save_project(path, source, cfg):
    path = Path(path).resolve()
    try:
        rel = os.path.relpath(source, path.parent) if source else None
    except ValueError:
        rel = str(source)
    path.write_text(
        json.dumps(dict(version=1, score=rel, settings=cfg), ensure_ascii=False, indent=2), "utf-8"
    )


def resolution(cfg):
    h = cfg["height"]
    return (h * 16 // 9, h) if cfg["shape"] == "wide" else (h, h * 16 // 9)


def timecode(t, detail=False):
    ms = int(round(max(t, 0) * 1000))
    return f"{ms // 60000:02d}:{ms // 1000 % 60:02d}" + (f".{ms % 1000 // 10:02d}" if detail else "")


class Part:
    def __init__(self, data):
        self.data = data
        self.kind = data["kind"]
        self.bars = data["measures"]
        self.notes = data["notes"]
        self.starts = [n["start"] for n in self.notes]
        self.longest = max((n["end"] - n["start"] for n in self.notes), default=0)

    @cached_property
    def fingerings(self):
        from fingering import Fingerings

        return Fingerings(self)

    def onsets(self, start, end):
        return self.notes[
            bisect.bisect_left(self.starts, start - 1e-5) : bisect.bisect_left(self.starts, end - 1e-5)
        ]

    def sounding(self, start, end):
        """Keep tied notes on camera, but never mistake drum tails for strikes."""
        if self.kind == "drums":
            return self.onsets(start, end)
        return [n for n in self.onsets(start - self.longest, end) if n["end"] > start + 1e-5]

    def presence(self, t):
        """Ease the lights down through long rests, returning before the next attack."""
        notes = self.onsets(t - self.longest - 1.0, t + 0.5)
        if not notes:
            return 0.0
        distance = min(max((n["start"] - t) * 2, t - n["end"], 0) for n in notes)
        u = min(1.0, (1 - distance) * 1.6)
        return u * u * (3 - 2 * u)

    def around(self, t):
        release = 0.12 if self.kind == "synth" else 0
        lo = bisect.bisect_left(self.starts, t - max(1.5, self.longest + release))
        hi = bisect.bisect_right(self.starts, t + 0.6)
        return [
            dict(n, capo=self.data["capo"])
            for n in self.notes[lo:hi]
            if n["end"] >= t - release or n["start"] >= t - 1.5
        ]


@dataclass(frozen=True)
class Shot:
    start: float
    end: float
    track: int
    view: str
    bar: int
    custom: bool = False


class _Phrase:
    """Musical action available to film in one candidate shot."""

    def __init__(self, part, start, end, bpm):
        self.kind = part.kind
        self.notes = ns = part.sounding(start, end)
        self.hold = bool(ns) and ns[-1]["start"] < start - 1e-5
        if not ns:
            self.score = -math.inf
            return

        # A six-string chord is one attack. Reward activity throughout the
        # window, rather than a burst of notes followed by a long silence.
        beat = 60 / max(1, bpm)
        attacks = len({max(start, n["start"]) for n in ns})
        self.density = attacks * beat / (end - start)
        delay = max(0.0, ns[0]["start"] - start)
        tail = max(0.0, end - max(n["end"] for n in ns))
        self.score = (
            0.26 * min(2.0, self.density)
            + 0.2 * any(n.get("accent") for n in ns)
            - 1.8 * (delay + tail) / (end - start)
            - 0.6 * min(1.0, delay / beat)
        )
        if part.kind == "drums":
            snare = [n["start"] for n in ns if n.get("target") == "Snare"]
            self.snare = len(snare)
            self.toms = sum(n.get("target") in ("High", "Low", "Floor") for n in ns)
            self.crash = sum(n.get("target") in ("Crash", "China") for n in ns)
            self.cymbals = sum(n.get("target") in ("Ride", "Hat") for n in ns)
            self.roll = any(c - a <= 1.05 * beat for a, c in zip(snare, snare[2:]))
            if self.toms >= 2 or self.roll:
                self.score += 1.15
            elif self.crash:
                self.score += 0.18
        elif part.kind == "synth":
            self.chords = len(ns) > 1.45 * attacks
            self.score += 0.3 + min(0.45, 0.06 * len({n["midi"] for n in ns}))
        else:
            self.chords = len(ns) > 1.45 * attacks
            self.stops = [n["fret"] for n in ns if n.get("fret") is not None and not n.get("dead")]
            self.stops.extend(n["slideTo"] for n in ns if n.get("slideTo") is not None)
            bends = sum(bool(n.get("bend")) for n in ns)
            self.detail = sum(
                n.get("slideTo") is not None or n.get("hammerTo") is not None or bool(n.get("vibrato"))
                for n in ns
            )
            self.bend = bool(bends)
            self.score += 0.26 if part.kind == "guitar" else 0.1
            self.score += 0.055 * min(5, len(set(self.stops)))
            self.score += min(2.45, 0.72 * self.bend + 0.32 * bends + 0.21 * self.detail)
            if not self.chords and self.density >= 3:
                self.score += 0.55

    def framing(self, reveal, recent, track):
        if not self.notes:
            return "hero"
        # Select useful angles first. A tom run needs the kit in frame, a
        # position shift needs the neck and a bend needs a legible close-up.
        if self.kind == "drums":
            scores = {"neck": 0.75, "hero": 0.55, "follow": 0.7}
            if self.snare or self.toms:
                scores["macro"] = 0.36 + min(0.9, 0.1 * (self.snare + self.toms))
            if self.cymbals or self.crash:
                scores["body"] = 0.55 + 0.38 * bool(self.crash)
            if self.toms >= 2:
                scores["neck"] += 0.55
            elif self.roll:
                scores["macro"] += 0.5
        elif self.kind == "synth":
            scores = {"hero": 0.77, "neck": 0.69, "body": 0.72, "follow": 1.12, "macro": 0.85}
            if self.chords:
                scores["neck"] += 0.35
        else:
            span = max(self.stops) - min(self.stops) if self.stops else 0
            scores = {
                "hero": 0.65,
                "body": 0.35 + 0.68 * (self.chords or not any(self.stops)),
                "neck": 0.68 + 0.55 * (span >= 6),
                "follow": 0.93 + 0.55 * self.bend + 0.25 * bool(self.detail),
            }
            if any(self.stops) and span <= 5 and not self.chords:
                scores["macro"] = 0.65 + 0.48 * self.bend + 0.17 * (self.density >= 2)
        if reveal:
            scores["hero"] += 0.58
        elif len(recent) >= 4 and all(s.view != "hero" for s in recent[-4:]):
            scores["hero"] += 0.26
        # Contrast shot scales, particularly on cuts between two guitars.
        for shot, penalty in zip(reversed(recent), (1.0, 0.48, 0.25)):
            if shot.view in scores:
                scores[shot.view] -= penalty * (1.5 if shot.track == track else 0.7)
        # Vary the angle when returning to an instrument in the next phrase.
        previous = next((s for s in reversed(recent) if s.track == track), None)
        if previous and previous.view in scores:
            scores[previous.view] -= 0.5
        return max(scores, key=scores.get)


class Concert:
    def __init__(self, song, cfg):
        if not song.get("engraved"):
            cfg["notation"] = "simple"
        else:
            cfg.setdefault("notation", "original")
        self.cfg = cfg
        self.song = song
        self.parts = [Part(p) for p in song["tracks"]]
        self.bars = self.parts[0].bars
        self.times = [b["start"] for b in self.bars]
        n = len(self.parts)
        visible = cfg["visible"]
        if not (
            1 <= cfg["first"] <= cfg["last"] <= len(self.bars)
            and cfg["mode"] in MODES
            and cfg["notation"] in NOTATION
            and isinstance(visible, list)
            and visible
            and all(type(i) is int and 0 <= i < n for i in visible)
            and len(set(visible)) == len(visible)
            and type(cfg["reader"]) is int
            and -1 <= cfg["reader"] < n
            and type(cfg["solo_track"]) is int
            and -1 <= cfg["solo_track"] < n
            and -1 <= cfg["track"] < n
            and cfg["period"] in (1, 2, 4, 8)
            and cfg["mix"] in MIX
            and cfg["markers"] in MARKERS
            and cfg["view"] in VIEWS
            and cfg["style"] in LIGHTS
            and cfg["quality"] in ("high", "max")
            and 0 <= cfg["motion"] <= 125
            and all(0 <= drive <= 100 for drive in cfg["drives"])
            and cfg["shape"] in ("wide", "tall")
            and cfg["height"] in (720, 1080, 2160)
            and cfg["fps"] in (24, 25, 30, 50, 60)
            and isinstance(cfg["finishes"], list)
            and len(cfg["drives"]) == len(cfg["models"]) == len(cfg["finishes"]) == n
        ):
            raise ValueError("工程设置与当前谱子不匹配。")
        allowed = {
            "drums": ("tama",),
            "guitar": ("lp", "prs", "jem", "tele"),
            "bass": ("bass",),
            "synth": ("nord", "synth"),
        }
        for i, part in enumerate(self.parts):
            if cfg["models"][i] not in allowed[part.kind]:
                raise ValueError("乐器和轨道不匹配。")
            paints = cfg["finishes"][i]
            if not isinstance(paints, dict) or any(
                model not in allowed[part.kind]
                or not isinstance(paint, str)
                or paint not in FINISHES[model]
                for model, paint in paints.items()
            ):
                raise ValueError("漆面与乐器型号不匹配。")
        for bar, (track, view) in cfg["cuts"].items():
            if not (
                1 <= int(bar) <= len(self.bars) and 0 <= track < n and view in VIEWS and view != "auto"
            ):
                raise ValueError("工程中的分镜与曲谱不匹配。")
        if not isinstance(cfg["cut_modes"], dict) or any(
            bar not in cfg["cuts"] or mode not in ("stage", "split")
            for bar, mode in cfg["cut_modes"].items()
        ):
            raise ValueError("合奏画面模式需要对应的手动分镜。")
        self.drums = next((p for p in self.parts if p.kind == "drums"), None)
        self.direct_shots()

    def direct_shots(self):
        """Rebuild just the cut list, retaining the score and note indices."""
        cfg = self.cfg
        self.start = self.times[cfg["first"] - 1]
        self.end = self.bars[cfg["last"] - 1]["end"]
        if self.end <= self.start:
            raise ValueError("没有可播放的小节。")
        self.duration = self.end - self.start
        self.visible = (
            tuple(range(len(self.parts))) if cfg["mode"] == "single" else tuple(sorted(cfg["visible"]))
        )
        self._active = [row.intersection(self.visible) for row in self._all_active]
        self.shots = list(self.direct())
        self.cues = [s.start for s in self.shots]
        self.split_director = None
        if cfg["mode"] == "split" or (cfg["mode"] == "stage" and "split" in cfg["cut_modes"].values()):
            from split_camera import SplitDirector

            self.split_director = SplitDirector(self)

    def bar_at(self, t):
        return max(0, bisect.bisect_right(self.times, t) - 1)

    def shot_at(self, t):
        return self.shots[max(0, bisect.bisect_right(self.cues, t) - 1)]

    def mode_at(self, t):
        mode = self.cfg["mode"]
        if mode != "single" and self.cfg["cut_modes"]:
            shot = self.shot_at(t)
            if shot.custom:
                return self.cfg["cut_modes"].get(str(shot.bar), mode)
        return mode

    def pulse(self, t, part):
        hits = (self.drums or part).onsets(t - 0.55, t + 0.00001)
        if not hits and part != self.drums:
            hits = part.onsets(t - 0.55, t + 0.00001)
        return max(
            (
                math.exp(-max(0, t - n["start"]) * 8)
                * (1 if n.get("target") in ("Snare", "Kick", "Crash") else 0.46)
                for n in hits
            ),
            default=0.0,
        )

    @cached_property
    def _all_active(self):
        return [
            {k for k, p in enumerate(self.parts) if p.sounding(b["start"], b["end"])} for b in self.bars
        ]

    def _end_bar(self, first, limit, track):
        """Use the requested cadence, making room for entrances and section changes."""

        def pitched(group):
            return {k for k in group if self.parts[k].kind != "drums"}

        last = min(first + self.cfg["period"], limit)
        for i in range(first + 1, last):
            t = self.times[i]
            before, after = self._active[i - 1], self._active[i]
            # Even a very short pickup must hand off to the actual entrance.
            if track < 0 and before != after and not (before & after):
                return i
            if min(t - self.times[first], self.bars[limit - 1]["end"] - t) < 1.2:
                continue
            left, right = self.bars[i - 1], self.bars[i]
            if track < 0:
                entrance = pitched(after) and not pitched(before & after)
                if entrance or len(after - before) >= 2:
                    return i
            elif (track in before) != (track in after):
                return i
            meter = any(left.get(k) != right.get(k) for k in ("numerator", "denominator"))
            if meter or abs(right["bpm"] - left["bpm"]) >= 0.1 * left["bpm"]:
                return i
        if 0 < self.bars[limit - 1]["end"] - self.bars[last - 1]["end"] < 1.2:
            return limit
        return last

    def _subject(self, phrases, i, j, recent, offscreen):
        # Recency decays so a solo can stay on screen. A rest clears the
        # cutaway bonus: late entrants do not owe shots for silent bars.
        for shot, penalty in zip(reversed(recent), (0.72, 0.3, 0.08)):
            phrases[shot.track].score -= penalty
        for k, phrase in phrases.items():
            offscreen[k] = offscreen[k] + 1 if phrase.notes else 0
            phrase.score += min(0.86, 0.28 * max(0, offscreen[k] - 3))
            phrase.score -= sum(k not in row for row in self._active[i:j]) / (j - i)
            if i and k not in self._active[i - 1]:
                phrase.score += 0.42
        # Do not cut to a solo a bar before the player comes in.
        track = max(self._active[i] or phrases, key=lambda k: (phrases[k].score, -k))
        if not phrases[track].notes and recent:
            track = recent[-1].track
        offscreen[track] = 0
        return track

    def direct(self):
        c = self.cfg
        i, stop = c["first"] - 1, c["last"]
        cues = {
            int(k) - 1: v for k, v in c["cuts"].items() if i <= int(k) - 1 < stop and v[0] in self.visible
        }
        focus = c["track"] if c["track"] in self.visible else -1
        recent = []
        offscreen = [0] * len(self.parts)
        while i < stop:
            track, view = cues.get(i, (focus, c["view"]))
            limit = min((x for x in cues if x > i), default=stop)
            auto = track < 0 or view == "auto"
            j = self._end_bar(i, limit, track) if auto else limit
            a, b = self.times[i], self.bars[j - 1]["end"]
            if auto:
                indices = self.visible if track < 0 else (track,)
                phrases = {k: _Phrase(self.parts[k], a, b, self.bars[i]["bpm"]) for k in indices}
                if track < 0:
                    track = self._subject(phrases, i, j, recent, offscreen)
                    # If the featured player drops out, cut at that release
                    # even when the backing band carries on uninterrupted.
                    if any(track not in row for row in self._active[i:j]):
                        j = self._end_bar(i, j, track)
                        b = self.bars[j - 1]["end"]
                        phrases[track] = _Phrase(self.parts[track], a, b, self.bars[i]["bpm"])
                if view == "auto":
                    reveal = not recent or j == stop or track not in self._active[i - 1]
                    if recent and recent[-1].track == track and phrases[track].hold:
                        view = recent[-1].view
                    else:
                        view = phrases[track].framing(reveal, recent, track)

            if recent and i not in cues and (track, view) == (recent[-1].track, recent[-1].view):
                # Continue an unbroken take instead of restarting its orbit.
                recent[-1] = replace(recent[-1], end=b)
            else:
                if recent:
                    yield recent[-1]
                recent.append(Shot(a, b, track, view, i + 1, i in cues))
                recent = recent[-6:]
            i = j
        if recent:
            yield recent[-1]

    @property
    def solo_track(self):
        c = self.cfg
        if c["mode"] != "single" and c["solo_track"] >= 0:
            return c["solo_track"]
        return max(0, c["track"])

    def audio_parts(self):
        c = self.cfg
        if c["mix"] == "mute":
            return []
        indices = [self.solo_track] if c["mix"] == "solo" else range(len(self.parts))
        return [dict(self.parts[i].data, drive=c["drives"][i] / 100) for i in indices]
