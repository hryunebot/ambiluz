"""Local calibration aids. No camera access, capture, file I/O or automatic start."""

from copy import deepcopy
import math
from time import monotonic

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from . import i18n
from .calibration import ANCHORS


_TEXT = {
    "en": {
        "screen": "Screen", "wall": "Wall glow", "reset": "Reset",
        "empty": "Choose a frame from the recording.",
        "first": "Drag inside the screen. Exclude the bezel and corners.",
        "second": "Pick an evenly lit patch of wall. Avoid corners, shadows and direct LEDs.",
        "edit": "Select 1 or 2. Drag a corner to resize, the middle to move, or draw again.",
        "overlap": "The two areas must not overlap. Try again.",
        "small": "Drag a larger rectangle inside the image.",
        "help": "1 / 2 select an area. Delete clears it. Esc cancels a drag.",
        "start": "Start recording now",
        "steady": "Keep the camera still. Include both the screen and the light on the wall.",
        "stop": "Esc or click to stop",
        "failed": "LED preview is unavailable. Check the connection and power.",
    },
    "ru": {
        "screen": "Экран", "wall": "Свечение стены", "reset": "Сбросить",
        "empty": "Выберите кадр из записи.",
        "first": "Выделите участок внутри экрана. Не захватывайте рамку и углы.",
        "second": "Выделите ровно освещённую стену. Избегайте углов, теней и самих диодов.",
        "edit": "Выберите 1 или 2. Потяните за угол, чтобы изменить размер, или за центр, чтобы переместить.",
        "overlap": "Области не должны пересекаться. Выделите участок заново.",
        "small": "Выделите прямоугольник побольше внутри кадра.",
        "help": "Клавиши 1 и 2 выбирают область. Delete удаляет её. Esc отменяет выделение.",
        "start": "Начните запись",
        "steady": "Держите камеру неподвижно. В кадр должны попасть экран и подсвеченная стена.",
        "stop": "Нажмите Esc или щёлкните мышью для остановки",
        "failed": "Подсветка недоступна. Проверьте подключение и питание.",
    },
    "uk": {
        "screen": "Екран", "wall": "Світіння стіни", "reset": "Скинути",
        "empty": "Виберіть кадр із запису.",
        "first": "Виділіть ділянку всередині екрана без рамки та кутів.",
        "second": "Виберіть рівномірно освітлену ділянку стіни без кутів, тіней і самих діодів.",
        "edit": "Виберіть 1 або 2. Потягніть за кут, щоб змінити розмір, або за центр, щоб перемістити.",
        "overlap": "Ділянки не повинні перетинатися. Виділіть ділянку ще раз.",
        "small": "Виділіть більший прямокутник у межах кадру.",
        "help": "Клавіші 1 і 2 вибирають ділянку. Delete видаляє її. Esc скасовує виділення.",
        "start": "Почніть запис",
        "steady": "Тримайте камеру нерухомо. У кадрі мають бути екран і підсвічена стіна.",
        "stop": "Натисніть Esc або клацніть мишею, щоб зупинити",
        "failed": "Підсвічування недоступне. Перевірте підключення й живлення.",
    },
}


def _text(key):
    return _TEXT.get(i18n.current, _TEXT["en"])[key]


_INK = ("#62e4ef", "#ffbf61")


def _overlap(a, b):
    return (b is not None and min(a[2], b[2]) > max(a[0], b[0])
            and min(a[3], b[3]) > max(a[1], b[1]))


