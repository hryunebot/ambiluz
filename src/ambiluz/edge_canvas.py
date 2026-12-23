"""Front/rear screen view. Indices passed to this widget are always wire indices."""
from collections import defaultdict

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget, QSizePolicy

from .layout import LEFT, TOP, RIGHT, BOTTOM


def panel_ratio(engine, frame, fallback):
    """The physical display survives letterboxing, source crops and window resizing."""
    size = getattr(getattr(engine, "capture", None), "panel_size", None)
    if isinstance(size, (tuple, list)) and len(size) == 2 and all(
            isinstance(v, (int, float)) and 0 < v < 100000 for v in size):
        return size[0]/size[1]
    if frame is not None and frame.shape[0] and frame.shape[1]:
        return frame.shape[1]/frame.shape[0]
    return fallback


def fraction(side, t):
    """Return distance from top (vertical) or left (horizontal). Self-inverse."""
    return 1 - t if side in (LEFT, BOTTOM) else t


def counts(points):
    side_counts = [0] * 4
    for side, _ in points:
        side_counts[side] += 1
    return side_counts


def wire_rgb(engine, layout):
    colors = engine.preview_colors
    if (engine.layout is not layout or colors is None or len(colors) != layout.n
            or engine.locked or engine.sleeping or engine.paused or engine._zone_preview is not None):
        return None
    return np.rint(colors[layout.perm]).clip(0, 255).astype(np.uint8).tolist()


