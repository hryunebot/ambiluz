"""Draft-only setup wizard. The strip is addressed only by explicit test actions."""

from copy import deepcopy

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout,
    QLabel, QProgressBar, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from . import capture, i18n, models
from .layout import Layout


_LABELS = {
    "title": ("Strip setup", "Настройка ленты", "Налаштування стрічки"),
    "display": ("Screen", "Экран", "Екран"),
    "geometry": ("LED layout", "Расположение диодов", "Розташування діодів"),
    "test": ("Check the wiring", "Проверка подключения", "Перевірка підключення"),
    "color": ("White balance and limits", "Баланс белого и лимиты", "Баланс білого й обмеження"),
    "summary": ("Review settings", "Проверка настроек", "Перевірка налаштувань"),
    "back": ("Back", "Назад", "Назад"),
    "next": ("Next", "Далее", "Далі"),
    "cancel": ("Cancel", "Отмена", "Скасувати"),
    "apply": ("Apply", "Применить", "Застосувати"),
    "left": ("Left", "Слева", "Ліворуч"),
    "top": ("Top", "Сверху", "Угорі"),
    "right": ("Right", "Справа", "Праворуч"),
    "bottom": ("Bottom", "Снизу", "Унизу"),
    "bl": ("Bottom left", "Снизу слева", "Знизу ліворуч"),
    "tl": ("Top left", "Сверху слева", "Згори ліворуч"),
    "tr": ("Top right", "Сверху справа", "Згори праворуч"),
    "br": ("Bottom right", "Снизу справа", "Знизу праворуч"),
    "cw": ("Clockwise", "По часовой стрелке", "За годинниковою стрілкою"),
    "ccw": ("Counterclockwise", "Против часовой стрелки", "Проти годинникової стрілки"),
    "forward": ("Left to right", "Слева направо", "Зліва направо"),
    "reverse": ("Right to left", "Справа налево", "Справа наліво"),
    "monitor": ("Choose the screen to sync with.", "Выберите экран для синхронизации.", "Виберіть екран для синхронізації."),
    "primary": ("Windows primary screen", "Основной экран Windows", "Головний екран Windows"),
    "keep": ("Keep current source", "Оставить текущий источник", "Залишити поточне джерело"),
    "refresh": ("Refresh list", "Обновить список", "Оновити список"),
    "none": ("No display detected. Refresh the list.", "Нет доступных экранов. Обновите список.",
             "Немає доступних екранів. Оновіть список."),
    "demo": ("Demo · Changes stay in memory. The screen and strip are simulated.",
             "Демо · Настройки останутся в памяти. Экран и лента виртуальные.",
             "Демо · Налаштування залишаться в пам’яті. Екран і стрічка віртуальні."),
    "draft": ("Settings stay unchanged until you apply. Test lights are temporary.",
              "Настройки сохранятся только после подтверждения. Тестовая подсветка временная.",
              "Налаштування збережуться лише після підтвердження. Тестове підсвічування тимчасове."),
    "manual": ("Count LEDs as seen from the front. Enter zero for a missing side.",
               "Смотрите на экран спереди. Укажите 0 там, где нет диодов.",
               "Дивіться на екран спереду. Вкажіть 0 там, де немає діодів."),
    "detect": ("Use detected model", "Подставить по модели", "Взяти з моделі"),
    "waiting": ("Model not detected yet. Retry or enter the LED counts manually.",
                "Модель ещё не определена. Повторите или введите число диодов вручную.",
                "Модель ще не визначено. Повторіть або введіть кількість діодів вручну."),
    "start": ("First corner", "Начальный угол", "Початковий кут"),
    "direction": ("Direction", "Направление", "Напрямок"),
    "shift": ("LEDs past corner", "Сдвиг от угла", "Зсув від кута"),
    "order": ("Color order", "Порядок цветов", "Порядок кольорів"),
    "missing": ("Enter at least one LED.", "Укажите хотя бы один диод.", "Вкажіть хоча б один діод."),
    "test_hint": ("Select a side or a physical LED number. The ring marks the first LED on the wire.",
                  "Выберите сторону или номер диода на проводе. Кольцом отмечен первый диод.",
                  "Виберіть сторону або номер діода на дроті. Кільцем позначено перший діод."),
    "test_order": ("If colors differ, go back and change the color order.",
                   "Если цвет отличается, вернитесь и смените порядок цветов.",
                   "Якщо колір відрізняється, поверніться та змініть порядок кольорів."),
    "white": ("White", "Белый", "Білий"),
    "one": ("Light one LED", "Подсветить диод", "Підсвітити діод"),
    "stop": ("Stop test", "Остановить тест", "Зупинити тест"),
    "red": ("Red", "Красный", "Червоний"),
    "green": ("Green", "Зелёный", "Зелений"),
    "blue": ("Blue", "Синий", "Синій"),
    "warm": ("Warm white", "Тёплый белый", "Теплий білий"),
    "unavailable": ("Test unavailable. Check the LED count, connection and power.",
                    "Тест недоступен. Проверьте число диодов, подключение и питание.",
                    "Тест недоступний. Перевірте кількість діодів, підключення та живлення."),
    "gamma": ("Gamma", "Гамма", "Гама"),
    "limit": ("Brightness cap", "Предел яркости", "Межа яскравості"),
    "balance": ("Channel gains set white balance. The cap limits output without changing the brightness slider or saved color trims.",
                "Каналы RGB задают баланс белого. Ограничение сохранит текущее положение ползунка яркости и цветокоррекцию.",
                "Канали RGB задають баланс білого. Обмеження збереже поточне положення повзунка яскравості та корекцію кольорів."),
    "error": ("Couldn't save. Check the active output and write permissions.",
              "Не удалось сохранить. Проверьте активный выход и права на запись.",
              "Не вдалося зберегти. Перевірте активний вихід і права на запис."),
    "changed": ("Display list changed. Choose the screen again.",
                "Список экранов изменился. Выберите экран ещё раз.",
                "Список екранів змінився. Виберіть екран ще раз."),
}

