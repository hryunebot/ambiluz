"""Explicit controller selection. Draft values never open a port or send data."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from . import i18n
from .outputs import BAUD_RATES


LABELS = {
    "en": {
        "controller": "Controller", "apply": "Apply", "baud": "Baud rate",
        "layout": "Enter the LED count for each side. For one strip, use the top only.",
        "manual": "Set at least one LED.",
        "usb": "Enter the controller’s COM port and select its baud rate.",
        "lan": "Only LED colors go to the selected local address over UDP 4048.",
        "port_error": "Enter a COM port such as COM7 and check the baud rate.",
        "ip_error": "Enter the WLED device’s private IPv4 address, without a port.",
        "saved": "Output selected",
    },
    "es": {
        "controller": "Controlador", "apply": "Aplicar", "baud": "Baudios",
        "layout": "Indica los LED por lado. Para una sola tira, usa solo el lado superior.",
        "manual": "Indica al menos un LED.",
        "usb": "Introduce el puerto COM del controlador y elige la velocidad.",
        "lan": "Solo se envían los colores de los LED a la dirección local elegida por UDP 4048.",
        "port_error": "Introduce un puerto como COM7 y comprueba la velocidad.",
        "ip_error": "Introduce la dirección IPv4 privada de WLED sin el puerto.",
        "saved": "Salida seleccionada",
    },
    "ru": {
        "controller": "Контроллер", "apply": "Применить", "baud": "Бод",
        "layout": "Укажите число диодов по сторонам. Для одной полосы заполните только верх.",
        "manual": "Укажите хотя бы один диод.",
        "usb": "Укажите COM-порт контроллера и выберите скорость передачи.",
        "lan": "На выбранный адрес в локальной сети уходят только цвета диодов по UDP 4048.",
        "port_error": "Укажите порт, например COM7, и проверьте скорость передачи.",
        "ip_error": "Укажите локальный IPv4-адрес WLED без номера порта.",
        "saved": "Выбран выход",
    },
    "uk": {
        "controller": "Контролер", "apply": "Застосувати", "baud": "Бод",
        "layout": "Укажіть кількість світлодіодів на кожній стороні. Для однієї стрічки заповніть лише верх.",
        "manual": "Укажіть хоча б один світлодіод.",
        "usb": "Укажіть COM-порт контролера й виберіть швидкість передавання.",
        "lan": "На вибрану адресу в локальній мережі надходять лише кольори світлодіодів через UDP 4048.",
        "port_error": "Укажіть порт, наприклад COM7, і перевірте швидкість передавання.",
        "ip_error": "Укажіть локальну IPv4-адресу WLED без номера порту.",
        "saved": "Вибрано вихід",
    },
    "fr": {
        "controller": "Contrôleur", "apply": "Appliquer", "baud": "Bauds",
        "layout": "Indiquez les LED par côté. Pour un seul ruban, renseignez uniquement le haut.",
        "manual": "Indiquez au moins une LED.",
        "usb": "Saisissez le port COM du contrôleur et choisissez le débit.",
        "lan": "Seules les couleurs des LED sont envoyées à l’adresse locale choisie via UDP 4048.",
        "port_error": "Indiquez un port comme COM7 et vérifiez le débit.",
        "ip_error": "Indiquez l’adresse IPv4 privée de WLED sans le numéro de port.",
        "saved": "Sortie sélectionnée",
    },
    "zh": {
        "controller": "控制器", "apply": "应用", "baud": "波特率",
        "layout": "请填写各边的 LED 数量。单条灯带只需填写顶部。",
        "manual": "请至少设置一个 LED。",
        "usb": "请输入控制器的 COM 端口并选择波特率。",
        "lan": "仅通过 UDP 4048 将 LED 颜色发送到所选局域网地址。",
        "port_error": "请输入 COM 端口（如 COM7）并检查波特率。",
        "ip_error": "请输入 WLED 的局域网 IPv4 地址，不包含端口号。",
        "saved": "已选择输出",
    },
    "ja": {
        "controller": "コントローラー", "apply": "適用", "baud": "ボーレート",
        "layout": "各辺の LED 数を入力してください。1 本のテープなら上辺だけに入力します。",
        "manual": "LED を 1 個以上指定してください。",
        "usb": "コントローラーの COM ポートを入力し、ボーレートを選んでください。",
        "lan": "選択したローカルアドレスに UDP 4048 で LED の色のみを送信します。",
        "port_error": "COM7 などのポートを入力し、ボーレートを確認してください。",
        "ip_error": "WLED のプライベート IPv4 アドレスをポート番号なしで入力してください。",
        "saved": "選択中の出力",
    },
}

_TYPES = (("skydimo", "Skydimo · USB"), ("adalight", "Adalight · USB"), ("wled", "WLED · DDP"))
_DEFAULTS = {"output_type": "skydimo", "generic_port": "", "generic_baud": 115200, "wled_ip": "",
             "generic_segments": [0, 0, 0, 0]}


def _row(*items):
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    for item in items:
        layout.addWidget(item, 0 if isinstance(item, (QLabel, QPushButton)) else 1)
    return box


def _field(title, example, value):
    field = QLineEdit(value)
    field.setAccessibleName(title)
    field.setPlaceholderText(example)
    field.setStyleSheet("QLineEdit { background: #232530; border: 1px solid #30333f; "
                       "border-radius: 8px; padding: 5px 8px; } QLineEdit:focus { border-color: #7c5cff; }")
    return field


class OutputPanel(QWidget):
    applied = Signal(str)
    selection_changed = Signal(str)

    def __init__(self, cfg, engine, parent=None):
        super().__init__(parent)
        self.cfg, self.engine = cfg, engine
        self.labels = LABELS.get(i18n.current, LABELS["en"])
        self._active = {key: cfg[key] if cfg[key] is not None else default
                        for key, default in _DEFAULTS.items()}
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, 0)
        self.kind = QComboBox()
        self.kind.setAccessibleName(self.labels["controller"])
        for key, name in _TYPES:
            self.kind.addItem(name, key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(self._active["output_type"])))
        self.apply_button = QPushButton(self.labels["apply"])
        self.apply_button.setAutoDefault(False)
        rows.addWidget(_row(QLabel(self.labels["controller"]), self.kind, self.apply_button))

        self.port = _field("COM", "COM7", str(self._active["generic_port"]))
        self.baud = QComboBox()
        self.baud.setAccessibleName(self.labels["baud"])
        for speed in BAUD_RATES:
            self.baud.addItem(str(speed), speed)
        self.baud.setCurrentIndex(max(0, self.baud.findData(self._active["generic_baud"])))
        self.usb_row = _row(QLabel("COM"), self.port, QLabel(self.labels["baud"]), self.baud)
        rows.addWidget(self.usb_row)
        self.address = _field("WLED IPv4", "192.168.1.42", str(self._active["wled_ip"]))
        self.lan_row = _row(QLabel("WLED IPv4"), self.address)
        rows.addWidget(self.lan_row)

        self.hint = QLabel()
        self.hint.setObjectName("sub")
        self.hint.setWordWrap(True)
        rows.addWidget(self.hint)
        self.geometry_row = QWidget()
        grid = QGridLayout(self.geometry_row)
        grid.setContentsMargins(0, 0, 0, 0)
        edges = QLabel(self.labels["layout"])
        edges.setWordWrap(True)
        grid.addWidget(edges, 0, 0, 1, 4)
        self.segments = []
        values = self._active["generic_segments"]
        if not isinstance(values, (tuple, list)) or len(values) != 4:
            values = [0, 0, 0, 0]
        for i, title in enumerate(("Izq.", "Arriba", "Der.", "Abajo")):
            spin = QSpinBox()
            spin.setRange(0, 300)
            spin.setAccessibleName(i18n._(title))
            spin.setSuffix(" LED")
            spin.setValue(values[i] if type(values[i]) is int and 0 <= values[i] <= 300 else 0)
            row, col = 1 + i // 2, 2 * (i % 2)
            grid.addWidget(QLabel(i18n._(title)), row, col)
            grid.addWidget(spin, row, col + 1)
            grid.setColumnStretch(col + 1, 1)
            self.segments.append(spin)
        rows.addWidget(self.geometry_row)
        self.feedback = QLabel()
        self.feedback.setTextFormat(Qt.PlainText)
        self.feedback.setWordWrap(True)
        rows.addWidget(self.feedback)
        self.kind.currentIndexChanged.connect(self._select)
        self.port.textChanged.connect(self._edited)
        self.address.textChanged.connect(self._edited)
        self.baud.currentIndexChanged.connect(self._edited)
        for spin in self.segments:
            spin.valueChanged.connect(self._edited)
        self.apply_button.clicked.connect(self._apply)
        self._select()

    def _select(self):
        kind = self.kind.currentData()
        self.usb_row.setVisible(kind == "adalight")
        self.lan_row.setVisible(kind == "wled")
        self.geometry_row.setVisible(kind != "skydimo")
        self.hint.setVisible(kind != "skydimo")
        self.hint.setText(self.labels["lan" if kind == "wled" else "usb"])
        self._edited()
        self.selection_changed.emit(kind)

    def _draft(self):
        # Never persist unsaved fields for a different transport.
        draft = self._active.copy()
        draft["output_type"] = self.kind.currentData()
        if draft["output_type"] == "adalight":
            draft.update(generic_port=self.port.text().strip().upper(), generic_baud=self.baud.currentData())
        elif draft["output_type"] == "wled":
            draft["wled_ip"] = self.address.text().strip()
        if draft["output_type"] != "skydimo":
            draft["generic_segments"] = [s.value() for s in self.segments]
        return draft

    def _edited(self):
        self.feedback.hide()
        self.apply_button.setEnabled(self._draft() != self._active)

    def _error(self, key, field=None):
        self.feedback.setStyleSheet("color: #ffb98d;")
        self.feedback.setText(self.labels[key])
        self.feedback.show()
        if field is not None:
            field.setFocus()
            field.selectAll()

    def _apply(self):
        draft = self._draft()
        kind = draft["output_type"]
        if draft == self._active:
            return
        if kind != "skydimo" and not any(draft["generic_segments"]):
            self._error("manual")
            return
        try:
            self.engine.set_output(draft)
        except ValueError:
            if kind == "wled":
                self._error("ip_error", self.address)
            elif kind == "adalight":
                self._error("port_error", self.port)
            else:
                self._error("manual")
            return
        self._active = draft
        self.apply_button.setEnabled(False)
        self.feedback.setStyleSheet("color: #86dfbd;")
        self.feedback.setText(f"{self.labels['saved']} · {self.kind.currentText()}")
        self.feedback.show()
        self.applied.emit(kind)

