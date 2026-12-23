"""Read-only view of the logical, post-calibration LED colors."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer, QRect, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import i18n
from .edge_canvas import EdgeCanvas, wire_rgb, panel_ratio
from .layout import LEFT, TOP, RIGHT, BOTTOM

_TEXT = {
    "uk": ("Кольори зон", "Екран", "Ліворуч", "Зверху", "Праворуч", "Знизу",
           "Пауза", "Вимкнено", "Немає кадру", "Тест", "Немає зв’язку", "Демо",
           "Розраховані RGB після корекції. Наведи на секцію, щоб побачити номер LED і колір.",
           "Показати зменшений кадр, з якого розраховується колір. Без додаткового захоплення."),
    "ru": ("Цвета зон", "Экран", "Слева", "Сверху", "Справа", "Снизу",
           "Пауза", "Выключено", "Нет кадра", "Тест", "Нет связи", "Демо",
           "Расчётные RGB после коррекции. Наведи на секцию, чтобы увидеть номер LED и цвет.",
           "Показать уменьшенный кадр для расчёта цвета. Без дополнительного захвата."),
    "en": ("Zone colors", "Screen", "Left", "Top", "Right", "Bottom",
           "Paused", "Off", "No frame", "Test", "Disconnected", "Demo",
           "Calculated RGB after calibration. Hover over a segment to see its LED number and color.",
           "Show the low-resolution sample used for color calculation. No additional capture."),
    "es": ("Colores por zona", "Pantalla", "Izquierda", "Arriba", "Derecha", "Abajo",
           "Pausa", "Apagado", "Sin imagen", "Prueba", "Sin conexión", "Demo",
           "RGB calculado tras la calibración. Pasa el cursor por un segmento para ver su LED y color.",
           "Mostrar la muestra de baja resolución, sin captura adicional."),
    "fr": ("Couleurs par zone", "Écran", "Gauche", "Haut", "Droite", "Bas",
           "Pause", "Éteint", "Aucune image", "Test", "Déconnecté", "Démo",
           "RVB calculé après étalonnage. Survolez un segment pour lire son numéro et sa couleur.",
           "Afficher la miniature de calcul sans capture supplémentaire."),
    "zh": ("分区颜色", "屏幕", "左", "上", "右", "下", "已暂停", "已关闭", "无画面", "测试", "未连接", "演示",
           "校准后的计算 RGB。悬停查看灯珠编号和颜色。", "显示用于计算颜色的缩略图，不进行额外捕获。"),
    "ja": ("ゾーンの色", "画面", "左", "上", "右", "下", "一時停止", "オフ", "画像なし", "テスト", "未接続", "デモ",
           "補正後の RGB 値。区画にカーソルを合わせると LED 番号と色を表示します。", "色の計算に使う縮小画像を表示します。追加のキャプチャはありません。"),
}


def sample_crop(crop, region):
    if not crop:
        return None
    y0, y1, x0, x1, h, w = crop
    if region == "top":
        y1 = y0 + max(1, (y1 - y0) // 2)
    elif region == "bottom":
        y0 = y1 - max(1, (y1 - y0) // 2)
    elif region == "left":
        x1 = x0 + max(1, (x1 - x0) // 2)
    elif region == "right":
        x0 = x1 - max(1, (x1 - x0) // 2)
    return y0, y1, x0, x1, h, w


def groups(layout, width):
    """Unfold the strip clockwise. Reserve space for labels on short sides."""
    if layout is None or not layout.n:
        return []
    sides = [(side, np.flatnonzero(layout.side == side))
             for side in (LEFT, TOP, RIGHT, BOTTOM)]
    sides = [(side, ids) for side, ids in sides if len(ids)]
    gap = 14 if width >= 480 else 8
    available = max(len(sides), width - (len(sides) - 1) * gap)
    floor = min(70, available // (2 * len(sides)))
    result, used = [], 0
    for pos, (side, ids) in enumerate(sides):
        start = pos * (gap + floor) + round((available - floor * len(sides)) * used / layout.n)
        used += len(ids)
        end = start + floor + round((available - floor * len(sides)) * used / layout.n) - round(
            (available - floor * len(sides)) * (used - len(ids)) / layout.n)
        result.append((side, ids, start, end))
    return result


class ColorBands(QWidget):
    """One bar per populated edge. Each side uses its actual direction."""
    def __init__(self, parent):
        super().__init__(parent)
        self.panel = parent
        self.setFixedHeight(56)
        self.setMouseTracking(True)
        self.setAccessibleName(parent.text[0])
        self.layout_key = None
        self.parts = []
        self.focus_led = None
        self.colors = None
        self.point = None
        self.side_icons = [QIcon(str(Path(__file__).with_name("navigation") / ("edge%d.svg" % i)))
                           for i in range(4)]

    def sync(self, layout, colors):
        key = (layout, self.width())
        if key != self.layout_key:
            self.layout_key = key
            self.parts = groups(layout, self.width())
            self.wire_ids = np.argsort(layout.perm) + 1 if self.parts else ()
        self.colors = colors
        self.focus_led = self.at(self.point)
        self.update()

    def at(self, point):
        if point is not None and self.colors is not None and 24 <= point.y() < self.height():
            for _, ids, start, end in self.parts:
                if start <= point.x() < end:
                    index = (point.x() - start) * len(ids) // (end - start)
                    return int(ids[index])
        return None

    def mouseReleaseEvent(self, event):
        if (event.button() != Qt.LeftButton or not self.layout_key
                or self.layout_key[0] is not self.panel.engine.layout):
            return
        led = self.at(event.position().toPoint())
        if led is not None:
            self.panel.edit_placement(int(self.wire_ids[led]) - 1)

    def mouseMoveEvent(self, event):
        self.point = event.position().toPoint()
        self.setCursor(Qt.PointingHandCursor if self.at(self.point) is not None else Qt.ArrowCursor)
        self.panel.refresh()

    def leaveEvent(self, event):
        self.point = None
        self.panel.refresh()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            fm = p.fontMetrics()
            for side, ids, start, end in self.parts:
                width = end - start
                if width < 1:
                    continue
                self.side_icons[side].paint(p, QRect(start, 1, 17, 17))
                label = self.panel.text[2 + side]
                count = str(len(ids))
                p.setPen(QColor("#d7daeb"))
                space = max(0, width - 28 - fm.horizontalAdvance(count))
                p.drawText(QRect(start + 23, 0, space, 20), Qt.AlignVCenter,
                           fm.elidedText(label, Qt.ElideRight, space))
                p.setPen(QColor("#9ea7c0"))
                p.drawText(QRect(start, 0, width, 20), Qt.AlignVCenter | Qt.AlignRight, count)
                # At high LED counts sample each visible pixel. Never brighten dark colors.
                slots = min(width, len(ids))
                gap = 1 if width >= 4 * slots else 0
                selected = None
                p.fillRect(start, 25, width, 29, QColor("#343748"))
                for k in range(slots):
                    led = int(ids[k * len(ids) // slots])
                    a = start + (k * width + slots - 1) // slots
                    b = start + ((k + 1) * width + slots - 1) // slots
                    value = QColor("#20222d") if self.colors is None else QColor(*self.colors[led])
                    rect = QRect(a, 26, b - a - (gap if k < slots - 1 else 0), 27)
                    p.fillRect(rect, value)
                    if led == self.focus_led:
                        selected = rect
                if selected is not None:
                    p.setPen(QPen(QColor("white"), 1))
                    p.drawRect(selected.adjusted(-1, -2, 0, 1))
        finally:
            p.end()


class FrameSample(EdgeCanvas):
    """Show the current frame and every LED at its physical screen position."""
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.setFixedHeight(222)
        self.setAccessibleName(panel.text[1])
        self.frame_provider = panel.sample
        self.crop_provider = lambda: sample_crop(panel.engine.border_crop, panel.engine.active_sync_region)
        self.unavailable = panel.text[8]
        self.picked.connect(panel.edit_placement)
        self._layout = None

    def refresh(self):
        from .placement import points
        e = self.panel.engine
        layout = e.layout
        if self._layout is not layout:
            self.set_points(points(layout) if layout is not None and layout.n else [])
            self._layout = layout
            self.hover = -1
        frame = self.panel.sample()
        self.aspect = panel_ratio(e, frame, self.aspect)
        self.rgb = wire_rgb(e, layout) if layout is not None else None
        self.update()


class StripPreview(QFrame):
    def __init__(self, engine, cfg):
        super().__init__()
        self.engine, self.cfg = engine, cfg
        self.text = _TEXT.get(i18n.current, _TEXT["en"])
        self.setObjectName("zonePanel")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet("""
            QFrame#zonePanel { background: #161821; border: 1px solid #2b2e3d; border-radius: 12px; }
            QLabel#zoneTitle { color: #f1f1fa; font-weight: 600; }
            QLabel#zoneDetail { color: #c0bbdb; font-size: 9.5pt; }
            QPushButton#sample { color: #c4c8db; padding: 4px 9px; border-radius: 7px; }
            QPushButton#sample:checked { background: #383056; color: #f4eeff; border-color: #8770d2; }
        """)
        v = QVBoxLayout(self)
        v.setContentsMargins(15, 10, 15, 12)
        v.setSpacing(8)
        row = QHBoxLayout()
        self.title = QLabel(self.text[0])
        self.title.setObjectName("zoneTitle")
        self.title.setToolTip(self.text[12])
        self.detail = QLabel()
        self.detail.setObjectName("zoneDetail")
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.detail.setAlignment(Qt.AlignCenter)
        self.button = QPushButton(QIcon(str(Path(__file__).with_name("navigation") / "sync.svg")),
                                  " " + self.text[1])
        self.button.setObjectName("sample")
        self.button.setIconSize(QSize(16, 16))
        self.button.setCheckable(True)
        self.button.setToolTip(self.text[13])
        row.addWidget(self.title)
        row.addWidget(self.detail, 1)
        self.edit_button = QPushButton(QIcon(str(Path(__file__).with_name("navigation") / "settings.svg")),
                                       " " + {"uk":"Розміщення LED", "ru":"Расстановка LED",
                                              "es":"Colocar LED", "fr":"Placer les LED",
                                              "zh":"排列 LED", "ja":"LED 配置"}.get(i18n.current, "Arrange LEDs"))
        self.edit_button.setObjectName("sample")
        self.edit_button.clicked.connect(lambda: self.edit_placement())
        row.addWidget(self.edit_button)
        row.addWidget(self.button)
        v.addLayout(row)
        self.frame = FrameSample(self)
        self.frame.hide()
        v.addWidget(self.frame)
        self.bands = ColorBands(self)
        v.addWidget(self.bands)
        self.button.toggled.connect(self.frame.setVisible)
        self.button.toggled.connect(self.bands.setHidden)
        self.button.toggled.connect(self.refresh)
        self.clock = QTimer(self)
        self.clock.setInterval(33)
        self.clock.timeout.connect(self.refresh)

    def edit_placement(self, index=None):
        from .placement_dialog import PlacementDialog
        layout = self.engine.layout
        if not self.edit_button.isEnabled() or layout is None or not layout.n:
            return
        dialog = PlacementDialog(self.engine, self.cfg, self)
        try:
            self._editing = True
            if self.button.isChecked():
                dialog.show_frame.setChecked(True)
            if index is not None and 0 <= index < layout.n:
                # Light only explicit selections, including wire #1, after the dialog opens.
                QTimer.singleShot(0, dialog, lambda: dialog.select(index))
            dialog.exec()
        finally:
            self._editing = False
            dialog.stop_identify()
            dialog.deleteLater()
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.clock.start()

    def hideEvent(self, event):
        self.clock.stop()
        self.button.setChecked(False)
        super().hideEvent(event)

    def state(self):
        e = self.engine
        if e.locked or e.sleeping or e.paused:
            return 6
        if e.test or e._color_preview is not None or e._zone_preview is not None:
            return 9
        if not self.cfg["power"]:
            return 7
        if e.demo:
            return 11
        if e.dev is None:
            return 10
        if self.cfg["mode"] == "sync" and e.preview_frame is None:
            return 8
        return None

    def sample(self):
        if (not self.frame.isVisible() or self.state() in (6, 7, 9)
                or self.cfg["mode"] != "sync"):
            return None
        return self.engine.preview_frame

    def refresh(self):
        e = self.engine
        state = self.state()
        if (state in (6, 7) or (state == 9 and not getattr(self, "_editing", False))
                or self.cfg["mode"] != "sync"):
            if self.button.isChecked():
                self.button.setChecked(False)
            self.button.setEnabled(False)
        else:
            self.button.setEnabled(True)
        layout, colors = e.layout, e.preview_colors
        self.edit_button.setEnabled(bool(layout is not None and layout.n and state != 9))
        if self.button.isChecked():
            self.bands.colors = None
            self.frame.refresh()
            index = self.frame.hover
            label = self.text[state] if state else ""
            if self.frame.rgb and 0 <= index < len(self.frame.rgb):
                rgb = self.frame.rgb[index]
                label = "LED %d   ·   RGB %d, %d, %d   ·   #%02X%02X%02X" % (index+1, *rgb, *rgb)
            if self.detail.text() != label:
                self.detail.setText(label)
            return
        if (layout is None or colors is None or len(colors) != layout.n
                or state in (6, 7) or e._zone_preview is not None):
            rgb = None
        else:
            rgb = np.rint(colors).clip(0, 255).astype(np.uint8).tolist()
        self.bands.sync(layout, rgb)
        led = self.bands.focus_led
        if led is not None:
            label = "LED %d   ·   RGB %d, %d, %d   ·   #%02X%02X%02X" % (
                self.bands.wire_ids[led], *rgb[led], *rgb[led])
        else:
            label = self.text[state] if state else ""
        if self.detail.text() != label:
            self.detail.setText(label)