class _Canvas(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.image = QImage()
        self.drag = self.draft = None
        self.setMinimumSize(235, 140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(_text("screen") + " / " + _text("wall"))
        self.setAccessibleDescription(_text("help"))
        self.setCursor(Qt.CrossCursor)

    def sizeHint(self):
        return QSize(600, 320)

    def image_rect(self):
        if self.image.isNull():
            return QRectF()
        scale = min((self.width() - 16) / self.image.width(),
                    (self.height() - 16) / self.image.height())
        w, h = self.image.width() * scale, self.image.height() * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _point(self, point):
        box = self.image_rect()
        return (min(1., max(0., (point.x() - box.x()) / box.width())),
                min(1., max(0., (point.y() - box.y()) / box.height())))

    def _box(self, area):
        x0, y0, x1, y1 = area
        b = self.image_rect()
        return QRectF(b.x() + x0*b.width(), b.y() + y0*b.height(),
                      (x1-x0)*b.width(), (y1-y0)*b.height())

    @staticmethod
    def _corners(box):
        return (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight())

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#090b11"))
        if self.image.isNull():
            p.setPen(QColor("#c1c5d7"))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, _text("empty"))
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(self.image_rect(), self.image)
        p.setRenderHint(QPainter.Antialiasing)
        for i, area in enumerate(self.owner.areas()):
            selected = i == self.owner.active
            if selected and self.draft is not None:
                area = self.draft
            if area is None:
                continue
            box = self._box(area)
            ink = QColor(_INK[i])
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#11121c"), 4))
            p.drawRect(box)
            p.setPen(QPen(ink, 2))
            p.drawRect(box)
            if box.width() >= 36 and box.height() >= 28:
                tag = QRectF(box.x()+6, box.y()+6, 20., 18.)
                p.fillRect(tag, ink)
                p.setPen(QColor("#12141c"))
                p.drawText(tag, Qt.AlignCenter, str(i+1))
            if selected:
                p.setPen(QPen(QColor("#12141c"), 1.5))
                p.setBrush(ink)
                for point in self._corners(box):
                    p.drawEllipse(point, 5., 5.)

    def _hit(self, pos):
        area = self.owner.areas()[self.owner.active]
        if area is not None:
            box = self._box(area)
            corners = self._corners(box)
            distance, index = min(((p-pos).manhattanLength(), i) for i,p in enumerate(corners))
            if distance <= 12:
                cursor = Qt.SizeFDiagCursor if index in (0, 3) else Qt.SizeBDiagCursor
                return "corner", self._point(corners[3-index]), cursor
            if box.contains(pos):
                return "move", self._point(pos), Qt.SizeAllCursor
        return "draw", None, Qt.CrossCursor

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.image.isNull():
            return
        pos = event.position()
        mode, anchor, cursor = self._hit(pos)
        if mode == "draw" and not self.image_rect().contains(pos):
            return
        self.setFocus()
        self.setCursor(cursor)
        self.drag = mode, anchor or self._point(pos)
        self.owner._hint()

    def _candidate(self, pos):
        mode, (a, b) = self.drag
        x, y = self._point(pos)
        if mode == "move":
            x0, y0, x1, y1 = self.owner.areas()[self.owner.active]
            dx = max(-x0, min(1.-x1, x-a))
            dy = max(-y0, min(1.-y1, y-b))
            return (x0+dx, y0+dy, x1+dx, y1+dy)
        return min(a, x), min(b, y), max(a, x), max(b, y)

    def _preview(self, pos):
        area = self._candidate(pos)
        rect = self._box(area)
        problem = None
        if min(rect.width(), rect.height()) < 5:
            problem = "small"
        elif _overlap(area, self.owner.areas()[1-self.owner.active]):
            problem = "overlap"
        self.draft = None if problem else area
        self.owner._hint(problem)
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag:
            self._preview(event.position())
        else:
            self.setCursor(self._hit(event.position())[2])

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.drag:
            self._preview(event.position())
            area = self.draft
            self.cancel()
            if area is not None:
                self.owner._commit(area)

    def cancel(self):
        self.drag = self.draft = None
        self.update()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape and self.drag:
            self.cancel()
            self.owner._hint()
        elif key in (Qt.Key_1, Qt.Key_2):
            self.owner.select(0 if key == Qt.Key_1 else 1)
        elif key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.cancel()
            self.owner._commit(None)
        else:
            super().keyPressEvent(event)


class VideoAreas(QWidget):
    """Edit non-overlapping rectangles in normalized, unletterboxed image coordinates."""

    areasChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._areas = [None, None]
        self.active = 0
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.buttons = []
        for i, key in enumerate(("screen", "wall")):
            button = QPushButton(f"{i+1}  {_text(key)}")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setStyleSheet("QPushButton:checked { color: #0a1020; background: " +
                                 _INK[i] + "; border-color: " + _INK[i] + "; }")
            button.clicked.connect(lambda _on=False, index=i: self.select(index))
            self.buttons.append(button)
            row.addWidget(button)
        row.addStretch(1)
        self.clear_button = QPushButton(_text("reset"))
        self.clear_button.setAutoDefault(False)
        self.clear_button.clicked.connect(self.reset)
        row.addWidget(self.clear_button)
        rows.addLayout(row)
        self.canvas = _Canvas(self)
        rows.addWidget(self.canvas, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #bfc4d9;")
        self.hint.setToolTip(_text("help"))
        self.hint.setMinimumHeight(self.hint.fontMetrics().lineSpacing()*2 + 3)
        rows.addWidget(self.hint)
        self.select(0)

    def set_frame(self, frame):
        """Own the pixels. Scrubbing a clip of unchanged dimensions keeps its geometry."""
        if frame is None:
            image = QImage()
        else:
            if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
                    or frame.ndim != 3 or frame.shape[2] != 3 or min(frame.shape[:2]) < 1):
                raise ValueError("Expected a non-empty RGB uint8 array of shape (H, W, 3)")
            pixels = np.ascontiguousarray(frame)
            h, w = pixels.shape[:2]
            image = QImage(pixels.data, w, h, pixels.strides[0], QImage.Format_RGB888).copy()
        resized = self.canvas.image.size() != image.size()
        self.canvas.image = image
        if resized or image.isNull():
            self.reset()
        else:
            self.canvas.update()

    def areas(self):
        return tuple(self._areas)

    def reset(self):
        changed = any(self._areas)
        self._areas = [None, None]
        self.select(0)
        if changed:
            self.areasChanged.emit()

    def select(self, index):
        self.canvas.cancel()
        self.active = index
        for i, button in enumerate(self.buttons):
            button.setChecked(i == index)
            button.setEnabled(not self.canvas.image.isNull())
        self.clear_button.setEnabled(any(self._areas))
        self._hint()

    def _hint(self, problem=None):
        if self.canvas.image.isNull():
            self.hint.setText("")
            return
        key = "edit" if all(self._areas) else ("first", "second")[self.active]
        self.hint.setText(_text(problem or key))
        self.hint.setStyleSheet("color: #ffb481;" if problem else "color: #bfc4d9;")

    def _commit(self, area):
        previous = self._areas[self.active]
        self._areas[self.active] = area
        advance = area is not None and self._areas[1-self.active] is None
        self.select(1-self.active if advance else self.active)
        if previous != area:
            self.areasChanged.emit()


class PatternWindow(QDialog):
    """Run a synchronized sequence only on explicit exec(). Never open a camera."""

    COUNTDOWN = 3

    def __init__(self, engine, profile, parent=None):
        from .video_fit import STEPS, PERIOD

        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setWindowTitle(_text("start"))
        self.engine = engine
        self.profile = deepcopy(profile)
        self.colors = tuple((0, 0, 0) if key == "black" else ANCHORS[key] for key in STEPS)
        self.period = PERIOD
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)
        self._running = self._success = False
        self._index = -1
        self._remaining = self.COUNTDOWN
        self.error = ""

    def exec(self):
        if self._running:
            raise RuntimeError("Pattern already running")
        parent = self.parentWidget()
        screen = parent.window().screen() if parent is not None else self.screen()
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.setWindowState(Qt.WindowFullScreen)
        self.setCursor(Qt.BlankCursor)
        self._running = True
        self._success = False
        self._remaining = self.COUNTDOWN
        self._index = -1
        self.error = ""
        try:
            self._deadline = monotonic() + self.COUNTDOWN
            self.timer.start(1000)
            return super().exec()
        finally:
            self._cleanup()

    def _cleanup(self):
        if self._running:
            self._running = False
            self.timer.stop()
            self.unsetCursor()
            self.engine.end_color_preview()

    def hideEvent(self, event):
        self._cleanup()
        super().hideEvent(event)

    def done(self, result):
        self._cleanup()
        super().done(result if self._success else QDialog.Rejected)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
        else:
            event.accept()

    def mousePressEvent(self, event):
        self.reject()

    def _tick(self):
        if not self._running:
            return
        left = self._deadline - monotonic()
        if left > 0:
            if self._index < 0:
                self._remaining = math.ceil(left)
                self.update()
                left -= self._remaining - 1
            self.timer.start(max(1, math.ceil(left*1000)))
            return
        index = self._index + 1
        if index == len(self.colors):
            self._success = True
            self.accept()
            return
        try:
            available = self.engine.preview_color(self.colors[index], self.profile)
        except Exception:
            available = False
        if not available:
            self.error = _text("failed")
            self.reject()
            return
        self._index = index
        self.repaint()
        # A late event must neither skip a patch nor shorten the next exposure.
        self._deadline = monotonic() + self.period
        self.timer.start(math.ceil(1000*self.period))

    def paintEvent(self, _event):
        p = QPainter(self)
        if self._index >= 0:
            p.fillRect(self.rect(), QColor(*self.colors[self._index]))
            return
        p.fillRect(self.rect(), QColor("#10131b"))
        w, h = self.width(), self.height()
        scale = min(w/960, h/640)
        for label, top, height, size, ink in (
            (_text("start"), .15, .12, 34, "#f2f5fa"),
            (str(self._remaining), .29, .31, 124, "#62e4ef"),
            (_text("steady"), .62, .16, 21, "#d5ddea"),
            (_text("stop"), .82, .12, 17, "#adb9c9"),
        ):
            font = self.font()
            font.setPixelSize(max(11, round(size*scale)))
            font.setBold(size >= 34)
            p.setFont(font)
            p.setPen(QColor(ink))
            p.drawText(QRectF(.06*w, top*h, .88*w, height*h),
                       Qt.AlignCenter | Qt.TextWordWrap, label)