SIDES = ("left", "top", "right", "bottom")
CORNERS = ("bl", "tl", "tr", "br")
COLORS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 190, 125))
COLOR_NAMES = ("red", "green", "blue", "warm")
PAGES = ("display", "geometry", "test", "color", "summary")
KEEP = -2


def _t(key):
    return _LABELS[key][{"ru": 1, "uk": 2}.get(i18n.current, 0)]


def model_counts(name):
    """Convert model segments to editable screen sides, including split linear strips."""
    descriptor = models.lookup(name)
    if not descriptor:
        return None
    kind, segments = descriptor
    if kind == "strip":
        return [0, sum(segments), 0, 0]
    if kind == "sides2":
        return [segments[0], 0, segments[1], 0]
    return (list(segments) + [0])[:4]


def wire_starts(counts, reverse):
    """Each reachable starting corner maps to (wire offset, length of first side).

    Layout reverses the logical array *before* rotating it. For example, a
    reversed three-sided strip at offset zero starts at the bottom right.
    Missing sides have no outgoing LED and cannot be selected as a start.
    """
    starts = {}
    offset = 0
    for side in (range(3, -1, -1) if reverse else range(4)):
        length = counts[side]
        if length:
            corner = CORNERS[(side + int(reverse)) % 4]
            starts[corner] = (offset, length)
            offset += length
    return starts


def _note(key):
    label = QLabel(_t(key))
    label.setWordWrap(True)
    label.setStyleSheet("color: #b9bed4")
    return label


def _button(key, method):
    button = QPushButton(_t(key))
    button.setAutoDefault(False)
    button.clicked.connect(method)
    return button


