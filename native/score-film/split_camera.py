"""Independent, score-timed cameras for the ensemble's fixed screen regions."""

from bisect import bisect_right
from dataclasses import replace

import numpy as np

from camera import KEYBOARDS, SPECS, Lens, Pose, _fingers, _move, camera_pose, project_pose
from concert import Shot


def _plan(concert):
    """Grant a single automatic change of framing on each downbeat."""
    cfg = concert.cfg
    first, last = cfg["first"] - 1, cfg["last"]
    tracks = concert.visible
    auto = cfg["view"] == "auto"
    opening = concert.shots[0]
    paths = {}
    for track in tracks:
        drums = concert.parts[track].kind == "drums"
        view = ("neck" if drums else "hero") if auto else cfg["view"]
        manual = opening.custom and opening.track == track
        paths[track] = [
            Shot(concert.start, concert.end, track, opening.view if manual else view, first + 1, manual)
        ]

    def change(shot):
        path = paths[shot.track]
        path[-1] = replace(path[-1], end=shot.start)
        path.append(shot)

    for i in range(first + 1, last):
        t = concert.times[i]
        focus = concert.shot_at(t)
        if focus.custom and focus.bar == i + 1:
            # The manual move finishes before this bar's automatic one.
            change(focus)
        choices = []
        for track in tracks:
            current = paths[track][-1]
            featured = track == focus.track
            drums = concert.parts[track].kind == "drums"
            if focus.custom and featured:
                continue
            if not auto:
                priority, view = 0, cfg["view"]
            elif track not in concert._active[i]:
                # Ignore one-bar pickups/rests. A longer rest eases back to
                # the full instrument without ever removing its window.
                if not current.custom and (i + 1 == last or track in concert._active[i + 1]):
                    continue
                priority, view = 10, "neck" if drums else "hero"
            elif current.view in ("hero", "fixed", "body"):
                # Bring active players in one at a time, focus first.
                priority, view = 60 + 10 * featured, "follow"
            elif i + 1 - current.bar < cfg["period"] and not current.custom:
                continue
            elif featured:
                # Keep both sticks and all strike targets in an automatic
                # kit angle. Only an explicit detail shot isolates a drum.
                priority = 75 if focus.view == "macro" else 45
                if drums:
                    view = "neck" if focus.view == "hero" else "follow"
                else:
                    view = focus.view if focus.view in ("follow", "macro") else "neck"
            elif current.view == "macro" or current.custom or drums:
                priority, view = 25, "neck" if drums else "follow"
            else:
                continue
            if current.view != view or current.custom:
                # Release a manual angle as soon as the next cue takes over.
                choices.append((90 if current.custom else priority, -track, view))
        if choices:
            _, neg_track, view = max(choices)
            change(Shot(t, concert.end, -neg_track, view, i + 1))
    return paths


def _tile_pose(part, shot, model, t, aspect, movement):
    """Use the actual viewport, with the shared notation already reserved."""
    pose = camera_pose(part, shot, model, t, aspect, movement)
    slide, orbit, dolly = movement
    view = shot.view
    if model in KEYBOARDS:
        # The keybed uses this tile's actual aspect. Keep the bounds attached
        # to the pose so they can travel with the camera through a cut.
        return pose
    if model == "tama":
        # Include both pedals below the shells on full-kit views.
        if view in ("hero", "fixed"):
            span = max(1760, 2360 / aspect) * (1 - 0.036 * dolly)
            return replace(pose, target=(44, 292, 554), span=span)
        if view not in ("neck", "follow"):
            return pose
        wide = view == "neck"
        if aspect < 1.2:
            target = (69 + 10 * slide, 260, 662)
            delta = (225 * slide, -1390, 1590 + 170 * orbit)
            span = (2070 if wide else 1960) / aspect
        elif wide:
            target, delta = (51 + 32 * slide, 253, 627), pose.delta
            span = max(1570, 2120 / aspect)
        else:
            target, delta = (48 + 42 * slide, 293, 690), pose.delta
            span = max(1350, 1990 / aspect)
        return replace(pose, target=target, delta=delta, span=span * (1 + 0.03 * slide))

    length, frets, left, right = SPECS[model]
    vertical = aspect < 1
    along = 1 if vertical else aspect
    across = aspect if vertical else 1
    angle = 90 if vertical else 0
    if view in ("hero", "fixed"):
        roll = angle if view == "fixed" else angle + 4 - 2 * slide
        # Centre the wide lower bout as the camera rolls around the neck.
        y = -3 - (roll - angle) * length * 0.009
        target = ((left + right) / 2 + pose.delta[0] * 0.088, y, -16)
        width = 397 if model == "bass" else 385
        span = max((right - left) * 1.13 / along, width / across)
        return replace(pose, target=target, roll=roll, span=span * (1 + 0.03 * slide))
    if view == "neck":
        neck = length * (1 - 2 ** (-frets / 12))
        span = max(neck * 1.19 / along, 115 / across)
        return replace(pose, span=span, roll=angle + 1.5 + 1.6 * slide)
    if view == "follow":
        return replace(pose, span=max(105 / across, pose.span * 1.16), roll=angle + 1.9 + 2 * slide)
    if view == "macro":
        return replace(pose, span=max(101 / across, pose.span * 0.87), roll=angle - 5 + 2 * slide)
    return pose