class EdgeCanvas(QWidget):
    """Preview uses the geometry from the engine. Only the editor accepts drops."""
    picked = Signal(int)
    hovered = Signal(int)
    moved = Signal(int, int, float)
    released = Signal()

    def __init__(self, parent, *, editable=False):
        super().__init__(parent)
        self.editable = editable
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(160)
        self.points = []
        self.rgb = None
        self.mirror = False
        self.selected = self.hover = self.drag = -1
        self.aspect = 16 / 9
        self.frame_provider = None
        self.crop_provider = None
        self.center_note = ""
        self.stretch = False
        self.unavailable = ""
        self._cache = self._cache_key = None

    def set_points(self, points):
        self.points = points
        self._cache_key = None
        self.update()

    def bounds(self):
        margin = 33 if self.editable else 21
        ratio = max(.2, min(6., float(self.aspect)))
        width = min(max(1., self.width() - 2 * margin), max(1., self.height() - 2 * margin) * ratio)
        height = width / ratio
        return QRectF((self.width()-width)/2, (self.height()-height)/2, width, height)

    def geometry_for_leds(self):
        key = self.width(), self.height(), self.aspect, self.mirror
        if self._cache_key == key:
            return self._cache
        screen = self.bounds()
        by_side = defaultdict(list)
        for k, (side, t) in enumerate(self.points):
            by_side[side].append((t, k))
        gap, thickness = (6, 14) if self.editable else (4, 9)
        out = [None] * len(self.points)
        for side, group in by_side.items():
            vertical = side in (LEFT, RIGHT)
            length = screen.height() if vertical else screen.width()
            group.sort()
            advance = length / len(group)
            for i, (t, k) in enumerate(group):
                # Keep real gaps in the installed strip visible.
                step = min(advance, (group[i+1][0]-t)*length if i+1 < len(group) else advance,
                           (t-group[i-1][0])*length if i else advance)
                bar = max(2., min(28., step - (1.6 if step > 6 else .7)))
                u = fraction(side, t)
                if vertical:
                    x = screen.left()-gap-thickness if side == LEFT else screen.right()+gap
                    y = screen.top()+u*length
                    r = QRectF(x, y-bar/2, thickness, bar)
                else:
                    x = screen.left()+u*length
                    y = screen.top()-gap-thickness if side == TOP else screen.bottom()+gap
                    r = QRectF(x-bar/2, y, bar, thickness)
                if self.mirror:
                    r.moveLeft(self.width()-r.right())
                out[k] = r
        self._cache, self._cache_key = out, key
        return out

    def center(self, index):
        return self.geometry_for_leds()[index].center().toPoint()

    def hit(self, point):
        best, distance = -1, float("inf")
        for k, r in enumerate(self.geometry_for_leds()):
            if not r.adjusted(-5, -5, 5, 5).contains(point):
                continue
            delta = r.center() - point
            d = delta.x()**2 + delta.y()**2
            if d < distance or (d == distance and k == self.selected):
                best, distance = k, d
        return best

    def project(self, point):
        r = self.bounds()
        x = (self.width()-point.x() if self.mirror else point.x()) - r.x()
        y = point.y() - r.y()
        u = min(1., max(0., x/r.width()))
        v = min(1., max(0., y/r.height()))
        # Compare actual distances to the four finite edge segments.
        candidates = ((0, v*r.height(), 1-v), (u*r.width(), 0, u),
                      (r.width(), v*r.height(), v), (u*r.width(), r.height(), 1-u))
        side = min(range(4), key=lambda k: (x-candidates[k][0])**2+(y-candidates[k][1])**2)
        return side, round(candidates[side][2], 6)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        k = self.hit(event.position())
        if k < 0:
            return
        if self.editable:
            self.drag = k
            self.origin = event.position()
            self.stretch = bool(event.modifiers() & Qt.ShiftModifier)
            self.setCursor(Qt.ClosedHandCursor)
        self.picked.emit(k)

    def mouseMoveEvent(self, event):
        if self.drag >= 0:
            if (event.position()-self.origin).manhattanLength() >= 1:
                self.moved.emit(self.drag, *self.project(event.position()))
            return
        k = self.hit(event.position())
        if k != self.hover:
            self.hover = k
            self.hovered.emit(k)
            self.setCursor((Qt.OpenHandCursor if self.editable else Qt.PointingHandCursor)
                           if k >= 0 else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.drag >= 0:
            if (event.position()-self.origin).manhattanLength() >= 1:
                self.moved.emit(self.drag, *self.project(event.position()))
            self.drag = -1
            self.stretch = False
            self.released.emit()
            self.unsetCursor()

    def leaveEvent(self, event):
        self.hover = -1
        self.hovered.emit(-1)
        self.update()
        super().leaveEvent(event)

    def _picture(self, p, r):
        frame = self.frame_provider() if self.frame_provider is not None else None
        p.fillRect(r, QColor("#10121b"))
        if frame is None:
            if self.editable:
                p.setPen(QPen(QColor("#1c2030"), 1))
                for i in (1, 2, 3):
                    p.drawLine(QPointF(r.x()+r.width()*i/4, r.top()), QPointF(r.x()+r.width()*i/4, r.bottom()))
                    p.drawLine(QPointF(r.left(), r.y()+r.height()*i/4), QPointF(r.right(), r.y()+r.height()*i/4))
            p.setPen(QColor("#b9bfd6"))
            caption = self.center_note or self.unavailable
            room = max(1, int(r.width())-8)
            if p.fontMetrics().horizontalAdvance(caption) > room:
                caption = caption.replace("    ·    ", "\n")
            p.drawText(r.adjusted(3, 2, -3, -2), Qt.AlignCenter | Qt.TextWordWrap, caption)
            return
        rgb = np.ascontiguousarray(frame, dtype=np.uint8)
        h, w = rgb.shape[:2]
        image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format_RGB888)
        p.save()
        if self.mirror:
            p.translate(self.width(), 0)
            p.scale(-1, 1)
        # The selected window may be much narrower than the physical screen.
        scale = min(r.width()/w, r.height()/h)
        r = QRectF(r.center().x()-w*scale/2, r.center().y()-h*scale/2, w*scale, h*scale)
        p.drawImage(r, image)
        crop = self.crop_provider() if self.crop_provider else None
        if crop and tuple(crop[4:]) == (h, w) and tuple(crop[:4]) != (0, h, 0, w):
            y0, y1, x0, x1 = crop[:4]
            p.setPen(QPen(QColor("#eae4ff"), 1, Qt.DashLine))
            p.drawRect(QRectF(r.x()+x0*r.width()/w, r.y()+y0*r.height()/h,
                              (x1-x0)*r.width()/w, (y1-y0)*r.height()/h))
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            p.fillRect(self.rect(), QColor("#10121a"))
            r = self.bounds()
            self._picture(p, r)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#394058"), 1))
            p.drawRect(r)
            rects = self.geometry_for_leds()
            colors = self.rgb
            live = colors is not None and len(colors) == len(rects)
            for i, rect in enumerate(rects):
                rgb = colors[i] if live else None
                dim = rgb is None or max(rgb) < 60
                p.setPen(QPen(QColor("#515971"), .8) if dim else Qt.NoPen)
                p.setBrush(QColor(*rgb) if rgb is not None else QColor("#383f55"))
                p.drawRoundedRect(rect, 1.5, 1.5)
            p.setBrush(Qt.NoBrush)
            for k in (self.hover, self.selected):
                if 0 <= k < len(rects):
                    cell = rects[k]
                    if k == self.selected:
                        p.setPen(QPen(QColor("#b599ff"), 2.5))
                        p.drawRoundedRect(cell.adjusted(-3, -3, 3, 3), 4, 4)
                    p.setPen(QPen(QColor("#ffffff"), 1.3))
                    p.drawRoundedRect(cell.adjusted(-1, -1, 1, 1), 2, 2)
        finally:
            p.end()
