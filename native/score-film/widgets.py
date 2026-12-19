"""Native preview monitor, cut strip and small Qt controls."""

from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QSize
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPen,
    QImage,
    QLinearGradient,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QWidget,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QSlider,
    QComboBox,
    QSizePolicy,
    QSpinBox,
    QFrame,
    QDialog,
    QDialogButtonBox,
    QAbstractButton,
)
from concert import KEY_VIEWS, MODES, VIEWS, timecode
from lighting import PRESETS

SKIN = """
QWidget {color:#e9eaf0; font: 13px "@family@"; background:transparent;}
Timeline {font-size:12px;}
QMainWindow, QDialog, QMessageBox, QToolTip {background:#101115;}
QFrame#sidebar, QFrame#row, QFrame#foot {background:#191b21; border:1px solid #282b32; border-radius:10px;}
QLabel#brand {font-size:19px; font-weight:700; color:#f2f4f7;}
QLabel#badge {font-size:12px; font-weight:700; letter-spacing:2px; color:#fac17c;}
QLabel#title {font-size:16px; font-weight:bold; color:#f4f5f8;}
QLabel#sub {color:#999eae; font-size:12px;}
QLabel#tag {color:#f6bb79; font-size:12px; font-weight:bold;}
QLabel#stamp {font-weight:600; color:#ffcf8a;}
QPushButton, QComboBox, QSpinBox {background:#252832; border:1px solid #353943; border-radius:6px; padding:6px 10px; min-height:18px;}
QPushButton:hover, QComboBox:hover, QSpinBox:hover {background:#303440; border-color:#525868;}
QPushButton:pressed {background:#444b56;}
QPushButton#mode {padding:5px 2px; color:#c5cad5;}
QPushButton#mode:checked {background:#46372a; color:#ffd091; border:1px solid #be925d; font-weight:bold;}
QPushButton#cta {background:#ffbf75; color:#231a14; font-weight:bold; border:1px solid #ffcb8d; padding:7px 17px;}
QPushButton#cta:hover {background:#ffd39e;}
QPushButton#flat {background:#1b1d24; border:1px solid #343742; color:#bfc5d4;}
QPushButton#flat:hover {background:#343845; color:white;}
QPushButton:disabled, QComboBox:disabled, QSpinBox:disabled, QSlider:disabled {color:#767a88; background:#1d1f26; border-color:#2b2d36;}
QComboBox, QSpinBox {padding-left:9px; padding-right:8px;}
QComboBox QAbstractItemView {background:#262934; color:#eef0f6; border:1px solid #454a59; selection-background-color:#63492e; selection-color:#ffdaaa; outline:none;}
QComboBox QAbstractItemView::item {min-height:29px;}
QComboBox::drop-down {border:none; width:24px;}
QComboBox::down-arrow, QSpinBox::up-arrow, QSpinBox::down-arrow {image:none;}
QSpinBox::up-button, QSpinBox::down-button {border:0; background:transparent; width:19px;}
QSlider::groove:horizontal {height:4px; border-radius:2px; background:#383c46;}
QSlider::sub-page:horizontal {background:#edaf68; border-radius:2px;}
QSlider::handle:horizontal {width:12px; margin:-4px 0; border-radius:6px; background:#ffca87;}
QCheckBox {spacing:7px;}
QCheckBox::indicator {width:15px; height:15px; background:#282c35; border:1px solid #555963; border-radius:4px;}
QCheckBox::indicator:checked {background:#ffbf75; border:3px solid #725132; width:11px; height:11px;}
QTabWidget::pane {border:0px; border-top:1px solid #2e313b;}
QTabBar::tab {color:#959ba9; padding:10px 12px; margin-right:5px; border-bottom:2px solid transparent;}
QTabBar::tab:selected {color:#ffd190; border-bottom:2px solid #ffc077;}
QProgressBar {border:none; border-radius:3px; background:#343843; max-height:6px;}
QProgressBar::chunk {background:#f6ba73; border-radius:3px;}
QScrollArea {border:none;}
QScrollBar:vertical {width:6px;background:#191b21;}
QScrollBar::handle:vertical {background:#3d4049; min-height:30px;border-radius:3px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QToolTip {padding:6px; border:1px solid #484d5b; color:white;}
"""


def label(text, name=""):
    w = QLabel(text)
    w.setObjectName(name)
    return w


def button(text, action, style="", tip=""):
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    b.setObjectName(style)
    b.setFocusPolicy(Qt.NoFocus)
    b.setToolTip(tip)
    b.clicked.connect(lambda: action())
    return b


def arrow(p, x, y, sign):
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#a8afbe"), 1.35))
    p.drawLine(QPointF(x - 3.5, y - 1.6 * sign), QPointF(x, y + 1.6 * sign))
    p.drawLine(QPointF(x, y + 1.6 * sign), QPointF(x + 3.5, y - 1.6 * sign))


