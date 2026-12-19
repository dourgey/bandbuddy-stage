"""Engrave the written percussion voices. The playhead follows actual beat times."""

from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
from math import cos, pi, sin, sqrt

from PIL import Image, ImageDraw, ImageFont


@lru_cache(maxsize=16)
def _font(face, size):
    return ImageFont.truetype(face, size)


def _curve(a, b, c, d):
    """Sample one cubic at staff scale for the rest and flag silhouettes."""
    for i in range(13):
        t = i / 12
        s = 1 - t
        yield tuple(
            s**3 * p0 + 3 * s * s * t * p1 + 3 * s * t * t * p2 + t**3 * p3
            for p0, p1, p2, p3 in zip(a, b, c, d)
        )


class _Staff:
    # Coordinates are in staff spaces, increasing downward from the top line.
    def __init__(self, mask, face, space, top):
        self.draw = ImageDraw.Draw(mask)
        self.face = face
        self.space = space
        self.top = top
        self.ink = 255

    def xy(self, x, y):
        return round(x * self.space), round(self.top + y * self.space)

    def line(self, x, y, u, v, weight=0.14, ink=None):
        self.draw.line(
            [self.xy(x, y), self.xy(u, v)],
            fill=self.ink if ink is None else ink,
            width=max(1, round(weight * self.space)),
        )

    def box(self, x, y, u, v):
        self.draw.rectangle([self.xy(min(x, u), min(y, v)), self.xy(max(x, u), max(y, v))], fill=self.ink)

    def shape(self, vertices, ink=None):
        self.draw.polygon([self.xy(*v) for v in vertices], fill=self.ink if ink is None else ink)

    def circle(self, x, y, r, hollow=False):
        self.draw.ellipse(
            [self.xy(x - r, y - r), self.xy(x + r, y + r)],
            fill=None if hollow else self.ink,
            outline=self.ink,
            width=max(1, round(0.14 * self.space)),
        )

    def number(self, x, y, value, size):
        font = _font(self.face, max(6, round(size * self.space)))
        text = str(value)
        left, t, r, b = font.getbbox(text)
        px, py = self.xy(x, y)
        self.draw.text((px - (left + r) * 0.5, py - (t + b) * 0.5), text, font=font, fill=self.ink)

    def rest(self, x, y, duration, flags):
        if duration <= 2:
            anchor = round(y) - (1 if duration == 1 else 0.5)
            self.box(x - 0.59, anchor, x + 0.59, anchor + 0.5)
        elif not flags:
            parts = [
                [(-0.38, -1.46), (0.46, -0.46)],
                _curve((0.46, -0.46), (-0.05, -0.03), (0.02, 0.32), (0.47, 0.74)),
                _curve((0.47, 0.74), (-0.12, 0.52), (-0.48, 0.75), (-0.05, 1.48)),
                _curve((-0.05, 1.48), (-0.63, 0.96), (-0.8, 0.21), (0.02, 0.42)),
                [(-0.56, -0.26)],
                _curve((-0.56, -0.26), (-0.14, -0.62), (-0.12, -0.84), (-0.38, -1.46)),
            ]
            self.shape((x + u, y + v) for p in parts for u, v in p)
        else:
            top = y - 0.66 - (flags - 1) * 0.48
            self.line(x + 0.45, top - 0.15, x - 0.1 - (flags - 1) * 0.25, top + 1.6 + (flags - 1) * 0.8)
            for n in range(flags):
                cx, cy = x - 0.25 * n, top + 0.8 * n
                self.circle(cx - 0.24, cy, 0.26)
                self.line(cx - 0.22, cy + 0.19, cx + 0.39, cy + 0.02)

    def flag(self, x, y, direction):
        self.shape(
            (x + u, y + v * direction)
            for u, v in (
                *_curve((0, 0), (0.18, 0.9), (1.58, 1.08), (0.72, 2.38)),
                *_curve((0.72, 2.38), (0.98, 1.42), (0.56, 1.07), (0, 0.78)),
            )
        )

    def head(self, x, step, glyph, midi, duration, squeeze):
        y = step * 0.5
        if step <= -2:
            self.line(x - 0.89 * squeeze, y, x + 0.89 * squeeze, y, 0.125)
        if glyph == "×":
            for direction in (-1, 1):
                self.line(
                    x - direction * 0.47 * squeeze,
                    y - 0.45,
                    x + direction * 0.47 * squeeze,
                    y + 0.45,
                    0.205,
                )
            if midi == 46:
                self.circle(x - 0.12, y - 1.15, 0.32, True)
        elif glyph == "◆":
            self.shape([(x - 0.54 * squeeze, y), (x, y - 0.56), (x + 0.54 * squeeze, y), (x, y + 0.56)])
        else:
            for i in range(2 if duration <= 2 else 1):
                a, b = (0.48, 0.215) if i else (0.77 if duration == 1 else 0.64, 0.45)
                angle = (0.92 if i else 0.0) if duration == 1 else -0.365
                ca, sa = cos(angle), sin(angle)
                self.shape(
                    (
                        (x + squeeze * (u * ca - v * sa), y + v * ca + u * sa)
                        for u, v in ((a * cos(j * pi / 14), b * sin(j * pi / 14)) for j in range(28))
                    ),
                    0 if i else self.ink,
                )


