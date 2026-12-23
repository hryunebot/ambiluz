"""Workspace for Ambiluz Prism. Opening it never changes the lighting mode."""

from pathlib import Path
from PySide6.QtCore import QSignalBlocker, Qt, Signal, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QTabWidget, QVBoxLayout, QWidget, QSizePolicy,
)

from . import i18n
from .capture_panel import CapturePanel
from .profiles_panel import ProfilesPanel
from .wizard import Wizard


_STRINGS = {
    "wizard": ("Setup wizard", "Мастер настройки", "Майстер налаштування"),
    "pause": ("Pause", "Пауза", "Пауза"),
    "resume": ("Resume", "Продолжить", "Продовжити"),
    "paused": ("Paused", "На паузе", "Призупинено"),
    "profiles": ("Profiles", "Профили", "Профілі"),
    "source": ("Source", "Источник", "Джерело"),
    "diagnostics": ("Diagnostics", "Диагностика", "Діагностика"),
    "demo": ("Demo", "Демо", "Демо"),
    "demo_hint": ("Demo · Generated colors only. No screen capture or controller output.",
                  "Демо · Цвета создаёт программа. Экран и лента не используются.",
                  "Демо · Кольори створює програма. Екран і стрічка не використовуються."),
    "limit": ("Brightness cap", "Предел яркости", "Межа яскравості"),
    "capture_fps": ("Capture", "Захват", "Захоплення"),
    "send_fps": ("Output", "Отправка", "Передавання"),
    "dropped": ("Dropped frames", "Пропущено кадров", "Пропущено кадрів"),
    "duplicates": ("Duplicate frames", "Повторы кадров", "Повтори кадрів"),
    "overruns": ("Late cycles", "Превышений времени цикла", "Перевищень часу циклу"),
    "reconnects": ("Reconnects", "Переподключения", "Повторні підключення"),
    "p50_ms": ("Latency p50", "Задержка p50", "Затримка p50"),
    "p95_ms": ("Latency p95", "Задержка p95", "Затримка p95"),
    "timing": (
        "Cycles >80 ms {late_checks} · Pairs {late_pairs} · Max send gap {gap}\n"
        "Left pulses {left_events} · Repeat holds {reused_pending} · Timeouts {pending_expired}",
        "Циклы >80 мс {late_checks} · Пар подряд {late_pairs} · Макс. пауза {gap}\n"
        "Скачки слева {left_events} · Удержаний {reused_pending} · Тайм-аутов {pending_expired}",
        "Цикли >80 мс {late_checks} · Пар поспіль {late_pairs} · Макс. пауза {gap}\n"
        "Стрибки зліва {left_events} · Утримань {reused_pending} · Тайм-аутів {pending_expired}"),
    "timing_hint": (
        "Since launch, cycles longer than 80 ms count at a target of 15 fps or higher. "
        "Three in a row form two pairs. The gap measures time between sync packets.\n"
        "Left edge pulses include dips and spikes in output brightness. "
        "When capture repeats a frame, the filter may hold the previous colors until the wait expires.",
        "Счётчики с запуска. Циклы дольше 80 мс учитываются при настройке от 15 fps. "
        "Три подряд дают две пары. Пауза измеряется между отправками в режиме синхронизации.\n"
        "Слева учитываются провалы и всплески яркости в отправленных цветах. "
        "При повторе кадра защита может удержать прежние цвета. Тайм-аут означает, что время ожидания истекло.",
        "Лічильники від запуску. Цикли довші за 80 мс враховуються за налаштування від 15 fps. "
        "Три поспіль дають дві пари. Паузу виміряно між надсиланнями в режимі синхронізації.\n"
        "Зліва враховуються провали та сплески яскравості в надісланих кольорах. "
        "У разі повтору кадру захист може втримати попередні кольори. Тайм-аут означає, що час очікування сплив."),
    "unit": ("ms", "мс", "мс"),
    "changed": ("Zones are numbered from 1 along the strip. Changes over the last 0.5 s.",
                "Зоны — номера от 1 вдоль ленты. Изменения за 0,5 с.",
                "Зони — номери від 1 уздовж стрічки. Зміни за 0,5 с."),
    "latency": ("From a fresh frame to the driver. LED response time is excluded.",
                "От готовности кадра до передачи драйверу. Время отклика диодов не учитывается.",
                "Від готовності кадру до передавання драйверу. Час відгуку діодів не враховано."),
    "simulation": ("From a generated frame to simulated output.",
                   "От готовности тестового кадра до имитации отправки.",
                   "Від готовності тестового кадру до імітації передавання."),
    "live_only": ("Blink reports are disabled in demo mode.",
                  "В деморежиме запись мерцания отключена.",
                  "У деморежимі запис мерехтіння вимкнено."),
}


