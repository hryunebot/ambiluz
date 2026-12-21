"""Spatial sampling and forced movie bounds, independent of transport."""
import numpy as np


def sample_rectangles(frame, rectangles):
    """Average each RGB rectangle, counting boundary pixels by their covered area."""
    height, width = frame.shape[:2]
    integral = np.zeros((height + 1, width + 1, 3), np.float64)
    interior = integral[1:, 1:]
    np.cumsum(frame, axis=0, dtype=np.float64, out=interior)
    np.cumsum(interior, axis=1, out=interior)

    def integral_at(x, y):
        # The integral of piecewise-constant pixels is bilinear within each pixel.
        ix, iy = x.astype(np.intp), y.astype(np.intp)
        nx, ny = np.minimum(ix + 1, width), np.minimum(iy + 1, height)
        dx, dy = (x - ix)[:, None], (y - iy)[:, None]
        upper = integral[iy, ix] * (1 - dx) + integral[iy, nx] * dx
        lower = integral[ny, ix] * (1 - dx) + integral[ny, nx] * dx
        return upper * (1 - dy) + lower * dy

    left, top, right, bottom = rectangles.T
    total = (integral_at(right, bottom) - integral_at(right, top)
             - integral_at(left, bottom) + integral_at(left, top))
    area = (right - left) * (bottom - top)
    return (total / area[:, None]).astype(np.float32)


class BorderDetector:
    """Detecta bandas negras (cine) de forma estable."""

    def __init__(self):
        self.current = None
        self.candidate = None
        self.count = 0

    def update(self, img):
        H, W = img.shape[:2]
        lum = img.max(axis=2)
        bright = lum > 28
        rows = np.flatnonzero(bright.mean(axis=1) > 0.03)
        # The fullscreen player timeline can span both black side bars.
        vertical_inset = H // 10
        cols = np.flatnonzero(bright[vertical_inset:H - vertical_inset].mean(axis=0) > 0.03)
        if self.current is None or self.current[1] > H or self.current[3] > W:
            self.current = (0, H, 0, W)
        if len(rows) == 0 or len(cols) == 0:
            return self.current                     # pantalla negra: no cambiar
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        left, right = int(cols[0]), int(cols[-1]) + 1
        top = min(top, int(H * 0.4)) // 2 * 2
        left = min(left, int(W * 0.4)) // 2 * 2
        bottom = H - (min(H - bottom, int(H * 0.4)) // 2 * 2)
        right = W - (min(W - right, int(W * 0.4)) // 2 * 2)
        # simétrico: las bandas de cine son iguales arriba y abajo
        v = min(top, H - bottom)
        h = min(left, W - right)
        # An alert in a corner can make one black bar appear to vanish.
        # Only keep an established crop while the middle of both bars is dark.
        old_v, old_bottom, old_h, old_right = self.current
        if old_bottom + old_v == H and old_right + old_h == W:
            if h < old_h:
                mid = bright[H // 3:H - H // 3]
                if not (mid[:, :old_h].any() or mid[:, W-old_h:].any()):
                    h = old_h
            if v < old_v:
                mid = bright[:, W // 3:W - W // 3]
                if not (mid[:old_v].any() or mid[H-old_v:].any()):
                    v = old_v
        cand = (v, H - v, h, W - h)
        if cand == self.candidate:
            self.count += 1
        else:
            self.candidate, self.count = cand, 1
        if self.count >= 12 and cand != self.current:
            self.current = cand
        return self.current
