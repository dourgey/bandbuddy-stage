"""BandBuddy Stage — native Windows shot editor and export monitor."""

import copy
from pathlib import Path
import tempfile
import time
import traceback

from PySide6.QtCore import Qt, QTimer, QThread, Signal, QFile, QIODevice, QUrl, QStandardPaths
from PySide6.QtGui import QIcon, QShortcut, QKeySequence, QDesktopServices
from PySide6.QtMultimedia import QAudioSink, QAudioFormat, QMediaDevices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QMainWindow,
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
    QCheckBox,
    QMessageBox,
    QProgressBar,
    QFileDialog,
    QTabWidget,
    QScrollArea,
    QSizePolicy,
)

from concert import (
    ASSETS,
    BASE,
    FROZEN,
    VIEWS,
    KEY_VIEWS,
    MODES,
    MODELS,
    MIX,
    MARKERS,
    NOTATION,
    LIGHTS,
    Concert,
    load_project,
    save_project,
    read_score,
    settings,
    timecode,
    resolution,
)
from encoder import audio, export_jobs, split_jobs, track_jobs
from finishes import FINISHES, swatch_colors
from stage_fonts import register_font
from widgets import FinishButton, add_light_swatches
from optics import Engine
from widgets import SKIN, CutDialog, Timeline, Monitor, group, panel, label, button, combo, slide, spin, row


class Background(QThread):
    update = Signal(float, str)

    def __init__(self, work, done):
        super().__init__()
        self.work = work
        self.done = done
        self.error = None
        self.result = None

    def progress(self, fraction, text):
        if self.isInterruptionRequested():
            raise InterruptedError()
        self.update.emit(fraction, text)

    def run(self):
        try:
            self.result = self.work(self.progress)
        except InterruptedError:
            self.error = ""
        except BaseException:
            # Native bindings can raise outside Exception (e.g. PyO3 panics).
            # Qt still emits finished, so record the failure before leaving run.
            self.error = traceback.format_exc()


