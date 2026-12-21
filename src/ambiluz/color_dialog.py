"""Manual calibration on solid reference colors. Only Apply changes the profile."""

from copy import deepcopy

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QSlider, QSpinBox, QVBoxLayout,
)

from . import calibration
from .color_labels import text
from .video_labels import tr


class ColorDialog(QDialog):
    def __init__(self, cfg, engine, parent=None):
        super().__init__(parent)
        self.cfg, self.engine = cfg, engine
        self._shown = self._previewing = False
        self.original = calibration.current_profile(cfg)
        self.draft = deepcopy(self.original)
        self.references = {**calibration.ANCHORS, "black": (0, 0, 0)}
        self.setWindowTitle(text("title"))
        self.setModal(True)
        self.resize(890, 470)
        self.setStyleSheet("""
            QDialog { background: #0f1016; }
            QLabel#hint { color: #b3b7ca; }
            QLabel#position { color: #c6baff; font-weight: 600; }
            QLabel#notice { color: #ffcd83; }
            QFrame#controls { background: #171821; border: 1px solid #303342; border-radius: 12px; }
            QPushButton#apply { background: #7051df; color: white; font-weight: 600; }
            QPushButton#apply:hover { background: #8164ea; }
            QPushButton#apply:disabled, QPushButton:disabled { background: #1c1d26; color: #878ba0; }
            QSlider:disabled, QSpinBox:disabled { color: #9297ac; }
            QSlider::groove:horizontal:disabled { background: #2c2d36; }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        guide = QLabel(text("instructions"))
        guide.setWordWrap(True)
        guide.setObjectName("hint")
        root.addWidget(guide)

        nav = QHBoxLayout()
        self.prev_button = self._button("prev", lambda: self._move(-1))
        self.next_button = self._button("next", lambda: self._move(1))
        self.steps = QComboBox()
        self.steps.setAccessibleName(text("title"))
        self.steps.setMaxVisibleItems(len(self.references))
        for key, rgb in self.references.items():
            swatch = QPixmap(16, 16)
            swatch.fill(QColor(*rgb))
            self.steps.addItem(QIcon(swatch), text(key), key)
        self.position = QLabel()
        self.position.setObjectName("position")
        nav.addWidget(self.prev_button)
        nav.addWidget(self.steps, 1)
        nav.addWidget(self.position)
        nav.addWidget(self.next_button)
        self.video_button = QPushButton(tr("entry"))
        self.video_button.setAutoDefault(False)
        self.video_button.clicked.connect(self._video)
        nav.addWidget(self.video_button)
        root.addLayout(nav)

        columns = QHBoxLayout()
        columns.setSpacing(18)
        reference = QVBoxLayout()
        self.patch = QFrame()
        self.patch.setObjectName("reference")
        self.patch.setMinimumSize(240, 175)
        self.patch.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        reference.addWidget(self.patch, 1)
        self.codes = QLabel()
        self.codes.setAlignment(Qt.AlignCenter)
        self.codes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        reference.addWidget(self.codes)
        columns.addLayout(reference, 5)

        controls = QFrame()
        controls.setObjectName("controls")
        grid = QGridLayout(controls)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        self.brightness = QLabel()
        self.brightness.setObjectName("hint")
        grid.addWidget(self.brightness, 0, 0, 1, 3)
        self.sliders, self.spins = [], []
        for i, (name, tint) in enumerate([("red_ch", "#ed777d"), ("green_ch", "#61cf95"),
                                         ("blue_ch", "#77a8fb")]):
            channel = QLabel(text(name))
            channel.setStyleSheet(f"color: {tint}; font-weight: 600;")
            slider = QSlider(Qt.Horizontal)
            slider.setMinimumWidth(105)
            slider.setStyleSheet(f"QSlider::sub-page:horizontal:enabled {{background: {tint};}}")
            spin = QSpinBox()
            spin.setSuffix(" %")
            spin.setAlignment(Qt.AlignRight)
            spin.setKeyboardTracking(False)
            channel.setBuddy(spin)
            for col, field in enumerate((slider, spin), 1):
                field.setRange(-100, 100)
                field.setAccessibleName(text(name))
                field.valueChanged.connect(lambda value, idx=i: self._edit(idx, value))
                grid.addWidget(field, i + 1, col)
            grid.addWidget(channel, i + 1, 0)
            self.sliders.append(slider)
            self.spins.append(spin)
        self.compare = QCheckBox(text("original"))
        self.compare.toggled.connect(self._render)
        grid.addWidget(self.compare, 4, 0, 1, 3)
        columns.addWidget(controls, 6)
        root.addLayout(columns, 1)

        self.notice = QLabel()
        self.notice.setObjectName("notice")
        self.notice.setWordWrap(True)
        self.notice.hide()
        root.addWidget(self.notice)
        actions = QHBoxLayout()
        self.reset_step = self._button("reset_step", self._reset_step)
        self.reset_all = self._button("reset_all", self._reset_all)
        self.cancel_button = self._button("cancel", self.reject)
        self.apply_button = self._button("apply", self.accept)
        self.apply_button.setObjectName("apply")
        actions.addWidget(self.reset_step)
        actions.addWidget(self.reset_all)
        actions.addStretch(1)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.apply_button)
        root.addLayout(actions)
        self.steps.currentIndexChanged.connect(self._render)

    @staticmethod
    def _button(key, callback):
        button = QPushButton(text(key))
        # Enter in a channel editor should only commit its number.
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        return button

    def _move(self, delta):
        index = self.steps.currentIndex() + delta
        if 0 <= index < self.steps.count():
            self.steps.setCurrentIndex(index)

    def _set_channel(self, index, value):
        for field in (self.sliders[index], self.spins[index]):
            with QSignalBlocker(field):
                field.setValue(value)

    def _render(self):
        key = self.steps.currentData()
        index = self.steps.currentIndex()
        self.prev_button.setEnabled(index > 0)
        self.next_button.setEnabled(index + 1 < self.steps.count())
        self.position.setText(f"{index + 1:02d} / {self.steps.count()}")
        rgb = self.references[key]
        code = QColor(*rgb).name().upper()
        self.patch.setStyleSheet(
            f"QFrame#reference {{background: {code}; border: 1px solid #454657; border-radius: 12px;}}"
        )
        self.patch.setAccessibleName(text(key))
        self.codes.setText(f"RGB {rgb[0]}, {rgb[1]}, {rgb[2]}  ·  {code}")
        self.brightness.setText(f"{text('brightness')}  {self.cfg['brightness']} %")
        comparing = self.compare.isChecked()
        editable = not comparing and key != "black"
        values = (self.original if comparing else self.draft).get(key, (0, 0, 0))
        for i, value in enumerate(values):
            self._set_channel(i, value)
            self.sliders[i].setEnabled(editable)
            self.spins[i].setEnabled(editable)
        self.reset_step.setEnabled(editable)
        self.reset_all.setEnabled(not comparing)
        self.apply_button.setEnabled(not comparing)
        self.video_button.setEnabled(not comparing)
        self._preview()

    def _video(self):
        from .video_dialog import launch_video
        self._stop()
        result = launch_video(self.cfg, self.engine, self, self.draft)
        if result is not None:
            self.original = deepcopy(result)
            self.done(QDialog.Accepted)
        elif self._shown:
            self._render()

    def _edit(self, channel, value):
        key = self.steps.currentData()
        if not self._shown or self.compare.isChecked() or key == "black":
            return
        self.draft[key][channel] = value
        self._set_channel(channel, value)
        self._preview()

    def _reset_step(self):
        key = self.steps.currentData()
        if key != "black" and not self.compare.isChecked():
            self.draft[key] = [0, 0, 0]
            self._render()

    def _reset_all(self):
        self.draft = {key: [0, 0, 0] for key in calibration.ANCHORS}
        self._render()

    def _preview(self):
        if not self._shown:
            return
        key = self.steps.currentData()
        profile = self.original if self.compare.isChecked() else self.draft
        self._previewing = True
        available = self.engine.preview_color(self.references[key], deepcopy(profile))
        self.notice.setText(text("no_device") if available is False else "")
        self.notice.setVisible(available is False)

    def _stop(self):
        if self._previewing:
            self._previewing = False
            self.engine.end_color_preview()

    def showEvent(self, event):
        super().showEvent(event)
        if not event.spontaneous():
            self.original = calibration.current_profile(self.cfg)
            self.draft = deepcopy(self.original)
            with QSignalBlocker(self.compare):
                self.compare.setChecked(False)
        self._shown = True
        self._render()

    def hideEvent(self, event):
        self._shown = False
        self._stop()
        if not event.spontaneous():
            self.draft = deepcopy(self.original)
        super().hideEvent(event)

    def done(self, result):
        self._shown = False
        self._stop()
        super().done(result)

    def accept(self):
        if self.compare.isChecked() or not self._shown:
            return
        try:
            saved = calibration.save_profile(self.cfg, deepcopy(self.draft))
        except (OSError, ValueError):
            saved = False
        if saved is False:
            self._stop()
            self.draft = deepcopy(self.original)
            self._shown = False
            self._render()
            self._shown = True
            self.notice.setText(text("save_error"))
            self.notice.show()
            return
        self.original = deepcopy(self.draft)
        super().accept()
