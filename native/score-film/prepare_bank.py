"""Build a redistributable 48 kHz sample bank for soundtrack.py.

    python prepare_bank.py path/to/downloads path/to/bank [--download]

Place the three unextracted source archives in downloads as gtr.zip, bass.zip
and drums.zip. --download fetches only missing files. No network access is
needed by the renderer. scipy is only needed at build time.
"""

import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
from urllib.request import urlopen
from zipfile import ZipFile

import numpy as np
from scipy import signal
import soundfile as sf

RATE = 48000
SOURCES = {
    "gtr": (
        "FreePats Electric Guitar FSBS Clean, bridge samples (2026-08-07)",
        "https://github.com/freepats/electric-guitar-FSBS-clean/archive/"
        "192cf0d9bf2c4ba6ead8e3524ba3f78818e4fe91.zip",
    ),
    "bass": (
        "Karoryfer Samples, Growlybass v1.002, sustained notes",
        "https://github.com/sfzinstruments/karoryfer.growlybass/releases/"
        "download/v1.002/Karoryfer.Growlybass.v1.002.zip",
    ),
    "drums": (
        "Karoryfer Samples, Big Rusty Drums, WAV one-shots prepared by Audizer / Intuzu LLC",
        "https://audizer.com/sample-packs/big-rusty-wav.zip",
    ),
}


def midi(name):
    root = name.split("_")[0].upper()
    tone = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[root[0]]
    return 12 * (1 + int(root[-1])) + tone + {"": 0, "#": 1, "B": -1}[root[1:-1]]


def high(x, hz):
    sos = signal.butter(2, hz, fs=RATE, btype="highpass", output="sos")
    return signal.sosfilt(sos, x, axis=0)


