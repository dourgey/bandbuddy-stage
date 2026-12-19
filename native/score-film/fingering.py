"""Pick one local, playable four-fret box, independent of the camera or seek order."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

LETTERS = "CDEFGAB"
NATURAL = (0, 2, 4, 5, 7, 9, 11)
MINOR = (0, 2, 3, 5, 7, 8, 10)
KEYS = ("C Db D Eb E F Gb G Ab A Bb B Cm C#m Dm Ebm Em Fm F#m Gm G#m Am Bbm Bm").split()
# Relative evidence for each chromatic degree. Prefer the tonic, third and
# fifth. A minor seventh over a major chord is common in blues and rock.
_PROFILES = np.array(
    [
        [1.64, -1.6, 0.83, -1.5, 1.16, 0.63, -1.5, 1.22, -1.6, 0.83, -0.24, 0.56],
        [1.64, -1.6, 0.56, 1.2, -1.6, 0.86, -1.35, 1.18, 0.53, -0.82, 1.02, -0.75],
    ]
)
_WEIGHTS = np.array([np.roll(mode, root) for mode in _PROFILES for root in range(12)])


@lru_cache(maxsize=32)
def key_notes(key):
    """Return the tonic and correctly spelled degrees, including E# and Cb."""
    key = (key or "C").replace("♭", "b").replace("♯", "#")
    base = LETTERS.index(key[0]) if key[0] in LETTERS else 0
    tonic = (NATURAL[base] + int("#" in key) - int("b" in key)) % 12
    notes = {}
    for step, interval in enumerate(MINOR if key.endswith("m") else NATURAL):
        pc = (tonic + interval) % 12
        letter = (base + step) % 7
        delta = (pc - NATURAL[letter]) % 12
        notes[pc] = LETTERS[letter] + {1: "#", 11: "b"}.get(delta, "")
    return tonic, notes


def infer_keys(bars, sections):
    """Follow the local melody. Treat a written key as evidence, not a hard lock."""
    weights = np.zeros((len(bars), 12))
    bias = np.zeros((len(bars), 24))
    for j, (bar, notes) in enumerate(zip(bars, sections)):
        for n in notes:
            pc = round(n["midi"]) % 12
            length = min(1.0, (n["end"] - n["start"]) * bar.get("bpm", 120) / 60)
            weights[j, pc] += (0.53 + max(0.0, length)) * (
                1.55 if abs(n["start"] - bar["start"]) < 0.001 else 1.0
            )
        name = bar.get("key") or "C"
        key = key_notes(name)[0] + 12 * name.endswith("m")
        bias[j, key] = 0.28 if name == "C" else 0.62
        chord = bar.get("chord") or ""
        if chord and chord[0] in LETTERS:
            root = chord[:2] if chord[1:2] in ("#", "b", "♭", "♯") else chord[0]
            suffix = chord[len(root) :]
            minor = suffix.startswith("m") and not suffix.startswith("maj")
            bias[j, key_notes(root)[0] + 12 * minor] += 0.22
    # Repeated notes reinforce the key with diminishing returns.
    weights = np.sqrt(weights)
    local = weights.copy()
    local[:-1] += 0.46 * weights[1:]
    local[1:] += 0.46 * weights[:-1]
    scores = local @ _WEIGHTS.T + bias
    # Penalize changing tonic for just one ambiguous bar (e.g. a passing chord).
    prev = np.empty(scores.shape, dtype=np.int8)
    for j in range(1, len(bars)):
        best = scores[j - 1].argmax()
        change = scores[j - 1, best] - 2.9
        prev[j] = np.where(scores[j - 1] >= change, np.arange(24), best)
        scores[j] += np.maximum(scores[j - 1], change)
    path = [int(scores[-1].argmax())]
    for j in range(len(bars) - 1, 0, -1):
        path.append(int(prev[j, path[-1]]))
    result = []
    for bar, k in zip(bars, reversed(path)):
        written = bar.get("key") or "C"
        result.append(written if key_notes(written)[0] + 12 * written.endswith("m") == k else KEYS[k])
    return result


@dataclass(frozen=True)
class Shape:
    key: str
    first: int
    # One-based string, physical fret, guiding-note opacity.
    marks: tuple