def label(key):
    return _STRINGS[key][{"ru": 1, "uk": 2}.get(i18n.current, 0)]


def timing_summary(diag):
    """Session totals are separate from rolling latency and frame-rate metrics."""
    gap = diag.get("max_gap_ms")
    gap_text = f"{gap:.1f} {label('unit')}" if gap else "—"
    keys = ("late_checks", "late_pairs", "left_events", "reused_pending", "pending_expired")
    return label("timing").format(gap=gap_text, **{k: diag.get(k, "—") for k in keys})


def wire_ranges(indices):
    """Compress adjacent wire numbers without discarding gaps."""
    groups = []
    for value in sorted(set(indices)):
        if groups and value == groups[-1][1] + 1:
            groups[-1][1] = value
        else:
            groups.append([value, value])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in groups) or "—"


def _wrapped(text):
    widget = QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.PlainText)
    return widget


def nav_icon(name):
    return QIcon(str(Path(__file__).with_name("navigation") / (name + ".svg")))


class WorkspaceTabs(QTabWidget):
    """Only the visible page should force the outer panel to scroll."""
    def _visible_size(self, base):
        page = self.currentWidget()
        if page is not None:
            base.setHeight(page.minimumSizeHint().height() + self.tabBar().sizeHint().height() + 6)
        return base

    def heightForWidth(self, width):
        page = self.currentWidget()
        if page is None:
            return super().heightForWidth(width)
        required = max(page.minimumSizeHint().height(), page.heightForWidth(max(1, width - 4)))
        return required + self.tabBar().sizeHint().height() + 6

    def minimumSizeHint(self):
        return self._visible_size(super().minimumSizeHint())

    def sizeHint(self):
        return self._visible_size(super().sizeHint())


