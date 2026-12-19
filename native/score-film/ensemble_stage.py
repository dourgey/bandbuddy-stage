"""Arrange the visible GLBs in one perspective shot, in millimetres."""

from functools import lru_cache
from math import ceil, cos, pi, radians, sin

import numpy as np

from camera import KEYBOARDS, SPECS, lens


# An upright guitar fills one place, a kit occupies three. The available
# aspect is the *remaining* image after reserving the score strip.
_PLACE = 490.0
_ROW = 1460.0
_KEY_ROW = 590.0


def _rows(models, aspect):
    # Keep the fretted instruments together, preserving score order within
    # each section. Try every wrapping width only when the lineup changes.
    order = sorted(
        (i for i, m in enumerate(models) if m not in KEYBOARDS), key=lambda i: models[i] == "tama"
    )
    keys = [i for i, m in enumerate(models) if m in KEYBOARDS]
    weights = [3 if model == "tama" else 0 if model in KEYBOARDS else 1 for model in models]
    best = float("inf")
    orientations = (False,) if 3 in weights or not order else (False, True)
    for horizontal in orientations:
        for capacity in range(max(weights), sum(weights) + 1):
            rows = [[]] if order else []
            used = 0
            for i in order:
                if used + weights[i] > capacity:
                    rows.append([])
                    used = 0
                rows[-1].append(i)
                used += weights[i]
            place, rise = (_ROW, _PLACE) if horizontal else (_PLACE, _ROW)
            # Keyboards have a shallow, landscape footprint. Give them their
            # own downstage row instead of turning them up like a guitar.
            for columns in range(1, max(1, len(keys)) + 1):
                width = max(capacity * place, columns * _ROW if keys else 0)
                height = len(rows) * rise + ceil(len(keys) / columns) * _KEY_ROW
                span = max(height, width / aspect)
                if span < best:
                    best = span
                    front = [keys[k : k + columns] for k in range(0, len(keys), columns)]
                    result = rows + front, horizontal, width, height
    return result


def _orient(yaw, pitch, roll):
    y, p, r = map(radians, (yaw, pitch, roll))
    return (
        np.array(((cos(y), 0, sin(y)), (0, 1, 0), (-sin(y), 0, cos(y))))
        @ np.array(((1, 0, 0), (0, cos(p), -sin(p)), (0, sin(p), cos(p))))
        @ np.array(((cos(r), -sin(r), 0), (sin(r), cos(r), 0), (0, 0, 1)))
    )


@lru_cache(maxsize=16)
def _layout(models, aspect):
    rows, horizontal, width, height = _rows(models, aspect)
    transforms = [None] * len(models)
    top = height / 2
    for indices in rows:
        keys = models[indices[0]] in KEYBOARDS
        rise = _KEY_ROW if keys else _PLACE if horizontal else _ROW
        strings = sum(models[i] != "tama" for i in indices)
        widths = [
            _ROW if horizontal or keys else _PLACE * (3 if models[i] == "tama" else 1) for i in indices
        ]
        left = -sum(widths) / 2
        y = top - rise / 2
        top -= rise
        for j, (i, slot) in enumerate(zip(indices, widths)):
            x = left + slot / 2
            left += slot
            yaw = -28 * x / width
            model = models[i]
            if model in KEYBOARDS:
                # The player edge sits closer to camera than the knobs.
                anchor = KEYBOARDS[model].center
                center = (x, y, 55)
                rotation = _orient(yaw, -25, 0)
                scale = 1300 / KEYBOARDS[model].width
            elif model == "tama":
                # The kit uses local +Z up. Tilt it towards the viewer to
                # keep the sticks, shells and foot pedals visible together.
                anchor = (84, 300, 616)
                center = (x, y - 20, -80)
                rotation = _orient(yaw, -55, 0)
                scale = 0.752
            else:
                _, _, head, tail = SPECS[model]
                length = 1285 if model == "bass" else 1160
                scale = length / (tail - head)
                anchor = ((head + tail) / 2, 0, -12)
                if horizontal:
                    rotation = _orient(yaw, 8, -3)
                    center = (x, y + 20, 42)
                else:
                    # Fan the necks out while keeping body centres evenly
                    # spaced and strap buttons on a common baseline.
                    fan = 1 - 2 * j / (strings - 1) if strings > 1 else 0
                    lean = 5 * fan + 1
                    rotation = _orient(yaw, -4, -90 + lean)
                    center = (
                        x - 0.31 * length * sin(radians(lean)),
                        y + length / 2 - 625,
                        22 + 38 * abs(fan),
                    )
            transform = np.eye(4)
            transform[:3, :3] = rotation * scale
            transform[:3, 3] = center - transform[:3, :3] @ anchor
            transform.setflags(write=False)
            transforms[i] = transform
    outline = np.hstack([matrix @ _outline(model) for model, matrix in zip(models, transforms)])
    return tuple(transforms), width, height, outline