class Select(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isEnabled():
            p = QPainter(self)
            arrow(p, self.width() - 14, self.height() / 2, 1)
            p.end()


class FinishButton(QAbstractButton):
    """A named, keyboard-accessible lacquer sample."""

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(30, 32)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.colours = [QColor("#202125")] * 3

    def sample(self, name, colours):
        self.colours = list(map(QColor, colours))
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.isChecked() or self.hasFocus() or self.underMouse():
            painter.setPen(QPen(QColor("#ffbf75" if self.isChecked() else "#d6dbe6"), 1.6))
            painter.drawRoundedRect(QRectF(1, 2, 28, 28), 8, 8)
        centre, middle, edge = self.colours
        if centre == edge:
            sheen = QLinearGradient(6, 5, 13, 27)
            sheen.setColorAt(0, centre.lighter(136))
            sheen.setColorAt(0.45, centre)
            sheen.setColorAt(1, centre.darker(146))
        else:
            sheen = QRadialGradient(15, 16, 12)
            sheen.setColorAt(0, centre.lighter(106))
            sheen.setColorAt(0.55, middle)
            sheen.setColorAt(1, edge)
        painter.setPen(QPen(QColor(255, 255, 255, 56), 1))
        painter.setBrush(sheen)
        painter.drawRoundedRect(QRectF(4, 5, 22, 22), 5, 5)
        painter.end()


class Number(QSpinBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        for sign in (-1, 1):
            arrow(p, self.width() - 10, self.height() / 2 + 7 * sign, sign)
        p.end()


def combo(options):
    box = Select()
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(1)
    box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    for val, text in options.items():
        box.addItem(text, val)
    return box


def add_light_swatches(box):
    """Use the same left and right lights as the renderer, including in the collapsed control."""

    def display(rgb):
        peak = max(1.0, *rgb)
        return QColor.fromRgbF(*((value / peak) ** 0.5 for value in rgb))

    size = QSize(34, 14)
    box.setIconSize(size)
    for index in range(box.count()):
        left, right, _ = PRESETS[box.itemData(index)].stage
        gradient = QLinearGradient(5, 0, 27, 0)
        gradient.setColorAt(0, display(left))
        gradient.setColorAt(1, display(right))
        pixmap = QPixmap(size * 3)
        pixmap.setDevicePixelRatio(3)
        pixmap.fill(Qt.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor(255, 255, 255, 65), 1))
            painter.setBrush(gradient)
            painter.drawRoundedRect(QRectF(0.5, 1.5, 31, 11), 4, 4)
        box.setItemIcon(index, QIcon(pixmap))


def spin(first, last, value):
    w = Number()
    w.setRange(first, last)
    w.setValue(value)
    w.setKeyboardTracking(False)
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return w


def slide(limit):
    w = QSlider(Qt.Horizontal)
    w.setRange(0, limit)
    return w


def group(kind, parent=None, margin=0, spacing=8):
    g = kind(parent)
    g.setContentsMargins(*([margin] * 4))
    g.setSpacing(spacing)
    return g


def row(*items, spacing=8):
    h = group(QHBoxLayout, spacing=spacing)
    for x in items:
        if x is None:
            h.addStretch()
        elif isinstance(x, str):
            h.addWidget(label(x, "sub"))
        else:
            h.addWidget(x)
    return h


def panel(name):
    p = QFrame()
    p.setObjectName(name)
    return p


class Monitor(QWidget):
    picked = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(380, 180)
        self.img = QImage()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_frame(self, data, size):
        self.img = QImage(data, *size, QImage.Format_RGBA8888).copy()
        self.update()

    def image_rect(self):
        rect = QRectF(self.rect())
        rect.setSize(self.img.size().scaled(self.size(), Qt.KeepAspectRatio).toSizeF())
        rect.moveCenter(QRectF(self.rect()).center())
        return rect

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.img.isNull():
            rect = self.image_rect()
            if rect.contains(event.position()):
                pos = event.position() - rect.topLeft()
                self.picked.emit(pos.x() / rect.width(), pos.y() / rect.height())

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#090a0d"))
        if self.img.isNull():
            p.setPen(QColor("#b2b8c3"))
            p.drawText(self.rect(), Qt.AlignCenter, "正在准备舞台…")
        else:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(self.image_rect(), self.img)
        p.end()


class Timeline(QWidget):
    seek = Signal(float)
    edit = Signal(int)
    focus_track = Signal(int)
    tones = ("#ae7d4b", "#5788a8", "#6b77ad", "#9d6494", "#669488", "#937dbe")
    row_height = 20
    max_rows = 5

    def __init__(self):
        super().__init__()
        self.setFixedHeight(76)
        self.concert = None
        self.time = 0.0
        self.tracks = ()
        self.top = 0
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点击或拖动定位，双击添加分镜")

    def bind(self, concert):
        tracks = concert.visible if concert.cfg["mode"] != "single" else ()
        if self.concert is not concert or self.tracks != tracks:
            self.top = 0
        self.concert = concert
        self.tracks = tracks
        self.lanes = None
        self.setFixedHeight(max(76, 28 + min(self.max_rows, len(tracks)) * self.row_height))
        tip = "点击或拖动定位，双击添加分镜"
        if tracks:
            tip += "，点击轨名锁定焦点"
            if len(tracks) > self.max_rows:
                tip += "，滚轮查看其他轨道"
        self.setToolTip(tip)
        self.update()

    def wheelEvent(self, event):
        if len(self.tracks) > self.max_rows:
            step = -1 if event.angleDelta().y() > 0 else 1
            self.top = max(0, min(self.top + step, len(self.tracks) - self.max_rows))
            self.lanes = None
            self.update()
        else:
            event.ignore()

    def track_at(self, pos):
        row = int((pos.y() - 23) // self.row_height)
        if 0 <= row < min(self.max_rows, len(self.tracks)):
            return self.tracks[self.top + row]
        return -1

    def origin(self):
        return max(104, min(156, self.width() // 6)) if self.tracks else 6

    def mousePressEvent(self, e):
        if self.tracks and e.position().x() < self.origin():
            track = self.track_at(e.position())
            if track >= 0:
                self.focus_track.emit(track)
        else:
            self.seek_to(e.position().x())

    def seek_to(self, x):
        if self.concert:
            left = self.origin()
            pos = max(0, min(1, (x - left) / (self.width() - left - 6)))
            self.seek.emit(self.concert.start + self.concert.duration * pos)

    def mouseMoveEvent(self, e):
        if e.buttons() and (not self.tracks or e.position().x() >= self.origin()):
            self.seek_to(e.position().x())

    def mouseDoubleClickEvent(self, e):
        if self.tracks and e.position().x() < self.origin():
            return
        self.mousePressEvent(e)
        self.edit.emit(self.track_at(e.position()))

    def draw_lanes(self, left, scale):
        """Cache notes in score time. Only the playhead and current focus change per frame."""
        d = self.concert
        img = QImage(self.size(), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setFont(self.font())
        tracks = self.tracks[self.top : self.top + self.max_rows]
        width = self.width() - 6 - left
        if len(self.tracks) > self.max_rows:
            p.setPen(QColor("#a6aab5"))
            p.drawText(QPointF(5, 14), f"↕  {self.top + 1}–{self.top + len(tracks)} / {len(self.tracks)}")
        for j, track in enumerate(tracks):
            y = 23 + self.row_height * j
            tint = QColor(self.tones[track % len(self.tones)]).lighter(150)
            p.setPen(tint)
            part = d.parts[track]
            name = f"{track + 1:02}  {part.data['name']}"
            p.drawText(QPointF(6, y + 12), p.fontMetrics().elidedText(name, Qt.ElideRight, left - 12))
            p.fillRect(QRectF(left, y, width, 15), QColor("#272a33"))
            tint.setAlpha(185)
            for note in part.sounding(d.start, d.end):
                a = max(d.start, note["start"])
                x = (a - d.start) * scale
                length = min(width - x, max(1.5, (min(note["end"], d.end) - a) * scale - 1))
                line = 5 if note.get("target") in ("Kick", "Snare") else (note.get("string") or 1) - 1
                p.fillRect(QRectF(left + x, y + 1 + min(5, line) * 1.6, length, 5), tint)
        next_label = left
        for i in range(d.cfg["first"] - 1, d.cfg["last"]):
            x = left + (d.times[i] - d.start) * scale
            if x >= next_label and x < self.width() - 33:
                p.setPen(QColor("#a6aab5"))
                p.drawText(QPointF(x, 14), str(i + 1))
                p.fillRect(QRectF(x, 18, 1, self.height() - 25), QColor(200, 210, 226, 48))
                next_label = x + 48
        for shot in d.shots:
            if shot.custom and shot.track in tracks:
                x = left + (shot.start - d.start) * scale
                y = 23 + self.row_height * tracks.index(shot.track)
                p.fillRect(QRectF(x, y, max(2, (shot.end - shot.start) * scale), 2), QColor("#ffcd89"))
        p.end()
        return img

    def paintEvent(self, event):
        d = self.concert
        if not d:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left = self.origin()
        w = self.width() - 6 - left
        scale = w / d.duration
        if self.tracks:
            if self.lanes is None or self.lanes.size() != self.size():
                self.lanes = self.draw_lanes(left, scale)
            p.drawImage(0, 0, self.lanes)
            index = self.tracks.index(d.shot_at(self.time).track) - self.top
            if 0 <= index < self.max_rows:
                p.fillRect(QRectF(0, 23 + self.row_height * index, 2, 15), QColor("#ffcd89"))
        else:
            self.draw_shots(p, d, w, scale)
        x = left + (self.time - d.start) * scale
        p.setPen(QPen(QColor("#ffdaad"), 1.8))
        p.drawLine(QPointF(x, 18), QPointF(x, self.height() - 6))
        p.setBrush(QColor("#ffdaad"))
        p.drawEllipse(QPointF(x, 20), 3, 3)
        p.end()

    def draw_shots(self, p, d, w, scale):
        p.setFont(self.font())
        step = next((x for x in (1, 2, 5, 10, 15, 30, 60, 90, 120, 300, 600) if x * scale > 57), 600)
        for t in range(0, int(d.duration) + 1, step):
            x = 6 + t * scale
            p.setPen(QColor("#9096a6"))
            if x < w - 18:
                p.drawText(QPointF(x, 13), timecode(t))
            p.setPen(QColor("#515666"))
            p.drawLine(QPointF(x, 17), QPointF(x, 22))
        for s in d.shots:
            x = 6 + (s.start - d.start) * scale
            width = max(0.5, (s.end - s.start) * scale - 1)
            tint = QColor(self.tones[s.track % len(self.tones)])
            p.setPen(Qt.NoPen)
            p.setBrush(tint.darker(195 if not s.start <= self.time < s.end else 135))
            p.drawRoundedRect(QRectF(x, 26, width, 36), min(width / 3, 4), 4)
            if s.custom:
                p.fillRect(QRectF(x, 26, width, 3), QColor("#ffcd89"))
            if width > 46:
                names = KEY_VIEWS if d.parts[s.track].kind == "synth" else VIEWS
                text = f"{s.track + 1}    {names[s.view]}"
                p.setPen(QColor("#fff0de"))
                p.drawText(
                    QRectF(x + 6, 26, width - 10, 36),
                    Qt.AlignVCenter,
                    p.fontMetrics().elidedText(text, Qt.ElideRight, int(width) - 10),
                )


class CutDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.setWindowTitle("手动分镜")
        self.setMinimumWidth(330)
        d, t = studio.d, studio.t
        c = d.cfg
        s = d.shot_at(t)
        layout = group(QVBoxLayout, self, 20, 12)
        self.start = spin(c["first"], c["last"], d.bar_at(t) + 1)
        layout.addLayout(row("起始小节", self.start))
        self.project_mode = c["mode"]
        self.mode = None
        if self.project_mode != "single":
            self.mode = combo({"": "沿用工程", "split": MODES["split"], "stage": MODES["stage"]})
            override = c["cut_modes"].get(str(self.start.value()), "")
            self.mode.setCurrentIndex(self.mode.findData(override))
            self.mode.currentIndexChanged.connect(self.refresh_views)
            layout.addLayout(row("画面模式", self.mode))
        self.track = combo({j: f"{j + 1:02}   {d.parts[j].data['name']}" for j in d.visible})
        self.track.setCurrentIndex(self.track.findData(s.track))
        self.keyboard_tracks = {j for j in d.visible if d.parts[j].kind == "synth"}
        self.track.currentIndexChanged.connect(self.refresh_views)
        self.view = combo({})
        layout.addLayout(row("乐器轨道", self.track))
        layout.addLayout(row("镜头类型", self.view))
        self.hint = label("", "sub")
        layout.addWidget(self.hint)
        self.refresh_views()
        self.view.setCurrentIndex(max(0, self.view.findData(s.view)))
        buttons = QDialogButtonBox()
        ok = buttons.addButton("应用分镜", QDialogButtonBox.AcceptRole)
        ok.setObjectName("cta")
        buttons.addButton("取消", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def refresh_views(self):
        mode = (self.mode.currentData() if self.mode else None) or self.project_mode
        previous = self.view.currentData()
        self.view.clear()
        views = KEY_VIEWS if self.track.currentData() in self.keyboard_tracks else VIEWS
        for key, name in views.items():
            if key != "auto" and (mode != "stage" or key in ("hero", "fixed")):
                self.view.addItem(name, key)
        self.view.setCurrentIndex(max(0, self.view.findData(previous)))
        hints = {
            "single": "镜头持续到下一个手动分镜或片段结尾。",
            "split": "仅调整所选分区的镜头，其他乐器仍在原位。",
            "stage": "镜头偏向所选轨，保留完整的乐队画面。",
        }
        self.hint.setText(hints[mode])
