"""Deterministic score audio for both the Windows preview and offline export.

All timing is in source score seconds. No synthesizer devices, browser or
external plugins are required. Only NumPy and libsndfile (via soundfile) are
loaded at runtime. See prepare_bank.py for the sample and filter sources.
"""

import json
import math
from pathlib import Path

import numpy as np
import soundfile as sf

RATE = 48000
_CHUNK = RATE * 10
# Rebuild a short history at each boundary for the speaker, room and echoes.
# Beat and bend times remain absolute, including when starting mid-note.
_HISTORY = round(1.44 * RATE)
_LOOKAHEAD = 1920

# GM note -> one-shot, RMS level, pan. Auxiliary percussion maps to the same
# drum families as the 3D kit, even when there is no dedicated model/pad.
_KIT = {
    35: ("Kick Open", 0.21, 0),
    36: ("Kick", 0.226, 0),
    37: ("Side Stick", 0.12, -0.08),
    38: ("Snare", 0.165, -0.04),
    39: ("Snare Edge", 0.144, -0.08),
    40: ("Rimshot", 0.166, -0.04),
    41: ("Floor Tom 22", 0.168, 0.23),
    42: ("Closed Hat", 0.043, -0.31),
    43: ("Tom 18", 0.16, 0.2),
    44: ("Pedal Hat", 0.041, -0.31),
    45: ("Tom 15", 0.155, 0.09),
    46: ("Open Hat", 0.047, -0.29),
    47: ("Tom 15", 0.15, 0.08),
    48: ("Tom 14", 0.15, -0.13),
    49: ("Crash", 0.048, -0.4),
    50: ("Tom 14", 0.151, -0.14),
    51: ("Ride", 0.05, 0.31),
    52: ("China", 0.047, 0.37),
    53: ("Ride Bell", 0.047, 0.32),
    54: ("Loose Hat", 0.04, -0.36),
    55: ("Stack", 0.043, -0.34),
    56: ("Ride Bell", 0.045, 0.32),
    57: ("Sizzle Crash", 0.046, 0.38),
    58: ("China", 0.045, 0.37),
    59: ("Sizzle Ride", 0.048, 0.31),
}
_AUX = {
    "High": 48,
    "Low": 45,
    "Floor": 41,
    "Crash": 55,
    "Ride": 53,
    "Hat": 42,
    "Snare": 37,
    "Kick": 36,
    "China": 52,
}


class _Bank:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.index = json.loads((self.folder / "index.json").read_text(encoding="utf-8"))
        self.roots = {
            layer: sorted(int(k.split("_")[1]) for k in self.index if k.startswith(layer + "_"))
            for layer in ("bass", "bright")
        }
        with np.load(self.folder / "filters.npz", allow_pickle=False) as filters:
            self.filters = dict(filters)
        self.waveforms = {}
        self.spectra = {}

    def wave(self, key, variation=0):
        choices = self.index[key]
        name, gain = choices[variation % len(choices)]
        if name not in self.waveforms:
            x, rate = sf.read(self.folder / name, dtype="float32")
            if rate != RATE:
                raise ValueError(f"Invalid sample rate for {name}")
            self.waveforms[name] = x * gain
        return self.waveforms[name]

    def apply(self, name, x):
        """FFT overlap-add, fixed block alignment and float32 through the chain."""
        taps = self.filters[name]
        hop = len(taps)
        if name not in self.spectra:
            self.spectra[name] = np.fft.rfft(taps, 2 * hop)
        n = len(x)
        padded = np.zeros((math.ceil(n / hop), hop), dtype=np.float32)
        padded.ravel()[:n] = x
        spectrum = np.fft.rfft(padded, 2 * hop, axis=1)
        spectrum *= self.spectra[name]
        y = np.fft.irfft(spectrum, 2 * hop, axis=1)
        y[1:, :hop] += y[:-1, hop:]
        return y[:, :hop].ravel()[:n]


def _pan(x, position):
    return np.array([math.sqrt(1 - position), math.sqrt(1 + position)], np.float32) * x[:, None]


def _curve(t, first, last):
    x = np.clip((t - first) / (last - first), 0, 1)
    return x * x * (3 - 2 * x)


