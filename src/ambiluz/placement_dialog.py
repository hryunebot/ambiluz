"""Edit measured LED positions locally. Nothing is sent until explicit identification."""
from copy import deepcopy

from PySide6.QtCore import Qt, QSignalBlocker, QTimer
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFrame,
                               QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSpinBox,
                               QVBoxLayout, QWidget)

from . import i18n, placement
from .edge_canvas import EdgeCanvas, counts, fraction, wire_rgb, panel_ratio
from .layout import LEFT, TOP, RIGHT, BOTTOM
from .strip_preview import sample_crop

_LABELS = {
    "auto": ("Auto", "Авто", "Авто"),
    "ratio": ("Diagram only. Auto follows the monitor, even with a cropped source.",
              "Формат схемы. Авто берёт пропорции монитора до обрезки кадра. Настройки захвата не меняются.",
              "Формат схеми. Авто враховує розміри монітора до обрізання кадру. Параметри захоплення не змінюються."),
    "title": ("LED placement", "Расстановка LED", "Розміщення LED"),
    "guide": ("Drag an LED along the edge or around a corner. The wire number stays the same.",
              "Перетащи диод вдоль края или за угол. Номер на проводе останется прежним.",
              "Перетягни діод уздовж краю або за кут. Номер на дроті не зміниться."),
    "rear": ("Rear view", "Вид сзади", "Вигляд ззаду"),
    "front": ("Front view", "Вид спереди", "Вигляд спереду"),
    "image": ("Screen", "Экран", "Екран"),
    "side": ("Side", "Сторона", "Бік"),
    "left": ("Left", "Слева", "Ліворуч"),
    "right": ("Right", "Справа", "Праворуч"),
    "top": ("Top", "Сверху", "Зверху"),
    "bottom": ("Bottom", "Снизу", "Знизу"),
    "from_left": ("From left", "От левого края", "Від лівого краю"),
    "from_top": ("From top", "От верхнего края", "Від верхнього краю"),
    "align": ("Space this side evenly", "Выровнять сторону", "Вирівняти бік"),
    "align_help": ("Shift + drag an end LED to stretch the entire side. Even spacing keeps both ends fixed.",
                   "Shift + перетаскивание крайнего диода меняет длину всей стороны. Выравнивание сохраняет оба края.",
                   "Shift + перетягування крайнього діода змінює довжину всього боку. Вирівнювання зберігає обидва краї."),
    "undo": ("Undo", "Отменить шаг", "Скасувати крок"),
    "reset": ("Factory layout", "Штатная схема", "Типова схема"),
    "save": ("Apply", "Применить", "Застосувати"),
    "cancel": ("Cancel", "Отмена", "Скасувати"),
    "identify": ("Light LED", "Подсветить", "Підсвітити"),
    "stop": ("Stop test", "Стоп", "Стоп"),
    "click": ("Light on click", "Свет по клику", "Світло за кліком"),
    "custom": ("Choose marker color", "Цвет диода для проверки", "Колір діода для перевірки"),
    "black": ("Pick a visible color. Black turns the LED off.",
              "Выбери другой цвет. Чёрный выключает диод.",
              "Вибери інший колір. Чорний вимикає діод."),
    "lit": ("LED {n} is lit. Choose another LED or press Stop test.",
            "Горит LED {n}. Выбери другой диод или нажми «Стоп».",
            "Світиться LED {n}. Вибери інший діод або натисни «Стоп»."),
    "help": ("Click a segment or change its number. The selected LED stays lit.",
             "Щёлкни секцию или смени номер. Диод горит, пока он выбран.",
             "Натисни секцію або зміни номер. Діод світиться, доки його вибрано."),
    "none": ("No live preview. Check the connection, power and pause.",
             "Проверь подключение, питание и паузу. Тест недоступен.",
             "Перевір підключення, живлення й паузу. Тест недоступний."),
    "changed": ("Device or layout changed. Reopen the editor.",
                "Устройство или раскладка изменились. Открой редактор заново.",
                "Пристрій або схема змінилися. Відкрий редактор знову."),
    "io": ("Could not save. Check the profile folder.", "Не удалось записать профиль. Проверь доступ к папке.",
           "Не вдалося записати профіль. Перевір доступ до теки."),
    "same": ("Overlapping LEDs. Select each by wire number.",
             "Диоды совпадают. Выбери нужный по номеру на проводе.",
             "Діоди збігаються. Вибери потрібний за номером на дроті."),
    "changes": ("Unsaved changes", "Есть изменения", "Є зміни"),
    "manual": ("Custom", "Вручную", "Вручну"),
    "waiting": ("No screen sample", "Нет кадра", "Немає кадру"),
    "mirror": ("Side and distance follow the rear view. The actual wiring is unchanged.",
               "Сторона и координата указаны со стороны задней стенки. Подключение остаётся прежним.",
               "Бік і координату вказано з боку задньої стінки. Підключення залишається без змін."),
    "drag": ("LED diagram. Select an LED, then drag it around the perimeter.",
             "Схема ленты. Выбери диод и перетащи его по периметру.",
             "Схема стрічки. Вибери діод і перетягни його вздовж периметра."),
}