def stage_camera(concert, t, aspect):
    """Return the shared camera and local-to-stage transforms by track ID."""
    cfg = concert.cfg
    models = tuple(cfg["models"][i] for i in concert.visible)
    transforms, width, height, outline = _layout(models, aspect)
    worlds = dict(zip(concert.visible, transforms))
    frame = max(height, width / aspect)
    shot = concert.shot_at(t)
    strength = 0 if shot.view == "fixed" else cfg["motion"] / 100
    # Keep a single continuous crane path across changes of lead player.
    # All parameters depend on score time, including the focus handover.
    duration = concert.duration
    u = max(0, min(1, (t - concert.start) / duration))
    strength *= min(1, duration / 4.5)
    phase = pi * u * max(1, duration / 13.5)
    slide = -cos(phase) * strength
    push = sin(phase * 0.93) ** 2 * strength
    focus = worlds[shot.track][:2, 3]
    handover = min(0.85, shot.end - shot.start)
    if shot.start > concert.start and 0 <= t - shot.start < handover:
        previous = concert.shot_at(shot.start - 1e-6)
        k = (t - shot.start) / handover
        k = k * k * (3 - 2 * k)
        focus = (1 - k) * worlds[previous.track][:2, 3] + k * focus
    target = (*(0.035 * strength * focus), 0)
    distance = max(3.75 * frame, 1.95 * width) * (1 - 0.115 * push)
    delta = (distance * 0.13 * slide, distance * (0.045 + 0.05 * push), distance)
    cam = lens(
        target,
        delta,
        frame * (1.12 - 0.058 * push),
        -0.8 * slide,
        0.36,
        (0, 1, 0),
        distance / 100,
        distance * 2.5,
        aspect,
        (slide * 0.74, push * 0.18, 0),
    )
    # A long take may align maximum push and yaw. Ease out the zoom once
    # the outermost headstock or cymbal reaches the 3% frame margin.
    clip = cam.vp @ outline
    extent = np.max(np.abs(clip[:2] / clip[3]))
    if extent > 0.94:
        excess = extent - 0.94
        cam.vp[:2] *= 1 - excess**2 / (extent * (excess + 0.02))
    return cam, worlds


@lru_cache(maxsize=8)
def _outline(model):
    """Local silhouettes for framing and picking, independent of mesh density."""
    if model in KEYBOARDS:
        return KEYBOARDS[model].hull
    if model == "tama":
        # Left/right cymbals and stands, high crash and china, low pedals.
        points = [
            (-745, 72, 835),
            (-746, 192, 0),
            (-675, 759, 0),
            (932, 511, 24),
            (912, 289, 862),
            (564, 889, 1048),
            (-508, 732, 1050),
            (-596, -146, 0),
            (267, -132, 0),
        ]
    else:
        _, _, head, tail = SPECS[model]
        points = [(head - 2, 0, -20), (tail + 2, 0, -20)]
        for sign in (-1, 1):
            points.extend(((head + 60, 87 * sign, -24), (tail - 150, 171 * sign, -22)))
    return np.array([(*p, 1.0) for p in points]).T


def stage_bounds(lens, worlds, models):
    """Normalised top-left hit boxes in the stage viewport, excluding the score."""
    bounds = {}
    for i, world in worlds.items():
        clip = lens.vp @ world @ _outline(models[i])
        x, y = clip[:2] / clip[3]
        bounds[i] = (0.5 + x.min() / 2, 0.5 - y.max() / 2, 0.5 + x.max() / 2, 0.5 - y.min() / 2)
    return bounds