def _note_positions(note, offset, count, duration, base):
    """Integrate instantaneous pitch from the onset, also for mid-bend seeks."""
    bend = note.get("bend")
    slide = note.get("slideTo")
    if not bend and slide is None and not note.get("vibrato"):
        return np.arange(offset, offset + count, dtype=np.float64) * 2 ** (base / 12)

    # Integrate at 1 kHz. A pitch curve varies slowly compared with the
    # audio waveform. Linear interpolation keeps the resampler phase continuous.
    ticks = np.arange(math.ceil((offset + count) / 48) + 1, dtype=np.float64)
    u = np.minimum(ticks * 48 / duration, 1)
    semis = np.full_like(ticks, base)
    if bend:
        semis += np.interp(u, [p["at"] for p in bend], [p["semitones"] for p in bend])
    if slide is not None:
        semis += (slide - note.get("fret", 0)) * _curve(u, 0.4, 1.0)
    if note.get("vibrato"):
        t = ticks / 1000
        semis += 0.155 * np.sin(t * (2 * math.pi * 5.75)) * _curve(t, 0.044, 0.124)
    rate = np.exp2(semis / 12)
    phase = np.empty_like(rate)
    phase[0] = 0
    phase[1:] = np.cumsum(24 * (rate[:-1] + rate[1:]))
    return np.interp(np.arange(offset, offset + count), ticks * 48, phase)


