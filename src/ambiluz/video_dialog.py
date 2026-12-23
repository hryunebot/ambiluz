"""One local session for capture guidance, manual edits and a second measurement."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import threading

from PySide6.QtCore import QPointF, QRectF, QThread, Signal, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
                                QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget)
from . import calibration
from .video_labels import tr
from .video_reader import read_clip
from .video_fit import fit_video
from .video_report import VideoReport
from .video_widgets import PatternWindow, VideoAreas


def _compare(first, second, measured, base):
    """Compare common valid colors. Never silently apply a second correction."""
    previous, report = deepcopy(first), deepcopy(second)
    usable = [{r["key"] for r in s["rows"] if r.get("usable", True)}
              for s in (previous, report)]
    common = usable[0] & usable[1]
    if len(common) < 5:
        raise ValueError("quality")
    for s in (previous, report):
        s["error"] = sum(r["error"] for r in s["rows"] if r["key"] in common) / len(common)
    report["draft"] = deepcopy(measured)
    for row in report["rows"]:
        key = row["key"]
        row["adjusted"] = measured[key] != base[key]
        # A bad second patch cannot erase a previously reviewed manual edit.
        # Keep the explicit selection, but display no score for a bad reading.
        row["selected_before_check"] = row["adjusted"]
    return previous, report


class _Reader(QThread):
    seconds = Signal(float)

    def __init__(self, owner, path, areas, profile):
        super().__init__(owner)
        self.path, self.areas, self.profile = path, areas, deepcopy(profile)
        self.cancel = threading.Event()
        self.error = self.result = self.identity = self.digest = None

    def run(self):
        try:
            if self.areas is None:
                self.result = read_clip(self.path, cancel=self.cancel)
            else:
                t, screen, wall = read_clip(self.path, *self.areas, cancel=self.cancel,
                                            progress=self.seconds.emit)
                if not self.cancel.is_set():
                    self.digest = sha256(t.tobytes()+screen.tobytes()+wall.tobytes()).digest()
                    self.result = fit_video(t, screen, wall, self.profile)
            info = Path(self.path).stat()
            self.identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        except ValueError as exc:
            self.error = str(exc)
        except Exception:
            self.error = "video_decode"


def _label(key, style=""):
    out = QLabel(tr(key) if key else "")
    out.setTextFormat(Qt.PlainText)
    out.setWordWrap(True)
    if style:
        out.setStyleSheet(style)
    return out


class _GuideArt(QWidget):
    """Small vector sketches of the phone framing and the saved clip."""

    def __init__(self, phone):
        super().__init__()
        self.phone = phone
        self.setMinimumHeight(52)
        self.setMaximumHeight(110)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        scale = min(self.width() / 240, self.height() / 108)
        p.translate((self.width() - 240 * scale) / 2, (self.height() - 108 * scale) / 2)
        p.scale(scale, scale)

        def box(x, y, w, h, color, radius=4):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

        def scene(x, y, w, h):
            # The two colors match the handles in VideoAreas.
            box(x, y, w, h, "#74523b")
            box(x + w*.10, y + h*.12, w*.80, h*.76, "#ffbf61")
            box(x + w*.16, y + h*.15, w*.68, h*.70, "#10131e")
            box(x + w*.19, y + h*.21, w*.62, h*.58, "#62e4ef", 2)

        if self.phone:
            scene(63, 5, 165, 90)
            box(11, 42, 102, 61, "#c8bcff", 10)
            box(14, 45, 96, 55, "#10131e", 8)
            scene(19, 49, 77, 47)
            box(98, 68, 9, 9, "#ff7185", 5)
        else:
            box(64, 7, 132, 83, "#44386f", 9)
            box(45, 19, 140, 83, "#b4a2ff", 9)
            box(49, 23, 132, 75, "#292348", 6)
            for x in range(57, 175, 15):
                for y in (28, 88):
                    box(x, y, 10, 5, "#b4a2ff", 1)
            box(90, 37, 47, 47, "#7760d8", 24)
            p.setBrush(QColor("#ffffff"))
            p.drawPolygon(QPolygonF([QPointF(108, 49), QPointF(126, 60), QPointF(108, 72)]))
        p.end()


class VideoDialog(QDialog):
    def __init__(self, engine, profile, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("title"))
        usable = (parent or self).screen().availableGeometry()
        self.resize(min(1000, max(880, usable.width() - 32)),
                    min(550, max(466, usable.height() - 56)))
        self.setModal(True)
        self.setStyleSheet("""
            QDialog { background: #101119; }
            QPushButton#primary { background: #694bd0; color: white; font-weight: 600; }
            QPushButton#primary:disabled { background: #262735; color: #858698; }
            QPushButton#primary:hover { background: #7a5ae3; }
            QPushButton#openClip { background: #393061; border-color: #9280e4; color: white; font-weight: 600; }
            QPushButton#openClip:hover { background: #504084; }
            QPushButton#openClip:disabled { background: #262735; color: #858698; }
            QFrame#guide { background: #191b27; border: 1px solid #313447; border-radius: 14px; }
        """)
        self.engine = engine
        self.base = calibration.normalize(profile)
        self.measured = deepcopy(self.base)
        self.selected = self.first = self.worker = self.path = None
        self.has_preview = self.closing = False
        self.identity = self.digest = self.preview_identity = None
        self.verified = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 7, 16, 8)
        layout.setSpacing(4)
        route = QHBoxLayout()
        self.steps = []
        for i, key in enumerate(("step_record", "step_mark", "step_compare"), 1):
            if self.steps:
                line = QFrame()
                line.setFixedHeight(2)
                line.setStyleSheet("background: #393947;")
                route.addWidget(line, 1)
            step = _label(None)
            step.setWordWrap(False)
            step.setText(f"{i}   {tr(key)}")
            self.steps.append(step)
            route.addWidget(step)
        layout.addLayout(route)
        self.head = _label(None, "font-size: 15px; font-weight: 600; color: #e4e0ff;")
        self.head.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.head)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.guide = QWidget()
        choices = QHBoxLayout(self.guide)
        choices.setContentsMargins(0, 2, 0, 2)
        choices.setSpacing(12)

        def card(phone):
            frame = QFrame()
            frame.setObjectName("guide")
            choices.addWidget(frame, 1)
            column = QVBoxLayout(frame)
            column.setContentsMargins(18, 12, 18, 14)
            column.setSpacing(6)
            title = _label(None, "font-size: 17px; font-weight: 600; color: #f5f3ff;")
            title.setAlignment(Qt.AlignCenter)
            column.addWidget(title)
            column.addWidget(_GuideArt(phone), 2)
            detail = _label(None, "font-size: 14px; color: #d7d9e5;")
            detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            column.addWidget(detail, 3)
            note = _label("record_hint" if phone else "file_hint", "font-size: 12px; color: #b9b0e8;")
            note.setAlignment(Qt.AlignCenter)
            column.addWidget(note)
            button = self._button("show" if phone else "open",
                                  self._show_series if phone else self._choose, True, column)
            if not phone:
                button.setObjectName("openClip")
            return title, detail, button

        self.record_title, self.instructions, self.show_series = card(True)
        self.file_title, self.file_instructions, self.load = card(False)
        self.areas = VideoAreas()
        self.panel = VideoReport()
        # Leave room for the progress indicator and actions on 720p at 125%.
        self.panel.editor.layout().setSpacing(4)
        for widget in (self.guide, self.areas, self.panel):
            self.pages.addWidget(widget)
        self.notice = _label(None, "font-size: 12px; color: #ffcf8a;")
        layout.addWidget(self.notice)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        layout.addLayout(self.actions)
        self.back = self._button("back", self._back)
        self.privacy = _label("local", "font-size: 12px; color: #aeb5cc;")
        self.actions.addWidget(self.privacy, 9)
        self.swatch = QFrame()
        self.swatch.setFixedSize(54, 28)
        self.actions.addWidget(self.swatch)
        self.live = QCheckBox(tr("live"))
        self.actions.addWidget(self.live)
        self.hold = self._button("hold", None)
        self.hold.pressed.connect(lambda: self._preview(True))
        self.hold.released.connect(lambda: self._preview(False))
        self.actions.addStretch(1)
        self.cancel = self._button("cancel", self.reject)
        self.replace = self._button("replace", self._choose)
        self.analyze = self._button("analyze", self._analyze, True)
        self.verify = self._button("verify", self._verify)
        self.apply = self._button("save", self._apply, True)
        self.areas.areasChanged.connect(self._enable)
        self.panel.selectionChanged.connect(self._changed)
        self.live.toggled.connect(self._changed)
        self._page(self.guide)

    def _button(self, name, callback, primary=False, row=None):
        button = QPushButton(tr(name))
        button.setAutoDefault(False)
        if primary:
            button.setObjectName("primary")
        if callback is not None:
            button.clicked.connect(callback)
        (self.actions if row is None else row).addWidget(button)
        return button

    def _page(self, widget):
        self.live.setChecked(False)
        self._stop()
        self.notice.clear()
        self.pages.setCurrentWidget(widget)
        guide = widget is self.guide
        areas = widget is self.areas
        result = widget is self.panel
        second = self.first is not None
        # Hide the previous page's actions before showing the new ones.
        # Qt otherwise grows the minimum width to fit both button rows.
        for w in (self.privacy, self.back, self.replace, self.analyze,
                  self.swatch, self.live, self.hold, self.apply, self.verify):
            w.hide()
        current = self.pages.currentIndex()
        for i, step in enumerate(self.steps):
            background, color = (("#443675", "#faf7ff") if i == current else
                                 ("#1d383a", "#8fe7cc") if i < current else ("#1b1d28", "#adb2c8"))
            step.setStyleSheet(f"background: {background}; color: {color}; font-size: 13px;"
                               "font-weight: 600; border-radius: 10px; padding: 4px 14px;")
        self.privacy.setVisible(guide)
        self.back.setVisible(areas or (guide and second))
        self.replace.setVisible(areas)
        self.load.setText(tr("open2" if second else "open"))
        self.analyze.setVisible(areas)
        for w in (self.swatch, self.live, self.hold, self.apply, self.verify):
            w.setVisible(result)
        if guide:
            self.record_title.setText(tr("record_again" if second else "record"))
            self.file_title.setText(tr("existing_again" if second else "existing"))
            self.instructions.setText(tr("second" if second else "prep"))
            self.file_instructions.setText(tr("second_file" if second else "file_help"))
            self.head.setText(tr("again" if second else "start"))
        if areas:
            self.head.setText(tr("areas2" if second else "areas"))
        if result:
            self.head.setText(tr("result" if self.verified else "draft"))
            self.verify.setText(tr("verify_again" if self.verified else "verify"))
            self.notice.setText(self.summary)
            self._changed()
        self._enable()

    def _enable(self):
        busy = self.worker is not None
        self.pages.setEnabled(not busy)
        self.cancel.setText(tr("stop" if busy else "cancel"))
        for w in (self.load, self.show_series, self.back, self.replace):
            w.setEnabled(not busy)
        self.analyze.setEnabled(not busy and self.path is not None and all(self.areas.areas()))

    def _back(self):
        if self.pages.currentWidget() is self.areas:
            self._page(self.guide)
        elif self.first is not None:
            self._page(self.panel)

    def _show_series(self):
        dlg = PatternWindow(self.engine, deepcopy(self.measured), self)
        try:
            ok = dlg.exec() == QDialog.Accepted
            self.notice.setText(tr("ready") if ok else dlg.error or tr("aborted"))
        finally:
            dlg.deleteLater()

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("open2" if self.first is not None else "open"), "", "MP4 / MOV (*.mp4 *.mov)")
        if path:
            self._read(path)

    def _analyze(self):
        if self.path and all(self.areas.areas()):
            self._read(self.path, self.areas.areas())

    def _read(self, path, areas=None):
        if self.worker is not None:
            return
        self.notice.setText(tr("busy"))
        self.worker = _Reader(self, path, areas, self.measured)
        self._enable()
        self.worker.seconds.connect(self._progress)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _progress(self, seconds):
        if self.sender() is self.worker and self.worker is not None:
            self.notice.setText(f"{tr('busy')}   {seconds:.1f} s")

    def _finished(self):
        task, self.worker = self.worker, None
        task.deleteLater()
        self._enable()
        if self.closing:
            self.reject()
            return
        if task.cancel.is_set():
            self.notice.clear()
            return
        if task.error:
            self.notice.setText(tr(task.error))
            return
        if self.first is not None and (task.identity == self.identity or task.digest == self.digest):
            self.notice.setText(tr("duplicate"))
            return
        if task.areas is None:
            self.path, self.preview_identity = task.path, task.identity
            self.areas.reset()
            self.areas.set_frame(task.result)
            self._page(self.areas)
            return
        if task.identity != self.preview_identity:
            self.notice.setText(tr("video_file"))
            return
        report = task.result
        previous = None
        if self.first is None:
            self.first = deepcopy(report)
            self.identity, self.digest = task.identity, task.digest
        else:
            try:
                previous, report = _compare(self.first, report, self.measured, self.base)
            except ValueError as exc:
                self.notice.setText(tr(str(exc)))
                return
            self.verified = True
        notes = [f"{tr('start_s')}  {report['start']:.2f}"]
        notes.extend(tr(w) for w in report["warnings"])
        self.summary = "   ·   ".join(notes)
        self.panel.set_report(report, self.base, previous)
        self.path = self.preview_identity = None
        self.areas.set_frame(None)
        self._page(self.panel)

    def _changed(self, *args):
        if self.pages.currentWidget() is not self.panel:
            return
        key = self.panel.selected_key()
        if key:
            rgb = calibration.ANCHORS[key]
            self.swatch.setStyleSheet("background: rgb(%d,%d,%d); border-radius: 6px;" % rgb)
            self.swatch.setToolTip("RGB %d, %d, %d" % rgb)
        self.hold.setEnabled(self.live.isChecked())
        self._preview(self.hold.isDown())

    def _stop(self):
        if self.has_preview:
            self.has_preview = False
            self.engine.end_color_preview()

    def _preview(self, original):
        key = self.panel.selected_key()
        if not (key and self.live.isChecked() and self.pages.currentWidget() is self.panel):
            self._stop()
            return
        profile = self.base if original else self.panel.selected_profile()
        self.has_preview = True
        if self.engine.preview_color(calibration.ANCHORS[key], deepcopy(profile)) is False:
            self.live.setChecked(False)
            self.notice.setText(tr("aborted"))

    def _verify(self):
        self.measured = self.panel.selected_profile()
        self._page(self.guide)

    def _apply(self):
        if self.pages.currentWidget() is self.panel and self.worker is None:
            self.selected = self.panel.selected_profile()
            self.accept()

    def done(self, result):
        if self.worker is not None:
            self.worker.cancel.set()
            return
        self._stop()
        super().done(result)

    def closeEvent(self, event):
        if self.worker is not None:
            self.closing = True
            self.worker.cancel.set()
            event.ignore()
            return
        super().closeEvent(event)

def launch_video(cfg, engine, parent, profile):
    """Commit only on explicit Apply. Keep an importable snapshot before saving."""
    from .profiles import write_calibration
    from .color_labels import text
    from datetime import datetime
    from PySide6.QtWidgets import QMessageBox
    output, device = cfg["output_type"], getattr(engine, "dev", None)
    dialog = VideoDialog(engine, profile, parent)
    try:
        if dialog.exec() != QDialog.Accepted or dialog.selected is None:
            return None
        if cfg["output_type"] != output or getattr(engine, "dev", None) is not device:
            QMessageBox.warning(parent, tr("title"), tr("aborted"))
            return None
        if engine.demo is not True:
            filename = "before-video-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json"
            try:
                write_calibration(Path(cfg.path).parent / filename, cfg, engine)
            except (OSError, ValueError):
                QMessageBox.warning(parent, tr("title"), tr("backup"))
                return None
        try:
            calibration.save_profile(cfg, dialog.selected)
        except (OSError, ValueError):
            QMessageBox.warning(parent, tr("title"), text("save_error"))
            return None
        return dialog.selected
    finally:
        dialog.deleteLater()