def _beats(bar):
    # Legacy GP tracks can have an empty hit encoded as key 0. Retain the
    # written rest value and its position without inventing a percussion hit.
    return sorted(
        (dict(b, keys=[k for k in b["keys"] if k]) for b in bar.get("drumBeats") or []),
        key=lambda b: (b["offset"], b["voice"]),
    )


def _positions(bar, beats, left, right):
    """Make room for fast subdivisions without changing which stroke the cursor hits."""
    unique = sorted({b["offset"] for b in beats})
    if not unique:
        return {}, 1.0
    end = max(bar["numerator"] * 4 / bar["denominator"], unique[-1] + 0.06)
    weight = [sqrt(max(0.03, b - a)) for a, b in zip(unique, unique[1:] + [end])]
    # Reserve extra space on mixed rhythms so flags and augmentation dots stay legible.
    unit = (right - left) / sum(weight)
    minimum = min(1.86, (right - left) / len(unique))
    for _ in range(4):
        extra = sum(max(0, minimum - x * unit) for x in weight)
        unit = (right - left - extra) / sum(weight)
    gaps = [max(minimum, x * unit) for x in weight]
    factor = (right - left) / sum(gaps)
    x = left
    result = {}
    for onset, gap in zip(unique, gaps):
        result[onset] = x
        x += gap * factor
    return result, min(1.0, min(gaps) * factor / 1.53)


def _groups(voice, pulse):
    """Beam only consecutive sounded subdivisions inside one written beat."""
    beam = []
    prev = None
    for beat in voice:
        group = int((beat["offset"] + 0.0001) / pulse)
        flagged = beat["keys"] and beat["duration"] > 4
        if beam and (not flagged or group != prev):
            yield beam
            beam = []
        if not flagged:
            yield [beat]
        else:
            beam.append(beat)
        prev = group
    if beam:
        yield beam


