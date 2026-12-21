"""Local, staged domain overrides and a separate, read-only rule check."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from . import i18n
from .site_rules import BUILTINS, normalize_domain, match_site


_TEXT = {
    "title": ("Site rules", "Правила для сайтов", "Правила для сайтів"),
    "guide": (
        "Enter a domain without a URL or path. Your choice overrides the built-in mode. "
        "Removing your rule restores the default.",
        "Введите домен без протокола и пути. Ваше правило заменяет встроенное. "
        "Удалите своё правило, чтобы вернуть исходный режим.",
        "Введіть домен без протоколу та шляху. Ваше правило замінює вбудоване. "
        "Видаліть власне правило, щоб повернути початковий режим."),
    "domain": ("Domain", "Домен", "Домен"),
    "built_in": ("Built-in", "Встроено", "Вбудовано"),
    "personal": ("My rule", "Моё правило", "Моє правило"),
    "anime": ("Anime", "Аниме", "Аніме"),
    "edges": ("Edges", "Края", "Краї"),
    "add": ("Add", "Добавить", "Додати"),
    "change": ("Replace", "Заменить", "Замінити"),
    "remove": ("Remove", "Удалить", "Видалити"),
    "check": ("Check", "Проверить", "Перевірити"),
    "check_note": (
        "Check this list locally. Test domains are not saved or contacted.",
        "Проверка по списку на экране. Домен не сохраняется, запросов к сайту нет.",
        "Перевірка за списком на екрані. Домен не зберігається, запитів до сайту немає."),
    "invalid": ("Enter a domain such as example.org", "Нужен домен вида example.org",
                "Потрібен домен на зразок example.org"),
    "bad": ("Invalid domain", "Ошибка домена", "Хибний домен"),
    "unknown": ("Edges · no rule", "Края · без правила", "Краї · без правила"),
    "limit": ("Up to 100 custom rules", "Предел в 100 своих правил", "Межа у 100 власних правил"),
    "count": ("My rules", "Мои правила", "Мої правила"),
    "cancel": ("Cancel", "Отмена", "Скасувати"),
    "apply": ("Apply", "Применить", "Застосувати"),
}


def _t(key):
    return _TEXT[key][{"ru": 1, "uk": 2}.get(i18n.current, 0)]


def _button(key, callback):
    button = QPushButton(_t(key))
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


def _input(label):
    field = QLineEdit()
    field.setAccessibleName(_t(label))
    field.setPlaceholderText("example.org")
    field.setClearButtonEnabled(True)
    return field


def _note(key):
    label = QLabel(_t(key))
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet("color: #b8bdcf;")
    return label


class SiteDialog(QDialog):
    """Keep rules in memory. The caller commits them only on acceptance."""

    def __init__(self, rules, parent=None):
        super().__init__(parent)
        self._rules = dict(rules or {})
        self._pending = False
        self.setWindowTitle(_t("title"))
        self.resize(840, 530)
        self.setStyleSheet("""
            QDialog { background: #101119; }
            QLineEdit { background: #1b1d28; border: 1px solid #42465b; border-radius: 7px; padding: 6px; }
            QLineEdit:focus { border-color: #a58bff; }
            QPushButton:disabled { color: #888ba0; background: #1c1e29; }
            QPushButton#commit { color: white; background: #7051df; border-color: #937cff; }
            QPushButton#commit:hover { background: #8061ef; }
            QTableWidget { background: #151722; alternate-background-color: #1d202c;
                           selection-background-color: #443971; selection-color: white;
                           border: 1px solid #35394d; border-radius: 8px; outline: none; }
            QHeaderView::section { background: #292c3b; color: #c9cde2; padding: 6px; border: none; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)
        root.addWidget(_note("guide"))
        edit = QHBoxLayout()
        self.domain = _input("domain")
        self.mode = QComboBox()
        self.mode.setAccessibleName(_t("personal"))
        for mode in ("anime", "edges"):
            self.mode.addItem(_t(mode), mode)
        self.add = _button("add", self._put)
        self.remove = _button("remove", self._remove)
        edit.addWidget(self.domain, 1)
        for widget in (self.mode, self.add, self.remove):
            edit.addWidget(widget)
        root.addLayout(edit)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([_t(key) for key in ("domain", "built_in", "personal")])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        root.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        root.addWidget(self.status)
        root.addWidget(_note("check_note"))
        check = QHBoxLayout()
        self.probe = _input("check")
        self.check = _button("check", self._check)
        self.check_result = QLabel("—")
        self.check_result.setStyleSheet("color: #c8bcff; font-weight: 600;")
        self.check_result.setAlignment(Qt.AlignCenter)
        self.check_result.setWordWrap(True)
        check.addWidget(self.probe, 4)
        check.addWidget(self.check)
        check.addWidget(self.check_result, 3)
        root.addLayout(check)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.cancel = _button("cancel", self.reject)
        self.apply = _button("apply", self.accept)
        self.apply.setObjectName("commit")
        actions.addWidget(self.cancel)
        actions.addWidget(self.apply)
        root.addLayout(actions)
        self.table.currentCellChanged.connect(self._select)
        self.table.cellClicked.connect(self._select)
        self.domain.textChanged.connect(self._edited)
        self.mode.currentIndexChanged.connect(self._edited)
        self.domain.returnPressed.connect(self._put)
        self.probe.returnPressed.connect(self._check)
        self.probe.textChanged.connect(lambda: self.check_result.setText("—"))
        self._populate()

    def selected_rules(self):
        return self._rules.copy()

    def _populate(self, selected=None):
        # A replacement remains next to its built-in value, not a duplicate row.
        hosts = sorted(self._rules) + sorted(BUILTINS.keys() - self._rules.keys())
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
            self.table.setRowCount(len(hosts))
            for i, host in enumerate(hosts):
                domain = QTableWidgetItem(host)
                domain.setToolTip(host)
                self.table.setItem(i, 0, domain)
                for col, rules in ((1, BUILTINS), (2, self._rules)):
                    value = QTableWidgetItem(_t(rules[host]) if host in rules else "—")
                    value.setTextAlignment(Qt.AlignCenter)
                    self.table.setItem(i, col, value)
            if selected in hosts:
                self.table.setCurrentCell(hosts.index(selected), 0)
                self.table.scrollToItem(self.table.currentItem())
        self._select()
        if self.check_result.text() != "—":
            self._check()

    def _select(self):
        item = self.table.item(self.table.currentRow(), 0)
        host = item.text() if item else ""
        mode = self._rules.get(host, BUILTINS.get(host, "anime"))
        with QSignalBlocker(self.domain), QSignalBlocker(self.mode):
            self.domain.setText(host)
            self.domain.setCursorPosition(0)
            self.mode.setCurrentIndex(self.mode.findData(mode))
        self._pending = False
        self._update_actions(host)

    def _edited(self):
        self._pending = bool(self.domain.text().strip())
        try:
            host = normalize_domain(self.domain.text())
        except ValueError:
            host = ""
        self._update_actions(host)

    def _update_actions(self, host):
        self.add.setText(_t("change" if host in self._rules or host in BUILTINS else "add"))
        self.remove.setEnabled(host in self._rules)
        self.status.setStyleSheet("color: #b8bdcf;")
        self.status.setText(f"{_t('count')}  {len(self._rules)} / 100")

    def _put(self):
        try:
            host = normalize_domain(self.domain.text())
        except ValueError:
            self._error("invalid")
            return False
        if host not in self._rules and len(self._rules) >= 100:
            self._error("limit")
            return False
        self._rules[host] = self.mode.currentData()
        self._populate(host)
        return True

    def _error(self, key):
        self.status.setStyleSheet("color: #ffbc85;")
        self.status.setText(_t(key))
        self.domain.setFocus()

    def _remove(self):
        try:
            host = normalize_domain(self.domain.text())
        except ValueError:
            return
        self._rules.pop(host, None)
        self._populate(host)

    def _check(self):
        try:
            host = normalize_domain(self.probe.text())
            mode = match_site(host, self._rules)
        except ValueError:
            self.check_result.setText(_t("bad"))
            return
        self.check_result.setText(_t(mode or "unknown"))

    def accept(self):
        if self._pending and not self._put():
            return
        super().accept()
