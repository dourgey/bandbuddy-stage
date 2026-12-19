"""Dimensions in mm, shared by the Blender build, lens and key mechanisms."""

from math import cos, exp, sin

LOW, HIGH = 36, 96
RANGES = {"synth": (LOW, HIGH), "nord": (28, 100)}
PITCH = 23.5
LEFT = -26.0
PIVOT = -8.0
BLACK = (1, 3, 6, 8, 10)
# C# and F# are left of their white-key boundaries. D# and A# sit to the
# right, so that D, G and A still have playable space between the sharps.
OFFSETS = (0.5, 0.88, 1.5, 2.12, 2.5, 3.5, 3.86, 4.5, 5, 5.5, 6.14, 6.5)


def key_pitch(midi, model="synth"):
    low, high = RANGES[model]
    pitch = round(midi)
    if pitch < low:
        return low + (pitch - low) % 12
    if pitch > high:
        return high - (high - pitch) % 12
    return pitch


def key_x(midi, model="synth"):
    octave, pc = divmod(key_pitch(midi, model) - LOW, 12)
    return LEFT + PITCH * (7 * octave + OFFSETS[pc])


def contact(pitch, angle=0.0, model="synth"):
    black = pitch % 12 in BLACK
    y, z = (-71, 13) if black else (-123, 1)
    return key_x(pitch, model), PIVOT + y * cos(angle) - z * sin(angle), y * sin(angle) + z * cos(angle)


def key_motion(t, notes, model="synth"):
    """Return rotation around the balance rail and attack light per sounding key."""
    keys = {}
    for note in notes:
        age = t - note["start"]
        tail = t - note["end"]
        if age < -0.019 or tail >= 0.115 or note.get("dead"):
            continue
        p = key_pitch(note["midi"], model)
        # Travel starts just before the attack. The note sounds when the
        # contact closes. Allow a small, damped overshoot on release.
        down = min(1.0, (age + 0.019) / 0.027)
        down = down * down * (3 - 2 * down)
        up = min(1.0, max(0.0, tail) / 0.064)
        down *= 1.0 - up * up * (3 - 2 * up)
        if up >= 1.0:
            down = -0.048 * sin((tail - 0.064) * 61.6)
        light = (0.52 + 0.48 * exp(-10 * age)) * (1 - up) if age >= 0 else 0.0
        angle = (0.083 if p % 12 in BLACK else 0.064) * down
        if p not in keys or angle > keys[p][0]:
            keys[p] = angle, light
    return keys