def _read(x, phase):
    """Resample a picked string. Crossfade loops only on very long ties."""

    def interpolate(q):
        i = q.astype(np.int32)
        return x[i] + (x[i + 1] - x[i]) * (q - i).astype(np.float32)

    loop = min(RATE, len(x) // 3)
    fade = loop // 6
    boundary = len(x) - 2 - fade
    if phase[-1] < boundary:
        return interpolate(phase)
    phase = phase.copy()
    over = phase >= boundary
    phase[over] = boundary + (phase[over] - boundary) % loop
    y = interpolate(np.where(over, phase - loop, phase))
    blend = over & (phase < boundary + fade)
    if np.any(blend):
        p = phase[blend]
        y[blend] += (interpolate(p) - y[blend]) * _curve(p, boundary + fade, boundary)
    return y


def _pluck(bank, note, attack, legato, role, begin, stop, bus):
    bass = role == "bass"
    lead = role == "lead"
    dead = note.get("dead")
    duration = max(1, round((note["end"] - note["start"]) * RATE))
    sustain = min(duration, 3264) if dead else duration
    release = 960 if lead else 648
    offset = max(0, begin - attack)
    count = min(sustain + release, stop - attack) - offset
    if count <= 0:
        return

    midi = note["midi"]
    string = note.get("string", 1)
    layer = "bass" if bass else "bright"
    root = min(bank.roots[layer], key=lambda k: abs(k - midi))
    # Prefer a rounded attack in the upper middle register. The G4 sample
    # has bright pick harmonics and lacks a softly picked layer.
    if lead and root == 67 and not dead:
        root = 64 if midi < 69 else 72
    if lead and not dead and f"warm_{root}" in bank.index:
        layer = "warm"
    variation = int(note.get("sourceId", attack // 240) + string)
    x = bank.wave(f"{layer}_{root}", variation)
    phase = _note_positions(note, offset, count, duration, midi - root)
    if legato:
        phase += 1008
    if dead:
        phase += 144
    y = _read(x, phase)
    # Neck pickup comb. Delay expressed as a fraction of the note's period.
    if lead:
        distance = round(RATE / (5.85 * 440 * 2 ** ((midi - 69) / 12)))
        if 0 < distance < len(y):
            y[distance:] = 0.72 * y[distance:] + 0.42 * y[:-distance]
            y[:distance] *= 0.72

    q = np.arange(offset, offset + count, dtype=np.float32)
    if dead or note.get("palmMute"):
        # Short damper release, then attenuate the pick's bright partials.
        rate = 60 if dead else 19
        y *= np.exp((-rate / RATE) * q)
        y = np.convolve(y, np.full(13, 1 / 13, np.float32), "full")[: len(y)]
    y *= _curve(q, 0, 192 if legato else 33)
    y *= _curve(q, sustain + release, max(0, sustain - 432))
    y *= np.exp((-0.112 / RATE) * q)
    if "dyn" in note:
        velocity = 0.86 * 1.17 ** (note["dyn"] - 5)
    else:
        velocity = 0.86 * (note.get("velocity", 0.72) / 0.72) ** 0.8
    if note.get("accent"):
        velocity *= 1.12
    if legato:
        velocity *= 0.84
    i = attack + offset - begin
    bus[i : i + count] += velocity * y


def _hit(bank, note, attack, choke, begin, stop, bus):
    midi = note["midi"]
    key = midi if midi in _KIT else _AUX.get(note.get("target"), 37)
    name, level, pan = _KIT[key]
    v = max(0.0, min(1.0, note.get("velocity", 0.72)))
    layer = "hard" if v >= 0.61 else "medium" if v >= 0.32 else "soft"
    x = bank.wave(f"{name}_{layer}")
    offset = max(0, begin - attack)
    count = min(len(x), stop - attack, choke - attack + 720 if choke else len(x)) - offset
    if count <= 0:
        return
    y = x[offset : offset + count] * level * (v / 0.73) ** 0.74
    if choke:
        y *= _curve(np.arange(count) + offset, choke - attack + 720, choke - attack)[:, None]
    if key in (35, 36):
        # Gentle downward pitch sweep supports the lowest octave of the kick.
        n = min(count, 13200 - offset)
        if n > 0:
            t = np.arange(offset, offset + n, dtype=np.float32) / RATE
            thud = np.sin(2 * math.pi * (53 * t + 1.93 * (1 - np.exp(-73 * t))))
            y[:n] += (0.107 * thud * np.exp(-16 * t) * _curve(t, 0, 0.001) * (v / 0.64) ** 0.8)[:, None]
    i = attack + offset - begin
    bus[i : i + count] += y * np.sqrt(np.array([1 - pan, 1 + pan], np.float32))


def _amplify(bank, x, drive, role):
    if role == "bass":
        x = bank.apply("bass", x)
        lo = bank.apply("bass_low", x)
        return (0.73 * np.tanh(0.58 * lo) + 0.17 * lo + 0.20 * np.tanh(1.5 * (x - lo))) * 0.245

    # Blend clean sound into a two-stage soft clipper. Evaluate each stage
    # at twice the sample rate, then decimate with a binomial low-pass.
    if drive < 0.35:
        clean = bank.apply("clean", x)
        clean = 0.165 * clean / np.sqrt(1 + 0.18 * clean * clean)
        if drive <= 0:
            return clean
    z = bank.apply(role + "_pre", x)
    a = np.empty(2 * len(x), np.float32)
    a[::2] = z
    a[1:-1:2] = (z[1:] + z[:-1]) * 0.5
    a[-1] = z[-1]
    g = 0.31 + drive * 1.18
    a = np.tanh(0.68 * g * a + 0.086) - np.float32(math.tanh(0.086))
    a = np.tanh(3.55 * g * a + 0.065) - np.float32(math.tanh(0.065))
    y = 0.375 * a[::2]
    y[1:] += 0.25 * a[1:-1:2] + 0.0625 * a[:-2:2]
    y[:-1] += 0.25 * a[1:-1:2] + 0.0625 * a[2::2]
    y = bank.apply(role + "_post", y) * (0.172 + 0.028 / g)
    if drive < 0.35:
        wet = drive / 0.35
        y = wet * y + (1 - wet) * clean
    return y


def _synth_patch(program):
    """Attack, decay, sustain, release (seconds) and harmonic levels above the fundamental."""
    if 0 <= program <= 7:
        return 0.004, 0.24, 0.20, 0.14, (0.31, 0.11, 0.055, 0.16, 0.025, 0.082)
    if 88 <= program <= 95:
        return 0.071, 0.41, 0.72, 0.32, (0.38, 0.18, 0.12, 0.091, 0.06, 0.04)
    if 80 <= program <= 87:
        levels = (
            (0.06, 0.41, 0.03, 0.21, 0.02, 0.13)
            if program == 80
            else (0.47, 0.32, 0.23, 0.18, 0.15, 0.12, 0.09, 0.066)
        )
        return 0.005, 0.14, 0.62, 0.097, levels
    # A bright, short pluck for arpeggios, including synth lines scored on
    # substitute guitar staves. The pulse-like partials soften during decay.
    return 0.0035, 0.094, 0.32, 0.082, (0.46, 0.24, 0.07, 0.19, 0.075, 0.045, 0.087, 0.048, 0.019, 0.038)


def _synth_voice(note, attack, patch, begin, stop, bus):
    rise, decay, sustain, release, levels = patch
    gate = max(1, round(note["end"] * RATE) - attack)
    offset = max(0, begin - attack)
    count = min(gate + round(release * RATE), stop - attack) - offset
    if count <= 0:
        return
    velocity = note.get("velocity")
    if velocity is None:
        velocity = 0.72 * 1.17 ** (note.get("dyn", 4) - 4)
    velocity = min(1.0, max(0.0, velocity))
    if velocity == 0:
        return
    hz = 440 * 2 ** ((note["midi"] - 69) / 12)
    # Absolute voice age keeps both oscillators in phase across seeks and
    # chunk boundaries. Wrap before converting to float32 for long ties.
    t = np.arange(offset, offset + count, dtype=np.float64) / RATE
    cycles = hz * (t + 0.000106 * (1 - np.exp(-71 * t)))
    phase = (math.tau * np.remainder(cycles, 1)).astype(np.float32)
    t = t.astype(np.float32)
    held = gate / RATE
    env = _curve(t, 0, min(rise, held * 0.6)) * (sustain + (1 - sustain) * np.exp(-t / decay))
    env *= _curve(t, held + release, held)
    env *= 0.169 * (velocity / 0.72) ** 0.8 * (1.12 if note.get("accent") else 1)

    # Additive oscillators avoid discontinuities in a sampled saw/pulse.
    # A velocity-sensitive filter envelope closes faster on the high partials.
    sweep = (0.46 + 0.75 * velocity) * np.exp(-t / (decay * 0.85))
    center = np.sin(phase)
    for harmonic, level in enumerate(levels, 2):
        if hz * harmonic > 18000:
            break
        weight = level / (1 + (hz * harmonic / 8400) ** 4)
        body = 0.90 / harmonic
        center += weight * (body + (1 - body) * sweep) * np.sin(phase * harmonic)

    # The main oscillator is common to both channels. The quieter pair has
    # independent tuning and free-running phase, so mono retains the attack.
    i = attack + offset - begin
    for ch, detune in enumerate((-0.0031, 0.0037)):
        drift = math.tau * (hz * attack / RATE * detune % 1)
        side = (math.tau * np.remainder(cycles * (1 + detune), 1) + drift).astype(np.float32)
        bus[i : i + count, ch] += env * (center + 0.29 * np.sin(side))


def _synth(track, events, begin, stop):
    bus = np.zeros((stop - begin, 2), np.float32)
    for attack, _, note, patch in events:
        _synth_voice(note, attack, patch, begin, stop, bus)
    measures = track.get("measures")
    bpm = measures[0].get("bpm", 120) if measures else 120
    beat = 60 / min(240, max(75, bpm))
    # Dark, quiet taps sit behind the dry attacks. The stereo room is shared
    # with the band in _master. Longest tap + room fits the seek history.
    send = bus.mean(axis=1)
    send = np.convolve(send, np.array([1, 2, 3, 4, 3, 2, 1], np.float32) / 16)[: len(send)]
    for delay, level, pan in ((0.021, 0.070, 0.78), (beat / 2, 0.059, -0.83), (beat * 0.75, 0.086, 0.85)):
        d = round(delay * RATE)
        bus[d:] += level * _pan(send[:-d], pan)
    return bus


def _events(track):
    """Identify legato and hi-hat choke transitions across bar boundaries."""
    result = []
    previous = {}
    open_hat = None
    for note in track["notes"]:
        attack = round(note["start"] * RATE)
        end = round(note["end"] * RATE)
        if track["kind"] == "drums":
            if note["midi"] in (42, 44, 46):
                if open_hat is not None:
                    open_hat[3] = attack
                open_hat = None
            event = [attack, attack + RATE * 4, note, None]
            if note["midi"] == 46:
                open_hat = event
        elif track["kind"] == "synth":
            patch = _synth_patch(note.get("program", track.get("program", 27)))
            event = [attack, end + round(patch[3] * RATE), note, patch]
        else:
            string = note.get("string", 1)
            last = previous.get(string)
            legato = (
                last is not None
                and last.get("hammerTo") == note.get("fret", -1)
                and abs(last["end"] - note["start"]) < 0.004
            )
            previous[string] = note
            event = [attack, end + 960, note, legato]
        result.append(event)
    return result


def _track(bank, track, role, events, begin, stop):
    gain = math.sqrt(max(0, min(1, track.get("volume", 1))))
    pos = max(-1, min(1, track.get("pan", 0)))
    if role == "synth":
        bus = _synth(track, events, begin, stop)
        return gain * bus * np.sqrt(np.array([1 - pos, 1 + pos], np.float32))
    if role == "drums":
        bus = np.zeros((stop - begin, 2), np.float32)
        for attack, _, note, choke in events:
            _hit(bank, note, attack, choke, begin, stop, bus)
        return gain * bus * np.sqrt(np.array([1 - 0.4 * pos, 1 + 0.4 * pos], np.float32))
    bus = np.zeros(stop - begin, np.float32)
    for attack, _, note, legato in events:
        _pluck(bank, note, attack, legato, role, begin, stop, bus)
    y = _amplify(bank, bus, min(1, max(0, track.get("drive", 0.6))), role)
    if role == "bass":
        return _pan(y, pos * 0.19) * gain
    if role == "rhythm":
        wide = pos * 0.67 if pos else -0.4
        stereo = _pan(y, wide)
        stereo[710:] += _pan(y[:-710], -0.93 if wide > 0 else 0.93) * 0.50
        return stereo * (0.54 * gain)

    stereo = _pan(y, pos * 0.27)
    for delay, level, side in (
        (0.053, 0.086, 0.74),
        (0.268, 0.119, -0.75),
        (0.42, 0.082, 0.9),
        (0.658, 0.048, 0.39),
    ):
        d = round(delay * RATE)
        stereo[d:] += _pan(y[:-d], side) * level
    return stereo * gain


def _master(bank, mix):
    mono = mix.mean(axis=1)
    for ch in range(2):
        room = bank.apply(f"room_{ch}", mono)
        mix[:, ch] = bank.apply("master", mix[:, ch] + 0.20 * room)
    # Stereo-linked look-ahead gain reduction, 5 ms blocks. Interpolate gain
    # between blocks and reserve headroom for AAC's intersample peaks.
    mix *= 1.28
    mix = np.tanh(mix * 0.86) * 1.16
    block = 240
    peak = np.maximum(np.abs(mix[:, 0]), np.abs(mix[:, 1]))
    amp = np.maximum.reduceat(peak, np.arange(0, len(mix), block))
    window = np.lib.stride_tricks.sliding_window_view(np.pad(amp, 4), 9)
    gain = np.minimum(1.0, 0.89 / np.maximum(0.02, window.max(axis=1)))
    gain = np.convolve(np.pad(gain, 2, mode="edge"), np.full(5, 0.2), "valid")
    limiter = np.interp(np.arange(len(mix)), np.arange(len(gain)) * block, gain)
    # AAC can overshoot even a limited PCM source on cymbal attacks.
    # Leave 5 dB downstream headroom; preview and export share the same gain.
    mix *= 0.56 * limiter[:, None]
    return mix


def render(tracks, start, end, bank, output, progress=None):
    """Write exactly round((end-start)*48000) stereo PCM16 frames.

    The caller supplies selected tracks with absolute-time notes and per-track
    drive in [0, 1]. progress(fraction) may raise to cancel. Memory usage is
    bounded by a short processing window plus the sample bank.
    """
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise ValueError("Invalid audio time range")
    first = round(start * RATE)
    count = round((end - start) * RATE)
    if count < 1:
        raise ValueError("Audio range shorter than one sample")
    if progress:
        progress(0.0)
    samples = _Bank(bank) if tracks else None
    parts = []
    for track in tracks:
        role = track["kind"]
        if role == "guitar":
            # Keep the same pickup and mic when soloing a rhythm part.
            notes = track["notes"]
            chord_tones = sum(a["start"] - b["start"] < 0.025 for a, b in zip(notes[1:], notes))
            role = "rhythm" if chord_tones > len(notes) * 0.39 else "lead"
        if role not in ("bass", "drums", "lead", "rhythm", "synth"):
            raise ValueError(f"Unsupported instrument {role!r}")
        parts.append((role, track, _events(track)))

    with sf.SoundFile(output, "w", RATE, channels=2, format="WAV", subtype="PCM_16") as wav:
        for cursor in range(0, count, _CHUNK):
            length = min(count - cursor, _CHUNK)
            begin = max(0, first + cursor - _HISTORY)
            # Anchor the 5 ms look-ahead limiter blocks to the song timeline.
            begin -= begin % 240
            stop = first + cursor + length + _LOOKAHEAD
            mix = np.zeros((stop - begin, 2), np.float32)
            for j, (role, track, events) in enumerate(parts):
                active = [event for event in events if event[0] < stop and event[1] > begin]
                if active:
                    mix += _track(samples, track, role, active, begin, stop)
                if progress:
                    progress((cursor + length * (j + 1) / (len(parts) + 1)) / count)
            if np.any(mix):
                mix = _master(samples, mix)
            i = first + cursor - begin
            clip = mix[i : i + length]
            if cursor == 0:
                n = min(36, length)
                clip[:n] *= np.linspace(0, 1, n)[:, None]
            fade = min(4320, count // 8)
            if fade and cursor + length > count - fade:
                q = np.arange(cursor, cursor + length)
                clip *= _curve(q, count - 1, count - 1 - fade)[:, None]
            # Round explicitly so FFT residuals in rests become digital silence.
            wav.write(np.rint(clip * 32767).astype(np.int16))
            if progress:
                progress((cursor + length) / count)
