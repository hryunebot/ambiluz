"""Studio capture source panel. Listing targets and applying a draft are separate."""

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from . import capture
from .capture_options import ASPECTS, label


class _Chooser(QComboBox):
    """Refresh only after a user opens the chooser or requests a refresh."""

    def showPopup(self):
        self.parent_panel.reload_targets()
        super().showPopup()


class CapturePanel(QGroupBox):
    applied = Signal()

    def __init__(self, cfg, engine, parent=None):
        super().__init__(label("title"), parent)
        self.cfg, self.engine = cfg, engine
        rows = QVBoxLayout(self)
        self.source = QComboBox()
        self.source.setAccessibleName(label("source"))
        for source in ("monitor", "window", "region"):
            self.source.addItem(label(source), source)
        self.chooser = _Chooser()
        self.chooser.parent_panel = self
        self.chooser.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.chooser.setMinimumContentsLength(14)
        self.reload = QPushButton(label("refresh"))
        row = QHBoxLayout()
        row.addWidget(self.source)
        row.addWidget(self.chooser, 1)
        row.addWidget(self.reload)
        rows.addLayout(row)

        self.coordinates = QWidget()
        grid = QGridLayout(self.coordinates)
        grid.setContentsMargins(0, 0, 0, 0)
        self.coords = []
        for i, name in enumerate(("X", "Y", label("width"), label("height"))):
            spin = QSpinBox()
            spin.setAccessibleName(name)
            spin.setRange(0 if i < 2 else 1, 65535)
            spin.setSuffix(" px")
            r, c = divmod(i, 2)
            grid.addWidget(QLabel(name), r, 2*c)
            grid.addWidget(spin, r, 2*c+1)
            grid.setColumnStretch(2*c+1, 1)
            self.coords.append(spin)
            spin.valueChanged.connect(self._hint)
        rows.addWidget(self.coordinates)

        self.aspect = QComboBox()
        self.aspect.addItem(label("auto"), "auto")
        self.aspect.addItem(label("native"), "native")
        for ratio in ASPECTS:
            self.aspect.addItem(ratio, ratio)
        self.backend = QComboBox()
        self.backend.addItem(label("auto"), "auto")
        self.backend.addItem("DXGI", "dxgi")
        self.backend.addItem("GDI", "gdi")
        row = QHBoxLayout()
        for key, widget in (("aspect", self.aspect), ("backend", self.backend)):
            widget.setAccessibleName(label(key))
            row.addWidget(QLabel(label(key)))
            row.addWidget(widget, 1)
        rows.addLayout(row)
        row = QHBoxLayout()
        self.hint = QLabel()
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setWordWrap(True)
        self.hint.setObjectName("sub")
        row.addWidget(self.hint, 1)
        self.apply_button = QPushButton(label("apply"))
        row.addWidget(self.apply_button)
        rows.addLayout(row)
        self.source.currentIndexChanged.connect(self._changed)
        self.aspect.currentIndexChanged.connect(self._hint)
        self.backend.currentIndexChanged.connect(self._hint)
        self.reload.clicked.connect(self.reload_targets)
        self.chooser.currentIndexChanged.connect(self._hint)
        self.apply_button.clicked.connect(self._apply)
        self.refresh()

    def refresh(self):
        """Reflect an external setup-wizard change without opening the desktop."""
        for box, key in ((self.source, "capture_source"), (self.backend, "capture_backend"),
                         (self.aspect, "capture_aspect")):
            with QSignalBlocker(box):
                box.setCurrentIndex(max(0, box.findData(self.cfg[key])))
        rect = self.cfg["capture_rect"]
        if (not isinstance(rect, (tuple, list)) or len(rect) != 4 or
                not all(type(n) is int for n in rect) or min(rect[2:]) <= 0):
            rect = (0, 0, 640, 360)
        for field, value in zip(self.coords, rect):
            with QSignalBlocker(field):
                field.setValue(value)
        self._changed()

    def _changed(self):
        mode = self.source.currentData()
        self.coordinates.setVisible(mode == "region")
        self.chooser.setAccessibleName(label("window" if mode == "window" else "monitor"))
        with QSignalBlocker(self.chooser):
            self.chooser.clear()
            if mode == "window":
                target = self.engine.capture.window_target
                self.chooser.addItem(label("current" if target else "select"), target)
            else:
                index = int(self.cfg["monitor"])
                name = self.cfg["capture_display"] or ""
                text = capture._short_name(name) if name else (
                    label("primary") if index < 0 else f"{label('monitor')} {index+1}")
                self.chooser.addItem(text, (index, name))
        self._hint()

    def reload_targets(self):
        mode = self.source.currentData()
        selected = self.chooser.currentData()
        items = []
        if mode == "window":
            items.append((label("select"), None))
            items.extend(capture.window_choices())
        else:
            items.append((label("primary"), (-1, "")))
            for index, mon in enumerate(capture.monitors()):
                text = f"{capture._short_name(mon[0])} · {mon[3]}×{mon[4]}"
                items.append((text, (index, mon[0])))
        with QSignalBlocker(self.chooser):
            self.chooser.clear()
            match = -1
            for index, (text, item) in enumerate(items):
                self.chooser.addItem(text, item)
                if mode == "window":
                    same = selected == item
                else:
                    same = (item[1] == selected[1] if selected[1] else item[0] == selected[0])
                if same:
                    match = index
            if match < 0 and mode != "window":
                self.chooser.addItem(label("missing"), selected)
                match = self.chooser.count() - 1
            self.chooser.setCurrentIndex(max(0, match))
        self._hint()

    def _hint(self):
        source = self.source.currentData()
        aspect = self.aspect.currentData()
        text = [label(source + "_hint")] if source in ("window", "region") else []
        if aspect == "auto":
            text.append(label("auto_hint"))
        elif aspect in ASPECTS:
            text.append(label("manual_hint"))
        self.hint.setStyleSheet("")
        self.hint.setText(" ".join(text))

    def _apply(self):
        source = self.source.currentData()
        choice = self.chooser.currentData()
        aspect = self.aspect.currentData()
        changes = dict(capture_source=source, capture_aspect=aspect,
                       capture_backend=self.backend.currentData())
        target = None
        try:
            if source == "window":
                if not choice:
                    raise capture.TargetPaused(label("manual"))
                target = tuple(choice)
                if capture._identity(target[0]) != target:
                    raise capture.TargetPaused(label("gone"))
            else:
                index, name = choice
                displays = capture.monitors()
                mon = capture.pick_display(displays, index, name)
                changes["monitor"] = displays.index(mon) if name or index >= 0 else -1
                changes["capture_display"] = mon[0] if changes["monitor"] >= 0 else ""
                if source == "region":
                    rect = [field.value() for field in self.coords]
                    capture.source_rect(mon, rect)
                    changes["capture_rect"] = rect
        except capture.CaptureError as exc:
            self.hint.setText(str(exc))
            self.hint.setStyleSheet("color: #ffb98d;")
            return
        self.engine.capture.configure_source(changes, target)
        self.engine.restart_capture()
        self._changed()  # discard all window titles from the combo
        self.hint.setText(label("ok") + " · " + label(source))
        self.applied.emit()
