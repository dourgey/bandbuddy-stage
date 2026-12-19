"""Score-driven camera paths in millimetres, framed for both screen formats."""

from dataclasses import dataclass
from math import cos, sin, pi, radians
import numpy as np

from synth_keys import PITCH, RANGES, key_x

# Scale length, fret count, left and right extent of each GLB.
SPECS = {
    "lp": (628, 22, -155, 822),
    "tele": (648, 22, -154, 815),
    "prs": (635, 24, -148, 794),
    "jem": (648, 24, -193, 786),
    "bass": (864, 20, -231, 931),
}


@dataclass
class Lens:
    vp: np.ndarray
    eye: np.ndarray
    motion: tuple
    focus: float
    aperture: float
    near: float
    far: float


@dataclass(frozen=True)
class Pose:
    """Millimetres and degrees, before applying the perspective projection."""

    target: tuple | np.ndarray
    delta: tuple
    span: float
    roll: float
    aperture: float
    zoom: float
    bounds: np.ndarray | None = None


# Follow the spread of fretted notes or played keys in physical space.
# With pre-roll the next position is in frame before the attack.
_RAIL_HZ = 12
_BLUR = np.exp(-0.5 * (np.arange(-12, 13) / 4.4) ** 2)
_BLUR /= _BLUR.sum()


def _stop(fret):
    return 1.0 - (1.0 + 2 ** (1 / 12)) * 0.5 * 2 ** (-fret / 12) if fret else -0.009