def _box(part, key, weighted, limit):
    capo = part.data["capo"]
    tuning = part.data["tuning"][: 4 if part.kind == "bass" else 6]
    hits = Counter()
    for n, w in weighted:
        if 1 <= n["string"] <= len(tuning):
            hits[n["string"], capo + n["fret"]] += w
            if n.get("slideTo") is not None:
                hits[n["string"], capo + n["slideTo"]] += w * 0.6
    if not hits or capo > limit:
        return Shape(key, capo, ())
    # Open strings don't pull a high-position phrase back to the nut.
    stops = Counter()
    for (_, fret), w in hits.items():
        if fret > capo:
            stops[fret] += w
    if not stops:
        stops[capo] = 1.0

    def cost(start):
        return sum(
            w * (min(3, max(start - f, f - start - 3, 0)) + 0.14 * min(4, abs(start + 1.5 - f)))
            for f, w in stops.items()
        )

    first = min(range(capo, max(capo, limit - 3) + 1), key=cost)
    root, pitches = key_notes(key)
    pentatonic = (0, 3, 5, 7, 10) if key.endswith("m") else (0, 2, 4, 7, 9)
    # Use the four most relevant neighbouring strings at most. A short lick
    # played on one string only needs guides on the two adjacent strings.
    activity = Counter()
    for (s, f), w in hits.items():
        if first <= f <= first + 3:
            activity[s] += w

    def coverage(start):
        # For a single-string lick, prefer a box with its neighbours on both sides.
        return (
            sum(activity[s] for s in range(start, start + 4)),
            activity[start + 1] + activity[start + 2],
        )

    top = max(range(1, max(2, len(tuning) - 2)), key=coverage)
    hints = []
    for s, open_pitch in enumerate(tuning, 1):
        if not top <= s < top + 4 or not any(abs(s - u) <= 1 for u in activity):
            continue
        options = []
        for f in range(first, min(limit, first + 3) + 1):
            pc = (open_pitch + f) % 12
            if pc in pitches:
                rank = (hits[s, f] > 0, hits[s, f], pc == root, (pc - root) % 12 in pentatonic)
                options.append((rank, f))
        # Retain the written tones first. Never put three labels on one string.
        for _, f in sorted(options, reverse=True)[:2]:
            hints.append((s, f, 0.94 if hits[s, f] >= 1 else 0.74 if hits[s, f] else 0.55))
    return Shape(key, first, tuple(hints))


class Fingerings:
    """Use the selected instrument's written stops, not the other players' positions."""

    def __init__(self, part):
        self.part = part
        self.sections = []
        for bar in part.bars:
            start = bar["start"]
            notes = [
                n
                for n in part.onsets(start, bar["end"])
                if not n.get("dead") and ("fret" in n or part.kind == "synth")
            ]
            if not notes:
                # The importer merges tied notes. A sustained chord can still
                # occupy this position even if the bar contains no new attacks.
                notes = [
                    n
                    for n in part.around(start)
                    if n["start"] < start < n["end"] - 1e-5
                    and not n.get("dead")
                    and ("fret" in n or part.kind == "synth")
                ]
            self.sections.append(notes)
        self.keys = infer_keys(part.bars, self.sections)
        # Only fretted notes contribute to position. Open-string pedal tones
        # must not increase the influence of a neighbouring run.
        self.stops = [sum(n.get("fret", 0) > 0 for n in notes) for notes in self.sections]
        self.cache = {}

    def shape(self, index, limit):
        k = index, limit
        if k not in self.cache:
            nearby = [
                (n, weight * min(1.0, max(1, self.stops[index]) / max(1, self.stops[j])))
                for j, weight in ((index, 1.0), (index - 1, 0.29), (index + 1, 0.33))
                if 0 <= j < len(self.sections) and self.sections[j]
                for n in self.sections[j]
            ]
            self.cache[k] = _box(self.part, self.keys[index], nearby, limit)
        return self.cache[k]

    def visible(self, index, limit, t):
        """Shared markers stay still. Fade only positions that enter or leave a box."""
        shape = self.shape(index, limit)
        bar = self.part.bars[index]
        fade = min(0.15, 0.24 * (bar["end"] - bar["start"]))
        before, after = t - bar["start"], bar["end"] - t
        other = index - 1 if before < after else index + 1
        if min(before, after) >= fade or not 0 <= other < len(self.sections) or fade <= 0:
            return shape
        neighbour = self.shape(other, limit)
        common = {(s, f): a for s, f, a in neighbour.marks}
        u = max(0.0, min(before, after) / fade)
        gain = u * u * (3.0 - 2.0 * u)
        return Shape(
            shape.key,
            shape.first,
            tuple(
                (s, f, a + (common[s, f] - a) * 0.5 * (1 - gain) if (s, f) in common else a * gain)
                for s, f, a in shape.marks
            ),
        )