def tr(name):
    return _LABELS[name][{"ru": 1, "uk": 2}.get(i18n.current, 0)]


def _button(label):
    button = QPushButton(tr(label))
    button.setAutoDefault(False)
    button.setDefault(False)
    return button


def _side(side, rear):
    return {LEFT: RIGHT, RIGHT: LEFT}.get(side, side) if rear else side


def _distance(side, value, rear):
    # Coordinate conversion is its own inverse. Vertical offsets always start at the top.
    return fraction(side, value) if not rear or side in (LEFT, RIGHT) else 1.-fraction(side, value)


class PlacementDialog(QDialog):
    def __init__(self, engine, cfg, parent=None):
        super().__init__(parent)
        self.engine, self.cfg = engine, cfg
        self.original = engine.layout
        self.device = engine.dev
        self.base = placement.defaults(self.original)
        self.initial = placement.points(self.original)
        self.draft = deepcopy(self.initial)
        self.selected = 0
        self.history = []
        self.before_drag = None
        self.lit = False
        self._owned_zone = None
        self.marker = getattr(parent, "marker", "#00ff00")
        self.stale = False
        self.error = ""
        self.setWindowTitle(tr("title"))
        self.setStyleSheet("""
            QDialog { background: #101118; }
            QLabel#heading { font-weight: 700; font-size: 15pt; color: white; }
            QLabel#tip { color: #b1b8ce; font-size: 10pt; }
            QLabel#tag { color: #bdaaff; font-weight: 600; }
            QFrame#fields { background: #181a24; border: 1px solid #323644; border-radius: 10px; }
            QPushButton#save { background: #6848dc; border-color: #a493ff; color: white; font-weight: 600; }
            QPushButton#save:hover { background: #7e5deb; }
            QPushButton#lamp { background: #302b49; color: #ebe6ff; border: 1px solid #665995; }
            QPushButton#lamp:checked { background: #483a32; border-color: #de9b6e; color: #fff2df; }
            QPushButton#lamp:pressed { color: #0d121a; background: #e4e0ff; }
            QPushButton:disabled, QPushButton#save:disabled, QPushButton#lamp:disabled {
                background: #20222d; color: #838ba6; border-color: #303342; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)
        heading = QHBoxLayout()
        title = QLabel(tr("title"))
        title.setObjectName("heading")
        heading.addWidget(title)
        self.tag = QLabel()
        self.tag.setObjectName("tag")
        heading.addWidget(self.tag)
        heading.addStretch()
        self.show_frame = QCheckBox(tr("image"))
        self.rear = QCheckBox(tr("rear"))
        self.rear.setToolTip(tr("mirror"))
        self.ratio = QComboBox()
        self.ratio.setAccessibleName(tr("ratio"))
        self.ratio.setToolTip(tr("ratio"))
        self.ratio.setMinimumWidth(98)
        self.ratio.addItem(tr("auto"), None)
        for a, b in ((16,9), (16,10), (4,3), (5,4), (21,9), (32,9), (9,16), (3,4)):
            self.ratio.addItem(f"{a}:{b}", a/b)
        heading.addWidget(self.ratio)
        heading.addSpacing(8)
        heading.addWidget(self.show_frame)
        heading.addSpacing(12)
        heading.addWidget(self.rear)
        root.addLayout(heading)
        self.hint = QLabel(tr("guide"))
        self.hint.setWordWrap(True)
        self.hint.setObjectName("tip")
        root.addWidget(self.hint)
        self.canvas = EdgeCanvas(self, editable=True)
        self.canvas.setAccessibleName(tr("drag"))
        self.canvas.set_points(self.draft)
        self.canvas.frame_provider = self._frame
        self.canvas.crop_provider = lambda: sample_crop(engine.border_crop, engine.active_sync_region)
        self.canvas.unavailable = tr("waiting")
        root.addWidget(self.canvas, 1)
        self.summary = QLabel()
        self.summary.setObjectName("tip")
        self.summary.setAlignment(Qt.AlignCenter)
        root.addWidget(self.summary)

        fields = QFrame()
        fields.setObjectName("fields")
        controls = QVBoxLayout(fields)
        controls.setContentsMargins(12, 10, 12, 10)
        controls.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.number = QSpinBox()
        self.number.setRange(1, len(self.draft))
        self.number.setKeyboardTracking(False)
        self.side = QComboBox()
        for key in ("left", "top", "right", "bottom"):
            self.side.addItem(tr(key))
        self.position = QDoubleSpinBox()
        self.position.setDecimals(2)
        self.position.setRange(0., 100.)
        self.position.setSingleStep(.1)
        self.position.setSuffix(" %")
        self.position.setKeyboardTracking(False)
        self.identify = _button("identify")
        self.identify.setObjectName("lamp")
        self.identify.setToolTip(tr("help"))
        self.identify.setAccessibleDescription(tr("help"))
        self.identify.setCheckable(True)
        self.identify.setMinimumWidth(max(115, self.identify.sizeHint().width()))
        self.on_click = QCheckBox(tr("click"))
        self.on_click.setChecked(getattr(parent, "light_on_click", True))
        self.on_click.setToolTip(tr("help"))
        self.on_click.toggled.connect(self._toggle_click)
        palette = QHBoxLayout()
        palette.setSpacing(6)
        palette.addWidget(self.on_click)
        palette.addStretch()
        self.swatches = {}
        for color in ("#ff0000", "#ffff00", "#00ff00", "#00ffff", "#0000ff", "#ff00ff", "#ffffff"):
            swatch = QPushButton()
            swatch.setAutoDefault(False)
            swatch.setCheckable(True)
            swatch.setFixedSize(30, 30)
            swatch.setAccessibleName(tr("custom") + " " + color.upper())
            swatch.setToolTip(color.upper())
            swatch.setCursor(Qt.PointingHandCursor)
            swatch.setStyleSheet("""
                QPushButton { background: %s; border: 3px solid #181a24; border-radius: 9px; padding: 0; }
                QPushButton:hover, QPushButton:focus { border-color: #646a83; }
                QPushButton:checked { border-color: #b59cff; }
            """ % color)
            swatch.clicked.connect(lambda checked, val=color: self.choose_marker(val))
            self.swatches[color] = swatch
            palette.addWidget(swatch)
        self.custom = QPushButton()
        self.custom.setAutoDefault(False)
        self.custom.setToolTip(tr("custom"))
        self.custom.setAccessibleName(tr("custom"))
        self.custom.clicked.connect(self.custom_marker)
        palette.addSpacing(4)
        palette.addWidget(self.custom)
        palette.addStretch()
        palette.addWidget(self.identify)
        controls.addLayout(palette)
        self._draw_marker()
        self.align = _button("align")
        self.align.setToolTip(tr("align_help"))
        self.distance = QLabel()
        for label, widget, stretch in [(QLabel("LED"), self.number, 2),
                                       (QLabel(tr("side")), self.side, 3),
                                       (self.distance, self.position, 3)]:
            label.setObjectName("tip")
            label.setBuddy(widget)
            field = QVBoxLayout()
            field.setSpacing(4)
            field.addWidget(label)
            field.addWidget(widget)
            row.addLayout(field, stretch)
        controls.addLayout(row)
        actions = QHBoxLayout()
        actions.addWidget(self.align)
        self.instructions = QLabel(tr("align_help"))
        self.instructions.setWordWrap(True)
        self.instructions.setObjectName("tip")
        actions.addWidget(self.instructions, 1)
        controls.addLayout(actions)
        root.addWidget(fields)
        footer = QHBoxLayout()
        self.undo_button = _button("undo")
        self.reset_button = _button("reset")
        self.cancel_button = _button("cancel")
        self.apply_button = _button("save")
        self.apply_button.setObjectName("save")
        footer.addWidget(self.undo_button)
        footer.addWidget(self.reset_button)
        footer.addStretch(1)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)

        self.identify.clicked.connect(lambda checked: self.start_identify() if checked else self.stop_identify())
        self.number.valueChanged.connect(lambda n: self.select(n-1))
        self.side.currentIndexChanged.connect(self.change_side)
        self.position.valueChanged.connect(self.change_distance)
        self.rear.toggled.connect(self._fields)
        self.show_frame.toggled.connect(self._tick)
        self.ratio.currentIndexChanged.connect(self._tick)
        self.canvas.picked.connect(self.begin_drag)
        self.canvas.moved.connect(self.move)
        self.canvas.released.connect(self.end_drag)
        self.align.clicked.connect(self.even)
        self.undo_button.clicked.connect(self.undo)
        self.reset_button.clicked.connect(self.reset)
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button.clicked.connect(self.apply)
        self.undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.undo_shortcut.activated.connect(self.undo)
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._tick)
        self._fields()
        self._tick()
        self.timer.start()
        area = self.screen().availableGeometry()
        self.resize(min(1040, area.width()-32), min(704, area.height()-70))

    def _frame(self):
        return self.engine.preview_frame if self.show_frame.isChecked() and self._can_view() else None

    def _can_view(self):
        e = self.engine
        return (not self.stale and not e.paused and not e.locked and not e.sleeping and not self.lit
                and not e.test and e._zone_preview is None and e._color_preview is None
                and self.cfg["power"] and self.cfg["mode"] == "sync")

    def _current(self):
        return self.engine.layout is self.original and self.engine.dev is self.device

    def _tick(self):
        e = self.engine
        if not self.stale and not self._current():
            self.stale = True
            self.stop_identify()
            self.error = tr("changed")
            self._fields()
        if self.lit and (e.paused or e.sleeping or e.locked or not self.cfg["power"]
                         or e._zone_preview is not self._owned_zone or e.test or e._color_preview is not None):
            self.stop_identify()
        if e.locked or e.sleeping or e.paused:
            self.show_frame.setChecked(False)
        self.show_frame.setEnabled(self._can_view())
        frame = e.preview_frame if self._can_view() else None
        auto = panel_ratio(e, frame, 16/9)
        self.canvas.aspect = self.ratio.currentData() or auto
        if self.lit:
            self.canvas.rgb = [None] * len(self.draft)
            self.canvas.rgb[self.selected] = QColor(self.marker).getRgb()[:3]
        else:
            self.canvas.rgb = wire_rgb(e, self.original) if self.cfg["power"] and not self.stale else None
        self.canvas.update()

    def _toggle_click(self, enabled):
        if self.parentWidget() is not None:
            self.parentWidget().light_on_click = enabled
        if not enabled:
            self.stop_identify()

    def _draw_marker(self):
        for name, button in self.swatches.items():
            button.setChecked(self.marker == name)
        icon = QPixmap(16, 16)
        icon.fill(QColor(self.marker))
        self.custom.setIcon(QIcon(icon))
        self.custom.setText(self.marker.upper() + " …")

    def custom_marker(self):
        color = QColorDialog.getColor(QColor(self.marker), self, tr("custom"),
                                      QColorDialog.DontUseNativeDialog)
        if color.isValid():
            self.choose_marker(color.name())

    def choose_marker(self, color):
        q = QColor(color)
        if not q.isValid() or q.value() < 4:
            self.error = tr("black")
            self._fields()
            return
        self.marker = q.name()
        if self.parentWidget() is not None:
            self.parentWidget().marker = self.marker
        self._draw_marker()
        if self.lit or self.on_click.isChecked():
            self.start_identify()

    def select(self, index):
        self.selected = index
        self.error = ""
        if self.on_click.isChecked() or self.lit:
            self.start_identify()
        else:
            self._fields()

    def _fields(self):
        n = self.selected
        side, t = self.draft[n]
        rear = self.rear.isChecked()
        self.canvas.mirror = rear
        self.canvas.selected = n
        self.canvas.set_points(self.draft)
        self.canvas.center_note = f'{tr("rear" if rear else "front")}    ·    LED {n+1}'
        self.hint.setText(tr("mirror" if rear else "guide"))
        with QSignalBlocker(self.number), QSignalBlocker(self.side), QSignalBlocker(self.position):
            self.number.setValue(n+1)
            self.side.setCurrentIndex(_side(side, rear))
            self.position.setValue(_distance(side, t, rear)*100)
        self.distance.setText(tr("from_top" if side in (LEFT, RIGHT) else "from_left"))
        self.position.setAccessibleName(self.distance.text())
        total = counts(self.draft)
        labels = ["left", "top", "right", "bottom"]
        self.summary.setText("     ·     ".join(f"{tr(k)}  {total[_side(i, rear)]}"
                                               for i, k in enumerate(labels)))
        changed = self.draft != self.initial
        state = "changes" if changed else ("manual" if placement.is_custom(self.original) else "reset")
        self.tag.setText(tr(state))
        self.identify.setEnabled(not self.stale)
        self.identify.setChecked(self.lit)
        self.identify.setText(tr("stop" if self.lit else "identify"))
        self.align.setEnabled(total[side] >= 3)
        self.undo_button.setEnabled(bool(self.history))
        self.reset_button.setEnabled(self.draft != self.base)
        self.apply_button.setEnabled(changed and not self.stale)
        overlap = any(s == side and abs(u - t) < 1e-6 for i, (s,u) in enumerate(self.draft) if i != n)
        alert = tr("changed") if self.stale else self.error or (tr("same") if overlap else "")
        self.instructions.setText(alert or (tr("lit").format(n=n+1) if self.lit else tr("align_help")))
        self.instructions.setStyleSheet("color: #ffc77b;" if alert else "")

    def _remember(self, before):
        if before is not None and before != self.draft:
            self.history = (self.history + [before])[-40:]
            self.error = ""
        self._fields()

    def begin_drag(self, index):
        self.select(index)
        self.before_drag = deepcopy(self.draft)

    def move(self, index, side, value):
        if self.canvas.stretch and self.before_drag:
            original_side, old = self.before_drag[index]
            line = sorted((t, k) for k, (s, t) in enumerate(self.before_drag) if s == original_side)
            if len(line) > 1 and index in (line[0][1], line[-1][1]):
                if side != original_side:
                    return
                start = index == line[0][1]
                fixed = line[-1][0] if start else line[0][0]
                if old == fixed:
                    return
                new = min(value, fixed-.0001) if start else max(value, fixed+.0001)
                factor = (new-fixed)/(old-fixed)
                for t, k in line:
                    self.draft[k] = [side, max(0., min(1., fixed+(t-fixed)*factor))]
                self._fields()
                return
        self.draft[index] = [int(side), float(value)]
        self._fields()

    def end_drag(self):
        self._remember(self.before_drag)
        self.before_drag = None

    def change_side(self, displayed_side):
        before = deepcopy(self.draft)
        rear = self.rear.isChecked()
        side = _side(displayed_side, rear)
        value = _distance(side, self.position.value()/100., rear)
        self.draft[self.selected] = [side, value]
        self._remember(before)

    def change_distance(self, value):
        before = deepcopy(self.draft)
        side = self.draft[self.selected][0]
        self.draft[self.selected] = [side, _distance(side, value / 100., self.rear.isChecked())]
        self._remember(before)

    def even(self):
        before = deepcopy(self.draft)
        side = self.draft[self.selected][0]
        line = sorted((u, i) for i, (s, u) in enumerate(self.draft) if s == side)
        for j, (_, i) in enumerate(line[1:-1], 1):
            self.draft[i] = [side, line[0][0] + (line[-1][0] - line[0][0])*j/(len(line)-1)]
        self._remember(before)

    def reset(self):
        before = self.draft
        self.draft = deepcopy(self.base)
        self._remember(before)

    def undo(self):
        if self.history:
            self.draft = self.history.pop()
            self.error = ""
            self._fields()

    def start_identify(self):
        e = self.engine
        rgb = QColor(self.marker).getRgb()[:3]
        available = (self.isVisible() and self._current() and not self.stale and not e.test
                     and e._color_preview is None and e._zone_preview is self._owned_zone
                     and not e.paused and not e.sleeping and not e.locked and self.cfg["power"]
                     and min(self.cfg["brightness"], self.cfg["brightness_limit"]) > 0)
        # 'strip' with identity mapping addresses the physical wire, even in rear view.
        if available and e.preview_zone("strip", [len(self.draft)], False, 0,
                                        self.cfg["color_order"], [self.selected], rgb=rgb):
            self.error = ""
            self._owned_zone = e._zone_preview
            self.lit = True
        else:
            self.stop_identify()
            self.error = tr("none")
        self._fields()
        self._tick()

    def stop_identify(self):
        if self.lit:
            if self.engine._zone_preview is self._owned_zone:
                self.engine.end_zone_preview()
            self._owned_zone = None
            self.lit = False
            self._fields()
            self._tick()

    def hideEvent(self, event):
        # Alt-Tab and native minimization leave the selection in place.
        # A real hide, close or finished modal session ends our test.
        if not event.spontaneous() and not self.isMinimized():
            self.stop_identify()
        super().hideEvent(event)

    def done(self, result):
        self.timer.stop()
        self.stop_identify()
        super().done(result)

    def apply(self):
        self.stop_identify()
        if not self._current():
            self.stale = True
            self._fields()
            return
        try:
            placement.save(self.cfg, self.engine, self.original, None if self.draft == self.base else self.draft)
        except (ValueError, OSError) as exc:
            self.error = tr("io" if isinstance(exc, OSError) else "changed")
            self._fields()
            return
        self.accept()
