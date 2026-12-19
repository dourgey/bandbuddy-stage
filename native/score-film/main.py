"""Entry point for the editor and for unattended native rendering."""

import argparse
import json
from pathlib import Path
import sys
import traceback

from concert import Concert, VIEWS, LIGHTS, MIX, MARKERS, MODES, NOTATION, read_score, load_project, settings


def read_args():
    parser = argparse.ArgumentParser(description="BandBuddy Stage")
    parser.add_argument("input", nargs="?", type=Path, help="Guitar Pro file or .bbstage project")
    parser.add_argument("--render", type=Path, help="MP4 or PNG output, omit for desktop")
    parser.add_argument(
        "--include-tracks", action="store_true", help="Also render each visible track for a split MP4"
    )
    parser.add_argument("--report", type=Path, help="UTF-8 status JSON for unattended rendering")
    parser.add_argument("--first", type=int)
    parser.add_argument("--last", type=int)
    parser.add_argument("--track", type=int, help="0 = auto, otherwise one-based")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--visible", type=int, nargs="+", help="Tracks to show together (one-based)")
    parser.add_argument("--reader", type=int, help="Ensemble score track, 0 floats all visible scores")
    parser.add_argument(
        "--solo-track", type=int, help="Independent solo track in ensemble modes (one-based)"
    )
    parser.add_argument("--view", choices=VIEWS)
    parser.add_argument("--style", choices=LIGHTS)
    parser.add_argument("--mix", choices=MIX)
    parser.add_argument("--shape", choices=["wide", "tall"])
    parser.add_argument("--quality", choices=["high", "max"])
    parser.add_argument("--height", type=int, choices=[720, 1080, 2160])
    parser.add_argument("--fps", type=int, choices=[24, 25, 30, 50, 60])
    parser.add_argument("--period", type=int, choices=[1, 2, 4, 8])
    parser.add_argument("--tab", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--notation", choices=NOTATION, help="Score style when --tab is enabled")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--markers", nargs="?", const="glow", choices=MARKERS, default=None)
    modes.add_argument("--no-markers", dest="markers", action="store_const", const="off")
    args = parser.parse_args()
    if args.include_tracks and not args.render:
        parser.error("--include-tracks requires --render")
    return args


def render(args):
    from concert import resolution
    from encoder import export, export_jobs, split_jobs

    def report(f, label):
        if args.report:
            args.report.write_text(
                json.dumps({"fraction": f, "message": label}, ensure_ascii=False), "utf-8"
            )
        if sys.stdout:
            print(f"{f:.2%}    {label}", flush=True)

    try:
        if args.input and args.input.suffix.lower() == ".bbstage":
            _, song, cfg = load_project(args.input)
        else:
            song = read_score(args.input)
            cfg = settings(song)
        for key, value in vars(args).items():
            if key in cfg and value is not None:
                if key == "visible":
                    value = [index - 1 for index in value]
                elif key in ("track", "reader", "solo_track"):
                    value -= 1
                cfg[key] = value
        d = Concert(song, cfg)
        if args.include_tracks:
            jobs = split_jobs(d, args.render)
            export_jobs(jobs, report)
        elif args.render.suffix.lower() == ".png":
            from optics import Engine, Image

            e = Engine(resolution(cfg), "max")
            try:
                args.render.parent.mkdir(exist_ok=True, parents=True)
                Image.frombytes("RGBA", e.size, e.frame(d, d.start)).convert("RGB").save(args.render)
            finally:
                e.close()
        else:
            export(d, args.render, report)
        report(1.0, str(args.render))
        return 0
    except Exception:
        report(-1, traceback.format_exc())
        return 1


def main():
    args = read_args()
    if args.render:
        return render(args)
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from studio import Studio

    app = QApplication(sys.argv[:1])
    app.setApplicationName("BandBuddy Stage")
    app.setStyle("Fusion")
    window = Studio()
    sys.excepthook = lambda *exc: window.error("".join(traceback.format_exception(*exc)))
    window.show()
    QTimer.singleShot(0, lambda: window.load(args.input))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
