"""Screen presets, independent color sampling and calibration actions."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSlider, QSpinBox, QWidget)

from . import color_labels, i18n, models
from .profiles import (CalibrationError, _commit, apply_calibration, apply_profile,
                       current_profile, model_segments, read_calibration, write_calibration)


LABELS = {
    "ru": {
        "profile": "Профиль экрана", "stable": "Стабильно", "cinema": "Кино",
        "games": "Игры", "manual": "Ручной",
        "stable_note": "Автоформат, сглаживание 10% и защита от мерцания.",
        "cinema_note": "Автоформат для фильмов, сглаживание 35% и защита от мерцания.",
        "games_note": "Весь экран, сглаживание 3%, защита отключена для быстрого отклика.",
        "manual_note": "Сохраняются ваши настройки области экрана, сглаживания и защиты.",
        "sampling": "Зона цвета", "edges": "Края", "anime": "Аниме", "depth": "Глубина",
        "edges_note": "У каждой стороны своя полоса. Для неподвижного фона выберите «Аниме».",
        "anime_note": "У каждой стороны своя полоса глубже в кадре. Удобно при неподвижном фоне.",
        "depth_hint": "Глубина от края к центру. Выбор сохраняется при смене профиля.",
        "sites": "Сайты…", "fallback": "По заголовку", "keywords": "Слова для аниме",
        "empty": "Пусто — без поиска по заголовку", "now": "Сейчас",
        "site": "По сайту", "unknown": "Без правила", "title": "Заголовок",
        "unavailable": "Нет адреса", "pending": "Ожидание", "manual_reason": "Вручную",
        "auto_hint": "Правила для адресной строки активной Opera. «Края» и «Аниме» отключают авто.",
        "auto_note": ("Проверяем только адресную строку активной Opera. Адреса и историю не сохраняем. "
                      "Незнакомый сайт всегда даёт «Края». Поиск по заголовку неточен и доступен только без адреса."),
        "words_hint": ("Только если адрес недоступен. Введите слова через запятую. "
                       "Слова из 3 букв ищутся целиком."),
        "import": "Импорт калибровки…", "export": "Экспорт калибровки…",
        "file": "Калибровка Ambiluz", "confirm": "Применить калибровку?",
        "info": "Проверьте раскладку и предел яркости. Текущая яркость, FPS и подключение сохранятся.",
        "sides": "Слева, сверху, справа, снизу", "offset": "Сдвиг",
        "reverse": "Обратный порядок", "forward": "Прямой порядок",
        "auto": "Авто", "custom": "Своя раскладка", "gamma": "Гамма",
        "limit": "Предел яркости", "trims": "Цветовых поправок", "balance": "Баланс RGB",
        "exported": "Калибровка сохранена.", "imported": "Калибровка применена.",
        "invalid": "Неверный файл калибровки. Проверьте формат JSON и значения.",
        "path": "Выберите обычный локальный файл .json, отличный от настроек программы.",
        "version": "Эта версия файла калибровки не поддерживается.",
        "layout": "Проверьте модель и число диодов на каждой стороне.",
        "too_large": "Файл калибровки превышает 64 КБ.",
        "io": "Не удалось открыть или сохранить файл. Проверьте доступ и место на диске.",
        "changed": "Контроллер изменился. Откройте файл ещё раз.",
    },
    "uk": {
        "profile": "Профіль екрана", "stable": "Стабільно", "cinema": "Кіно",
        "games": "Ігри", "manual": "Вручну",
        "stable_note": "Автоформат, згладжування 10% і захист від мерехтіння.",
        "cinema_note": "Автоформат для фільмів, згладжування 35% і захист від мерехтіння.",
        "games_note": "Увесь екран, згладжування 3%, захист вимкнено для швидкого відгуку.",
        "manual_note": "Зберігаються ваші налаштування області екрана, згладжування й захисту.",
        "sampling": "Зона кольору", "edges": "Краї", "anime": "Аніме", "depth": "Глибина",
        "edges_note": "Кожен бік має свою смугу. Для нерухомого тла виберіть «Аніме».",
        "anime_note": "Кожен бік має свою смугу глибше в кадрі. Зручно для нерухомого тла.",
        "depth_hint": "Глибина від краю до центру. Вибір зберігається під час зміни профілю.",
        "sites": "Сайти…", "fallback": "За заголовком", "keywords": "Слова для аніме",
        "empty": "Порожньо — без пошуку за заголовком", "now": "Зараз",
        "site": "За сайтом", "unknown": "Без правила", "title": "Заголовок",
        "unavailable": "Немає адреси", "pending": "Очікування", "manual_reason": "Вручну",
        "auto_hint": "Правила для адресного рядка активної Opera. «Краї» й «Аніме» вимикають авто.",
        "auto_note": ("Перевіряємо лише адресний рядок активної Opera. Адреси й історію не зберігаємо. "
                      "Невідомий сайт завжди дає «Краї». Пошук за заголовком неточний і діє лише без адреси."),
        "words_hint": ("Лише якщо адреса недоступна. Введіть слова через кому. "
                       "Слова з 3 літер шукаємо цілком."),
        "import": "Імпорт калібрування…", "export": "Експорт калібрування…",
        "file": "Калібрування Ambiluz", "confirm": "Застосувати калібрування?",
        "info": "Перевірте розташування й межу яскравості. Поточні яскравість, FPS і підключення збережуться.",
        "sides": "Зліва, угорі, справа, унизу", "offset": "Зсув",
        "reverse": "Зворотний порядок", "forward": "Прямий порядок",
        "auto": "Авто", "custom": "Власна схема", "gamma": "Гама",
        "limit": "Межа яскравості", "trims": "Колірних поправок", "balance": "Баланс RGB",
        "exported": "Калібрування збережено.", "imported": "Калібрування застосовано.",
        "invalid": "Хибний файл калібрування. Перевірте формат JSON і значення.",
        "path": "Виберіть локальний файл .json, відмінний від налаштувань програми.",
        "version": "Ця версія файлу калібрування не підтримується.",
        "layout": "Перевірте модель і кількість світлодіодів на кожному боці.",
        "too_large": "Розмір файлу калібрування перевищує 64 КБ.",
        "io": "Не вдалося відкрити чи зберегти файл. Перевірте доступ і місце на диску.",
        "changed": "Контролер змінився. Відкрийте файл знову.",
    },
    "en": {
        "profile": "Screen profile", "stable": "Stable", "cinema": "Cinema",
        "games": "Games", "manual": "Manual",
        "stable_note": "Automatic framing, 10% smoothing and flicker protection.",
        "cinema_note": "Automatic framing for films, 35% smoothing and flicker protection.",
        "games_note": "Full screen, 3% smoothing and protection off for faster response.",
        "manual_note": "Keeps your screen area, smoothing and protection settings.",
        "sampling": "Sampling", "edges": "Edges", "anime": "Anime", "depth": "Depth",
        "edges_note": "Each side uses its own strip. Choose Anime for a static background.",
        "anime_note": "Each side samples its own strip farther in, useful when the edges stay still.",
        "depth_hint": "Depth from the edge toward the center. Switching profiles keeps this setting.",
        "sites": "Sites…", "fallback": "Use title", "keywords": "Anime keywords",
        "empty": "Empty skips title matching", "now": "Now",
        "site": "Site rule", "unknown": "No rule", "title": "Title",
        "unavailable": "No address", "pending": "Pending", "manual_reason": "Manual",
        "auto_hint": "Rules for the active Opera address bar. Choose Edges or Anime to turn Auto off.",
        "auto_note": ("Only the active Opera address bar is checked. Addresses and history are never saved. "
                      "Unknown sites always use Edges. Title matching can be inaccurate and only runs without an address."),
        "words_hint": ("Only when the address is unavailable. Separate keywords with commas. "
                       "Three-letter keywords match whole words only."),
        "import": "Import calibration…", "export": "Export calibration…",
        "file": "Ambiluz calibration", "confirm": "Apply calibration?",
        "info": "Check the layout and brightness limit. Current brightness, FPS and connection stay unchanged.",
        "sides": "Left, top, right, bottom", "offset": "Offset",
        "reverse": "Reverse order", "forward": "Forward order",
        "auto": "Auto", "custom": "Custom layout", "gamma": "Gamma",
        "limit": "Brightness limit", "trims": "Color adjustments", "balance": "RGB balance",
        "exported": "Calibration saved.", "imported": "Calibration applied.",
        "invalid": "Invalid calibration. Check the JSON format and values.",
        "path": "Choose a local .json file other than the app settings.",
        "version": "This calibration file version is unsupported.",
        "layout": "Check the model and LED count on each side.",
        "too_large": "The calibration file exceeds 64 KB.",
        "io": "Could not open or save the file. Check permissions and disk space.",
        "changed": "Controller changed. Open the file again.",
    },
}


class ProfilesPanel(QWidget):
    applied = Signal()
    video_requested = Signal()

    def __init__(self, cfg, engine, parent=None):
        super().__init__(parent)
        self.cfg, self.engine = cfg, engine
        self.labels = labels = LABELS.get(i18n.current, LABELS["en"])
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(1, 1)
        self.combo = QComboBox()
        self.combo.setAccessibleName(labels["profile"])
        for name in ("stable", "cinema", "games", "manual"):
            self.combo.addItem(labels[name], name)
        caption = QLabel(labels["profile"])
        caption.setBuddy(self.combo)
        grid.addWidget(caption, 4, 0)
        grid.addWidget(self.combo, 4, 1)
        from .video_labels import tr
        self.video_button = QPushButton(tr("entry"))
        self.video_button.setObjectName("videoCalibration")
        self.video_button.setStyleSheet("""
            QPushButton { background: #39305e; border-color: #7968be; color: #eae5ff; }
            QPushButton:hover { background: #54468b; }
            QPushButton:pressed { background: #30274e; }
            QPushButton:disabled { background: #272933; color: #8e92a6; }
        """)
        self.video_button.clicked.connect(self.video_requested)
        grid.addWidget(self.video_button, 4, 2)
        self.hint = QLabel()
        self.hint.setObjectName("sub")
        self.hint.setWordWrap(True)
        grid.addWidget(self.hint, 5, 0, 1, 3)
        self._build_sampling(grid)
        files = QHBoxLayout()
        files.setSpacing(8)
        self.import_button = QPushButton(labels["import"])
        self.export_button = QPushButton(labels["export"])
        files.addWidget(self.import_button)
        files.addWidget(self.export_button)
        grid.addLayout(files, 6, 0, 1, 3)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.PlainText)
        self.feedback.hide()
        grid.addWidget(self.feedback, 7, 0, 1, 3)
        self.refresh()
        self.combo.currentIndexChanged.connect(self._select)
        self.import_button.clicked.connect(self._import)
        self.export_button.clicked.connect(self._export)

    def _build_sampling(self, grid):
        labels = self.labels
        self.sampling_bar = QWidget()
        controls = QHBoxLayout(self.sampling_bar)
        controls.setContentsMargins(0, 0, 0, 0)
        self.sampling_title = QLabel(labels["sampling"])
        self.sampling_title.setStyleSheet("color: #cbd0e3; font-weight: 600;")
        controls.setSpacing(10)
        controls.addWidget(self.sampling_title)
        segment = QWidget()
        self.segments = segment
        segment.setObjectName("colorMode")
        segment.setAccessibleName(labels["sampling"])
        segment.setStyleSheet("""
            QWidget#colorMode { background: #1b1d28; border: 1px solid #383b4d; border-radius: 10px; }
            QPushButton { background: transparent; color: #c2c6da; border: 1px solid transparent;
                          border-radius: 7px; padding: 4px 12px; }
            QPushButton:hover { background: #303346; color: white; }
            QPushButton:checked { color: #16122b; background: #c2b0ff; font-weight: 600; }
            QPushButton:focus { border-color: #f0e9ff; }
        """)
        choices = QHBoxLayout(segment)
        choices.setContentsMargins(4, 4, 4, 4)
        choices.setSpacing(2)
        controls.addWidget(segment)
        self.sampling = QButtonGroup(self)
        self.edges_button = QPushButton(labels["edges"])
        self.anime_button = QPushButton(labels["anime"])
        self.auto_button = QPushButton(labels["auto"])
        self.modes = {"edges": self.edges_button, "anime": self.anime_button, "auto": self.auto_button}
        for key, button in self.modes.items():
            button.setCheckable(True)
            button.setToolTip(labels["auto_hint" if key == "auto" else key + "_note"])
            self.sampling.addButton(button)
            button.clicked.connect(lambda checked, mode=key: self._set_sampling("sync_sampling", mode))
            choices.addWidget(button)
        self.sites_button = QPushButton(labels["sites"])
        self.sites_button.setStyleSheet("""
            QPushButton { background: #413667; border-color: #8874cd; color: #eeeaff; }
            QPushButton:hover { background: #584995; }
        """)
        self.sites_button.clicked.connect(self._edit_sites)
        controls.addWidget(self.sites_button)
        controls.addStretch(1)
        self.active_label = QLabel()
        self.active_label.setTextFormat(Qt.PlainText)
        self.active_label.setStyleSheet("color: #c6baff; font-weight: 600;")
        controls.addWidget(self.active_label)
        grid.addWidget(self.sampling_bar, 0, 0, 1, 3)
        self.active_timer = QTimer(self)
        self.active_timer.setInterval(500)
        self.active_timer.timeout.connect(self._refresh_active)

        self.title_fallback = QCheckBox(labels["fallback"])
        self.title_fallback.setToolTip(labels["words_hint"])
        self.title_fallback.toggled.connect(lambda enabled: self._set_sampling("title_fallback", enabled))
        self.keywords = QLineEdit()
        self.keywords.setAccessibleName(labels["keywords"])
        self.keywords.setStyleSheet("""
            QLineEdit { background: #232530; border: 1px solid #484360;
                        border-radius: 7px; padding: 5px 8px; }
            QLineEdit:disabled { color: #9296ac; background: #1c1e27; }
        """)
        self.keywords.setMaxLength(512)
        self.keywords.setPlaceholderText(labels["empty"])
        self.keywords.setToolTip(labels["words_hint"])
        self.keywords.editingFinished.connect(self._save_keywords)
        grid.addWidget(self.title_fallback, 1, 0)
        grid.addWidget(self.keywords, 1, 1, 1, 2)

        self.depth_label = QLabel(labels["depth"])
        grid.addWidget(self.depth_label, 2, 0)
        self.depth_controls = QWidget()
        row = QHBoxLayout(self.depth_controls)
        row.setContentsMargins(0, 0, 0, 0)
        self.depth_slider = QSlider(Qt.Horizontal)
        self.depth_slider.setTracking(False)
        self.depth_slider.setMinimumWidth(62)
        self.depth = QSpinBox()
        self.depth.setSuffix("%")
        self.depth.setKeyboardTracking(False)
        for field in (self.depth_slider, self.depth):
            field.setAccessibleName(labels["depth"])
            field.setToolTip(labels["depth_hint"])
            field.setRange(20, 45)
            field.valueChanged.connect(lambda value: self._set_sampling("anime_depth", value))
            row.addWidget(field)
        self.depth_slider.sliderMoved.connect(self._show_depth)
        grid.addWidget(self.depth_controls, 2, 1, 1, 2)
        self.sampling_hint = QLabel()
        self.sampling_hint.setObjectName("sub")
        self.sampling_hint.setWordWrap(True)
        grid.addWidget(self.sampling_hint, 3, 0, 1, 3)

    def take_video_button(self):
        grid = self.layout()
        grid.removeWidget(self.video_button)
        grid.removeWidget(self.combo)
        grid.addWidget(self.combo, 4, 1, 1, 2)
        self._fit_rows()
        return self.video_button

    def take_sampling_bar(self):
        """Let Prism place the same controls above all three tabs."""
        self.layout().removeWidget(self.sampling_bar)
        self._fit_rows()
        return self.sampling_bar

    def _edit_sites(self):
        from .site_dialog import SiteDialog
        dialog = SiteDialog(self.cfg["site_rules"], self)
        try:
            if dialog.exec() == QDialog.Accepted:
                self._set_sampling("site_rules", dialog.selected_rules())
        finally:
            dialog.deleteLater()

    def _save_keywords(self):
        self.keywords.setModified(False)
        self._set_sampling("anime_keywords", self.keywords.text())

    def _refresh_active(self):
        # Only expose an allow-listed effect, never a title or arbitrary text.
        mode = self.cfg["sync_sampling"]
        source = self.labels["now"]
        if mode == "auto":
            mode = getattr(self.engine, "active_sampling", "edges")
            reason = getattr(self.engine, "sampling_reason", None)
            if reason not in ("site", "unknown", "title", "unavailable", "pending", "manual"):
                reason = "unavailable"
            source = self.labels["manual_reason" if reason == "manual" else reason]
        effect = self.labels["anime" if mode == "anime" else "edges"]
        message = f"{source} · {effect}"
        if self.active_label.text() != message:
            self.active_label.setText(message)

    def _show_depth(self, value):
        # While dragging, update the number but commit only on release.
        with QSignalBlocker(self.depth):
            self.depth.setValue(value)

    def _set_sampling(self, key, value):
        if self.cfg[key] == value:
            return
        self.feedback.hide()
        try:
            with self.cfg.lock:
                _commit(self.cfg, {key: value})
        except OSError:
            self._report("io")
            self.refresh()
            return
        self.refresh()
        self.applied.emit()

    def refresh(self):
        name = current_profile(self.cfg)
        if self.combo.currentData() != name:
            old = self.combo.blockSignals(True)
            self.combo.setCurrentIndex(self.combo.findData(name))
            self.combo.blockSignals(old)
        self.hint.setText(self.labels[name + "_note"])
        mode = self.cfg["sync_sampling"]
        self.modes.get(mode, self.edges_button).setChecked(True)
        auto = mode == "auto"
        # Keep the buttons at the same x positions when Auto reveals site rules.
        metrics = self.active_label.fontMetrics()
        widest = max(metrics.horizontalAdvance(self.labels[k]) for k in
                     ("manual_reason", "site", "unknown", "title", "unavailable", "pending"))
        effect = max(metrics.horizontalAdvance(self.labels[k]) for k in ("anime", "edges"))
        reserve = widest + effect + metrics.horizontalAdvance(" · ") + 30
        needed = (self.sampling_title.sizeHint().width() + self.segments.sizeHint().width()
                  + self.sites_button.sizeHint().width() + reserve)
        self.sampling_title.setVisible(needed <= 710)
        self.sites_button.setVisible(auto)
        self.title_fallback.setVisible(auto)
        with QSignalBlocker(self.title_fallback):
            self.title_fallback.setChecked(self.cfg["title_fallback"] is True)
        self.keywords.setVisible(auto)
        self.keywords.setEnabled(auto and self.title_fallback.isChecked())
        if not (self.keywords.hasFocus() and self.keywords.isModified()):
            words = self.cfg["anime_keywords"] or ""
            if words != self.keywords.text():
                self.keywords.setText(words)
                self.keywords.setCursorPosition(0)
        self._refresh_active()
        if auto and not self.active_timer.isActive():
            self.active_timer.start()
        elif not auto:
            self.active_timer.stop()
        depth = self.cfg["anime_depth"]
        depth = depth if type(depth) is int and 20 <= depth <= 45 else 34
        self._show_depth(depth)
        with QSignalBlocker(self.depth_slider):
            self.depth_slider.setValue(depth)
        self.depth_label.setVisible(mode in ("anime", "auto"))
        self.depth_controls.setVisible(mode in ("anime", "auto"))
        self.sampling_hint.setText(self.labels.get(f"{mode}_note", self.labels["edges_note"]))
        self._fit_rows()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rows()

    def _fit_rows(self):
        # QTabWidget can allocate just one line for a wrapped hint. Give the
        # enclosing scroll area the actual height instead of shrinking buttons.
        layout = self.layout()
        if self.width() >= layout.minimumSize().width():
            self.setMinimumHeight(layout.totalHeightForWidth(self.width()))

    def _report(self, code, success=False):
        self.feedback.setStyleSheet("color: #86dfbd;" if success else "color: #ffb98d;")
        self.feedback.setText(self.labels.get(code, self.labels["invalid"]))
        self.feedback.show()
        self._fit_rows()

    def _select(self):
        self.feedback.hide()
        try:
            apply_profile(self.cfg, self.combo.currentData())
        except OSError:
            self._report("io")
            self.refresh()
            return
        self.refresh()
        self.applied.emit()

    def _confirm(self, data):
        labels = self.labels
        model = data["model"]
        if self.cfg["output_type"] != "skydimo":
            model = "custom"
        seg = data["segments"]
        lines = [labels.get(model, model)]
        if model == "auto":
            # The destination controller can differ from the one used for export.
            detected = getattr(self.engine, "detected_model", None)
            seg = None
            if detected in models.MODELS:
                lines[0] += " · " + detected
                seg = model_segments(detected)
        if seg:
            lines.append(f"{labels['sides']}  {' / '.join(map(str, seg))}")
        direction = labels["reverse" if data["reverse"] else "forward"]
        lines.append(f"{direction} · {labels['offset']} {data['offset']} · {data['color_order']}")
        lines.append(f"{labels['balance']}  {' / '.join(map(str, data['wb']))} %")
        lines.append(f"{labels['gamma']} {data['gamma']/10:.1f} · {labels['limit']} {data['brightness_limit']}%")
        trims = data["adjustments"]
        lines.append(f"{labels['trims']}  {sum(any(v) for v in trims.values())}")
        box = QMessageBox(self)
        box.setTextFormat(Qt.PlainText)
        box.setWindowTitle(labels["confirm"])
        box.setText("\n".join(lines))
        box.setInformativeText(labels["info"])
        box.setDetailedText("\n".join(
            f"{color_labels.text(key)}  {v[0]:+d} / {v[1]:+d} / {v[2]:+d}"
            for key, v in trims.items()))
        accept = box.addButton(color_labels.text("apply"), QMessageBox.AcceptRole)
        cancel = box.addButton(color_labels.text("cancel"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() == accept

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.labels["import"], "", self.labels["file"] + " (*.json)")
        if not path:
            return
        try:
            output = self.cfg["output_type"]
            data = read_calibration(path)
            if output != "skydimo" and data["segments"] is None:
                raise CalibrationError("layout")
            if not self._confirm(data):
                return
            if self.cfg["output_type"] != output:
                raise CalibrationError("changed")
            apply_calibration(self.cfg, self.engine, data)
        except CalibrationError as exc:
            self._report(str(exc))
        except OSError:
            self._report("io")
        else:
            self._report("imported", True)
            self.applied.emit()

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, self.labels["export"], "Ambiluz-calibration.json", self.labels["file"] + " (*.json)")
        if not path:
            return
        try:
            write_calibration(Path(path), self.cfg, self.engine)
        except CalibrationError as exc:
            self._report(str(exc))
        except OSError:
            self._report("io")
        else:
            self._report("exported", True)
