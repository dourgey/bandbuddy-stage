"""Stable viewports in output pixels, independent of beats and camera cuts."""

from math import ceil, sqrt


def _cells(start, extent, count, gap):
    # Distribute rounding errors rather than cutting off the last row.
    gap = min(gap, max(0, (extent - count) // count))
    stride = extent + gap
    for i in range(count):
        a = i * stride // count
        b = (i + 1) * stride // count
        yield start + a, max(1, b - a - gap)


def _grid(tracks, rect, gap, drums):
    x, y, w, h = rect
    # Strings read best as horizontal strips. Give a kit a more square view.
    n = len(tracks)
    ideal = 1.35 if drums else 2.85
    rows = max(1, min(n, round(sqrt(n * ideal * h / w))))
    if not drums and n <= 3 and w / h < 2.0:
        rows = n
    at = 0
    result = {}
    for i, (top, height) in enumerate(_cells(y, h, rows, gap)):
        cols = ceil((n - at) / (rows - i))
        for left, width in _cells(x, w, cols, gap):
            result[tracks[at]] = (left, top, width, height)
            at += 1
    return result


def panels(concert, size):
    """Keep each instrument's screen position independent of the active shot."""
    w, h = size
    tracks = concert.visible
    gap = max(1, round(min(w, h) / 340))
    strings = [i for i in tracks if concert.parts[i].kind in ("guitar", "bass")]
    keys = [i for i in tracks if concert.parts[i].kind == "synth"]
    drums = [i for i in tracks if concert.parts[i].kind == "drums"]
    pitched = strings + keys
    if not pitched or not drums:
        return _grid(pitched or drums, (0, 0, w, h), gap, bool(drums))

    share = len(drums) / len(tracks)
    if concert.cfg["shape"] == "wide":
        # A full band gets one square-ish drum viewport and a landscape
        # keybed under it. The four guitar/bass windows stay together.
        if len(keys) == len(drums) == 1 and len(strings) >= 2:
            right = round((w - gap) * min(0.49, max(0.34, (1.55 * share) ** 0.69)))
            x = w - right
            bank = _grid(strings, (0, 0, x - gap, h), gap, False)
            # Align the bottom row across the two banks, unless a very
            # sparse or dense lineup would starve the kit or the keyboard.
            key_h = round(min(0.44 * h, max(0.26 * h, bank[strings[-1]][3])))
            return bank | {
                drums[0]: (x, 0, right, h - gap - key_h),
                keys[0]: (x, h - key_h, right, key_h),
            }
        # A tall drummer window still needs room for both outside cymbals.
        fraction = min(0.68, max(0.31, share**0.64))
        right = round((w - gap) * fraction)
        a = (0, 0, w - gap - right, h)
        b = (w - right, 0, right, h)
    else:
        fraction = min(0.69, max(0.24, share**0.74))
        bottom = round((h - gap) * fraction)
        a = (0, 0, w, h - gap - bottom)
        b = (0, h - bottom, w, bottom)
    return _grid(pitched, a, gap, False) | _grid(drums, b, gap, True)
