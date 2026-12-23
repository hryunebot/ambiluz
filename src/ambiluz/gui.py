"""Interfaz gráfica (PySide6)."""

import os
import textwrap
import time

from .i18n import LANGUAGE_CHOICES, _
from .guard_labels import label as guard_label
from .control_style import control_style
from .video_labels import tr as video_tr
from . import i18n, __version__
from .output_panel import OutputPanel
from .studio_panel import StudioPanel, label as studio_label, nav_icon
from .strip_preview import StripPreview
from PySide6.QtCore import QSize, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QKeySequence, QColor, QDesktopServices, QIcon, QPalette)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QPushButton, QScrollArea, QSlider, QSpinBox,
                               QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import models
from .audio import list_sources
from .device import list_ports
from .effects import (FLOW_EFFECTS, MONO_EFFECTS, MUSIC_STYLES, PALETTES, RACE_STYLES)

ICON_PATH = os.path.join(os.path.dirname(__file__), "icon.svg")
ACCENT = "#7c5cff"

MODES = [
    ("sync", _("Sincronizar pantalla"), "🖥"),
    ("flow", _("Flujo"), "🌈"),
    ("mono", _("Monocromo"), "🎨"),
    ("music", _("Música"), "🎵"),
    ("race", _("Carrera de luces"), "🏇"),
]
MODE_NAMES = {m: name for m, name, _ in MODES}
SYNC_PRESETS = [("auto", _("Automático")), ("movie", _("Modo película")),
                ("full", _("Pantalla completa"))]
SYNC_PRESET_NAMES = dict(SYNC_PRESETS)

SWATCHES = ["#ff0000", "#ff6a00", "#ffb000", "#ffee00", "#7dff00", "#00ff40",
            "#00ffc8", "#00b4ff", "#0040ff", "#7a00ff", "#ff00d0", "#ff0060",
            "#ffffff", "#ffd8a8", "#ff8a2a"]

STYLE = f"""
QMainWindow, QWidget#central {{ background: #0f1016; }}
QWidget {{ color: #e6e7ee; font-size: 10.5pt; }}
QLabel#title {{ font-size: 17pt; font-weight: 700; }}
QLabel#sub {{ color: #a9aec2; }}
QListWidget#sidebar {{ background: #15161d; border: none; border-radius: 14px; padding: 6px; outline: 0; }}
QListWidget#sidebar::item {{ padding: 11px 12px; border-radius: 9px; margin: 2px 0; color: #c9cbd6; }}
QListWidget#sidebar::item:hover {{ background: #20222c; }}
QListWidget#sidebar::item:selected {{ background: #5842bb; color: white; }}
QGroupBox {{ background: #15161d; border: 1px solid #23252f; border-radius: 12px; margin-top: 18px; padding: 14px 12px 10px 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; top: 2px; padding: 0 4px; color: #9aa0b4; font-weight: 600; }}
QSlider::groove:horizontal {{ height: 6px; background: #2a2c38; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: white; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
QPushButton {{ background: #232530; border: 1px solid #30333f; border-radius: 9px; padding: 7px 12px; }}
QPushButton:hover {{ background: #2c2f3c; }}
QPushButton:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton#power {{ font-weight: 700; padding: 8px 18px; border-radius: 18px; }}
QPushButton#power:checked {{ background: #22c55e; border-color: #22c55e; color: #08130c; }}
QComboBox, QSpinBox {{ background: #232530; border: 1px solid #30333f; border-radius: 8px; padding: 5px 8px; }}
QComboBox QAbstractItemView {{ background: #1b1c24; selection-background-color: {ACCENT}; }}
QCheckBox::indicator {{ width: 18px; height: 18px; }}
QScrollArea {{ border: none; background: transparent; }}
QStatusBar {{ color: #a2a8bd; }}
QPushButton:focus {{ border-color: #c1b8ff; }}
QFrame#calibrationCard {{ background: #201d33; border: 1px solid #413861; border-radius: 14px; }}
QLabel#phoneHint {{ color: #c8c3e2; font-size: 10pt; }}
QToolTip {{ background: #202331; color: white; border: 1px solid #565979; padding: 5px; }}
"""
STYLE += control_style()


def nav_label(key):
    return {
        "home": ("Home", "Главная", "Головна"),
        "manual": ("Manual calibration…", "Ручная калибровка…", "Ручне калібрування…"),
        "hint": ("Film your screen and the wall with your phone.",
                 "Сними экран и стену на телефон.",
                 "Зніми екран і стіну на телефон."),
        "tests": ("LED tests", "Проверка ленты", "Перевірка стрічки"),
    }[key][{"ru": 1, "uk": 2}.get(i18n.current, 0)]


def dark_palette():
    p = QPalette()
    for role, col in [(QPalette.Window, "#0f1016"), (QPalette.WindowText, "#e6e7ee"),
                      (QPalette.Base, "#1b1c24"), (QPalette.AlternateBase, "#20222c"),
                      (QPalette.Text, "#e6e7ee"), (QPalette.Button, "#232530"),
                      (QPalette.ButtonText, "#e6e7ee"), (QPalette.Highlight, ACCENT),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#1b1c24"),
                      (QPalette.ToolTipText, "#e6e7ee")]:
        p.setColor(role, QColor(col))
    return p


