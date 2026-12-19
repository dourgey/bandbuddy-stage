"""Rasterize the original GP staves and follow the written beat positions."""

from bisect import bisect_right
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import local

from PIL import Image, ImageDraw, ImageFont
from resvg import render, usvg

from stage_fonts import FACE, MISANS, MUSIC

# usvg.Options is a thread-affine Rust object. Qt creates a fresh QThread for
# each export. Only completed raster images can be shared with the preview.
_renderer = local()


def page_for(part, bar, style):
    if style == "simple":
        return None
    profiles = part.data.get("engraved", {})
    pages = profiles.get(style) or profiles.get("original", {})
    return pages.get(str(bar.get("number")))


def _options():
    if hasattr(_renderer, "options"):
        return _renderer.options
    # Hold the font bytes in memory. Reopening a Chinese typeface for each
    # individual run of text produces noticeable hitches at each bar line.
    options = usvg.Options.default()
    options.load_font_data(MUSIC.read_bytes())
    if Path(FACE).is_file():
        options.load_font_data(Path(FACE).read_bytes())
    else:
        options.load_system_fonts()
    options.font_family = (
        "MiSans"
        if MISANS
        else next((name for name in options.list_fonts() if name != "Bravura"), "sans-serif")
    )
    _renderer.options = options
    return options


@lru_cache(maxsize=16)
def _raster(svg, width, height, w, h):
    # Render at the output resolution. Tiny differences in aspect ratio allow
    # for portrait layouts and taller bars containing bends, lyrics or dynamics.
    body = svg[svg.index(">") + 1 :]
    header = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {width} {height}" preserveAspectRatio="none">'
    )
    opts = _options()
    if not MISANS:
        body = body.replace("font-family:MiSans;", f"font-family:{opts.font_family};")
    tree = usvg.Tree.from_str(header + body, opts)
    png = render(tree, (1, 0, 0, 0, 1, 0))
    with Image.open(BytesIO(png)) as raster:
        return raster.convert("RGBA")


def playback_cursor(bar, page, offset, span):
    """Convert one played occurrence's seconds into normalized texture x."""
    start, end = bar["start"], bar["end"]
    positions = page["points"]
    anchors = {}
    for beat in bar.get("engraving", {}).get("beats", ()):
        x = positions.get(str(beat["id"]))
        if x is not None and beat["start"] < end:
            # Prefer the regular beat when a grace note precedes the bar line.
            anchors[max(start, beat["start"])] = x
    anchors.setdefault(start, page["left"])
    anchors[end] = page["right"]
    times, xs = [], []
    for time, x in sorted(anchors.items()):
        # A second voice may contain a whole-bar rest in the middle of the bar.
        # Never move backwards to a delayed symbol.
        x = offset + span * x / page["width"]
        if xs and x <= xs[-1] and time != end:
            continue
        times.append(time)
        xs.append(x)

    def at(t):
        if t <= start:
            return xs[0]
        if t >= end:
            return xs[-1]
        i = bisect_right(times, t) - 1
        f = (t - times[i]) / (times[i + 1] - times[i])
        return xs[i] + (xs[i + 1] - xs[i]) * f

    return at


def draw_original(image, part, index, count, style, *, floating=False):
    """Return a cursor, or None if the simplified renderer should take over."""
    bars = part.bars[index : index + count]
    pages = [page_for(part, bar, style) for bar in bars]
    if not pages or not pages[0]:
        return None
    if not all(pages):
        pages = pages[:1]
    width, height = image.size
    x0, x1, y0, y1 = (0.092, 0.968, 0.025, 0.96) if floating else (0.056, 0.944, 0.249, 0.944)
    lane = width * (x1 - x0) / len(pages)
    room = height * (y1 - y0)
    # Align the first string (or top drum line) across the current and next
    # bar, even when a bend or rehearsal mark raises one bar's upper margin.
    above = max(page["top"] for page in pages)
    below = max(page["height"] - page["top"] for page in pages)
    scale = min(room / (above + below), lane / max(p["width"] for p in pages) * 1.23)
    baseline = height * y0 + (room - (above + below) * scale) / 2 + above * scale
    cursor = None
    for i, page in enumerate(pages):
        sw, sh = page["width"], page["height"]
        h = max(1, round(sh * scale))
        w = max(1, round(min(lane, sw * scale * 1.36)))
        x = round(width * x0 + lane * i + (lane - w) / 2)
        y = round(baseline - page["top"] * scale)
        ink = _raster(page["svg"], sw, sh, w, h)
        if i:
            ink = ink.copy()
            ink.putalpha(ink.getchannel("A").point(lambda a: a * 0.65))
        else:
            cursor = playback_cursor(bars[0], page, x / width, w / width)
        image.alpha_composite(ink, (x, y))
    return cursor


