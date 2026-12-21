"""One asynchronous probe at a time. The capture thread never waits for UIA."""
from queue import SimpleQueue, Empty
import threading
import weakref
from .site_policy import SiteDelay


def _probe_loop(jobs, results):
    while True:
        job = jobs.get()
        if job is None:
            return
        token, stamp, operation = job
        try:
            value = operation()
        except Exception:
            value = "edges", "unavailable"
        results.put((token, stamp, value))
        del operation, job


class SiteSampler:
    """Serialised by the capture lock. Jobs return a choice, never an address."""
    PERIOD = .20
    MAX_AGE = 1.0

    def __init__(self):
        self.jobs = None
        self.results = SimpleQueue()
        self.busy = False
        self.reset()

    def reset(self):
        self.active = False
        self.identity = None
        self.token = object()
        self.delay = SiteDelay()
        self.next_check = self.last_fresh = None
        # If a provider stalls, do not spawn a second worker or queue more.
        # The old operation is disqualified by token before its next read.

    def _submit(self, job):
        if self.jobs is None:
            jobs = SimpleQueue()
            thread = threading.Thread(target=_probe_loop, args=(jobs, self.results),
                                      name="Prism-site", daemon=True)
            thread.start()
            weakref.finalize(self, jobs.put, None)
            self.jobs = jobs
        self.jobs.put(job)

    def poll(self, hwnd, now, cfg, enabled):
        self.active = True
        version = cfg.version
        identity = hwnd, version
        if self.identity != identity:
            # Never spend another window's pending dwell on a new choice.
            # Keep the already committed effect during a brief focus change.
            if self.delay.pending is not None:
                self.delay.pending = None
            self.identity = identity
            self.token = object()
            self.next_check = None
        if self.busy:
            try:
                token, stamp, result = self.results.get_nowait()
            except Empty:
                pass
            else:
                self.busy = False
                if token is self.token and 0 <= now-stamp <= self.MAX_AGE:
                    self.last_fresh = stamp
                    self.delay.update(stamp, *result)
        if self.last_fresh is not None and now - self.last_fresh > self.MAX_AGE:
            self.delay = SiteDelay()
            self.last_fresh = None
        if not hwnd:
            self.last_fresh = now
            self.delay.update(now, "edges", "unavailable")
        elif not self.busy and (self.next_check is None or now >= self.next_check - 1.e-9):
            self.next_check = now + self.PERIOD
            token = self.token

            def permitted():
                return (token is self.token and enabled() and cfg.version == version
                        and cfg["sync_sampling"] == "auto")

            def operation():
                if not permitted():
                    return "edges", "unavailable"
                from .opera_address import read_choice
                return read_choice(hwnd, cfg["site_rules"], cfg["anime_keywords"],
                                   cfg["title_fallback"] is True, permitted)
            try:
                self._submit((token, now, operation))
                self.busy = True
            except RuntimeError:
                self.reset()
        mode, reason = self.delay.result
        return mode == "anime", reason
