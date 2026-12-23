"""Geometría de los LEDs alrededor del monitor.

Orden lógico (el que usan efectos, vista previa y muestreo): sentido horario
empezando abajo a la izquierda:
    izquierda (abajo -> arriba), arriba (izq -> der),
    derecha (arriba -> abajo), abajo (der -> izq)
El orden físico del cable se obtiene con `perm` (dirección + desplazamiento).
"""

import numpy as np

LEFT, TOP, RIGHT, BOTTOM = 0, 1, 2, 3
SIDES = {
    "perim3": [LEFT, TOP, RIGHT],
    "perim4": [LEFT, TOP, RIGHT, BOTTOM],
    "sides2": [LEFT, RIGHT],
    "strip": [TOP],
}


class Layout:
    def __init__(self, kind, segments, reverse=False, offset=0, *, placement=None):
        if kind == "strip":
            segments = [int(sum(segments))]
        sides = SIDES.get(kind, SIDES["perim3"])
        segments = [max(0, int(s)) for s in segments][:len(sides)]
        while len(segments) < len(sides):
            segments.append(0)
        self.kind = kind
        self.segments = segments
        side, a0, a1 = [], [], []
        for code, n in zip(sides, segments):
            for i in range(n):
                side.append(code)
                a0.append(i / n)
                a1.append((i + 1) / n)
        self.n = n = len(side)
        self.side = np.array(side, dtype=np.int8)
        self.a0 = np.array(a0, dtype=np.float32)
        self.a1 = np.array(a1, dtype=np.float32)
        mid = (self.a0 + self.a1) / 2

        order = np.arange(n)
        if reverse:
            order = order[::-1]
        if n:
            order = np.roll(order, -(int(offset) % n))
        self.perm = order.copy()  # physical k -> logical perm[k]
        stock = [(code, (i + .5) / count) for code, count in zip(sides, segments)
                 for i in range(count)]
        self.stock_points = tuple(stock[i] for i in order)
        self.placement = None
        if placement is not None:
            from .placement import _geometry, validate
            manual = tuple(map(tuple, validate(placement, n)))
            if manual != self.stock_points:
                self.placement = manual
                (self.side, mid, self.a0, self.a1, self.perm,
                 self.linked, self.wrap) = _geometry(manual, self.stock_points)
        if self.placement is None:
            self.linked = np.abs(np.diff(self.side)) <= 1
            self.wrap = bool(n and self.side[0] == LEFT and self.side[-1] == BOTTOM)

        x = np.zeros(n, np.float32)
        y = np.zeros(n, np.float32)
        m = self.side == LEFT
        x[m], y[m] = 0.0, 1.0 - mid[m]
        m = self.side == TOP
        x[m], y[m] = mid[m], 0.0
        m = self.side == RIGHT
        x[m], y[m] = 1.0, mid[m]
        m = self.side == BOTTOM
        x[m], y[m] = 1.0 - mid[m], 1.0
        self.pos = np.stack([x, y], 1)

        self.idx = np.arange(n, dtype=np.float32)
        self.t = (self.idx + 0.5) / max(1, n)            # 0..1 a lo largo de la tira
        self.sym = 1.0 - np.abs(2.0 * self.t - 1.0)      # 0 en extremos, 1 en el centro

        # Partition by *screen* position before cable reversal or offset.
        # A centre LED can cover portions of both halves of the display.
        self.halves = (x <= .5, x >= .5)
        self.upper_right = ((self.side == TOP) & (x >= .88)) | ((self.side == RIGHT) & (y <= .20))

    def changed_fraction(self, mask):
        """Fraction of each screen half changing, in logical LED order."""
        result = np.zeros(self.n, dtype=np.float32)
        for half in self.halves:
            count = np.count_nonzero(half)
            if count:
                fraction = np.count_nonzero(mask & half) / count
                result[half] = np.maximum(result[half], fraction)
        return result

    def corner_patch(self, mask):
        """An L-shaped window touches two sides, but occupies little screen area.

        Test its *screen* bounding box in each half. This does not assume a
        particular monitor shape, LED count, cable direction or starting corner.
        """
        patch = np.zeros_like(mask)
        for half in self.halves:
            selected = mask & half
            if selected.sum() < 3:
                continue
            sides = self.side[selected]
            if np.all(sides == sides[0]):
                continue
            span = np.ptp(self.pos[selected], axis=0)
            if span[0] <= .36 and span[1] <= .40:
                patch |= selected
        return patch

    def neighbors(self, mask):
        """Expand one zone along connected segments, never across separate bars."""
        result = mask.copy()
        linked = self.linked
        result[1:] |= mask[:-1] & linked
        result[:-1] |= mask[1:] & linked
        if self.wrap:
            result[0] |= mask[-1]
            result[-1] |= mask[0]
        return result

    def rects(self, depth):
        """Rectángulos de muestreo normalizados (x0, y0, x1, y1) por LED."""
        d = float(np.clip(depth, 0.02, 0.5))
        r = np.zeros((self.n, 4), np.float64 if self.placement is not None else np.float32)
        s, a0, a1 = self.side, self.a0, self.a1
        m = s == LEFT
        r[m] = np.stack([np.zeros(m.sum()), 1 - a1[m], np.full(m.sum(), d), 1 - a0[m]], 1)
        m = s == TOP
        r[m] = np.stack([a0[m], np.zeros(m.sum()), a1[m], np.full(m.sum(), d)], 1)
        m = s == RIGHT
        r[m] = np.stack([np.full(m.sum(), 1 - d), a0[m], np.ones(m.sum()), a1[m]], 1)
        m = s == BOTTOM
        r[m] = np.stack([1 - a1[m], np.full(m.sum(), 1 - d), 1 - a0[m], np.ones(m.sum())], 1)
        return r
