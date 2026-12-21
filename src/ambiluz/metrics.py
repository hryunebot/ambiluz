"""Thread-safe rolling telemetry. No bitmaps, window metadata or histories on disk."""
from collections import deque
from threading import Lock
from time import perf_counter
import numpy as np


class LiveMetrics:
    def __init__(self):
        self.lock = Lock()
        self.history = deque(maxlen=512)
        self.last_seq = self.wire = None
        self.dropped = self.duplicates = self.overruns = 0
        self.changed = ()
        self.submit_ms = None

    def reset(self):
        with self.lock:
            self.last_seq = self.wire = None
            self.changed = ()
            self.history.clear()

    def observe(self, seq, capture_at, submitted, wire, dt, fps):
        # A repeated snapshot is not a second exposure. Count sequence gaps
        # separately from missed scheduler deadlines and static DXGI polls.
        now = perf_counter()
        with self.lock:
            self.overruns += int(dt > 1.5/max(5, fps))
            fresh = skipped = 0
            if seq is not None:
                delta = seq-self.last_seq if self.last_seq is not None else 1
                self.last_seq = seq
                self.duplicates += int(delta == 0)
                skipped = max(delta-1, 0)
                self.dropped += skipped
                fresh = int(delta != 0)
            else:
                self.last_seq = None
            self.submit_ms = None
            self.changed = ()
            if wire is not None:
                if fresh and capture_at and 0 < capture_at <= submitted:
                    self.submit_ms = round((submitted-capture_at)*1000, 3)
                if self.wire is not None and len(wire) == len(self.wire) and wire != self.wire:
                    a = np.frombuffer(self.wire, np.uint8)
                    b = np.frombuffer(wire, np.uint8)
                    self.changed = tuple((np.flatnonzero((a!=b).reshape(-1,3).any(axis=1))+1).tolist())
                self.wire = wire
            self.history.append((now, fresh+skipped, int(wire is not None), self.submit_ms, self.changed))

    def snapshot(self):
        t = perf_counter()
        with self.lock:
            rows = [r for r in self.history if r[0] >= t-2]
            result = dict(dropped=self.dropped, duplicates=self.duplicates, overruns=self.overruns)
        span = max(.01, t-rows[0][0]) if len(rows)>1 else 1.
        rates = [round(sum(row[i] for row in rows[1:])/span, 1) for i in (1,2)]
        latency = [r[3] for r in rows if r[3] is not None]
        pct = np.percentile(latency, [50,95]).round(2).tolist() if latency else [None,None]
        recent = sorted({i for r in rows if r[0] >= t-.5 for i in r[4]})
        return dict(result, capture_fps=rates[0], send_fps=rates[1], changed=recent,
                    p50_ms=pct[0], p95_ms=pct[1])
