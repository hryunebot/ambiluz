"""Review measured screen and wall colors. Only the enclosing dialog can save."""

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QSlider, QSpinBox, QStyledItemDelegate,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import calibration, i18n
from .color_labels import text as color_name


_LABELS = {
    "color": ("Color", "Цвет", "Колір"),
    "screen": ("Screen", "Экран", "Екран"),
    "wall": ("Wall", "Стена", "Стіна"),
    "before": ("Before", "Было", "Було"),
    "after": ("Now", "Стало", "Стало"),
    "error": ("Error", "Ошибка", "Похибка"),
    "hint": ("Measured error from 0 to 100. Lower is better. Editing does not change the measurement.",
             "Ошибка замера от 0 до 100. Чем меньше, тем лучше. Правки не меняют результат замера.",
             "Похибка вимірювання від 0 до 100. Що менше, то краще. Правки не змінюють вимірювання."),
    "all": ("All", "Все", "Усі"),
    "none": ("None", "Снять", "Зняти"),
    "auto": ("Auto", "Авто", "Авто"),
    "auto_hint": ("Select only colors with a recommendation",
                  "Выбрать только цвета с рекомендацией", "Вибрати лише кольори з порадою"),
    "include": ("Use this color", "Учесть цвет", "Урахувати колір"),
    "delta": ("From original, pp", "К исходному, п. п.", "Від бази, в. п."),
    "warm": ("Warmer", "Теплее", "Тепліше"),
    "cool": ("Cooler", "Холоднее", "Холодніше"),
    "strength": ("Strength", "Сила", "Сила"),
    "manual": ("Manual", "Вручную", "Вручну"),
    "no_advice": ("No suggestion", "Без поправки", "Без поради"),
    "reset": ("Restore suggestion", "Как предложено", "Повернути пораду"),
    "undo": ("Restore original", "Вернуть исходный", "До оригіналу"),
    "empty": ("No samples", "Нет замеров", "Немає вимірів"),
}


def _t(key):
    return _LABELS[key][{"ru": 1, "uk": 2}.get(i18n.current, 0)]


def _button(key, slot):
    button = QPushButton(_t(key))
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    return button


def _number(n):
    return "—" if n is None else f"{n:.1f}"