def _spin(lo, hi, value):
    field = QSpinBox()
    field.setRange(lo, hi)
    field.setValue(value)
    field.setKeyboardTracking(False)
    return field


class _Map(QWidget):
    """Draw the draft, not a capture of the selected screen."""

    def __init__(self):
        super().__init__()
        self.strip = None
        self.indices = []
        self.rgb = (255, 255, 255)
        self.setMinimumSize(245, 180)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = min(self.width() - 38, (self.height() - 38) * 1.7)
        h = w / 1.7
        box = QRectF((self.width() - w)/2, (self.height() - h)/2, w, h)
        painter.setBrush(QColor("#10121c"))
        painter.setPen(QPen(QColor("#3e4258"), 1))
        painter.drawRoundedRect(box.adjusted(8, 8, -8, -8), 9, 9)
        strip = self.strip
        if strip and strip.n:
            dots = [QPointF(box.left()+x*w, box.top()+y*h) for x, y in strip.pos]
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#777f9d"))
            for pt in dots:
                painter.drawEllipse(pt, 2.4, 2.4)
            painter.setBrush(QColor(*self.rgb))
            for i in self.indices:
                painter.drawEllipse(dots[i], 4.0, 4.0)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#beafff"), 2))
            painter.drawEllipse(dots[int(strip.perm[0])], 7.0, 7.0)
            painter.setPen(QColor("#e8e5ff"))
            painter.drawText(box, Qt.AlignCenter, f"{strip.n} LED")
        painter.end()