def draw_roll(image, part, index, count, face, *, floating=False):
    """A transparent piano roll. Notes and cursor share the same seconds axis."""
    bars = part.bars[index : index + count]
    w, h = image.size
    left, right, top, bottom = (0.11, 0.96, 0.09, 0.89) if floating else (0.066, 0.934, 0.30, 0.89)
    top, bottom = h * top, h * bottom
    key_width = min(w * 0.026, h * 0.19)
    x0, x1 = w * left + key_width, w * right
    lane = (x1 - x0) / len(bars)
    notes = part.sounding(bars[0]["start"], bars[-1]["end"])
    pitches = [int(n["midi"]) for n in notes] or [60, 72]
    lo, hi = min(pitches) - 1, max(pitches) + 1
    pad = max(0, 14 - (hi - lo))
    lo -= pad // 2
    hi += pad - pad // 2
    step = (bottom - top) / (hi - lo + 1)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(face, max(6, round(min(w * 0.014, h * 0.09, step * 3))))
    weight = max(1, round(h * 0.006))

    def row(pitch):
        return top + (hi - pitch + 0.5) * step

    # A compact keyboard and octave labels orient the notes without a backdrop.
    for pitch in range(lo, hi + 1):
        y = row(pitch)
        octave = pitch % 12 == 0
        black = pitch % 12 in (1, 3, 6, 8, 10)
        if octave or pitch % 12 == 7:
            draw.line((x0, y, x1, y), fill=(216, 227, 247, 104 if octave else 50), width=weight)
        if octave and step * 12 >= 9:
            draw.text((w * left - 3, y), f"C{pitch // 12 - 1}", font=font, anchor="rm", fill="#e9eff8")
        key = key_width * (0.49 if black else 0.88)
        draw.rectangle(
            (w * left, y - step * 0.39, w * left + key, y + step * 0.39),
            fill=(149, 181, 208, 170) if black else (238, 244, 251, 220),
        )
    for i, bar in enumerate(bars):
        start, end = bar["start"], bar["end"]
        x = x0 + lane * i
        rate = lane / max(1e-6, end - start)
        beats = bar.get("numerator", 4)
        for j in range(beats):
            tick = x + j * lane / beats
            draw.line((tick, top, tick, bottom), fill=(211, 226, 246, 63 if j else 170), width=weight)
        for n in notes:
            if n["start"] >= end or n["end"] <= start:
                continue
            y = row(int(n["midi"]))
            attack = max(n["start"], start)
            begin = x + (attack - start) * rate
            stop = x + (min(end, n["end"]) - start) * rate
            radius = max(1, step * 0.395)
            stop = max(begin, stop - min(weight * 2, (stop - begin) * 0.10))
            draw.rounded_rectangle(
                (begin, y - radius, stop, y + radius),
                radius=radius * 0.6,
                fill=(149, 233, 236, 245 if not i else 142),
            )
            if n["start"] >= start:
                draw.line(
                    (begin, y - radius, begin, y + radius),
                    fill=(255, 251, 232, 255 if not i else 160),
                    width=2 * weight,
                )
    draw.line((x1, top, x1, bottom), fill=(211, 226, 246, 170), width=weight)
    start = bars[0]["start"]
    duration = max(1e-6, bars[0]["end"] - start)
    return lambda t: (x0 + lane * min(1.0, max(0.0, (t - start) / duration))) / w
