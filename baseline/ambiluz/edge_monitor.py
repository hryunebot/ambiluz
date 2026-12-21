"""Observe transmitted colors in physical wire order for any layout."""
from collections import deque
import time
import numpy as np


class EdgeMonitor:
    def __init__(self, diag):
        self.history = deque(maxlen=9)
        self.diag = diag
        self.layout = None
        diag.update(edge_events=[], left_events=0, right_events=0, upper_events=0, bottom_events=0)

    def reset(self):
        self.history.clear()
        self.layout = None

    def watch(self, data, stamp, layout, grab, area, step, edges, fullscreen=None):
        rgb = np.frombuffer(data, np.uint8).reshape(layout.n, 3).astype(np.int16)
        if layout is not self.layout or (self.history and stamp-self.history[-1][0] > .120):
            self.reset()
            self.layout = layout
        self.history.append((stamp, rgb, grab))
        if len(self.history) < 3:
            return
        samples = [x for x in self.history if stamp-x[0] <= .310]
        if len(samples)<3:
            return
        # Use the dominant channel for brightness. A hue-only change isn't a dropout.
        light = np.stack([x[1] for x in samples]).max(axis=2)
        end = light[-1]
        before = light[-2]
        start = light[:-2]
        same = np.abs(start-end) <= 3
        # Require a return on this tick to avoid counting a single excursion twice.
        rises = np.max(light[1:-1],axis=0)
        falls = np.min(light[1:-1],axis=0)
        possible = (((end<=6) & (before>=end+3) & (rises>=end+8)) |
                    ((end>=9) & (before<=end-3) & (falls<=5)))
        if not possible.any():
            return
        up = np.maximum.accumulate(light[-2:0:-1],axis=0)[::-1] - np.maximum(start,end)
        down = np.minimum(start,end) - np.minimum.accumulate(light[-2:0:-1],axis=0)[::-1]
        # The last pre-return level must still be away from the baseline.
        up = np.where(same & (start<=6) & (end<=6) & (before>np.maximum(start,end)+3),up,0)
        down = np.where(same & (before<np.minimum(start,end)-3) &
                        ((np.minimum(start,end)-down)<=5),down,0)
        counts=layout.side[layout.perm]
        for side, name in enumerate(("left","upper","right","bottom")):
            mask=counts==side
            for kind,values in (("rise",up),("dip",down)):
                peaks = values.max(axis=0)
                idx = np.flatnonzero(mask & (peaks>=8))
                if not len(idx):
                    continue
                j = int(idx[peaks[idx].argmax()])
                row = len(values)-1-int(values[::-1,j].argmax())
                record=dict(time=time.strftime("%H:%M:%S"),side=name,kind=kind,
                    leds=int(len(idx)),adjacent=bool((np.diff(np.sort(layout.perm[idx]))==1).any()),
                    first=int(idx[0]),last=int(idx[-1]),delta=int(peaks[j]),
                    ms=round((stamp-samples[row+1][0])*1000),
                    frames=len(set(x[2] for x in samples[row+1:-1])),area=area,step=step)
                if fullscreen is not None:
                    record['fullscreen'] = bool(fullscreen)
                if edges:
                    recent = [c for t,c in edges if t >= samples[row][0]-.05 and len(c) == layout.n]
                    if len(recent)>1:
                        record["raw_range"]=int(round(np.ptp(np.stack(recent)[:,idx,:],axis=0).max()))
                self.diag[name+"_events"]+=1
                self.diag["edge_events"]=(self.diag["edge_events"]+[record])[-12:]