# ---------------------------------------------------------------------------
class Binder:
    """Crea controles enlazados a claves de configuración."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.refreshers = []

    def slider(self, key, lo, hi, fmt=lambda v: f"{v}%", on_change=None):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        lab = QLabel()
        lab.setMinimumWidth(52)
        lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def changed(v):
            self.cfg.set(key, int(v))
            lab.setText(fmt(v))
            if on_change:
                on_change(v)

        def refresh():
            s.blockSignals(True)
            s.setValue(int(self.cfg[key]))
            s.blockSignals(False)
            lab.setText(fmt(int(self.cfg[key])))

        s.valueChanged.connect(changed)
        refresh()
        self.refreshers.append(refresh)
        h.addWidget(s, 1)
        h.addWidget(lab)
        return w

    def combo(self, key, options, on_change=None):
        c = QComboBox()
        for val, label in options:
            c.addItem(label, val)

        def changed(_i):
            self.cfg.set(key, c.currentData())
            if on_change:
                on_change(c.currentData())

        def refresh():
            c.blockSignals(True)
            i = c.findData(self.cfg[key])
            c.setCurrentIndex(max(0, i))
            c.blockSignals(False)

        c.currentIndexChanged.connect(changed)
        refresh()
        self.refreshers.append(refresh)
        return c

    def check(self, key, text, on_change=None):
        b = QCheckBox(text)
        # Unwrapped translations must not push counters off the right edge.
        b.ensurePolished()
        line_width = b.fontMetrics().horizontalAdvance(text)
        if line_width > 570:
            columns = max(15, int(540 * len(text) / line_width))
            b.setText(textwrap.fill(text, width=columns, break_long_words=False))

        def changed(v):
            self.cfg.set(key, bool(v))
            if on_change:
                on_change(bool(v))

        def refresh():
            b.blockSignals(True)
            b.setChecked(bool(self.cfg[key]))
            b.blockSignals(False)

        b.toggled.connect(changed)
        refresh()
        self.refreshers.append(refresh)
        return b

    def choice_grid(self, key, options, cols=3, on_change=None):
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(8)
        grp = QButtonGroup(w)
        grp.setExclusive(True)
        buttons = {}
        select = on_change if on_change is not None else lambda value: self.cfg.set(key, value)
        for i, (val, label) in enumerate(options):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setMinimumHeight(38)
            grp.addButton(b)
            buttons[val] = b
            g.addWidget(b, i // cols, i % cols)
            b.clicked.connect(lambda _=False, v=val: select(v))

        def refresh():
            b = buttons.get(self.cfg[key])
            if b:
                b.setChecked(True)

        refresh()
        self.refreshers.append(refresh)
        return w

    def color(self, key):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        btn = QPushButton(_("Elegir color…"))
        btn.setMinimumHeight(38)
        top.addWidget(btn, 1)
        v.addLayout(top)
        grid = QGridLayout()
        grid.setSpacing(6)
        for i, hexc in enumerate(SWATCHES):
            s = QPushButton()
            s.setFixedSize(30, 30)
            s.setStyleSheet(f"background:{hexc}; border-radius:15px; border:2px solid #2a2c38;")
            s.clicked.connect(lambda _=False, c=hexc: (self.cfg.set(key, c), refresh()))
            grid.addWidget(s, i // 8, i % 8)
        v.addLayout(grid)

        def refresh():
            c = self.cfg[key]
            q = QColor(c)
            fg = "#000" if q.lightness() > 140 else "#fff"
            btn.setText(f"{_('Color')}: {c.upper()}  ({_('elegir…')})")
            btn.setStyleSheet(f"background:{c}; color:{fg}; border-radius:9px; font-weight:600;")

        def pick():
            col = QColorDialog.getColor(QColor(self.cfg[key]), w, _("Elige un color"))
            if col.isValid():
                self.cfg.set(key, col.name())
                refresh()

        btn.clicked.connect(pick)
        refresh()
        self.refreshers.append(refresh)
        return w

    def refresh_all(self):
        for r in self.refreshers:
            r()


def group(title, rows):
    g = QGroupBox(title)
    f = QFormLayout(g)
    f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    f.setRowWrapPolicy(QFormLayout.WrapLongRows)
    f.setHorizontalSpacing(16)
    f.setVerticalSpacing(10)
    for row in rows:
        if isinstance(row, tuple):
            f.addRow(row[0], row[1])
        else:
            f.addRow(row)
    return g


def note(text):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setObjectName("sub")
    return lab


# ---------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, cfg, engine, on_quit):
        super().__init__()
        self.cfg, self.engine, self.on_quit = cfg, engine, on_quit
        self.b = Binder(cfg)
        self.demo = bool(getattr(engine, "demo", False))
        self.offline = self.demo or bool(getattr(engine, "self_check", False))
        self.brand = "Ambiluz Prism" + (" · " + studio_label("demo") if self.demo else "")
        self.setWindowTitle(self.brand + "  " + __version__.split("+")[0])
        self.setWindowIcon(QIcon(ICON_PATH))
        self.resize(1060, 760)
        self._center_on_screen()

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 8)
        root.setSpacing(12)

        # cabecera
        head = QHBoxLayout()
        titles = QVBoxLayout()
        t = QLabel(self.brand)
        t.setObjectName("title")
        self.dev_label = QLabel("")
        self.dev_label.setObjectName("sub")
        headline = QHBoxLayout()
        headline.setSpacing(10)
        headline.addWidget(t)
        build = QLabel(__version__.split("+")[0])
        build.setStyleSheet("color: #d1c9ff; background: #2a2440; border-radius: 6px; padding: 2px 7px; font-size: 9pt;")
        headline.addWidget(build, 0, Qt.AlignVCenter)
        headline.addStretch(1)
        titles.addLayout(headline)
        titles.addWidget(self.dev_label)
        head.addLayout(titles, 1)
        head.addWidget(QLabel(_("Brillo")))
        bw = self.b.slider("brightness", 0, 100)
        bw.setMinimumWidth(240)
        head.addWidget(bw)
        self.power = QPushButton()
        self.power.setObjectName("power")
        self.power.setCheckable(True)
        self.power.toggled.connect(self._power_toggled)
        head.addSpacing(10)
        head.addWidget(self.power)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setIconSize(QSize(19, 19))
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for m, name, _icon in [("studio", nav_label("home"), ""), *MODES, ("settings", _("Ajustes"), "")]:
            it = QListWidgetItem(nav_icon(m), "  " + name)
            it.setToolTip(name)
            if m == "studio":
                font = it.font()
                font.setBold(True)
                it.setFont(font)
                it.setForeground(QColor("#c6baff"))
            it.setData(Qt.UserRole, m)
            self.sidebar.addItem(it)
        rail = QVBoxLayout()
        rail.setSpacing(12)
        card = QFrame()
        card.setObjectName("calibrationCard")
        self.calibration_bar = QVBoxLayout(card)
        self.calibration_bar.setContentsMargins(10, 10, 10, 10)
        self.calibration_bar.setSpacing(7)
        rail.addWidget(card)
        rail.addWidget(self.sidebar, 1)
        body.addLayout(rail)

        right = QVBoxLayout()
        right.setSpacing(10)
        self.preview = StripPreview(engine, cfg)
        right.addWidget(self.preview)
        self.stack = QStackedWidget()
        self.pages = {}
        for m, builder in [("studio", self._page_studio), ("sync", self._page_sync),
                           ("flow", self._page_flow),
                           ("mono", self._page_mono), ("music", self._page_music),
                           ("race", self._page_race), ("settings", self._page_settings)]:
            page = builder()
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setWidget(page)
            sc.setFrameShape(QFrame.NoFrame)
            self.pages[m] = self.stack.addWidget(sc)
        right.addWidget(self.stack, 7)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.status = self.statusBar()
        self.sidebar.currentRowChanged.connect(self._side_changed)
        self._select_mode_row("studio")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(400)
        self._tick()
        self._make_tray()
        self.refresh()

    def _center_on_screen(self):
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen()
        if scr is None:
            return
        av = scr.availableGeometry()
        self.resize(min(self.width(), av.width() - 40), min(self.height(), av.height() - 60))
        self.move(av.x() + (av.width() - self.width()) // 2, av.y() + (av.height() - self.height()) // 2)

    # ---------------------------------------------------------- páginas
    def _page_studio(self):
        self.studio = StudioPanel(self.cfg, self.engine, self, calibration_bar=self.calibration_bar)
        self.video_button = self.studio.profiles.video_button
        self.video_button.setText(" " + video_tr("title"))
        self.video_button.setIcon(nav_icon("video"))
        self.video_button.setIconSize(QSize(20, 20))
        self.video_button.setShortcut(QKeySequence("Alt+V"))
        self.video_button.setToolTip(nav_label("hint") + "  (Alt+V)")
        self.video_button.setAccessibleName(video_tr("title"))
        self.video_button.setStyleSheet("""
            QPushButton { padding: 10px 6px; font-weight: 600; color: white;
                          background: #6343c8; border: 1px solid #997aff; border-radius: 9px; }
            QPushButton:hover { background: #7853e7; }
            QPushButton:pressed { background: #4f31a6; }
            QPushButton:focus { border: 2px solid #e1dbff; padding: 9px 5px; }
        """)
        hint = note(nav_label("hint"))
        hint.setObjectName("phoneHint")
        hint.setAlignment(Qt.AlignCenter)
        self.calibration_bar.addWidget(hint)
        self.manual_button = QPushButton(nav_label("manual"))
        self.manual_button.clicked.connect(self._calibrate_colors)
        self.calibration_bar.addWidget(self.manual_button)
        width = max(232, self.video_button.sizeHint().width() + 28,
                    self.manual_button.sizeHint().width() + 28)
        self.sidebar.setFixedWidth(width)
        self.calibration_bar.parentWidget().setFixedWidth(width)
        self.capture_panel = self.studio.capture
        self.profiles_panel = self.studio.profiles
        self.profiles_panel.video_requested.connect(self._video_colors)
        self.studio.applied.connect(self._studio_applied)
        self.studio.pause_requested.connect(self._set_paused)
        return self.studio

    def _studio_applied(self):
        # Calibration imports and the wizard can change the layout. Reflect
        # those values without applying unrelated draft connection settings.
        panel = self.output_panel
        counts = self.cfg["generic_segments"]
        if panel._active.get("generic_segments") != counts:
            panel._active["generic_segments"] = list(counts)
            for spin, value in zip(panel.segments, counts):
                with QSignalBlocker(spin):
                    spin.setValue(value)
            panel._edited()
        self._update_custom_vis()
        self.refresh()

    def _choose_capture(self):
        self._select_mode_row("studio")
        self.studio.tabs.setCurrentWidget(self.capture_panel)
        self.stack.currentWidget().verticalScrollBar().setValue(0)

    def _set_paused(self, paused):
        self.engine.set_paused(bool(paused))
        self._sync_pause()

    def _sync_pause(self):
        paused = bool(getattr(self.engine, "paused", False))
        self.studio.show_pause(paused)
        if getattr(self, "tray", None):
            with QSignalBlocker(self.act_pause):
                self.act_pause.setChecked(paused)
            self.act_pause.setText(studio_label("resume" if paused else "pause"))

    def _select_sync_region(self, region):
        self.cfg.select_sync_region(region)
        self.refresh()

    def _page_sync(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)
        self.sync_status = note("")
        v.addWidget(group(_("Zona de la pantalla"), [
            self.b.choice_grid("sync_region", SYNC_PRESETS + [
                ("top", _("Mitad superior")), ("bottom", _("Mitad inferior")),
                ("left", _("Mitad izquierda")), ("right", _("Mitad derecha")),
            ], on_change=self._select_sync_region),
        ]))
        again = QPushButton(_("Elegir otra pantalla…"))
        again.clicked.connect(self._choose_capture)
        retry = QPushButton(_("Reintentar captura"))
        retry.setEnabled(not self.offline)
        retry.clicked.connect(lambda: self.engine.restart_capture(False))
        btns = QHBoxLayout()
        btns.setContentsMargins(0, 0, 0, 0)
        btns.addWidget(again)
        btns.addWidget(retry)
        btns.addStretch(1)
        bw = QWidget()
        bw.setLayout(btns)
        self.smooth_check = self.b.check("sync_smooth_enabled", guard_label("smooth"),
                                         on_change=self._update_guard)
        self.sync_guard = self.b.check("sync_protection", guard_label("protect"),
                                       on_change=self._update_guard)
        v.addWidget(group(_("Imagen"), [
            (_("Suavizado"), self.b.slider("sync_smooth", 0, 100)),
            self.smooth_check,
            self.sync_guard,
            self.b.check("sync_blackborder", _("Detectar bandas negras automáticamente")),
            (_("Saturación"), self.b.slider("sync_saturation", 50, 200)),
            (_("Profundidad"), self.b.slider("sync_depth", 3, 40)),
            (_("Gamma"), self.b.slider("sync_gamma", 5, 30, lambda x: f"{x / 10:.1f}")),
            (_("Umbral de negro"), self.b.slider("sync_minlevel", 0, 30)),
            bw, self.sync_status,
        ]))
        v.addStretch(1)
        return w

    def _page_flow(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)
        v.addWidget(group(_("Efecto"), [self.b.choice_grid("flow_effect", FLOW_EFFECTS, cols=4)]))
        v.addWidget(group(_("Ajustes"), [
            (_("Paleta"), self.b.combo("flow_palette", [(k, _(k)) for k in PALETTES])),
            (_("Velocidad"), self.b.slider("flow_speed", 0, 100)),
            (_("Tamaño"), self.b.slider("flow_scale", 0, 100)),
            self.b.check("flow_reverse", _("Sentido inverso")),
            note(_("La paleta se usa en Degradado, Aurora, Ola, Respiración, Ciclo y Destellos.")),
        ]))
        v.addStretch(1)
        return w

    def _page_mono(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)
        v.addWidget(group(_("Color"), [self.b.color("mono_color")]))
        v.addWidget(group(_("Efecto"), [
            self.b.choice_grid("mono_effect", MONO_EFFECTS, cols=5),
            (_("Velocidad"), self.b.slider("mono_speed", 0, 100)),
        ]))
        v.addStretch(1)
        return w

    def _page_music(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)
        v.addWidget(group(_("Estilo"), [self.b.choice_grid("music_style", MUSIC_STYLES, cols=3)]))
        self.music_src = QComboBox()
        self.music_src.currentIndexChanged.connect(
            lambda _i: self.music_src.currentData() and self.cfg.set("music_device", self.music_src.currentData()))
        refresh_src = QPushButton("↻")
        refresh_src.setFixedWidth(40)
        refresh_src.clicked.connect(self._fill_sources)
        srow = QHBoxLayout()
        srow.setContentsMargins(0, 0, 0, 0)
        srow.addWidget(self.music_src, 1)
        srow.addWidget(refresh_src)
        sw = QWidget()
        sw.setLayout(srow)
        self.music_status = note("")
        v.addWidget(group(_("Sonido"), [
            (_("Fuente"), sw),
            (_("Sensibilidad"), self.b.slider("music_sensitivity", 0, 100)),
            (_("Suavizado"), self.b.slider("music_smooth", 0, 100)),
            self.music_status,
        ]))
        v.addWidget(group(_("Colores"), [
            (_("Modo de color"), self.b.combo("music_colormode", [
                ("rainbow", _("Arcoíris")), ("palette", _("Paleta")), ("fixed", _("Color fijo"))])),
            (_("Paleta"), self.b.combo("music_palette", [(k, _(k)) for k in PALETTES])),
            (_("Color fijo"), self.b.color("music_color")),
        ]))
        v.addStretch(1)
        self._fill_sources()
        return w

    def _fill_sources(self):
        self.music_src.blockSignals(True)
        self.music_src.clear()
        for val, label in ([] if self.offline else list_sources()):
            self.music_src.addItem(label, val)
        i = self.music_src.findData(self.cfg["music_device"])
        if i < 0:
            self.music_src.addItem(self.cfg["music_device"], self.cfg["music_device"])
            i = self.music_src.count() - 1
        self.music_src.setCurrentIndex(i)
        self.music_src.blockSignals(False)

    def _page_race(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)
        v.addWidget(group(_("Estilo"), [self.b.choice_grid("race_style", RACE_STYLES, cols=3)]))
        v.addWidget(group(_("Ajustes"), [
            (_("Paleta"), self.b.combo("race_palette", [(k, _(k)) for k in PALETTES])),
            (_("Velocidad"), self.b.slider("race_speed", 0, 100)),
            (_("Cantidad"), self.b.slider("race_count", 1, 10, lambda x: str(x))),
            (_("Longitud"), self.b.slider("race_length", 0, 100)),
            self.b.check("race_reverse", _("Sentido inverso")),
        ]))
        v.addStretch(1)
        return w

    def _guard_box(self):
        box = QGroupBox(guard_label("title"))
        rows = QVBoxLayout(box)
        rows.setSpacing(7)
        self.settings_guard = self.b.check("sync_protection", guard_label("protect"),
                                           on_change=self._update_guard)
        rows.addWidget(self.settings_guard)
        self.guard_hint = note("")
        rows.addWidget(self.guard_hint)

        # Logical sides match the picture, regardless of wiring direction or offset.
        self.guard_values = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(3, 1)
        grid.setColumnMinimumWidth(2, 8)
        filters = ("dip_holds", "white_holds", "held", "focus_ticks")
        edges = [("left_events", _("Izq.")), ("upper_events", _("Arriba")),
                 ("right_events", _("Der.")), ("bottom_events", _("Abajo"))]
        for col, title, fields in [(0, "filters", [(k, guard_label(k)) for k in filters]),
                                   (3, "edges", edges)]:
            heading = QLabel(guard_label(title))
            heading.setWordWrap(True)
            heading.setStyleSheet("font-weight: 600; color: #c6baff;")
            grid.addWidget(heading, 0, col, 1, 2)
            for row, (key, text) in enumerate(fields, 1):
                name = QLabel(text)
                name.setWordWrap(True)
                value = QLabel("0")
                value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                value.setMinimumWidth(value.fontMetrics().horizontalAdvance("00000"))
                value.setAccessibleName(text)
                self.guard_values[key] = value
                grid.addWidget(name, row, col)
                grid.addWidget(value, row, col + 1)
        rows.addLayout(grid)

        controls = QHBoxLayout()
        self.blink_button = QPushButton(guard_label("mark"))
        self.blink_button.clicked.connect(self.mark_blink)
        self.blink_action = QAction(guard_label("mark"), self)
        self.blink_action.triggered.connect(self.mark_blink)
        self.blink_hint = note("")
        controls.addWidget(self.blink_button)
        controls.addWidget(self.blink_hint, 1)
        rows.addLayout(controls)
        self.set_blink_hotkey(False)

        result = QHBoxLayout()
        self.blink_result = QLabel()
        self.blink_result.setTextFormat(Qt.PlainText)
        self.blink_result.setWordWrap(True)
        self.blink_result.hide()
        self.blink_folder = QPushButton(guard_label("folder"))
        self.blink_folder.clicked.connect(self._show_blink_folder)
        self.blink_folder.hide()
        result.addWidget(self.blink_result, 1)
        result.addWidget(self.blink_folder)
        rows.addLayout(result)
        self._blink_path = None
        self._feedback_until = 0.0
        return box

    def _update_guard(self, checked=None):
        smooth = bool(self.cfg["sync_smooth_enabled"])
        hint = guard_label("delay" if smooth else "needs")
        self.guard_hint.setText(hint)
        for box in (self.sync_guard, self.settings_guard):
            with QSignalBlocker(box):
                box.setChecked(bool(self.cfg["sync_protection"]))
            box.setEnabled(smooth)
            box.setToolTip(hint)

    def set_blink_hotkey(self, registered: bool, shortcut="Ctrl+Alt+F8"):
        suffix = "\t" + shortcut if registered and shortcut and not self.offline else ""
        self.blink_action.setText(guard_label("mark") + suffix)
        hint = shortcut if suffix else guard_label("unavailable")
        self.blink_button.setEnabled(not self.offline)
        self.blink_action.setEnabled(not self.offline)
        self.blink_hint.setText(studio_label("live_only") if self.offline
                                else hint + "  ·  " + guard_label("privacy"))

    def mark_blink(self):
        """One explicit save, shared by the button, tray and global shortcut."""
        if self.offline:
            return
        self._blink_path = None
        try:
            self._blink_path = self.engine.save_blink()
        except ValueError:
            msg = guard_label("empty")
        except OSError:
            msg = guard_label("failed")
        else:
            msg = f"{guard_label('saved')} · {self._blink_path.name}"
        saved = self._blink_path is not None
        self.blink_folder.setVisible(saved)
        self.blink_result.setText(guard_label("saved") if saved else msg)
        self.blink_result.setToolTip(str(self._blink_path) if saved else "")
        self.blink_folder.setToolTip(str(self._blink_path.parent) if saved else "")
        self.blink_result.show()
        self._feedback_until = time.monotonic() + 6
        self.status.showMessage(msg)
        if self.tray:
            icon = QSystemTrayIcon.MessageIcon
            self.tray.showMessage(self.brand + " · " + guard_label("mark"), msg,
                                  icon.Information if saved else icon.Warning, 6000)

    def _show_blink_folder(self):
        if self._blink_path is None:
            return
        url = QUrl.fromLocalFile(str(self._blink_path.parent))
        if not QDesktopServices.openUrl(url):
            self.blink_result.setText(guard_label("folder_error"))

    def _page_settings(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)

        self.port_combo = QComboBox()
        self.port_combo.currentIndexChanged.connect(self._port_changed)
        rescan = QPushButton(_("Buscar"))
        rescan.clicked.connect(self._fill_ports)
        prow = QHBoxLayout()
        prow.setContentsMargins(0, 0, 0, 0)
        prow.addWidget(self.port_combo, 1)
        prow.addWidget(rescan)
        pw = QWidget()
        pw.setLayout(prow)

        model_opts = [("auto", _("Automático (detectar)"))] + \
            [(m, f"{m}  ({sum(s)} LEDs)") for m, (_k, s) in models.MODELS.items()] + \
            [("custom", _("Personalizado"))]
        self.custom_box = QWidget()
        cb = QGridLayout(self.custom_box)
        cb.setContentsMargins(0, 0, 0, 0)
        self.custom_spins = []
        for i, name in enumerate([_("Izq."), _("Arriba"), _("Der."), _("Abajo")]):
            sp = QSpinBox()
            sp.setRange(0, 300)
            sp.valueChanged.connect(self._custom_changed)
            row, col = divmod(i, 2)
            cb.addWidget(QLabel(name), row, 2 * col)
            cb.addWidget(sp, row, 2 * col + 1)
            self.custom_spins.append(sp)
        self.device_info = note("")
        self.output_panel = OutputPanel(self.cfg, self.engine, self)
        model_box = self.b.combo("model", model_opts, on_change=lambda _v: self._update_custom_vis())
        hardware = group(_("Dispositivo"), [
            self.output_panel,
            (_("Puerto"), pw),
            (_("Modelo"), model_box),
            (_("LEDs por lado"), self.custom_box),
            self.device_info,
        ])
        v.addWidget(hardware)

        def show_skydimo(mode):
            for field in (pw, model_box, self.custom_box):
                hardware.layout().setRowVisible(field, mode == "skydimo")
            ready = mode == "skydimo" and self.cfg["output_type"] == "skydimo"
            pw.setEnabled(ready)
            model_box.setEnabled(ready)
            self.custom_box.setEnabled(ready and self.cfg["model"] == "custom")

        self.output_panel.applied.connect(show_skydimo)
        self.output_panel.selection_changed.connect(show_skydimo)
        show_skydimo(self.cfg["output_type"])
        self.output_panel.applied.connect(self._studio_applied)
        if self.offline:
            hardware.setEnabled(False)

        v.addWidget(group(_("Instalación"), [
            (_("Dirección"), self.b.combo("reverse", [
                (False, _("Izquierda → derecha (sentido horario)")),
                (True, _("Derecha → izquierda (antihorario)"))])),
            (_("Desplazamiento"), self._offset_spin()),
            (_("Orden de color"), self.b.combo("color_order", [(k, k) for k in
                                                           ["RGB", "GRB", "BRG", "RBG", "GBR", "BGR"]])),
            note(_("Usa las pruebas para comprobar la colocación: en «Identificar lados» la izquierda debe verse ROJA, "
                   "arriba VERDE y la derecha AZUL. Si están intercambiadas, cambia la dirección.")),
        ]))

        tests = QGridLayout()
        tests.setContentsMargins(0, 0, 0, 0)
        for label, kind in [(_("Identificar lados"), "sides"), (_("Recorrido LED a LED"), "sweep"),
                            (_("Prueba R/G/B/Blanco"), "rgb")]:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=kind: self.engine.run_test(k, 8.0 if k != "sweep" else 9.0))
            tests.addWidget(b, *divmod(tests.count(), 2))
        stop = QPushButton(_("Parar prueba"))
        stop.clicked.connect(lambda: setattr(self.engine, "test", None))
        tests.addWidget(stop, 1, 1)
        tw = QWidget()
        tw.setLayout(tests)
        tw.setStyleSheet("QPushButton { padding-left: 8px; padding-right: 8px; }")
        self.color_button = QPushButton(nav_label("manual"))
        self.color_button.clicked.connect(self._calibrate_colors)
        self.settings_video = QPushButton(nav_icon("video"), " " + video_tr("entry"))
        self.settings_video.clicked.connect(self._video_colors)
        actions = QWidget()
        # Wrap the shortcuts on systems with a wide fallback font.
        wide = self.settings_video.sizeHint().width() + self.color_button.sizeHint().width() > 495
        row = QVBoxLayout(actions) if wide else QHBoxLayout(actions)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.settings_video)
        row.addWidget(self.color_button)
        v.addWidget(group(nav_label("tests"), [tw]))

        v.addWidget(group(_("Color y rendimiento"), [
            (_("Rojo"), self.b.slider("wb_r", 0, 100)),
            (_("Verde"), self.b.slider("wb_g", 0, 100)),
            (_("Azul"), self.b.slider("wb_b", 0, 100)),
            (studio_label("limit"), self.b.slider("brightness_limit", 1, 100)),
            (_("Fotogramas/s"), self.b.slider("fps", 10, 60, lambda x: f"{x} fps")),
        ]))

        v.insertWidget(0, group(_("Sistema"), [
            self.b.check("off_on_lock", _("Apagar las luces al bloquear la pantalla o suspender")),
            (_("Idioma (requiere reiniciar)"), self.b.combo("language", LANGUAGE_CHOICES)),
        ]))
        v.insertWidget(0, self._guard_box())
        v.insertWidget(0, group(_("Calibración"), [actions]))
        v.addStretch(1)
        self._fill_ports()
        self._update_custom_vis()
        return w

    def _video_colors(self):
        from PySide6.QtWidgets import QApplication
        active = QApplication.activeModalWidget()
        if active is not None:
            active.raise_()
            active.activateWindow()
            return
        if not self.isVisible() or self.isMinimized():
            self.show_raise()
        from .video_dialog import launch_video
        from .calibration import current_profile
        launch_video(self.cfg, self.engine, self, current_profile(self.cfg))

    def _calibrate_colors(self):
        from .color_dialog import ColorDialog
        dialog = ColorDialog(self.cfg, self.engine, self)
        try:
            dialog.exec()
        finally:
            self.engine.end_color_preview()
            dialog.deleteLater()

    def _offset_spin(self):
        sp = QSpinBox()
        sp.setRange(-1200, 1200)
        self.offset_spin = sp

        def refresh():
            sp.blockSignals(True)
            sp.setValue(int(self.cfg["offset"]))
            sp.blockSignals(False)

        sp.valueChanged.connect(lambda x: self.cfg.set("offset", int(x)))
        refresh()
        self.b.refreshers.append(refresh)
        return sp

    def _fill_ports(self):
        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        self.port_combo.addItem(_("Automático"), "auto")
        for p in ([] if self.offline else list_ports()):
            tag = "  (Skydimo/CH340)" if p["likely"] else ""
            self.port_combo.addItem(p["path"] + tag, p["path"])
        i = self.port_combo.findData(self.cfg["port"])
        if i < 0:
            self.port_combo.addItem(self.cfg["port"], self.cfg["port"])
            i = self.port_combo.count() - 1
        self.port_combo.setCurrentIndex(i)
        self.port_combo.blockSignals(False)

    def _port_changed(self, _i):
        if self.cfg["output_type"] != "skydimo":
            return
        val = self.port_combo.currentData()
        if val and val != self.cfg["port"]:
            self.cfg.set("port", val)
            self.engine.reconnect()

    def _custom_changed(self, _v):
        self.cfg.set("custom_segments", [s.value() for s in self.custom_spins])

    def _update_custom_vis(self):
        custom = self.cfg["model"] == "custom"
        self.custom_box.setEnabled(custom and self.cfg["output_type"] == "skydimo")
        segs = list(self.cfg["custom_segments"]) + [0, 0, 0, 0]
        for s, val in zip(self.custom_spins, segs):
            s.blockSignals(True)
            s.setValue(int(val))
            s.blockSignals(False)

    # ---------------------------------------------------------- lógica
    def _select_mode_row(self, mode):
        for i in range(self.sidebar.count()):
            if self.sidebar.item(i).data(Qt.UserRole) == mode:
                self.sidebar.blockSignals(True)
                self.sidebar.setCurrentRow(i)
                self.sidebar.blockSignals(False)
                self.stack.setCurrentIndex(self.pages[mode])
                return

    def _side_changed(self, row):
        m = self.sidebar.item(row).data(Qt.UserRole)
        self.stack.setCurrentIndex(self.pages[m])
        if m == "studio":
            self.profiles_panel.refresh()
            self.studio.update_metrics()
        elif m != "settings":
            self.cfg.set("mode", m)
            self.cfg.set("power", True)
            self.refresh()

    def _power_toggled(self, on):
        self.cfg.set("power", bool(on))
        self._update_power_btn()
        self._sync_tray()

    def _update_power_btn(self):
        on = bool(self.cfg["power"])
        self.power.blockSignals(True)
        self.power.setChecked(on)
        self.power.blockSignals(False)
        self.power.setText(_("●  Encendido") if on else _("○  Apagado"))

    def refresh(self):
        self.b.refresh_all()
        self._update_guard()
        self._update_power_btn()
        cur = self.sidebar.currentItem()
        self.profiles_panel.refresh()
        self._sync_pause()
        if cur is None or cur.data(Qt.UserRole) not in ("settings", "studio"):
            self._select_mode_row(self.cfg["mode"])
        self._sync_tray()

    def _tick(self):
        e = self.engine
        model = e.effective_model()
        n = e.layout.n if e.layout else 0
        self.dev_label.setText(f"{e.device_msg}  ·  {model} · {n} LEDs")
        serial = f" · {_('nº serie')} {e.detected_serial}" if e.detected_serial else ""
        self.device_info.setText(f"{_('Detectado')}: {e.detected_model or '—'}{serial}")
        cap = e.capture
        txt = cap.message or (_("Captura en pausa") if cap.state == "idle" else "")
        if self.cfg["sync_region"] == "auto" and cap.state == "running":
            aspect = e.auto_view.get("aspect", "")
            preset = SYNC_PRESET_NAMES.get(e.active_sync_region, SYNC_PRESET_NAMES["full"])
            txt = " · ".join(x for x in (SYNC_PRESET_NAMES["auto"], preset, aspect, txt) if x)
        if cap.state == "error":
            txt = "⚠ " + txt + " — " + _("pulsa «Reintentar captura».")
        self.sync_status.setText(txt)
        a = e.audio
        self.music_status.setText(a.message or "")
        self._sync_pause()
        if self.stack.currentIndex() == self.pages["studio"]:
            self.studio.update_metrics()
        extra = ""
        if getattr(e, "paused", False):
            extra = " · " + studio_label("paused")
        elif e.test:
            extra = " · " + _("prueba en curso")
        elif self.cfg["off_on_lock"] and (e.locked or e.sleeping):
            extra = " · " + _("en pausa (pantalla bloqueada)")
        err = f" · error: {e.error}" if e.error else ""
        for key, label in self.guard_values.items():
            value = str(e.diag.get(key, 0))
            if label.text() != value:
                label.setText(value)
        if err or time.monotonic() >= self._feedback_until:
            self.status.showMessage(f"{MODE_NAMES.get(self.cfg['mode'], '')} · {e.actual_fps:.0f} fps{extra}{err}")
        if self.power.isChecked() != bool(self.cfg["power"]):
            self._update_power_btn()

    # ---------------------------------------------------------- bandeja
    def _make_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(QIcon(ICON_PATH), self)
        self.tray.setToolTip(self.brand)
        menu = QMenu()
        act_show = QAction(_("Mostrar ventana"), self)
        act_show.triggered.connect(self.show_raise)
        menu.addAction(act_show)
        self.act_video = QAction(nav_icon("video"), video_tr("entry"), self)
        self.act_video.triggered.connect(self._video_colors)
        menu.addAction(self.act_video)
        self.act_pause = QAction(studio_label("pause"), self)
        self.act_pause.setCheckable(True)
        self.act_pause.toggled.connect(self._set_paused)
        menu.addAction(self.act_pause)
        menu.addAction(self.blink_action)
        labels = self.profiles_panel.labels
        sampling = menu.addMenu(labels["sampling"])
        self.sampling_group = QActionGroup(self)
        self.sampling_actions = {}
        for key in ("edges", "anime", "auto"):
            act = sampling.addAction(labels[key])
            act.setCheckable(True)
            self.sampling_group.addAction(act)
            self.sampling_actions[key] = act
            act.triggered.connect(lambda checked=False, mode=key: self._sample_from_tray(mode))
        sampling.aboutToShow.connect(self._sync_tray)
        self.act_power = QAction(_("Encendido"), self)
        self.act_power.setCheckable(True)
        self.act_power.toggled.connect(lambda on: (self.cfg.set("power", on), self._update_power_btn()))
        menu.addAction(self.act_power)
        menu.addSeparator()
        self.mode_group = QActionGroup(self)
        self.mode_actions = {}
        for m, name, emo in MODES:
            a = QAction(nav_icon(m), name, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, mm=m: (self.cfg.set("mode", mm), self.cfg.set("power", True),
                                                        self.refresh()))
            self.mode_group.addAction(a)
            menu.addAction(a)
            self.mode_actions[m] = a
        sync_menu = menu.addMenu(_("Zona de la pantalla"))
        for region, label in SYNC_PRESETS:
            action = sync_menu.addAction(label)
            action.triggered.connect(lambda _=False, r=region: self._activate_sync_preset(r))
        menu.addSeparator()
        act_quit = QAction(_("Salir"), self)
        act_quit.triggered.connect(self.on_quit)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()
        self._tray_menu = menu

    def _activate_sync_preset(self, region):
        self.cfg.set("mode", "sync")
        self.cfg.set("power", True)
        self._select_sync_region(region)

    def _sample_from_tray(self, mode):
        self.profiles_panel._set_sampling("sync_sampling", mode)
        self._sync_tray()

    def _sync_tray(self):
        if not getattr(self, "tray", None):
            return
        self.act_power.blockSignals(True)
        self.act_power.setChecked(bool(self.cfg["power"]))
        self.act_power.blockSignals(False)
        sample = self.sampling_actions.get(self.cfg["sync_sampling"])
        if sample:
            sample.setChecked(True)
        a = self.mode_actions.get(self.cfg["mode"])
        if a:
            a.setChecked(True)

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_raise()

    def show_raise(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, ev):
        if self.cfg["close_to_tray"] and self.tray is not None:
            ev.ignore()
            self.hide()
        else:
            ev.accept()
            self.on_quit()
