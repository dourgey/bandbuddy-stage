"""Native preview monitor, cut strip and small Qt controls."""

from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QImage, QLinearGradient, QRadialGradient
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
from concert import VIEWS, timecode

SKIN = """
QWidget {color:#e9eaf0; font: 13px "Microsoft YaHei UI"; background:transparent;}
QMainWindow, QDialog, QMessageBox, QToolTip {background:#101115;}
QFrame#sidebar, QFrame#row, QFrame#foot {background:#191b21; border:1px solid #282b32; border-radius:10px;}
QLabel#brand {font:700 19px "Segoe UI"; color:#f2f4f7;}
QLabel#badge {font:700 12px "Segoe UI"; letter-spacing:2px; color:#fac17c;}
QLabel#title {font-size:16px; font-weight:bold; color:#f4f5f8;}
QLabel#sub {color:#999eae; font-size:12px;}
QLabel#tag {color:#f6bb79; font-size:12px; font-weight:bold;}
QLabel#stamp {font:600 13px "Consolas"; color:#ffcf8a;}
QPushButton, QComboBox, QSpinBox {background:#252832; border:1px solid #353943; border-radius:6px; padding:6px 10px; min-height:18px;}
QPushButton:hover, QComboBox:hover, QSpinBox:hover {background:#303440; border-color:#525868;}
QPushButton:pressed {background:#444b56;}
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
    def __init__(self):
        super().__init__()
        self.setMinimumSize(380, 180)
        self.img = QImage()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_frame(self, data, size):
        self.img = QImage(data, *size, QImage.Format_RGBA8888).copy()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#090a0d"))
        if self.img.isNull():
            p.setPen(QColor("#b2b8c3"))
            p.drawText(self.rect(), Qt.AlignCenter, "正在准备舞台…")
        else:
            r = QRectF(self.rect())
            size = self.img.size().scaled(self.size(), Qt.KeepAspectRatio)
            r.setSize(size.toSizeF())
            r.moveCenter(QRectF(self.rect()).center())
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(r, self.img)
        p.end()


class Timeline(QWidget):
    seek = Signal(float)
    edit = Signal()
    tones = ("#ae7d4b", "#5788a8", "#6b77ad", "#9d6494", "#669488", "#937dbe")

    def __init__(self):
        super().__init__()
        self.setFixedHeight(76)
        self.concert = None
        self.time = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点击或拖动定位，双击添加分镜")

    def mousePressEvent(self, e):
        if self.concert:
            pos = max(0, min(1, (e.position().x() - 6) / (self.width() - 12)))
            self.seek.emit(self.concert.start + self.concert.duration * pos)

    def mouseMoveEvent(self, e):
        if e.buttons():
            self.mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)
        self.edit.emit()

    def paintEvent(self, event):
        d = self.concert
        if not d:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width() - 12
        scale = w / d.duration
        p.setFont(QFont("Segoe UI", 9))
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
                text = f"{s.track + 1}    {VIEWS[s.view]}"
                p.setPen(QColor("#fff0de"))
                p.drawText(
                    QRectF(x + 6, 26, width - 10, 36),
                    Qt.AlignVCenter,
                    p.fontMetrics().elidedText(text, Qt.ElideRight, int(width) - 10),
                )
        x = 6 + (self.time - d.start) * scale
        p.setPen(QPen(QColor("#ffdaad"), 1.8))
        p.drawLine(QPointF(x, 18), QPointF(x, 70))
        p.setBrush(QColor("#ffdaad"))
        p.drawEllipse(QPointF(x, 20), 3, 3)
        p.end()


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
        self.track = combo({j: p.data["name"] for j, p in enumerate(d.parts)})
        self.track.setCurrentIndex(s.track)
        self.view = combo({k: v for k, v in VIEWS.items() if k != "auto"})
        self.view.setCurrentIndex(self.view.findData(s.view))
        layout.addLayout(row("乐器轨道", self.track))
        layout.addLayout(row("镜头类型", self.view))
        layout.addWidget(label("镜头持续到下一个手动分镜或片段结尾。", "sub"))
        buttons = QDialogButtonBox()
        ok = buttons.addButton("应用分镜", QDialogButtonBox.AcceptRole)
        ok.setObjectName("cta")
        buttons.addButton("取消", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