def _engrave_voice(staff, voice, positions, heads, split, down, pulse, squeeze):
    direction = -1 if down else 1
    rest_y = (3.47 if down else 0.54) if split else 2.0

    def stem(beat):
        return positions[beat["offset"]] + direction * 0.54 * squeeze

    ends = {}
    for group in _groups(voice, pulse):
        flags = [max(0, int(b["duration"]).bit_length() - 3) for b in group]
        stacks = []
        for b in group:
            # Collapse duplicate hits on the same staff position in one chord.
            stack = {}
            for key in b["keys"]:
                step, shape = heads.get(key, (3, "◆"))
                stack[step] = (shape, key)
            stacks.append(stack)
        ys = [step * 0.5 for stack in stacks for step in stack]
        if ys:
            length = 2.85 + max(0, max(flags) - 2) * 0.43
            end = min(6.77, max(ys) + length) if down else max(-4.0, min(ys) - length)
            if any(b.get("tuplet", -1) > 1 for b in group):
                end = min(end, 5.82) if down else max(end, -3.74)
        else:
            end = 5.5 if down else -1.5
        for i, (b, stack) in enumerate(zip(group, stacks)):
            x = positions[b["offset"]]
            sx = stem(b)
            ends[b["offset"]] = end
            duration = b["duration"]
            if not stack:
                staff.rest(x, rest_y, duration, flags[i])
            elif duration > 1:
                base = (min(stack) if down else max(stack)) * 0.5
                staff.line(sx, base, sx, end)
                for level in range(flags[i]):
                    y = end + direction * level * 0.69
                    if len(group) == 1:
                        staff.flag(sx, y, direction)
                    elif i + 1 < len(group) and flags[i + 1] > level:
                        staff.box(sx - 0.06, y, stem(group[i + 1]) + 0.06, y + direction * 0.4)
                    elif not i or flags[i - 1] <= level:
                        other = i - 1 if i else i + 1
                        dx = stem(group[other]) - sx
                        staff.box(sx, y, sx + max(-1.28, min(1.28, dx * 0.4)), y + direction * 0.4)
            previous = None
            for step in sorted(stack, reverse=not down):
                adjacent = previous is not None and abs(previous - step) == 1
                cx = x + (direction * 1.08 * squeeze if adjacent else 0.0)
                staff.head(cx, step, *stack[step], duration, squeeze)
                previous = None if adjacent else step
            for j in range(b.get("dots", 0)):
                for step in stack or [round(rest_y * 2)]:
                    staff.circle(x + (0.98 + j * 0.45) * squeeze, ((step - 1) // 2) + 0.5, 0.135)
    # Quarter-note tuplets need a bracket even though they have no beams.
    k = 0
    while k < len(voice):
        tuplet = voice[k].get("tuplet", -1)
        if tuplet <= 1:
            k += 1
            continue
        seq = []
        while k < len(voice) and len(seq) < tuplet and voice[k].get("tuplet") == tuplet:
            seq.append(voice[k])
            k += 1
        x0, x1 = stem(seq[0]), stem(seq[-1])
        middle = (x0 + x1) * 0.5
        end = (max if down else min)(ends[b["offset"]] for b in seq)
        y = end - direction * 0.73
        if x1 - x0 > 2 and any(b["duration"] <= 4 or not b["keys"] for b in seq):
            for start, stop in ((x0, middle - 0.65), (x1, middle + 0.65)):
                staff.line(start, y + direction * 0.4, start, y, 0.1)
                staff.line(start, y, stop, y, 0.1)
        staff.number(middle, y, tuplet, 1.34)


def draw_staff(image, part, idx, count, face, *, floating=False):
    """Draw one or two measures and return an absolute-time to normalized-X cursor."""
    bars = part.bars[idx : idx + count]
    w, h = image.size
    scale = 3 if w < 1300 else 2
    mask = Image.new("L", (w * scale, h * scale))
    # A floating staff has no caption above it. Keep stems and tuplets in
    # frame, and leave the same narrow track legend as on floating TAB.
    space = h * scale * (0.073 if floating else 0.060)
    staff = _Staff(mask, face, space, h * scale * (0.42 if floating else 0.552))
    width = w * scale / space
    left = (0.10 if floating else 0.066) * width
    right = (0.96 if floating else 0.934) * width
    # Reuse the GM positions and cymbal glyphs already attached by indexPerformance.
    heads = {n["midi"]: (n["step"], n["symbol"]) for n in part.notes}
    boundary = left
    anchors = {}
    for j, bar in enumerate(bars):
        beats = _beats(bar)
        start = boundary
        boundary = left + (right - left) * (j + 1) / len(bars)
        staff.ink = 255 if not j else 166
        for line in range(5):
            staff.line(start, line, boundary, line, 0.083, staff.ink // 2)
        if not j:
            staff.line(start, 0, start, 4)
            for cx in (0.98, 1.78):
                staff.box(start + cx, 1, start + cx + 0.46, 3)
        staff.line(boundary, 0, boundary, 4)
        sig = (bar["numerator"], bar["denominator"])
        meter = not j or sig != (bars[j - 1]["numerator"], bars[j - 1]["denominator"])
        music = start + (2.75 if not j else 0.45)
        if meter:
            half = 1.72 if max(sig) > 9 else 1.17
            for y, value in zip((1.0, 3.0), sig):
                staff.number(music + half, y, value, 2.3)
            music += 2 * half + 0.45
        positions, squeeze = _positions(bar, beats, music + 0.91, boundary - 0.4)
        if not j:
            anchors[bar["start"]] = (music + 0.91) / width
            for beat in beats:
                anchors[beat["start"]] = positions[beat["offset"]] / width
            anchors[bar["end"]] = boundary / width
        if not any(b["keys"] for b in beats):
            staff.rest((music + boundary) * 0.5, 2, 1, 0)
            continue
        voices = defaultdict(list)
        for beat in beats:
            voices[beat["voice"]].append(beat)
        compound = sig[1] == 8 and sig[0] > 3 and sig[0] % 3 == 0
        pulse = (12 if compound else 4) / sig[1]
        for voice, events in voices.items():
            down = (
                voice % 2 == 1
                if len(voices) > 1
                else all(k in (35, 36, 44) for b in events for k in b["keys"])
            )
            _engrave_voice(staff, events, positions, heads, len(voices) > 1, down, pulse, squeeze)
    ink = Image.new("RGBA", (w, h), "#faf7f1")
    ink.putalpha(mask.resize((w, h), Image.Resampling.BOX))
    image.alpha_composite(ink)

    times = sorted(anchors)

    def cursor(t):
        i = bisect_right(times, t)
        if not i or i >= len(times):
            return anchors[times[max(0, i - 1)]]
        start, stop = times[i - 1 : i + 1]
        return anchors[start] + (anchors[stop] - anchors[start]) * (t - start) / (stop - start)

    return cursor