def low(x, hz, order=2):
    sos = signal.butter(order, hz, fs=RATE, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def peq(x, hz, db, q=1):
    a = 10 ** (db / 40)
    w = 2 * math.pi * hz / RATE
    b = math.sin(w) / (2 * q)
    c = -2 * math.cos(w)
    return signal.lfilter([1 + b * a, c, 1 - b * a], [1 + b / a, c, 1 - b / a], x, axis=0)


def save_filters(output):
    # Own minimum-phase speaker/preamp responses. No third-party cabinet IRs.
    impulse = np.zeros(2048)
    impulse[0] = 1
    filters = {}
    for name, lead in (("lead", True), ("rhythm", False)):
        pre = peq(high(impulse, 106 if lead else 91), 233, -2.8, 0.68)
        pre = low(pre, 5300 if lead else 7800)
        filters[name + "_pre"] = peq(pre, 950 if lead else 1980, 3.1, 0.9)

        # Closed-back box, breakup lobes and low-pass of the driver, plus
        # three short off-axis reflections for different microphone positions.
        cabinet = high(impulse, 103 if lead else 87)
        for hz, db, q in (
            (132, 2.9, 1.45),
            (327, -2.5, 1.25),
            (777, -2.1, 2.4),
            (1110, 1.4, 2.6),
            (1620, 2.2, 1.6),
            (2030, -2.7, 3.3),
            (2640, 1.4, 3.2),
            (3610, -3.8, 1.3),
            (4240, 1.2, 3.1),
        ):
            cabinet = peq(cabinet, hz if lead else hz * 0.91, db, q)
        if lead:
            cabinet = peq(peq(cabinet, 390, 2.2, 1.4), 2070, -4.2, 1.12)
        else:
            cabinet = peq(peq(cabinet, 1190, -4.8, 0.93), 2910, 2.4, 1.76)
        cabinet = low(cabinet, 4680 if lead else 5130, 6)
        for delay, gain in ((9, 0.105), (23, -0.105), (57, 0.059)):
            cabinet[delay:] += gain * cabinet[:-delay]
        filters[name + "_post"] = cabinet

    filters["clean"] = peq(low(high(impulse, 78), 6700), 2180, 1.8)
    filters["bass"] = peq(peq(peq(low(high(impulse, 32), 5200), 325, -2.7), 112, 1.8), 800, 1.7)
    filters["bass_low"] = low(impulse, 440)
    filters["master"] = peq(peq(high(impulse, 27), 153, -0.9, 0.8), 7180, 1.4, 0.65)
    for h in filters.values():
        h[-256:] *= np.linspace(1, 0, 256)

    # Stereo early reflections + diffuse late response, fixed seed for reproducibility.
    rng = np.random.default_rng(7399)
    t = np.arange(32768) / RATE
    for channel in range(2):
        x = rng.normal(size=len(t)) * np.exp(-t * 8.2) * np.clip((t - 0.019) * 120, 0, 1)
        x /= np.linalg.norm(x)
        for delay, level in ((0.021, 0.31), (0.042, -0.27), (0.078, 0.19)):
            x[int(RATE * (delay + rng.uniform(-0.007, 0.007)))] += level
        filters[f"room_{channel}"] = low(high(x, 202), 5900)
    np.savez(output / "filters.npz", **{k: v.astype("<f4") for k, v in filters.items()})


def kit_hit(x, name):
    if name.startswith("Kick"):
        x = np.repeat(x[: round(0.8 * RATE)].mean(axis=1, keepdims=True), 2, axis=1)
        x = peq(peq(peq(high(x, 32), 274, -4, 0.7), 3330, 4.1), 62, 1.9)
        x *= np.exp(-np.arange(len(x)) * (4.3 / RATE))[:, None]
    elif "Tom" in name:
        x = high(x[: round(1.4 * RATE)], 43)
    elif name.endswith("Hat"):
        x = high(x[: round(0.82 * RATE)], 600)
        decay = 5.2 if name == "Open Hat" else 7.4
        x *= np.exp(-np.arange(len(x)) * (decay / RATE))[:, None]
    elif name.startswith("Snare") or name in ("Side Stick", "Rimshot"):
        x = peq(peq(high(x[:RATE], 105), 201, 1.8), 4700, 2.4)
    else:
        x = high(x[: round(3.85 * RATE)], 350)
        x *= np.exp(-np.arange(len(x)) * (0.86 / RATE))[:, None]
    x[:18] *= np.linspace(0, 1, 18)[:, None]
    x[-3360:] *= np.linspace(1, 0, 3360)[:, None]
    return x


def unpack(source, dest, family, index):
    with ZipFile(source) as archive:
        license_name = next(n for n in archive.namelist() if Path(n).stem == "LICENSE")
        license_text = archive.read(license_name)
        if b"CC0" not in license_text:
            raise ValueError(f"Unexpected license in {source.name}, check source archive")
        (dest / f"{family}-LICENSE.txt").write_bytes(license_text)

        for member in sorted(archive.namelist()):
            path = Path(member)
            if family == "gtr":
                if path.parent.name != "bridge" or path.suffix != ".flac":
                    continue
                root = midi(path.name)
                layer = "warm" if "soft" in path.name else "bright"
                key = f"{layer}_{root}"
            elif family == "bass":
                if path.parent.name != "sustain" or not re.search(r"_f_rr\d+\.wav$", path.name):
                    continue
                # Growlybass labels low E (MIDI 28) as E2.
                root = midi(path.name) - 12
                key = f"bass_{root}"
            else:
                hit = re.fullmatch(r"Big Rusty - ([\w ]+) \((hard|medium|soft)\)\.wav", path.name)
                if not hit:
                    continue
                name, layer = hit.groups()
                key = f"{name}_{layer}"

            bucket = index.setdefault(key, [])
            if len(bucket) >= 2:
                continue
            x, rate = sf.read(io.BytesIO(archive.read(member)), frames=RATE * 6, always_2d=True)
            if rate != RATE:
                x = signal.resample_poly(x, RATE, rate, axis=0)
            if family != "drums":
                x = x.mean(axis=1)
                x -= x.mean()
            attack = np.argmax(np.abs(x).reshape(len(x), -1).max(axis=1) > np.abs(x).max() * 0.039)
            x = x[max(0, attack - 61) :]
            if family == "drums":
                x = kit_hit(x, name)
                body = x[:4320]
            else:
                body = x[720:9360]
            gain = 0.97 / np.abs(x).max()
            filename = f"sample{len(listing(index)):03d}.flac"
            sf.write(dest / filename, x * gain, RATE, subtype="PCM_16")
            bucket.append([filename, 1 / (gain * math.sqrt((body * body).mean()))])


def listing(samples):
    return [entry for bucket in samples.values() for entry in bucket]


def prepare(source, output, download=False):
    source.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    credits = [
        "BandBuddy · Score Film",
        "The following samples are released under CC0 1.0. See the included license files.",
        "Edits include trimming, resampling, level matching, filtering and FLAC compression.",
        "The amplifier, cabinet and room filters were generated in prepare_bank.py.",
    ]
    index = {}
    for family, (title, url) in SOURCES.items():
        path = source / (family + ".zip")
        if not path.exists() and download:
            print("Downloading", url, flush=True)
            with urlopen(url, timeout=120) as stream:
                data = stream.read()
            path.write_bytes(data)
        print("Processing", path, flush=True)
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        credits.extend(["", title, url, f"{path.name} SHA-256 {digest}"])
        count = len(listing(index))
        unpack(path, output, family, index)
        if len(listing(index)) == count:
            raise ValueError(f"No {family} samples found in {path}")
    save_filters(output)
    (output / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    (output / "CREDITS.txt").write_text("\n".join(credits) + "\n", encoding="utf-8")
    print(f"Wrote {len(listing(index))} samples to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    prepare(args.source, args.output, args.download)