class Studio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("BandBuddy Stage   •   乐谱电影工作台")
        self.setWindowIcon(QIcon(str(BASE / "icon.png" if FROZEN else ASSETS.parent / "assets/icon.png")))
        self.resize(1376, 870)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1376, available.width() - 32), min(870, available.height() - 56))
        self.setMinimumSize(946, 604)
        self.setAcceptDrops(True)
        self.setStyleSheet(SKIN.replace("@family@", register_font()))
        self.d = self.job = self.engine = self.sink = self.file = None
        self.latest = self.audio_key = None
        self.folder = Path(QStandardPaths.writableLocation(QStandardPaths.MoviesLocation))
        self.temp = tempfile.TemporaryDirectory(prefix="StagePreview-")
        self.wav = Path(self.temp.name) / "monitor.wav"
        self.remix = None
        self.mix_delay = QTimer(self)
        self.mix_delay.setSingleShot(True)
        self.mix_delay.setInterval(130)
        self.mix_delay.timeout.connect(self.request_mix)
        self.t = 0.0
        self.lock = True
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)
        self.ui()
        self.lock = False
        self.keymap = []
        for key, fn in (
            ("Space", self.play),
            ("Left", lambda: self.jump(-1)),
            ("Right", lambda: self.jump(1)),
            ("Ctrl+O", self.choose),
            ("Ctrl+S", self.save),
            ("Ctrl+E", self.render),
            ("M", self.cut),
        ):
            k = QShortcut(QKeySequence(key), self)
            k.activated.connect(lambda fn=fn: fn() if self.d and not self.job else None)
            self.keymap.append(k)

    def ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = group(QVBoxLayout, root, 16, 12)
        self.editor = QWidget()
        outer.addWidget(self.editor, 1)
        page = group(QVBoxLayout, self.editor, spacing=14)
        icon = label("")
        icon.setPixmap(self.windowIcon().pixmap(32, 32))
        brand = label("BandBuddy", "brand")
        brand.setToolTip("本软件使用小米 MiSans 字体")
        self.export_btn = button("导出视频", self.render, "cta", "Ctrl+E")
        page.addLayout(
            row(
                icon,
                brand,
                label(" STAGE", "badge"),
                None,
                button("内置示例", lambda: self.load(None), "flat"),
                button("打开乐谱 / 工程", self.choose, "", "Ctrl+O"),
                button("保存工程", self.save, "", "Ctrl+S"),
                self.export_btn,
            )
        )
        middle = group(QHBoxLayout, spacing=14)
        page.addLayout(middle, 1)
        left = group(QVBoxLayout, spacing=10)
        middle.addLayout(left, 1)
        self.title = label("", "title")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.sub = label("", "sub")
        self.sub.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.shot = label("", "tag")
        self.shot.setTextFormat(Qt.PlainText)
        self.shot.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        left.addLayout(row(self.title, self.sub))
        self.screen = Monitor()
        self.screen.picked.connect(self.pick)
        left.addWidget(self.screen, 1)
        self.stamp = label("", "stamp")
        self.stamp.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        left.addLayout(row(self.shot, self.stamp))
        transport = panel("row")
        rack = group(QVBoxLayout, transport, 10, 4)
        self.timeline = Timeline()
        self.timeline.seek.connect(self.seek)
        self.timeline.edit.connect(self.cut)
        self.timeline.focus_track.connect(self.focus_track)
        rack.addWidget(self.timeline)
        self.play_button = button("播放", self.play, "cta", "空格键")
        self.prev = button("上一节", lambda: self.jump(-1), "flat", "←")
        self.next = button("下一节", lambda: self.jump(1), "flat", "→")
        self.go = spin(1, 1, 1)
        self.go.setFixedWidth(72)
        self.go.valueChanged.connect(self.goto)
        rack.addLayout(
            row(
                self.play_button,
                self.prev,
                self.next,
                "小节",
                self.go,
                None,
                button("＋ 分镜", self.cut, "", "双击时间线或按 M 添加"),
                button("移除", self.remove_cut, "flat", "移除当前生效的手动分镜"),
            )
        )
        left.addWidget(transport)
        sidebar = panel("sidebar")
        sidebar.setFixedWidth(329)
        side = group(QVBoxLayout, sidebar, 14, 11)
        side.addWidget(label("场景设置", "title"))
        self.opts = {}

        def box(key, options):
            w = self.opts[key] = combo(options)
            w.currentIndexChanged.connect(lambda: self.change(key))
            return w

        modes = group(QHBoxLayout, spacing=3)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for mode, name in MODES.items():
            b = button(name, lambda mode=mode: self.choose_mode(mode), "mode")
            b.setCheckable(True)
            self.mode_group.addButton(b)
            self.mode_buttons[mode] = b
            modes.addWidget(b, 1)
        self.mode_buttons["single"].setChecked(True)
        side.addLayout(modes)
        self.focus_label = label("镜头主角", "sub")
        side.addLayout(row(self.focus_label, box("track", {})))
        self.stage_view = combo({k: VIEWS[k] for k in ("auto", "fixed")})
        self.stage_view.currentIndexChanged.connect(lambda: self.change("stage_view"))
        self.stage_view.hide()
        side.addLayout(row("运镜方式", box("view", VIEWS), self.stage_view))
        lights = box("style", LIGHTS)
        add_light_swatches(lights)
        side.addLayout(row("舞台灯光", lights))
        tabs = QTabWidget()

        def tab(title):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            w = QWidget()
            scroll.setWidget(w)
            tabs.addTab(scroll, title)
            g = group(QVBoxLayout, w, spacing=13)
            g.setContentsMargins(0, 15, 6, 8)
            return g

        side.addWidget(tabs, 1)
        self.tabs = tabs
        shot = tab("分镜")
        mix = tab("乐器与声音")
        video = tab("输出")
        shot.addLayout(row("切镜间隔", box("period", {i: f"{i} 小节" for i in (1, 2, 4, 8)})))
        self.motion = slide(125)
        self.motion.valueChanged.connect(lambda: self.change("motion"))
        self.strength = label("", "stamp")
        shot.addLayout(row("运镜幅度", self.motion, self.strength))
        self.markers = box("markers", MARKERS)
        self.markers.setToolTip(
            "音阶根据当前和前后小节推测，只标临近四品，最多 8 个参考音。金色圈为主音，实心亮色为演奏音。"
        )
        self.tab = QCheckBox("同步谱面")
        self.tab.setToolTip("合奏时可在「读谱轨道」选择单轨谱或多轨浮谱。")
        self.tab.toggled.connect(lambda: self.change("tab"))
        score_controls = group(QVBoxLayout, spacing=8)
        shot.addLayout(score_controls)
        score_controls.addLayout(row("演奏提示", self.markers, self.tab))
        self.notation_label = label("谱面样式", "sub")
        score_controls.addLayout(row(self.notation_label, box("notation", {})))
        self.notation_label.hide()
        self.opts["notation"].hide()
        self.reader_label = label("读谱轨道", "sub")
        score_controls.addLayout(row(self.reader_label, box("reader", {})))
        self.opts["reader"].setToolTip(
            "选择「多轨浮谱」可同时查看所有入画轨的乐谱。\n"
            "分区合奏时谱面浮在各自画面上，同台全景时按轨排列。"
        )
        self.reader_label.hide()
        self.opts["reader"].hide()
        self.note = label("", "sub")
        self.note.setWordWrap(True)
        shot.addWidget(self.note)
        self.cues = combo({})
        self.cues.setPlaceholderText("尚未添加")
        self.cues.activated.connect(lambda i: self.goto(self.cues.itemData(i)))
        shot.addLayout(row("手动分镜", self.cues))
        shot.addStretch()
        self.edit_track = combo({})
        self.edit_track.currentIndexChanged.connect(self.show_part)
        self.model = combo({})
        self.model.currentIndexChanged.connect(lambda: self.change("models"))
        self.drive = slide(100)
        self.drive.valueChanged.connect(lambda: self.change("drives"))
        self.percent = label("", "stamp")
        self.in_frame = QCheckBox("入画")
        self.in_frame.hide()
        self.in_frame.toggled.connect(lambda: self.change("visible"))
        mix.addLayout(row("设置轨道", self.edit_track, self.in_frame))
        mix.addLayout(row("乐器型号", self.model))
        self.finish_label = label("琴身漆面", "sub")
        self.finish_name = label("", "tag")
        self.paints = [FinishButton() for _ in range(max(map(len, FINISHES.values())))]
        for n, paint in enumerate(self.paints):
            paint.clicked.connect(lambda checked, index=n: self.choose_finish(index))
        palette = group(QVBoxLayout, spacing=4)
        palette.addLayout(row(self.finish_label, None, self.finish_name))
        palette.addLayout(row(*self.paints, None, spacing=5))
        mix.addLayout(palette)
        mix.addLayout(row("失真强度", self.drive, self.percent))
        mix.addLayout(row("声音来源", box("mix", MIX)))
        self.solo_label = label("独听轨道", "sub")
        mix.addLayout(row(self.solo_label, box("solo_track", {})))
        self.solo_label.hide()
        self.opts["solo_track"].hide()
        self.mix_info = label("", "sub")
        self.mix_info.setWordWrap(True)
        mix.addWidget(self.mix_info)
        mix.addStretch()
        video.addLayout(row("画幅", box("shape", {"wide": "横版   16 ∶ 9", "tall": "竖版   9 ∶ 16"})))
        video.addLayout(
            row(
                "分辨率",
                box(
                    "height",
                    {720: "HD   /   720p", 1080: "Full HD   /   1080p", 2160: "4K UHD   /   2160p"},
                ),
            )
        )
        video.addLayout(row("帧率", box("fps", {i: f"{i} fps" for i in (24, 25, 30, 50, 60)})))
        video.addLayout(
            row("画质", box("quality", {"high": "高画质   ·   4× MSAA", "max": "电影   ·   双采样快门"}))
        )
        self.separate = QCheckBox("为每条轨道单独导出视频")
        self.separate.toggled.connect(self.export_summary)
        video.addWidget(self.separate)
        self.include_tracks = QCheckBox("同时导出各入画乐器的单独视频")
        self.include_tracks.setToolTip("每条入画轨单独渲染全画幅视频，使用当前运镜方式和幅度，忽略手动分镜。")
        self.include_tracks.toggled.connect(self.export_summary)
        self.include_tracks.hide()
        video.addWidget(self.include_tracks)
        self.export_info = label("", "sub")
        self.export_info.setWordWrap(True)
        video.addWidget(self.export_info)
        video.addStretch()
        side.addWidget(label("渲染范围    /    播放顺序", "sub"))
        self.first = spin(1, 1, 1)
        self.last = spin(1, 1, 1)
        self.first.valueChanged.connect(lambda: self.change("first"))
        self.last.valueChanged.connect(lambda: self.change("last"))
        side.addLayout(row(self.first, "至", self.last, "小节", button("全曲", self.reset_range, "flat")))
        self.spec = label("", "tag")
        side.addLayout(row(self.spec, None, button("保存静帧", self.still, "flat")))
        middle.addWidget(sidebar)
        self.status = label("支持拖入 Guitar Pro 乐谱或 .bbstage 工程", "sub")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.progress = QProgressBar()
        self.progress.setMaximum(1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(208)
        self.cancel = button("取消", self.interrupt, "flat")
        self.open_out = button("打开输出目录", self.folder_open, "flat")
        self.open_out.hide()
        self.device = label("", "sub")
        self.device.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.cancel.hide()
        self.progress.hide()
        outer.addLayout(row(self.status, self.progress, self.cancel, self.open_out, self.device))
        self.editor.setEnabled(False)

    def worker(self, work, done, text):
        self.pause()
        self.editor.setEnabled(False)
        self.job = Background(work, done)
        self.job.update.connect(self.report)
        self.job.finished.connect(self.complete)
        self.cancel.show()
        self.progress.show()
        self.report(0, text)
        self.job.start()

    def report(self, fraction, text):
        self.progress.setValue(int(1000 * fraction))
        self.status.setText(text)

    def interrupt(self):
        if self.job:
            self.job.requestInterruption()
            self.status.setText("正在取消…")

    def complete(self):
        worker = self.job
        self.job = None
        worker.deleteLater()
        self.cancel.hide()
        self.progress.hide()
        self.editor.setEnabled(True)
        if worker.error is not None or worker.isInterruptionRequested():
            if worker.error:
                self.error(worker.error)
            else:
                self.status.setText("已取消")
            return
        try:
            worker.done(worker.result)
        except Exception:
            self.error(traceback.format_exc())

    def error(self, message):
        self.pause()
        self.status.setText("操作未完成")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("BandBuddy Stage")
        box.setText(message.strip().splitlines()[-1][:450])
        box.setDetailedText(message)
        box.exec()

    def choose(self):
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "打开乐谱或工程",
            str(self.source.parent if self.d and self.source else ""),
            "乐谱和工程 (*.gtp *.gp3 *.gp4 *.gp5 *.gpx *.gp *.gp7 *.gp8 *.bbstage);;所有文件 (*)",
        )
        if filename:
            self.load(Path(filename))

    def dragEnterEvent(self, event):
        if not self.job and event.mimeData().hasUrls() and event.mimeData().urls()[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.job:
            self.load(Path(event.mimeData().urls()[0].toLocalFile()))
            event.acceptProposedAction()

    def load(self, path):
        if self.job:
            return

        def read(progress):
            if path and path.suffix.lower() == ".bbstage":
                src, song, cfg = load_project(path)
            else:
                src, song = path, read_score(path)
                cfg = settings(song)
            return src, Concert(song, cfg)

        self.worker(read, self.install, "正在读取乐谱与速度变化…")

    def install(self, result):
        self.source, self.d = result
        d = self.d
        c = d.cfg
        self.lock = True
        self.audio_key = None
        if c["mode"] != "single" and c["mix"] == "solo":
            c["solo_track"] = d.solo_track
        self.t = d.start
        self.title.setTextFormat(Qt.PlainText)
        self.title.setText(d.song["title"])
        self.title.setToolTip(d.song["title"] + "   " + d.song["artist"])
        self.sub.setText(
            f"{len(d.parts)} 轨    ·    {len(d.bars)} 小节    ·    {timecode(d.bars[-1]['end'])}"
        )
        self.edit_track.clear()
        notation = self.opts["notation"]
        notation.clear()
        has_score = bool(d.song.get("engraved"))
        notation.setEnabled(has_score)
        if has_score:
            for key, name in NOTATION.items():
                notation.addItem(name, key)
            notation.setToolTip(
                "原谱保留小节、时值和演奏技法。可为吉他和贝斯加上五线谱，鼓轨始终使用五线谱。"
            )
        else:
            notation.addItem(f"{NOTATION['simple']} · 无原始谱面", "simple")
            notation.setToolTip("当前曲目没有原始谱面。导入 Guitar Pro 乐谱后即可选择原谱样式。")
        self.opts["reader"].clear()
        self.opts["solo_track"].clear()
        for i, part in enumerate(d.parts):
            name = f"{i + 1:02}   {part.data['name']}"
            self.edit_track.addItem(name, i)
            self.opts["reader"].addItem(name, i)
            self.opts["solo_track"].addItem(name, i)
        self.opts["reader"].addItem("多轨浮谱 · 所有入画轨", -1)
        for key, widget in self.opts.items():
            widget.setCurrentIndex(widget.findData(c[key]))
        self.first.setRange(1, len(d.bars))
        self.last.setRange(1, len(d.bars))
        self.first.setValue(c["first"])
        self.last.setValue(c["last"])
        self.motion.setValue(c["motion"])
        self.tab.setChecked(c["tab"])
        self.separate.setChecked(False)
        self.include_tracks.setChecked(False)
        self.edit_track.setCurrentIndex(max(0, c["track"]))
        self.mode_buttons[c["mode"]].setChecked(True)
        self.update_mode()
        self.lock = False
        self.show_part()
        self.refresh()
        msg = "拖入乐谱即可替换    ·    空格播放    ·    ← / → 跳转小节    ·    M 添加分镜"
        if d.song.get("omitted"):
            msg = "已跳过其他乐器轨道    " + "、".join(d.song["omitted"])
        if any(len(p.data["tuning"]) > (4 if p.kind == "bass" else 6) for p in d.parts):
            msg = "扩展弦数会保留声音，画面仅显示吉他前六弦、贝斯前四弦"
        self.status.setText(msg)
        self.status.setToolTip(msg)

    def show_part(self):
        if self.lock:
            return
        self.lock = True
        i = self.edit_track.currentIndex()
        c = self.d.cfg
        self.show_visibility(i)
        part = self.d.parts[i]
        keys = {"guitar": ("lp", "tele", "prs", "jem"), "synth": ("nord", "synth")}.get(
            part.kind, (c["models"][i],)
        )
        self.model.clear()
        for key in keys:
            self.model.addItem(MODELS[key], key)
        self.model.setCurrentIndex(self.model.findData(c["models"][i]))
        self.show_finishes(i)
        self.drive.setValue(c["drives"][i])
        self.percent.setText(f"{self.drive.value()}%" if part.kind == "guitar" else "—")
        self.drive.setEnabled(part.kind == "guitar")
        self.model.setEnabled(len(keys) > 1)
        self.lock = False

    def show_visibility(self, track):
        visible = self.d.cfg["visible"]
        last = visible == [track]
        self.in_frame.setChecked(track in visible)
        self.in_frame.setEnabled(not last)
        self.in_frame.setToolTip("至少保留一条入画轨道" if last else "只影响画面，不改变混音")

    def export_summary(self):
        mode = self.d.cfg["mode"] if self.d else "single"
        self.separate.setVisible(mode == "single")
        self.separate.setEnabled(mode == "single")
        self.include_tracks.setVisible(mode == "split")
        if mode == "split" and self.include_tracks.isChecked():
            count = len(self.d.visible)
            sound = {
                "band": "所有视频共用乐队混音。",
                "solo": "合奏片保留所选独听轨，单轨片各自独听。",
                "mute": "所有视频均无声。",
            }[self.d.cfg["mix"]]
            self.export_btn.setText(f"导出 {count + 1} 条视频")
            self.export_info.setText(
                f"1 条合奏视频和 {count} 条全画幅单轨视频。单轨视频保存在同目录的「文件名-分轨」文件夹中。"
                + sound
            )
        elif mode != "single":
            self.export_btn.setText("导出合奏视频")
            self.export_info.setText(
                f"{len(self.d.visible)} 轨同屏，导出一个 MP4 文件。可在「乐器与声音」选择入画轨道。"
            )
        else:
            self.export_btn.setText("逐轨导出" if self.separate.isChecked() else "导出视频")
            self.export_info.setText(
                "逐轨导出会锁定对应乐器，沿用当前运镜方式和幅度，忽略手动分镜。编码器由程序自动匹配。"
            )

    def update_mode(self):
        """Reflect an installed project or changed layout while signals are locked."""
        c = self.d.cfg
        ensemble = c["mode"] != "single"
        stage = c["mode"] == "stage"
        self.opts["view"].setVisible(not stage)
        self.stage_view.setVisible(stage)
        self.stage_view.setCurrentIndex(max(0, self.stage_view.findData(c["view"])))
        self.focus_label.setText("镜头焦点" if ensemble else "镜头主角")
        focus = self.opts["track"]
        focus.clear()
        focus.addItem("自动跟随乐句" if ensemble else "自动切换乐器", -1)
        for i in self.d.visible:
            focus.addItem(self.edit_track.itemText(i), i)
        focus.setCurrentIndex(max(0, focus.findData(c["track"])))
        self.in_frame.setVisible(ensemble)
        self.show_visibility(self.edit_track.currentIndex())
        self.mix_info.setText(
            "入画、独听和读谱可分别选择。取消入画后，该轨仍会参与乐队合奏。"
            if ensemble
            else "漆面按轨道和型号分别记忆。独听使用「镜头主角」选定的轨道。"
        )
        self.screen.setCursor(Qt.PointingHandCursor if ensemble else Qt.ArrowCursor)
        self.show_selectors()
        self.export_summary()

    def show_selectors(self):
        c = self.d.cfg
        ensemble = c["mode"] != "single"
        for key, caption, visible in (
            ("notation", self.notation_label, c["tab"]),
            ("reader", self.reader_label, ensemble and c["tab"]),
            ("solo_track", self.solo_label, ensemble and c["mix"] == "solo"),
        ):
            caption.setVisible(visible)
            self.opts[key].setVisible(visible)
        self.opts["solo_track"].setCurrentIndex(self.d.solo_track)

    def choose_mode(self, mode):
        if not self.d or self.lock or self.d.cfg["mode"] == mode:
            return
        c = self.d.cfg
        # Entering a layout never changes the instrument already being heard.
        if c["mix"] == "solo":
            c["track" if mode == "single" else "solo_track"] = self.d.solo_track
        c["mode"] = mode
        self.recut(layout=True)

    def pick(self, x, y):
        if self.d and self.engine and self.d.cfg["mode"] != "single":
            track = self.engine.pick(x, y)
            if track is not None:
                self.focus_track(track)

    def focus_track(self, track):
        if self.d and not self.lock and track in self.d.visible:
            box = self.opts["track"]
            box.setCurrentIndex(box.findData(track))

    def show_finishes(self, i):
        c = self.d.cfg
        model = c["models"][i]
        active = c["finishes"][i].get(model, "original")
        choices = list(FINISHES[model])
        self.finish_label.setText(
            {"tama": "鼓腔漆面", "synth": "面板配色", "nord": "面板配色"}.get(model, "琴身漆面")
        )
        self.finish_name.setText(FINISHES[model][active])
        for n, paint in enumerate(self.paints):
            paint.setVisible(n < len(choices))
            if n < len(choices):
                key = choices[n]
                paint.sample(FINISHES[model][key], swatch_colors(model, key))
                paint.setChecked(key == active)

    def choose_finish(self, n):
        if self.lock or not self.d:
            return
        i = self.edit_track.currentIndex()
        c = self.d.cfg
        model = c["models"][i]
        chosen = list(FINISHES[model])[n]
        c["finishes"][i][model] = chosen
        self.finish_name.setText(FINISHES[model][chosen])
        if not self.timer.isActive():
            self.draw()

    def change(self, key):
        if self.lock or not self.d:
            return
        c = self.d.cfg
        before = self.sound_id()
        self.lock = True
        if key == "stage_view":
            key = "view"
            self.opts["view"].setCurrentIndex(self.opts["view"].findData(self.stage_view.currentData()))
        if key in self.opts:
            c[key] = self.opts[key].currentData()
            if c["mode"] != "single":
                if key == "mix" and c["mix"] == "solo":
                    c["solo_track"] = self.edit_track.currentIndex()
            elif c["mix"] == "solo" and c["track"] < 0:
                if key == "mix":
                    c["track"] = self.edit_track.currentIndex()
                    self.opts["track"].setCurrentIndex(self.opts["track"].findData(c["track"]))
                elif key == "track":
                    c["mix"] = "band"
                    self.opts["mix"].setCurrentIndex(0)
            if c["track"] >= 0 and (key == "track" or (key == "mix" and c["mode"] == "single")):
                self.edit_track.setCurrentIndex(c["track"])
        elif key == "visible":
            visible = set(c["visible"])
            track = self.edit_track.currentIndex()
            if self.in_frame.isChecked():
                visible.add(track)
            elif len(visible) > 1:
                visible.discard(track)
            c["visible"] = sorted(visible)
        elif key == "tab":
            c[key] = getattr(self, key).isChecked()
        elif key in ("first", "last"):
            if self.first.value() > self.last.value():
                other = self.last if key == "first" else self.first
                other.setValue(getattr(self, key).value())
            c["first"], c["last"] = self.first.value(), self.last.value()
        elif key == "motion":
            c[key] = self.motion.value()
        else:
            c[key][self.edit_track.currentIndex()] = (
                self.drive.value() if key == "drives" else self.model.currentData()
            )
        if key in ("tab", "mix"):
            self.show_selectors()
        if key == "mix":
            self.export_summary()
        if key == "tab" and c["tab"]:
            # Let Qt finish laying out the extra rows before scrolling a short panel.
            scroll = self.tabs.widget(0)
            QTimer.singleShot(0, scroll, lambda: scroll.ensureWidgetVisible(self.opts["notation"], 0, 12))
        self.lock = False
        if key in ("track", "mix", "drives", "models"):
            self.show_part()
        if key in ("first", "last", "period", "view", "track", "mix", "visible"):
            self.recut(layout=key == "visible")
        else:
            self.strength.setText(f"{c['motion']}%")
            self.spec.setText(f"{' × '.join(map(str, resolution(c)))}    {c['fps']} fps")
            if not self.timer.isActive():
                self.draw()
        if self.timer.isActive() and before != self.sound_id():
            self.sync_mix()

    def recut(self, layout=False):
        c = self.d.cfg
        if layout and c["mode"] != "single" and c["track"] not in c["visible"]:
            c["track"] = -1
        self.d.direct_shots()
        if layout:
            self.lock = True
            self.update_mode()
            self.lock = False
        if not self.d.start <= self.t < self.d.end:
            self.t = self.d.start
            if self.timer.isActive():
                self.reposition()
        self.refresh()

    def refresh(self):
        self.lock = True
        c = self.d.cfg
        views = KEY_VIEWS if c["track"] >= 0 and self.d.parts[c["track"]].kind == "synth" else VIEWS
        angles = self.opts["view"]
        for i in range(angles.count()):
            angles.setItemText(i, views[angles.itemData(i)])
        self.strength.setText(f"{c['motion']}%")
        self.spec.setText(f"{' × '.join(map(str, resolution(c)))}    {c['fps']} fps")
        self.go.setRange(c["first"], c["last"])
        self.timeline.bind(self.d)
        self.cues.clear()
        for k in sorted(c["cuts"], key=int):
            if c["first"] <= int(k) <= c["last"]:
                track, view = c["cuts"][k]
                if track not in self.d.visible:
                    continue
                mode = self.d.mode_at(self.d.times[int(k) - 1])
                if mode == "stage" and view != "fixed":
                    view = "hero"
                names = KEY_VIEWS if self.d.parts[track].kind == "synth" else VIEWS
                framing = names[view] if mode == "single" else MODES[mode]
                self.cues.addItem(f"第 {k} 节  ·  轨 {track + 1}  ·  {framing}", int(k))
        self.cues.setEnabled(bool(self.cues.count()))
        self.cues.setPlaceholderText(
            f"已添加 {self.cues.count()} 个分镜" if self.cues.count() else "尚未添加"
        )
        if c["mode"] != "single":
            self.note.setText(
                "点击乐器或轨名锁定焦点，双击时间线安排分镜。勾选「同步谱面」后可选择「多轨浮谱」。"
            )
        else:
            self.note.setText(
                "手动分镜优先，点击时间线定位后按 M 添加下一个镜头。"
                if self.cues.count()
                else "自动运镜会跟随乐段切换机位。双击时间线，可以从指定小节开始安排镜头。"
            )
        self.lock = False
        self.draw()

    def reset_range(self):
        self.first.setValue(1)
        self.last.setValue(len(self.d.bars))

    def cut(self, track=-1):
        dialog = CutDialog(self)
        if track in self.d.visible:
            dialog.track.setCurrentIndex(dialog.track.findData(track))
        if dialog.exec():
            start = dialog.start.value()
            self.d.cfg["cuts"][str(start)] = [dialog.track.currentData(), dialog.view.currentData()]
            if dialog.mode is not None:
                mode = dialog.mode.currentData()
                if mode:
                    self.d.cfg["cut_modes"][str(start)] = mode
                else:
                    self.d.cfg["cut_modes"].pop(str(start), None)
            if not self.timer.isActive():
                self.t = self.d.times[start - 1]
            self.recut()

    def remove_cut(self):
        s = self.d.shot_at(self.t)
        if s.custom:
            self.d.cfg["cuts"].pop(str(s.bar), None)
            self.d.cfg["cut_modes"].pop(str(s.bar), None)
            self.recut()
        else:
            self.status.setText("当前位置是自动分镜，请先定位到手动分镜。")

    def draw(self):
        d, t = self.d, self.t
        size = (1152, 648) if d.cfg["shape"] == "wide" else (648, 1152)
        if not self.engine:
            self.engine = Engine(size, "preview")
            self.device.setText(self.engine.gpu.split("/")[0])
        elif self.engine.size != size:
            self.engine.resize(size)
        self.screen.show_frame(self.engine.frame(d, t), size)
        s = d.shot_at(t)
        part = d.parts[s.track]
        index = d.bar_at(t)
        self.timeline.time = t
        self.timeline.update()
        self.stamp.setText(f"{timecode(t - d.start, True)}   /   {timecode(d.duration, True)}")
        self.lock = True
        self.go.setValue(index + 1)
        self.cues.setCurrentIndex(self.cues.findData(s.bar) if s.custom else -1)
        self.lock = False
        scale = ""
        if d.cfg["markers"] == "scale" and part.kind != "drums":
            key = part.fingerings.keys[index]
            scale = "    ·    推测 " + (key[:-1] + " 小调" if key.endswith("m") else key + " 大调")
        mode = d.mode_at(t)
        angle = d.split_director.view_at(s.track, t) if mode == "split" else s.view
        view = VIEWS[angle].split(" / ")[-1 if part.kind == "drums" else 0]
        if part.kind == "synth":
            view = KEY_VIEWS[angle]
        elif angle == "macro" and part.kind != "drums":
            view = "琴弦微距"
        if mode == "stage":
            view = VIEWS["fixed" if angle == "fixed" else "hero"]
        prefix = f"{MODES[mode]}  ·  {len(d.visible)} 轨    /    " if mode != "single" else ""
        text = f"{prefix}{part.data['name'][:23]}    /    {view}    ·    {d.bars[index]['bpm']} BPM{scale}"
        self.shot.setText(text)

    def goto(self, i):
        if not self.lock and self.d and i:
            self.seek(self.d.times[i - 1])

    def jump(self, step):
        self.goto(min(self.d.cfg["last"], max(self.d.cfg["first"], self.d.bar_at(self.t) + step + 1)))

    def seek(self, t):
        self.t = max(self.d.start, min(t, self.d.end - 0.00001))
        if self.timer.isActive():
            self.reposition()
        self.draw()

    def sound_id(self):
        c = self.d.cfg
        solo = self.d.solo_track
        drives = tuple(c["drives"]) if c["mix"] == "band" else None
        return (
            id(self.d.song),
            c["first"],
            c["last"],
            c["mix"],
            solo if c["mix"] == "solo" else -1,
            c["drives"][solo] if c["mix"] == "solo" else drives,
        )

    def reposition(self):
        self.origin = self.t
        self.anchor = time.perf_counter()
        if self.sink:
            self.connect_sound()

    def sync_mix(self):
        """A visual edit must never restart the transport or the audio device."""
        self.mix_delay.stop()
        if self.remix:
            if self.remix.mix_key == self.sound_id() and not self.remix.isInterruptionRequested():
                return
            self.remix.requestInterruption()
        if self.d.cfg["mix"] == "mute":
            self.disconnect_sound()
            self.status.setText("播放中    ·    静音")
        elif self.audio_key == self.sound_id():
            if not self.sink:
                self.connect_sound()
            self.status.setText("播放中    ·    空格暂停")
        else:
            self.mix_delay.start()

    def request_mix(self):
        if not self.timer.isActive() or self.remix:
            return
        key = self.sound_id()
        if self.d.cfg["mix"] == "mute" or key == self.audio_key:
            return
        # Snapshot editable settings. The indexed notes are immutable.
        snapshot = copy.copy(self.d)
        snapshot.cfg = copy.deepcopy(self.d.cfg)
        path = self.wav.with_name("next.wav" if self.wav.name == "monitor.wav" else "monitor.wav")
        self.status.setText("播放中    ·    正在更新音色")
        self.remix = Background(lambda progress: audio(snapshot, path, progress), None)
        self.remix.mix_key = key
        self.remix.path = path
        self.remix.finished.connect(self.mix_ready)
        self.remix.start()

    def mix_ready(self):
        job = self.remix
        self.remix = None
        job.deleteLater()
        if not self.timer.isActive():
            return
        # QThread clears its interruption bit on exit. The user may have changed
        # tracks after the worker returned but before this queued slot ran.
        if job.mix_key != self.sound_id() or job.error == "":
            if not self.mix_delay.isActive():
                self.request_mix()
            return
        if job.error is not None:
            self.status.setText("音色更新失败，继续使用之前的声音")
            self.status.setToolTip(job.error)
            return
        self.wav = job.path
        self.audio_key = job.mix_key
        self.connect_sound()
        self.status.setText("播放中    ·    空格暂停")

    def play(self):
        if self.timer.isActive():
            self.pause()
            return
        if self.t >= self.d.end - 0.001:
            self.t = self.d.start
        if self.d.cfg["mix"] == "mute" or self.audio_key == self.sound_id():
            self.start_preview()
            return
        self.audio_key = None

        def ready(_):
            self.audio_key = self.sound_id()
            self.start_preview()

        self.worker(lambda progress: audio(self.d, self.wav, progress), ready, "准备预览音频")

    def start_preview(self):
        self.engine.warm_preview(self.d)
        self.origin = self.t
        self.status.setText("播放中    ·    空格暂停")
        self.connect_sound()
        self.anchor = time.perf_counter()
        self.play_button.setText("暂停")
        self.timer.start()

    def connect_sound(self):
        self.disconnect_sound()
        if self.d.cfg["mix"] == "mute" or self.audio_key != self.sound_id():
            return
        if not QMediaDevices.defaultAudioOutput().isNull():
            fmt = QAudioFormat()
            fmt.setChannelCount(2)
            fmt.setSampleRate(48000)
            fmt.setSampleFormat(QAudioFormat.Int16)
            self.file = QFile(str(self.wav))
            if self.file.open(QIODevice.ReadOnly):
                header = bytes(self.file.read(4096))
                offset = header.index(b"data") + 8
                self.file.seek(offset + 4 * int((self.t - self.d.start) * 48000))
                self.sink = QAudioSink(fmt, self)
                self.sink.setBufferSize(19200)
                self.audio_origin = self.t
                self.sink.start(self.file)
        if self.sink is None:
            self.status.setText("未找到音频输出设备，预览暂时静音，导出不受影响。")

    def tick(self):
        target = self.origin + time.perf_counter() - self.anchor
        if self.sink:
            audio_t = self.audio_origin + self.sink.processedUSecs() / 1e6
            if self.audio_origin < audio_t < self.d.end - 0.04 and abs(target - audio_t) < 0.22:
                target = audio_t
        self.t = min(self.d.end - 0.00001, max(self.t, target))
        if self.t >= self.d.end - 0.00002:
            self.pause()
        self.draw()

    def pause(self):
        self.mix_delay.stop()
        if self.remix:
            self.remix.requestInterruption()
        if self.timer.isActive():
            self.timer.stop()
            self.status.setText("已暂停")
        self.disconnect_sound()
        self.play_button.setText("播放")

    def disconnect_sound(self):
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
            self.sink = None
        if self.file:
            self.file.close()
            self.file = None

    def destination(self, suffix, kind):
        self.pause()
        name = self.source.stem if self.source else "Midnight Drive"
        fn, _ = QFileDialog.getSaveFileName(
            self, kind, str(self.folder / (name + suffix)), f"{kind} (*{suffix})"
        )
        if not fn:
            return
        path = Path(fn)
        return path if path.suffix.lower() == suffix else Path(fn + suffix)

    def finished_file(self, path):
        if not isinstance(path, Path):
            raise RuntimeError("任务没有返回保存路径，无法确认文件已写入。")
        self.folder = path.parent
        self.latest = path
        self.status.setText(f"已保存    {path}")
        self.status.setToolTip(str(path))
        self.open_out.show()

    def folder_open(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.latest.parent)))

    def save(self):
        path = self.destination(".bbstage", "保存分镜工程")
        if path:
            try:
                save_project(path, self.source, self.d.cfg)
                self.finished_file(path)
            except Exception:
                self.error(traceback.format_exc())

    def still(self):
        path = self.destination(".png", "保存当前画面")
        if not path:
            return

        def write(progress):
            from PIL import Image

            e = Engine(resolution(self.d.cfg), "max")
            try:
                Image.frombytes("RGBA", e.size, e.frame(self.d, self.t)).convert("RGB").save(path)
            finally:
                e.close()
            return path

        self.worker(write, self.finished_file, "正在渲染高分辨率静帧")

    def render(self):
        if self.d.cfg["mode"] == "single" and self.separate.isChecked():
            self.pause()
            where = QFileDialog.getExistingDirectory(self, "选择逐轨视频保存位置", str(self.folder))
            if not where:
                return
            dest = Path(where) / time.strftime("BandBuddy-%Y%m%d-%H%M%S")
            self.render_jobs(track_jobs(self.d, dest))
        else:
            batch = self.d.cfg["mode"] == "split" and self.include_tracks.isChecked()
            path = self.destination(".mp4", "保存合奏视频" if batch else "导出视频")
            if path:
                self.render_jobs(split_jobs(self.d, path) if batch else [(self.d, path)])

    def render_jobs(self, jobs):
        cached = self.wav if self.audio_key == self.sound_id() else None

        def run(progress):
            return export_jobs(jobs, progress, cached)

        def done(path):
            self.finished_file(path)
            if len(jobs) > 1 and jobs[0][0].cfg["mode"] == "split":
                folder = jobs[1][1].parent
                self.status.setText(f"已导出合奏视频和 {len(jobs) - 1} 条单轨视频    {folder.name}")
                self.status.setToolTip(f"{path}\n{folder}")
            elif len(jobs) > 1:
                self.status.setText(f"已导出 {len(jobs)} 条视频    {path.parent}")

        self.worker(run, done, "正在准备渲染…")

    def closeEvent(self, event):
        if self.job:
            self.interrupt()
            event.ignore()
            return
        self.pause()
        if self.remix:
            self.remix.wait()
        if self.engine:
            self.engine.close()
            self.engine = None
        self.temp.cleanup()
        super().closeEvent(event)
