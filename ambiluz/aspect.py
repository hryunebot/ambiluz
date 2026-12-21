"""Fullscreen aspect detection. Retains geometry and counters, never video."""
import numpy as np


class AutoBorders:
    def __init__(self):
        self.shape = self.current = self.candidate = None
        self.count = 0
        self.last_seq = None
        self.hold_age = 0.0
        self.hold = False

    @staticmethod
    def _edge(profile, previous, min_bar):
        """Locate content at *both* ends, ignoring isolated bright columns."""
        length = len(profile)
        limit = int(0.35 * length)
        sides = np.stack((profile[:limit + 3], profile[::-1][:limit + 3]))
        # Require two adjacent supported lines, with a mostly dark run outside.
        present = sides > 0.18
        adjacent = present[:, :-1] & present[:, 1:]
        if not adjacent.any(axis=1).all():
            return None
        a, b = map(int, adjacent.argmax(axis=1))
        if abs(a-b) > 2:
            # An alert, subtitle or playback control can light one bar.
            # Don't infer a change based on one side alone.
            return previous if min(abs(previous-a), abs(previous-b)) <= 2 else None
        edge = min(a, b)
        if edge < min_bar:
            return 0
        if edge > limit or sides[:, :edge].mean() > 0.08:
            return None
        if previous and abs(edge-previous) <= 1:
            return previous
        return edge

    def estimate(self, img):
        height, width = img.shape[:2]
        bright = img.max(axis=2) > 28
        core = bright[height//4:height-height//4, width//3:width-width//3]
        # Fades and small text on a black field provide no reliable geometry.
        if not core.size or core.mean() < 0.12 or bright.mean() < 0.09:
            return None
        y, _, x, _ = self.current
        pad_y, pad_x = height//5, width//8
        columns = bright[pad_y:height-pad_y].mean(axis=0)
        rows = bright[:, pad_x:width-pad_x].mean(axis=1)
        left = self._edge(columns, x, max(2, round(width * 0.04)))
        top = self._edge(rows, y, max(2, round(height * 0.04)))
        if left is None or top is None:
            return None
        # Avoid cropping to a small centred title or a bright patch.
        if (width-2*left)*(height-2*top) < width*height*0.29:
            return None
        return (top, height-top, left, width-left)

    def update(self, img, sequence, dt, smooth):
        h, w = img.shape[:2]
        if (h,w) != self.shape:
            self.__init__()
            self.shape = (h,w)
            self.current = (0,h,0,w)
        self.hold = False
        # Zero denotes an unsequenced input. Actual captures start at one.
        if not sequence or sequence != self.last_seq:
            self.last_seq = sequence
            measured = self.estimate(img)
            if measured is None or measured == self.current:
                self.candidate, self.count = None, 0
                self.hold_age = 0.0
                return self.current
            if self.candidate and max(abs(a-b) for a,b in zip(measured,self.candidate)) <= 1:
                self.count += 1
            else:
                self.candidate, self.count = measured, 1
            threshold = 3 if smooth else 12
            if self.count >= threshold:
                self.current = self.candidate
                self.candidate, self.count, self.hold_age = None, 0, 0.0
                return self.current
        if smooth and self.candidate is not None:
            y, _, x, _ = self.candidate
            if x > self.current[2] or y > self.current[0]:
                # Before narrowing, don't send the empty bars to the LEDs.
                self.hold_age += dt
                self.hold = self.hold_age <= 0.100
        return self.current


def aspect_label(bounds, shape, screen_size):
    h, w = shape
    y0, y1, x0, x1 = bounds
    if (y0, y1, x0, x1) == (0,h,0,w) and screen_size:
        return "%d×%d" % tuple(screen_size)
    sw, sh = screen_size or (w,h)
    ratio = ((x1-x0)*h*sw) / max(1, (y1-y0)*w*sh)
    standards = ((1,"1:1"), (4/3,"4:3"), (3/2,"3:2"), (1.6,"16:10"),
                 (16/9,"16:9"), (1.85,"1.85:1"), (2.0,"2:1"),
                 (2.35,"2.35:1"), (2.39,"2.39:1"))
    known, label = min(standards, key=lambda item: abs(item[0]-ratio))
    return label if abs(ratio-known) <= 0.025*known else f"{ratio:.2f}:1"