def _rail(part, model):
    """Envelope of current, just released and upcoming finger positions."""
    length = int(part.bars[-1]["end"] * _RAIL_HZ) + 2
    low = np.full(length, np.inf)
    high = np.full(length, -np.inf)
    keyboard = part.kind == "synth"
    capo = part.data.get("capo", 0)
    for note in part.notes:
        if keyboard:
            a = b = key_x(note["midi"], model)
        else:
            if not 1 <= note.get("string", 0) <= (4 if part.kind == "bass" else 6):
                continue
            a = b = _stop(capo + note["fret"])
            if note.get("slideTo") is not None:
                b = _stop(capo + note["slideTo"])
        i = max(0, int((note["start"] - 0.84) * _RAIL_HZ))
        j = min(length, int((note["end"] + 0.65) * _RAIL_HZ) + 1)
        low[i:j] = np.minimum(low[i:j], min(a, b))
        high[i:j] = np.maximum(high[i:j], max(a, b))
    valid = np.flatnonzero(np.isfinite(low))
    if not len(valid):
        if keyboard:
            center = KEYBOARDS[model].key_center
            return np.array([[center - 82, center + 82]])
        return np.array([[_stop(4), _stop(8)]])

    def smooth(edge):
        # Drift to the next entrance during rests. The shutter is symmetric
        # and runs on score time, so seeks, previews and exports agree.
        filled = np.interp(np.arange(length), valid, edge[valid])
        return np.convolve(np.pad(filled, len(_BLUR) // 2, mode="edge"), _BLUR, "valid")

    return np.column_stack((smooth(low), smooth(high)))


def _fingers(part, t, length, model=None):
    # Frets use a common normalized scale. Keyboards must each use their
    # own register, even when the player changes models during a take.
    if not hasattr(part, "_camera_rails"):
        part._camera_rails = {}
    if model not in part._camera_rails:
        part._camera_rails[model] = _rail(part, model)
    rail = part._camera_rails[model]
    phase = max(0, min(t * _RAIL_HZ, len(rail) - 1))
    # Quadratic B-spline. Continuous velocity also at 60 fps and between
    # two film exposures, without overshooting an open-string transition.
    i = round(phase)
    u = phase - i
    lo, hi = length * (
        rail[max(i - 1, 0)] * (0.5 * (0.5 - u) ** 2)
        + rail[i] * (0.75 - u * u)
        + rail[min(i + 1, len(rail) - 1)] * (0.5 * (0.5 + u) ** 2)
    )
    return (lo + hi) * 0.5, hi - lo


def _move(shot, t, motion):
    """Short inserts glide a shorter distance. Long takes vary arc and push
    on different periods so the camera never retraces the same path."""
    if shot.view == "fixed" or not motion:
        return 0.0, 0.0, 0.0
    duration = max(shot.end - shot.start, 1e-5)
    u = min(1.0, max(0.0, (t - shot.start) / duration))
    strength = motion * 0.01 * min(1.0, duration / 4.5)
    seed = (shot.bar + shot.track * 3) % 7
    yaw = (-1, 1, 1, -1, 1, -1, 1)[seed]
    push = (1, 1, -1, -1, 1, 1, -1)[seed]
    turns = max(0.0, duration / 7.7 - 1)
    theta = u * pi * (1 + turns)
    slide = -cos(theta) * strength * yaw
    arc = sin(u * pi * (1 + 0.83 * turns)) ** 2 * strength
    dolly = -cos(u * pi * (1 + 0.71 * turns) + 0.27 * sin(theta)) * strength * push
    return slide, arc, dolly


# TAMA strike centres, halfway between the bell and the stick contact on cymbals.
_CYMBALS = {
    "Crash": (-482, 480, 1002),
    "China": (466, 591, 997),
    "Hat": (-515, 54, 834),
    "Ride": (584, 266, 822),
}
_HEADS = {
    "Snare": (-177, 129, 692),
    "High": (-152, 487, 854),
    "Low": (165, 465, 875),
    "Floor": (343, 86, 657),
}


def _kit_subject(part, shot):
    # Lock to a subject over a shot. A fill may occupy two toms at once.
    if not hasattr(part, "_camera_heads"):
        part._camera_heads = {}
    if shot not in part._camera_heads:
        cymbals = {}
        heads = set()
        for n in part.onsets(shot.start, shot.end):
            name = n.get("target")
            if name in _CYMBALS:
                weight = 2.7 if name in ("Crash", "China") else 1.0
                cymbals[name] = cymbals.get(name, 0) + weight * n.get("velocity", 0.7)
            elif name in _HEADS:
                heads.add(_HEADS[name])
        cymbal = _CYMBALS[max(cymbals, key=cymbals.get, default="Crash")]
        hits = np.array(list(heads) or [_HEADS["Snare"]])
        centre = (hits.max(axis=0) + hits.min(axis=0)) * 0.5
        part._camera_heads[shot] = cymbal, centre, np.ptp(hits, axis=0)
    return part._camera_heads[shot]


def _box(left, right, front, back, bottom, top):
    return np.array([(x, y, z, 1.0) for x in (left, right) for y in (front, back) for z in (bottom, top)]).T


class _Keyboard:
    """Frame the case and the playable part independently of the side controls."""

    def __init__(self, model, left, right, front, back, base, top):
        self.hull = _box(left, right, front, back, base, top)
        self.center = ((left + right) / 2, (front + back) / 2, (base + top) / 2)
        self.width = right - left
        low, high = RANGES[model]
        first, last = key_x(low, model) - PITCH / 2, key_x(high, model) + PITCH / 2
        self.keybed = _box(first, last, -159, -9, -9, 13)
        self.key_center = (first + last) / 2
        self.key_width = last - first


KEYBOARDS = {
    "synth": _Keyboard("synth", -188, 860, -172, 192, -63, 51),
    "nord": _Keyboard("nord", -174, 895, -168, 168, -61, 55),
}


def _synth_pose(part, model, view, t, aspect, movement):
    """The camera faces the player edge. Low notes always stay on the left."""
    slide, arc, push = movement
    board = KEYBOARDS[model]
    cx, cy, cz = board.center
    if view in ("hero", "fixed"):
        fixed = view == "fixed"
        delta = (0, -278, 1590) if fixed else (346 * slide, -690 + 205 * arc, 1420 - 110 * push)
        target = (cx + delta[0] * 0.10, cy - 9, cz)
        roll = 0 if fixed else (12 if aspect < 1 else 4) - 3 * slide
        span = max(454, board.width * 1.15 / aspect) * (1 - 0.045 * push)
        return Pose(target, delta, span, roll, 0.36, 0.0, board.hull)
    if view == "neck":
        delta = (126 * slide, -120 + 40 * arc, 1220)
        span = max(195, board.key_width * 1.12 / aspect) * (1 - 0.037 * push)
        # In wider split panes frame the keys alone. A taller frame can
        # also include the display and switches just above the keybed.
        y = -81 + min(37, max(0, (span - 250) * 0.16))
        return Pose(
            (board.key_center + 9 * slide, y, 3), delta, span, 1.8 * slide, 0.42, 0.35, board.keybed
        )

    # The shared rail covers held chords plus the next attack. In keyboard
    # space it is already in millimetres, independent of any string scale.
    x, reach = _fingers(part, t, 1, model)
    left, right = x - reach / 2 - 35, x + reach / 2 + 35
    spread = reach**2 / (reach + 115)
    if view == "body":
        target = (0.7 * x + 0.3 * cx + 31 * slide, -8, 13)
        delta = (162 - 118 * slide, -439, 448 + 88 * arc)
        span = max(305, (496 + 0.6 * spread) / aspect) * (1 - 0.085 * push)
        bounds = _box(left, right, -137, 100, -8, 31)
        return Pose(target, delta, span, -5 + 3 * slide, 1.04, 0.55, bounds)
    if view == "macro":
        target = (x + 15 * slide, -84, 6)
        delta = (-163 + 76 * slide, -225 + 35 * arc, 172 + 0.36 * reach - 23 * push)
        span = max(117, (207 + 0.92 * spread) / aspect) * (1 - 0.075 * push)
        bounds = _box(left, right, -137, -38, -8, 13)
        return Pose(target, delta, span, -4 + 5 * slide, 2.1, 0.92, bounds)
    target = (x + 24 * slide, -57, 5)
    delta = (178 * slide, -267 + 83 * arc, 536 + 0.32 * reach - 38 * push)
    span = max(203, (375 + 0.96 * spread) / aspect) * (1 - 0.05 * push)
    bounds = _box(left, right, -155, -12, -3, 12)
    return Pose(target, delta, span, 3.8 * slide, 0.83, 0.64, bounds)


def camera_pose(part, shot, model, t, aspect, movement, tab=False):
    if model in KEYBOARDS:
        return _synth_pose(part, model, shot.view, t, aspect, movement)
    tall = aspect < 1
    slide, orbit, dolly = movement
    view = shot.view
    zoom = 0.0
    if model == "tama":
        if view == "macro":
            _, centre, size = _kit_subject(part, shot)
            # Closer shells loom larger. Bias downstage so the floor tom
            # stays above the notation when a fill spans the whole kit.
            target = centre + (31 * slide, -18 - 0.10 * size[1], -8 - 0.09 * size[2])
            rise = size[1] * 0.67 + size[2] * 0.74
            span = max(447 + 1.45 * rise, (440 + size[0]) / aspect) * (1 - 0.09 * dolly)
            delta = (-29 + 181 * slide, -691 + 52 * dolly, 524 + 124 * orbit + 0.6 * rise)
            dof, roll, zoom = 1.85, 5 * slide, 0.85
        elif view == "body":
            (x, y, z), _, _ = _kit_subject(part, shot)
            target = (x + 32 * slide, y, z)
            delta = (-0.22 * x + 178 * slide, -589, 433 + 141 * orbit)
            span = (922 if tall else 468) * (1 - 0.1 * dolly)
            dof, roll, zoom = 2.1, 7 * slide, 0.8
        elif view in ("hero", "fixed"):
            target = (40, 342, 632)
            delta = (681 * slide, -1770 + 153 * dolly, 1460 + 239 * orbit)
            span = max(1600, 2200 / aspect) * (1 - 0.049 * dolly)
            dof, roll = 0.29, -3.5 * slide
        else:
            follow = view == "follow"
            target = (32 + (161 if follow else 37) * slide, 312, 765)
            delta = (-20 + 172 * slide, -1320 + 72 * dolly, 1170 + 155 * orbit)
            span = (1080 if follow else 1280) * (1 - 0.045 * dolly)
            dof, roll = 0.46, 2 * slide
            if tall:
                if follow:
                    target = (10 + 48 * slide, 246, 735)
                    delta = (-30 + 87 * slide, -1060, 1140 + 112 * orbit)
                    span = 2470 - 104 * dolly
                else:
                    target = (34 + 32 * slide, 290, 695)
                    delta = (151 * slide, -998, 1670 + 127 * orbit)
                    span = 3530 - 79 * dolly
            zoom = 0.32
    else:
        length, frets, left, right = SPECS[model]
        if view in ("hero", "fixed"):
            roll = (79 + 5 * slide if tall else 9 - 4 * slide) if view != "fixed" else (90 if tall else 0)
            delta = (53 + 384 * slide, -243 + 168 * orbit, 1550 - 104 * dolly)
            target = ((left + right) / 2 + delta[0] * 0.092, -6 if tall else -6 - roll * 2.95, -16)
            span = (right - left) * (1.21 if tall else 0.684) * (1 - 0.043 * dolly)
            dof = 0.32
        elif view == "neck":
            neck = length * (1 - 2 ** (-frets / 12))
            target, delta = (neck * 0.5 + 10 * slide, 0, 0), (142 * slide, -105 + 64 * orbit, 912)
            span = neck * (1.21 if tall else 0.64) * (1 - 0.037 * dolly)
            dof, roll, zoom = 0.44, (85 if tall else 0) + 3.5 * slide, 0.34
        elif view == "body":
            target = (length * 0.958 - 39 * slide, 3, -8)
            delta = (224 - 189 * slide, -190 + 109 * orbit, 672 - 56 * dolly)
            span = (753 if tall else 397) * (1 - 0.122 * dolly)
            dof, roll, zoom = 1.35, (72 if tall else 17) + 10 * slide, 0.6
        else:
            x, reach = _fingers(part, t, length)
            spacing = (length - x) * 0.058
            # Hold the field of view through a compact lick. Only pull out
            # appreciably for a shift, wide stretch or long slide.
            spread = reach * reach / (reach + 68)
            if view == "macro":
                target = (x + 6 * slide, -1, 1.6)
                delta = (-110 + 71 * slide, -146 + 33 * orbit, 140 + 15 * dolly + reach * 0.48)
                span = (208 + 1.45 * spread if tall else 96 + 0.82 * spread) - 8 * dolly
                dof, roll, zoom = 2.96, (66 if tall else -3) + 7 * slide, 1.0
            else:
                target = (x, 0, 0.8)
                delta = (138 * slide, -157 + 52 * orbit, 438 - 36 * dolly + reach * 0.34)
                span = (132 + 3.0 * spacing + 1.38 * spread) * (1 - 0.042 * dolly)
                span *= (1.15 if tab else 1.02) if tall else 1 / aspect
                dof, roll, zoom = 1.03, (81 if tall else 0) + 4 * slide, 0.68
    if tab and view in ("hero", "fixed", "neck"):
        span *= (1 if model == "tama" else 1.18) if tall else 1.079
    return Pose(target, delta, span, roll, dof, zoom)


def lens(target, delta, span, roll, dof, up, near, far, aspect, motion, shift=0.0):
    # A right-handed orthonormal camera basis allows independent lens roll.
    eye = np.add(target, delta, dtype=float)
    distance = np.linalg.norm(delta)
    normal = np.array(delta) / distance
    right = np.cross(up, normal)
    right /= np.linalg.norm(right)
    vertical = np.cross(normal, right)
    a = radians(roll)
    mat = np.eye(4)
    mat[:3, :3] = (right * cos(a) + vertical * sin(a), vertical * cos(a) - right * sin(a), normal)
    mat[:3, 3] = -mat[:3, :3] @ eye
    y = 2 * distance / span
    proj = np.array(
        [
            [y / aspect, 0, 0, 0],
            [0, y, -shift, 0],
            [0, 0, (far + near) / (near - far), 2 * far * near / (near - far)],
            [0, 0, -1, 0],
        ]
    )
    return Lens(proj @ mat, eye, motion, distance, dof, near, far)


def project_pose(pose, model, aspect, movement, shift=0.0):
    if model == "tama":
        up, near, far = (0.0, 0.0, 1.0), 40.0, 9500.0
    else:
        up, near, far = (0.0, 1.0, 0.0), 4.0, 5800.0
    slide, orbit, _ = movement
    motion = (slide * 0.71, orbit * 0.38 + slide * 0.17, pose.zoom)
    result = lens(
        pose.target, pose.delta, pose.span, pose.roll, pose.aperture, up, near, far, aspect, motion, shift
    )
    if pose.bounds is not None:
        # Fit the interpolated key range after perspective and roll, including
        # the clearance above a pinned score. A soft limit avoids zoom snaps.
        clip = result.vp @ pose.bounds
        x, y = clip[:2] / clip[3]
        extent = max(np.max(np.abs(x)), np.max(np.abs(y - shift)) / (1 - 1.35 * shift))
        if extent > 0.89:
            excess = extent - 0.89
            scale = 1 - excess**2 / (extent * (excess + 0.044))
            result.vp[:2] *= scale
            result.vp[1] += shift * (1 - scale) * result.vp[3]
    return result


def camera(concert, shot, model, t, aspect):
    c = concert.cfg
    movement = _move(shot, t, c["motion"])
    pose = camera_pose(concert.parts[shot.track], shot, model, t, aspect, movement, c["tab"])
    shift = (0.19 if aspect < 1 else 0.253) if c["tab"] else 0.0
    return project_pose(pose, model, aspect, movement, shift)