def _blend(a, b, f):
    # Interpolate physical camera parameters, never projection matrices.
    # A geometric zoom keeps the apparent change in magnification even.
    g = 1 - f
    return Pose(
        tuple(x * g + y * f for x, y in zip(a.target, b.target)),
        tuple(x * g + y * f for x, y in zip(a.delta, b.delta)),
        a.span**g * b.span**f,
        a.roll * g + b.roll * f,
        a.aperture * g + b.aperture * f,
        a.zoom * g + b.zoom * f,
        a.bounds * g + b.bounds * f if a.bounds is not None and b.bounds is not None else None,
    )


def _fit_fingers(lens, part, t, length, weight):
    # During a long slide or a push from the body centre to the nut, the
    # edges of the playing area can briefly go outside an oblique frustum.
    # Use the continuous rail (including upcoming attacks), not live notes.
    x, span = _fingers(part, t, length)
    lo, hi = x - span / 2 - 7, x + span / 2 + 7
    clip = lens.vp @ np.array([[lo, lo, hi, hi], [-34, 34, -34, 34], [4] * 4, [1] * 4])
    extent = np.max(np.abs(clip[:2] / clip[3]))
    if extent > 0.91:
        lens.vp[:2] *= 1 + weight * (0.91 / extent - 1)


class SplitDirector:
    """Index once per edit so random seeks and motion-blur samples agree."""

    def __init__(self, concert):
        self.cfg, self.parts = concert.cfg, concert.parts
        self.paths = _plan(concert)
        self._starts = {}
        self._durations = {}
        self._orbits = {}
        for track, path in self.paths.items():
            starts, durations = [concert.start], [0.0]
            for shot in path[1:]:
                # Land a manual angle on its requested beat. Its pre-roll
                # occupies the end of the previous bar, after any auto move.
                bar = concert.bars[shot.bar - (2 if shot.custom else 1)]
                duration = min(1.05, (bar["end"] - bar["start"]) * (0.4 if shot.custom else 0.56))
                starts.append(shot.start - duration if shot.custom else shot.start)
                durations.append(duration)
            self._starts[track] = starts
            self._durations[track] = durations
            self._orbits[track] = Shot(concert.start, concert.end, track, "hero", path[0].bar)

    def view_at(self, track, t):
        index = max(0, bisect_right(self._starts[track], t) - 1)
        return self.paths[track][index].view

    def camera(self, track: int, t: float, aspect: float) -> Lens:
        path = self.paths[track]
        starts = self._starts[track]
        i = max(0, bisect_right(starts, t) - 1)
        part = self.parts[track]
        model = self.cfg["models"][track]
        # A single, restrained continuous orbit per window. Taking a new
        # close-up must not reset the pan or reverse the other instruments.
        movement = _move(self._orbits[track], t, 0.48 * self.cfg["motion"])

        def pose(shot):
            move = (0, 0, 0) if shot.view == "fixed" else movement
            return _tile_pose(part, shot, model, t, aspect, move)

        current = pose(path[i])
        duration = self._durations[track][i]
        elapsed = t - starts[i]
        view = path[i].view
        fit = float(view in ("follow", "macro"))
        motion = float(view != "fixed")
        if i and elapsed < duration:
            previous = path[i - 1].view
            u = elapsed / duration
            f = u * u * u * (10 + u * (6 * u - 15))
            current = _blend(pose(path[i - 1]), current, f)
            motion = motion * f + (previous != "fixed") * (1 - f)
            # A deliberate body shot frames the pickups, not the fingers.
            if "body" in (previous, view):
                fit = fit * f + (previous in ("follow", "macro")) * (1 - f)
            elif previous in ("follow", "macro"):
                fit = 1.0
        movement = tuple(x * motion for x in movement)
        result = project_pose(current, model, aspect, movement)
        if model in SPECS and fit:
            _fit_fingers(result, part, t, SPECS[model][0], fit)
        return result