class StudioPanel(QWidget):
    applied = Signal()
    pause_requested = Signal(bool)

    def __init__(self, cfg, engine, parent=None, *, calibration_bar=None):
        super().__init__(parent)
        self.cfg, self.engine = cfg, engine
        self.demo = bool(getattr(engine, "demo", False))
        checking = bool(getattr(engine, "self_check", False))
        self.setStyleSheet("""
            QPushButton#setup { background: #292638; border-color: #50476e; color: #e0d7ff; }
            QPushButton#setup:hover { background: #393252; border-color: #a694ff; }
            QPushButton#setup:disabled { background: #343344; color: #b0afbf; }
            QTabWidget::pane { background: #15161d; border: 1px solid #303342;
                               border-bottom-left-radius: 10px; border-bottom-right-radius: 10px;
                               border-top-right-radius: 10px; }
            QTabBar::tab { border: none; border-bottom: 3px solid transparent;
                           background: #0f1016; color: #b0b4c8; padding: 9px 15px;
                           margin-right: 6px; border-top-left-radius: 8px; border-top-right-radius: 8px; }
            QTabBar::tab:hover { color: white; background: #20222e; }
            QTabBar::tab:selected { color: white; background: #242136;
                                    border-bottom: 3px solid #ad97ff; }
            QTabBar::tab:focus:selected { background: #35304c; }
            QLabel#metric { color: #c5b8ff; font-weight: 600; }
            QPlainTextEdit { background: #10121c; border: 1px solid #34374a; border-radius: 6px; }
        """)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(8)
        controls = QHBoxLayout()
        self.wizard_button = QPushButton(nav_icon("wizard"), " " + label("wizard"))
        self.wizard_button.setObjectName("setup")
        self.wizard_button.setEnabled(not checking)
        self.wizard_button.clicked.connect(self._wizard)
        self.pause_button = QPushButton()
        self.pause_icons = (nav_icon("pause"), nav_icon("play"))
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self.pause_requested)
        controls.addWidget(self.wizard_button)
        controls.addStretch(1)
        controls.addWidget(self.pause_button)
        v.addLayout(controls)
        self.demo_hint = _wrapped(label("demo_hint"))
        self.demo_hint.setStyleSheet("color: #f3c580;")
        self.demo_hint.setVisible(self.demo)
        v.addWidget(self.demo_hint)

        self.tabs = WorkspaceTabs()
        self.tabs.setIconSize(QSize(17, 17))
        self.tabs.setDocumentMode(False)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.currentChanged.connect(self._size_for_page)
        self.profiles = ProfilesPanel(cfg, engine, self)
        # Standalone panels keep the video entry in their own toolbar.
        if calibration_bar is None:
            controls.insertWidget(1, self.profiles.take_video_button())
        else:
            calibration_bar.addWidget(self.profiles.take_video_button())
        v.addWidget(self.profiles.take_sampling_bar())
        self.profiles.applied.connect(self.applied)
        profile_page = QWidget()
        rows = QVBoxLayout(profile_page)
        rows.setContentsMargins(14, 14, 14, 12)
        rows.addWidget(self.profiles)
        rows.addStretch(1)
        self.tabs.addTab(profile_page, nav_icon("profiles"), label("profiles"))

        self.capture = CapturePanel(cfg, engine, self)
        self.capture.applied.connect(self.applied)
        if self.demo or checking:
            # Leave source/region controls visible for exploration, but do
            # not enumerate windows or apply any real capture targets.
            for field in (self.capture.chooser, self.capture.reload, self.capture.apply_button):
                field.setEnabled(False)
        self.tabs.addTab(self.capture, nav_icon("sync"), label("source"))
        self.tabs.addTab(self._metrics_page(), nav_icon("diagnostics"), label("diagnostics"))
        self._size_for_page(self.tabs.currentIndex())
        v.addWidget(self.tabs)
        v.addStretch(1)
        self.show_pause(bool(getattr(engine, "paused", False)))

    def _size_for_page(self, current):
        for i in range(self.tabs.count()):
            vertical = QSizePolicy.Preferred if i == current else QSizePolicy.Ignored
            self.tabs.widget(i).setSizePolicy(QSizePolicy.Preferred, vertical)
        self.tabs.updateGeometry()

    def _metrics_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(14, 12, 14, 10)
        counters = QGridLayout()
        counters.setHorizontalSpacing(12)
        counters.setColumnStretch(0, 1)
        counters.setColumnStretch(3, 1)
        self.values = {}
        keys = ("capture_fps", "send_fps", "dropped", "duplicates",
                "overruns", "reconnects", "p50_ms", "p95_ms")
        for i, key in enumerate(keys):
            row, col = divmod(i, 2)
            value = QLabel("—")
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setAccessibleName(label(key))
            value.setObjectName("metric")
            self.values[key] = value
            counters.addWidget(_wrapped(label(key)), row, 3*col)
            counters.addWidget(value, row, 3*col + 1)
        v.addLayout(counters)
        latency = _wrapped(label("simulation" if self.demo else "latency"))
        latency.setObjectName("sub")
        v.addWidget(latency)
        self.timing = _wrapped(timing_summary(self.engine.diag))
        self.timing.setToolTip(label("timing_hint"))
        self.timing.setAccessibleDescription(label("timing_hint"))
        self.timing.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.timing.setStyleSheet("color: #d4cbff;")
        v.addWidget(self.timing)
        v.addWidget(_wrapped(label("changed")))
        self.changed = QPlainTextEdit()
        self.changed.setAccessibleName(label("changed"))
        self.changed.setReadOnly(True)
        self.changed.setFixedHeight(54)
        v.addWidget(self.changed)
        return page

    def _wizard(self):
        if getattr(self.engine, "self_check", False):
            return
        wizard = Wizard(self.cfg, self.engine, self)
        try:
            if wizard.exec() == QDialog.Accepted:
                self.capture.refresh()
                self.applied.emit()
        finally:
            self.engine.end_zone_preview()
            wizard.deleteLater()

    def show_pause(self, paused):
        with QSignalBlocker(self.pause_button):
            self.pause_button.setChecked(paused)
        self.pause_button.setText(label("resume" if paused else "pause"))
        self.pause_button.setIcon(self.pause_icons[bool(paused)])

    def update_metrics(self):
        metrics = getattr(self.engine, "metrics", None)
        snapshot = metrics.snapshot() if metrics is not None else {}
        for key, widget in self.values.items():
            value = self.engine.diag.get("reconnects", 0) if key == "reconnects" else snapshot.get(key)
            if value is None:
                text = "—"
            elif key.endswith("_fps"):
                text = f"{value:.1f} fps"
            elif key.endswith("_ms"):
                text = f"{value:.1f} {label('unit')}"
            else:
                text = str(value)
            if text != widget.text():
                widget.setText(text)
        timing = timing_summary(self.engine.diag)
        if timing != self.timing.text():
            self.timing.setText(timing)
        changes = wire_ranges(snapshot.get("changed") or ())
        if changes != self.changed.toPlainText():
            self.changed.setPlainText(changes)