class _Swatch(QStyledItemDelegate):
    """Keep the measured RGB visible even when Qt highlights the current row."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor("#656979"))
        painter.setBrush(index.data(Qt.UserRole))
        painter.drawRoundedRect(option.rect.adjusted(4, 4, -4, -4), 5, 5)
        painter.restore()


class _SignedSpin(QSpinBox):
    def textFromValue(self, value):
        return f"{value:+d}" if value else "0"


class VideoReport(QWidget):
    """Edits are per anchor. A checkbox determines whether an edit is returned."""

    selectionChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("""
            QFrame#edit { background: #191b25; border: 1px solid #323649; border-radius: 10px; }
            QLabel#summary, QLabel#name { color: #d2c6ff; font-weight: 600; }
            QLabel#delta { color: #b9bdd2; font-size: 9.5pt; }
            QPushButton { padding: 5px 5px; font-size: 9pt; }
            QSpinBox { padding: 3px 5px; font-size: 10pt; }
            QTableWidget { background: #13151e; alternate-background-color: #1a1d29;
                           border: 1px solid #303449; border-radius: 7px; outline: none;
                           selection-background-color: #403666; selection-color: white;
                           font-size: 9.5pt; }
            QTableWidget::indicator { width: 17px; height: 17px; }
            QHeaderView::section { background: #282b3a; color: #c8cbe0; border: none;
                                   padding: 5px 1px; font-size: 9pt; font-weight: 600; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(7)
        bar = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setToolTip(_t("hint"))
        self.count = QLabel()
        self.auto_button = _button("auto", lambda: self._check_rows(self._advised))
        self.auto_button.setToolTip(_t("auto_hint"))
        self.all_button = _button("all", lambda: self._check_rows(self._keys))
        self.none_button = _button("none", lambda: self._check_rows(()))
        bar.addWidget(self.summary, 1)
        for widget in (self.count, self.auto_button, self.all_button, self.none_button):
            bar.addWidget(widget)
        root.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(10)
        self.table = QTableWidget()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.horizontalHeader().setSectionsClickable(False)
        self.table.currentCellChanged.connect(self._refresh)
        self.table.itemChanged.connect(self._refresh)
        body.addWidget(self.table, 1)
        self.editor = self._make_editor()
        body.addWidget(self.editor)
        root.addLayout(body, 1)
        self.set_report({}, {})

    def _make_editor(self):
        box = QFrame()
        box.setObjectName("edit")
        box.setFixedWidth(264)
        form = QVBoxLayout(box)
        form.setContentsMargins(11, 10, 11, 10)
        form.setSpacing(7)
        self.name = QLabel()
        self.name.setObjectName("name")
        self.name.setWordWrap(True)
        form.addWidget(self.name)
        self.include = QCheckBox(_t("include"))
        self.include.toggled.connect(self._include)
        form.addWidget(self.include)
        delta = QLabel(_t("delta"))
        delta.setObjectName("delta")
        form.addWidget(delta)
        channels = QGridLayout()
        channels.setColumnStretch(1, 1)
        self.sliders, self.spins = [], []
        for i, (code, tint, key) in enumerate(zip("RGB", ("#ff9292", "#7edf9c", "#8ebaff"),
                                                ("red_ch", "green_ch", "blue_ch"))):
            title = QLabel(code)
            title.setStyleSheet(f"color: {tint}; font-weight: 600;")
            channels.addWidget(title, i, 0)
            slider = QSlider(Qt.Horizontal)
            slider.setStyleSheet(f"QSlider::sub-page:horizontal {{ background: {tint}; }}")
            spin = _SignedSpin()
            spin.setAlignment(Qt.AlignRight)
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(88)
            for column, control in enumerate((slider, spin), 1):
                control.setAccessibleName(color_name(key))
                control.valueChanged.connect(lambda value, channel=i: self._edit(channel, value))
                channels.addWidget(control, i, column)
            self.sliders.append(slider)
            self.spins.append(spin)
        form.addLayout(channels)
        direction = QHBoxLayout()
        self.warm = _button("warm", lambda: self._nudge(3))
        self.cool = _button("cool", lambda: self._nudge(-3))
        self.warm.setToolTip("R +3   B −3")
        self.cool.setToolTip("R −3   B +3")
        direction.addWidget(self.warm)
        direction.addWidget(self.cool)
        form.addLayout(direction)
        form.addStretch(1)
        self.percent = QLabel()
        self.strength = QSlider(Qt.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setAccessibleName(_t("strength"))
        self.strength.valueChanged.connect(self._scale)
        form.addWidget(self.percent)
        form.addWidget(self.strength)
        self.reset = _button("reset", self._reset)
        form.addWidget(self.reset)
        return box

    def set_report(self, report, original, previous=None):
        """Replace the draft. Only a previous recording supplies comparison data."""
        self._base = calibration.normalize(original)
        self._draft = calibration.normalize(original)
        self._advice = calibration.normalize(report.get("draft"))
        rows = {r["key"]: r for r in report.get("rows", ()) if r.get("key") in self._base}
        usable = {k for k, row in rows.items() if row.get("usable", True)}
        self._keys = sorted(rows, key=lambda k: rows[k]["error"] if k in usable else -1, reverse=True)
        self._advised = {k for k in usable if rows[k]["adjusted"]}
        if previous is not None:
            self._advised.update(k for k in rows if rows[k].get("selected_before_check"))
        self._scale_by_key = {k: 100 for k in self._advised}
        for k in self._advised:
            self._draft[k] = self._advice[k].copy()
        prior = {r["key"]: r["error"] for r in (previous or {}).get("rows", ())
                 if r.get("usable", True) and r["key"] in usable}
        columns = ["color", "screen", "wall"]
        score = _number(report.get("error"))
        if previous is not None:
            columns += ["before", "after"]
            score = f"{_number(previous.get('error'))} → {score}"
        else:
            columns += ["error"]
        self.summary.setText(f"{_t('error')}  {score} / 100" if rows else _t("empty"))
        with QSignalBlocker(self.table):
            self.table.clear()
            self.table.setColumnCount(len(columns))
            self.table.setRowCount(len(self._keys))
            self.table.setHorizontalHeaderLabels([_t(c) for c in columns])
            header = self.table.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.Stretch)
            for column in range(1, len(columns)):
                header.setSectionResizeMode(column, QHeaderView.Fixed)
                self.table.setColumnWidth(column, 80)
                if column in (1, 2):
                    if self.table.itemDelegateForColumn(column) is None:
                        self.table.setItemDelegateForColumn(column, _Swatch(self.table))
                else:
                    self.table.horizontalHeaderItem(column).setToolTip(_t("hint"))
            for i, key in enumerate(self._keys):
                row = rows[key]
                item = QTableWidgetItem(color_name(key))
                item.setToolTip(item.text() if key in self._advised else f"{item.text()} · {_t('no_advice')}")
                item.setCheckState(Qt.Checked if key in self._advised else Qt.Unchecked)
                self.table.setItem(i, 0, item)
                for col, source in enumerate(("screen", "wall"), 1):
                    rgb = [max(0, min(255, round(v))) for v in row[source]]
                    swatch = QTableWidgetItem()
                    color = QColor(*rgb)
                    description = f"{_t(source)}  {color.name().upper()}  ·  RGB {rgb[0]}, {rgb[1]}, {rgb[2]}"
                    swatch.setData(Qt.UserRole, color)
                    swatch.setData(Qt.AccessibleTextRole, description)
                    swatch.setToolTip(description)
                    self.table.setItem(i, col, swatch)
                errors = [row["error"] if key in usable else None]
                if previous is not None:
                    errors.insert(0, prior.get(key))
                for col, error in enumerate(errors, 3):
                    cell = QTableWidgetItem(_number(error))
                    cell.setTextAlignment(Qt.AlignCenter)
                    self.table.setItem(i, col, cell)
            if rows:
                self.table.setCurrentCell(0, 0)
                self.table.scrollToTop()
        self._refresh()

    def selected_key(self):
        """The row being viewed, even if excluded from the resulting profile."""
        row = self.table.currentRow()
        return self._keys[row] if 0 <= row < len(self._keys) else None

    def _checked(self, row):
        return self.table.item(row, 0).checkState() == Qt.Checked

    def selected_profile(self):
        result = calibration.normalize(self._base)
        for row, key in enumerate(self._keys):
            if self._checked(row):
                result[key] = self._draft[key].copy()
        return result

    def _check_rows(self, keys):
        with QSignalBlocker(self.table):
            for row, key in enumerate(self._keys):
                self.table.item(row, 0).setCheckState(Qt.Checked if key in keys else Qt.Unchecked)
        self._refresh()

    def _include(self, checked):
        if self.selected_key() is None:
            return
        with QSignalBlocker(self.table):
            self.table.item(self.table.currentRow(), 0).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self._refresh()

    def _refresh(self):
        key = self.selected_key()
        count = sum(self._checked(i) for i in range(len(self._keys)))
        self.count.setText(f"{count} / {len(self._keys)}")
        self.editor.setEnabled(key is not None)
        for button in (self.auto_button, self.all_button, self.none_button):
            button.setEnabled(bool(self._keys))
        self.name.setText(color_name(key) if key else "—")
        with QSignalBlocker(self.include):
            self.include.setChecked(bool(key) and self._checked(self.table.currentRow()))
        initial = self._base.get(key, [0, 0, 0])
        current = self._draft.get(key, initial)
        for i, base in enumerate(initial):
            for widget in (self.sliders[i], self.spins[i]):
                with QSignalBlocker(widget):
                    widget.setRange(-100 - base, 100 - base)
                    widget.setValue(current[i] - base)
        strength = self._scale_by_key.get(key)
        with QSignalBlocker(self.strength):
            self.strength.setValue(strength or 0)
            self.strength.setEnabled(strength is not None)
        if strength is not None:
            self.percent.setText(f"{_t('strength')}  {strength}%")
        else:
            self.percent.setText(_t("manual" if key in self._advised or current != initial else "no_advice"))
        self.reset.setText(_t("reset" if key in self._advised else "undo"))
        self.selectionChanged.emit()

    def _edit(self, channel, value):
        key = self.selected_key()
        if key:
            self._draft[key][channel] = self._base[key][channel] + value
            self._scale_by_key.pop(key, None)
            self._include(True)

    def _nudge(self, step):
        key = self.selected_key()
        if key:
            r, g, b = self._draft[key]
            self._draft[key] = [min(100, max(-100, r+step)), g, min(100, max(-100, b-step))]
            self._scale_by_key.pop(key, None)
            self._include(True)

    def _scale(self, percent):
        key = self.selected_key()
        if key in self._advised:
            self._scale_by_key[key] = percent
            base = self._base[key]
            scaled = [(b - a) * percent for a, b in zip(base, self._advice[key])]
            delta = [round(v / 100) for v in scaled]
            # If the recommendation holds or reduces total trim, independent
            # rounding of three channels can still introduce one extra point.
            if sum(scaled) <= 0 < sum(delta):
                above = max(range(3), key=lambda i: 100 * delta[i] - scaled[i])
                delta[above] -= 1
            self._draft[key] = [a + d for a, d in zip(base, delta)]
            self._include(True)

    def _reset(self):
        key = self.selected_key()
        if key in self._advised:
            self._scale(100)
        elif key:
            self._draft[key] = self._base[key].copy()
            self._include(False)