class Wizard(QDialog):
    def __init__(self, cfg, engine, parent=None):
        super().__init__(parent)
        self.cfg, self.engine = cfg, engine
        self.demo = getattr(engine, "demo", False) is True
        self.output = cfg["output_type"]
        self.detected = engine.detected_model if self.output == "skydimo" else None
        self._previewing = False
        self._single = False
        self._use_detected = False
        self.setWindowTitle(_t("title"))
        self.setModal(True)
        self.resize(990, 530)
        self.setStyleSheet("""
            QDialog { background: #101119; }
            QLabel#stage { color: #edeaff; font-size: 15pt; font-weight: 600; }
            QLabel#notice { color: #ffcd83; }
            QProgressBar { border: none; background: #313345; border-radius: 3px; }
            QProgressBar::chunk { background: #9882ff; border-radius: 3px; }
            QPushButton#forward { background: #7051df; color: white; font-weight: 600; }
            QPushButton#forward:hover { background: #8164ea; }
            QPushButton:disabled, QPushButton#forward:disabled { background: #1c1d26; color: #878ba0; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        self.heading = QLabel()
        self.heading.setObjectName("stage")
        self.progress = QProgressBar()
        self.progress.setRange(0, len(PAGES))
        self.progress.setFixedHeight(6)
        self.progress.setTextVisible(False)
        root.addWidget(self.heading)
        root.addWidget(self.progress)
        body = QHBoxLayout()
        body.setSpacing(20)
        diagram = QVBoxLayout()
        self.map = _Map()
        diagram.addWidget(self.map, 1)
        self.output_label = QLabel()
        self.output_label.setWordWrap(True)
        self.output_label.setAlignment(Qt.AlignCenter)
        self.output_label.setTextFormat(Qt.PlainText)
        diagram.addWidget(self.output_label)
        diagram.addStretch(0)
        body.addLayout(diagram, 2)
        self.pages = QStackedWidget()
        for builder in (self._screen_page, self._geometry_page, self._test_page,
                        self._color_page, self._review_page):
            self.pages.addWidget(builder())
        body.addWidget(self.pages, 3)
        root.addLayout(body, 1)
        self.notice = QLabel()
        self.notice.setObjectName("notice")
        self.notice.setWordWrap(True)
        self.notice.hide()
        root.addWidget(self.notice)
        nav = QHBoxLayout()
        self.cancel_button = _button("cancel", self.reject)
        self.back_button = _button("back", lambda: self._go(self.pages.currentIndex() - 1))
        self.next_button = _button("next", self._advance)
        self.next_button.setObjectName("forward")
        nav.addWidget(self.cancel_button)
        nav.addStretch(1)
        nav.addWidget(self.back_button)
        nav.addWidget(self.next_button)
        root.addLayout(nav)
        self._rebuild(use_saved=True)
        self._go(0)

    def _screen_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addStretch()
        v.addWidget(_note("monitor"))
        self.monitor = QComboBox()
        self.monitor.setAccessibleName(_t("display"))
        v.addWidget(self.monitor)
        if not self.demo:
            v.addWidget(_button("refresh", self._populate_monitors), 0, Qt.AlignLeft)
        v.addSpacing(16)
        v.addWidget(_note("demo" if self.demo else "draft"))
        v.addStretch()
        self._populate_monitors()
        self.monitor.currentIndexChanged.connect(self._sync_page)
        return page

    def _populate_monitors(self):
        if self.demo:
            self.screens = [("DEMO", 0, 0, 160, 66, True)]
            self.monitor.clear()
            self.monitor.addItem("DEMO · 160 × 66", -1)
            self.monitor.setEnabled(False)
            self.original_monitor = -1
            return
        try:
            self.screens = capture.monitors()
        except OSError:
            self.screens = []
        self.monitor.clear()
        self.monitor.addItem(_t("primary"), -1)
        idx = self.cfg["monitor"]
        source = self.cfg["capture_source"] or "monitor"
        display = self.cfg["capture_display"]
        if display:
            idx = next((i for i, m in enumerate(self.screens) if m[0] == display), KEEP)
        if source != "monitor" or idx < -1 or idx >= len(self.screens):
            self.monitor.addItem(_t("keep"), KEEP)
            idx = KEEP
        for i, (name, x, y, width, height, primary) in enumerate(self.screens):
            tag = "  ★" if primary else ""
            self.monitor.addItem(f"{i+1} · {name.split(chr(92))[-1]} · {width} × {height}{tag}", i)
        self.monitor.setCurrentIndex(self.monitor.findData(idx))
        self.original_monitor = idx
        if hasattr(self, "next_button"):
            self._sync_page()

    def _geometry_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_note("manual"))
        controls = QGridLayout()
        self.counts = []
        if self.output == "skydimo":
            model = self.detected if self.cfg["model"] == "auto" else self.cfg["model"]
            values = self.cfg["custom_segments"] if model == "custom" else model_counts(model)
        else:
            values = self.cfg["generic_segments"]
        if not (isinstance(values, (list, tuple)) and len(values) == 4 and
                all(type(v) is int and 0 <= v <= 300 for v in values)):
            values = [0, 0, 0, 0]
        self.initial_counts = list(values)
        for side, (key, value) in enumerate(zip(SIDES, self.initial_counts)):
            field = _spin(0, 300, value)
            field.setAccessibleName(_t(key))
            self.counts.append(field)
            row, col = divmod(side, 2)
            controls.addWidget(QLabel(_t(key)), row, col * 2)
            controls.addWidget(field, row, col * 2 + 1)
            field.valueChanged.connect(self._counts_changed)
        v.addLayout(controls)
        self.detect_button = _button("detect", self._restore_model)
        self.detect_button.setVisible(self.output == "skydimo")
        v.addWidget(self.detect_button, 0, Qt.AlignLeft)
        form = QFormLayout()
        self.direction = QComboBox()
        self.direction.addItems([_t("cw"), _t("ccw")])
        self.direction.setCurrentIndex(int(bool(self.cfg["reverse"])))
        self.corner = QComboBox()
        self.shift = _spin(0, 0, 0)
        self.order = QComboBox()
        self.order.addItems(["RGB", "GRB", "BRG", "RBG", "GBR", "BGR"])
        self.order.setCurrentText(self.cfg["color_order"])
        for key, obj in (("direction", self.direction), ("start", self.corner),
                         ("shift", self.shift), ("order", self.order)):
            obj.setAccessibleName(_t(key))
            form.addRow(_t(key), obj)
        v.addLayout(form)
        v.addStretch()
        self.direction.currentIndexChanged.connect(self._rebuild)
        self.corner.currentIndexChanged.connect(self._update_shift)
        self.shift.valueChanged.connect(self._update_map)
        self.order.currentIndexChanged.connect(self._update_map)
        return page

    def _test_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_note("test_hint"))
        buttons = QGridLayout()
        self.side_buttons = []
        for i, key in enumerate(SIDES):
            button = _button(key, lambda checked=False, side=i: self._show_side(side))
            button.setText(f"{_t(key)} · {_t(COLOR_NAMES[i])}")
            self.side_buttons.append(button)
            buttons.addWidget(button, *divmod(i, 2))
        v.addLayout(buttons)
        row = QHBoxLayout()
        self.led = _spin(1, 1, 1)
        self.led.setPrefix("LED #")
        self.led.setAccessibleName(_t("one"))
        self.led.valueChanged.connect(self._number_changed)
        self.led_color = QComboBox()
        self.led_color.setAccessibleName("RGB")
        self.led_color.addItem(_t("white"), (255, 255, 255))
        for label, rgb in zip(COLOR_NAMES[:3], COLORS[:3]):
            self.led_color.addItem(_t(label), rgb)
        self.led_color.currentIndexChanged.connect(self._number_changed)
        self.one_button = _button("one", self._show_one)
        row.addWidget(self.led, 1)
        row.addWidget(self.led_color)
        row.addWidget(self.one_button)
        v.addLayout(row)
        self.stop_button = _button("stop", self._stop)
        v.addWidget(self.stop_button)
        v.addWidget(_note("test_order"))
        v.addStretch()
        return page

    def _color_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_note("balance"))
        form = QFormLayout()
        self.channels = []
        for i, key in enumerate(("wb_r", "wb_g", "wb_b")):
            field = _spin(0, 100, self.cfg[key])
            field.setSuffix(" %")
            field.setAccessibleName(_t(COLOR_NAMES[i]))
            self.channels.append(field)
            form.addRow(_t(COLOR_NAMES[i]), field)
        self.gamma = QDoubleSpinBox()
        self.gamma.setDecimals(1)
        self.gamma.setRange(0.5, 3.0)
        self.gamma.setSingleStep(0.1)
        self.gamma.setValue(self.cfg["sync_gamma"] / 10)
        self.gamma.setAccessibleName(_t("gamma"))
        form.addRow(_t("gamma"), self.gamma)
        self.limit = _spin(1, 100, self.cfg["brightness_limit"] or 100)
        self.limit.setSuffix(" %")
        self.limit.setAccessibleName(_t("limit"))
        form.addRow(_t("limit"), self.limit)
        v.addLayout(form)
        v.addStretch()
        return page

    def _review_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.summary)
        v.addWidget(_note("demo" if self.demo else "draft"))
        return page

    def _counts(self):
        return [field.value() for field in self.counts]

    def _counts_changed(self):
        self._use_detected = False
        self._rebuild()

    def _restore_model(self):
        self.detected = self.engine.detected_model
        counts = model_counts(self.detected)
        if not counts:
            self._message("waiting")
            return
        for field, value in zip(self.counts, counts):
            with QSignalBlocker(field):
                field.setValue(value)
        self._use_detected = True
        self._rebuild()

    def _rebuild(self, *args, use_saved=False):
        counts = self._counts()
        reverse = bool(self.direction.currentIndex())
        linear = bool(counts[1] and sum(counts) == counts[1])
        self.direction.setItemText(0, _t("forward" if linear else "cw"))
        self.direction.setItemText(1, _t("reverse" if linear else "ccw"))
        self.starts = wire_starts(counts, reverse)
        corner = self.corner.currentData()
        if use_saved and self.starts:
            offset = self.cfg["offset"] % sum(counts)
            corner = next(k for k, (base, length) in self.starts.items() if base <= offset < base + length)
        with QSignalBlocker(self.corner):
            self.corner.clear()
            for key in self.starts:
                self.corner.addItem(_t(key), key)
            if corner in self.starts:
                self.corner.setCurrentIndex(self.corner.findData(corner))
        if use_saved and self.starts:
            base, length = self.starts[corner]
            with QSignalBlocker(self.shift):
                self.shift.setMaximum(length - 1)
                self.shift.setValue(offset - base)
        self._update_shift()
        if self.pages.currentIndex() == 1:
            self._sync_page()

    def _update_shift(self):
        base, length = self.starts.get(self.corner.currentData(), (0, 1))
        with QSignalBlocker(self.shift):
            self.shift.setMaximum(length - 1)
        self.shift.setEnabled(length > 1)
        self._update_map()

    def _geometry(self):
        counts = self._counts()
        if not sum(counts):
            raise ValueError("Empty LED layout")
        kind, segments = models.custom_kind(counts)
        reverse = bool(self.direction.currentIndex())
        offset = self.starts[self.corner.currentData()][0] + self.shift.value()
        saved = self.cfg["offset"]
        if saved % sum(counts) == offset:
            offset = saved
        return kind, segments, reverse, offset, self.order.currentText()

    def _update_map(self):
        if self._previewing:
            self._stop()
        self.map.strip = Layout(*self._geometry()[:4]) if self.starts else None
        output = {"skydimo": "Skydimo", "wled": "WLED", "adalight": "Adalight"}.get(self.output, self.output)
        if self.detected:
            output += f" · {self.detected}"
        self.output_label.setText(output + "\n" + "  /  ".join(str(n) for n in self._counts()))
        self.map.update()

    def _show_side(self, side):
        if self.map.strip is None:
            return
        self._single = False
        indices = [i for i, zone in enumerate(self.map.strip.side) if zone == side]
        if indices:
            self._preview(indices, COLORS[side])

    def _number_changed(self):
        if self._single:
            self._show_one()

    def _show_one(self):
        if self.map.strip is None:
            return
        self._single = True
        logical = int(self.map.strip.perm[self.led.value() - 1])
        self._preview([logical], tuple(self.led_color.currentData()))

    def _preview(self, indices, rgb):
        if self.pages.currentIndex() != 2 or not self.isVisible():
            return
        self._previewing = True
        try:
            ok = self.engine.preview_zone(*self._geometry(), indices, rgb=rgb)
        except (ValueError, OSError):
            ok = False
        if ok is False:
            self._stop()
            self._message("unavailable")
            return
        self._message()
        self.stop_button.setEnabled(True)
        self.map.indices, self.map.rgb = indices, rgb
        self.map.update()

    def _stop(self):
        if self._previewing:
            self._previewing = False
            self.engine.end_zone_preview()
        self._single = False
        self.stop_button.setEnabled(False)
        self.map.indices = []
        self.map.update()

    def _message(self, key=None):
        self.notice.setText(_t(key) if key else "")
        self.notice.setVisible(bool(key))

    def _go(self, index):
        if not 0 <= index < len(PAGES):
            return
        self._stop()
        self.pages.setCurrentIndex(index)
        self._sync_page()

    def _sync_page(self):
        index = self.pages.currentIndex()
        self.heading.setText(f"{index + 1} / {len(PAGES)}   ·   {_t(PAGES[index])}")
        self.progress.setValue(index + 1)
        self.back_button.setEnabled(index > 0)
        self.next_button.setText(_t("apply" if index == 4 else "next"))
        problem = None
        if index == 0 and not self.screens and self.monitor.currentData() != KEEP:
            problem = "none"
        elif index == 1 and not self.starts:
            problem = "missing"
        elif index == 2:
            counts = self._counts()
            for field, n in zip(self.side_buttons, counts):
                field.setEnabled(n > 0)
            self.led.setMaximum(sum(counts))
        elif index == 4:
            counts = "  ·  ".join(f"{_t(k)} {n}" for k, n in zip(SIDES, self._counts()))
            gains = " / ".join(str(field.value()) for field in self.channels)
            self.summary.setText("\n\n".join([
                self.monitor.currentText(), counts,
                f"{self.corner.currentText()}  +{self.shift.value()}   ·   {self.direction.currentText()}",
                f"{_t('order')}   {self.order.currentText()}",
                f"RGB   {gains} %   ·   {_t('gamma')} {self.gamma.text()}",
                f"{_t('limit')}   {self.limit.value()} %",
            ]))
        self.next_button.setEnabled(not problem)
        self._message(problem)

    def _advance(self):
        index = self.pages.currentIndex()
        if index == len(PAGES) - 1:
            self.accept()
        else:
            self._go(index + 1)

    def _settings(self):
        counts = self._counts()
        _, _, reverse, offset, order = self._geometry()
        values = dict(reverse=reverse, offset=offset, color_order=order,
                      sync_gamma=round(self.gamma.value() * 10), brightness_limit=self.limit.value())
        values.update(zip(("wb_r", "wb_g", "wb_b"), (field.value() for field in self.channels)))
        if self.output == "skydimo":
            if self._use_detected:
                if self.detected != self.engine.detected_model or counts != model_counts(self.detected):
                    raise ValueError("Detected model changed")
                values["model"] = "auto"
            elif counts != self.initial_counts:
                values.update(model="custom", custom_segments=counts)
        elif counts != self.initial_counts:
            values["generic_segments"] = counts
        monitor = self.monitor.currentData()
        if monitor != KEEP and monitor != self.original_monitor:
            values.update(monitor=monitor, capture_source="monitor",
                          capture_display=self.screens[monitor][0] if monitor >= 0 else "")
        return {key: value for key, value in values.items() if self.cfg[key] != value}

    def accept(self):
        if self.pages.currentIndex() != len(PAGES) - 1 or not self.isVisible():
            return
        self._stop()
        selected = self.monitor.currentData()
        if selected >= 0 and selected != self.original_monitor:
            try:
                screens = capture.monitors()
            except OSError:
                screens = []
            if selected >= len(screens) or screens[selected][0] != self.screens[selected][0]:
                self._populate_monitors()
                self._go(0)
                self._message("changed")
                return
        try:
            changes = self._settings()
            with self.cfg.lock:
                if self.output != self.cfg["output_type"]:
                    raise ValueError("Output changed")
                generic = "generic_segments" in changes
                if generic:
                    self.engine._validate_output({**self.cfg.data, **changes})
                previous = {k: deepcopy(self.cfg[k]) for k in changes}
                dirty = self.cfg.dirty
                saved = False
                try:
                    for k, value in changes.items():
                        self.cfg.set(k, value)
                    if self.cfg.save() is False:
                        raise OSError("Profile was not saved")
                    saved = True
                    if generic:
                        self.engine.set_output({"generic_segments": changes["generic_segments"]})
                except (ValueError, OSError):
                    for k, value in previous.items():
                        self.cfg.set(k, value)
                    if saved:
                        self.cfg.save()
                    else:
                        self.cfg.dirty = dirty
                    raise
        except (ValueError, OSError):
            self._message("error")
            return
        if any(k in changes for k in ("monitor", "capture_source", "capture_display")):
            self.engine.restart_capture()
        super().accept()

    def hideEvent(self, event):
        self._stop()
        super().hideEvent(event)

    def done(self, result):
        self._stop()
        super().done(result)
