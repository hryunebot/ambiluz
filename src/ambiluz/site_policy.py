"""Auto sampling uses a top-level host or an explicitly enabled title heuristic."""
from .site_rules import match_site


def decide(host, rules, title_match=False, fallback=False):
    """When the address is known, even an unknown site outranks a caption."""
    if host is not None:
        site = match_site(host, rules)
        if site in ("anime", "edges"):
            return site, "site"
        return "edges", "unknown"
    if fallback is True:
        return ("anime" if title_match else "edges"), "title"
    return "edges", "unavailable"


class SiteDelay:
    """Do not paint a new mode until fresh observations agree for 400 ms.

    Dwell is based on the target effect, not on a stored browsing identity.
    No timer is extended by duplicate packets or the label in the UI.
    """
    WAIT = .40

    def __init__(self):
        self.mode = "edges"
        self.reason = "unavailable"
        self.pending = self.observed = None

    def update(self, now, mode, reason):
        if mode not in ("anime", "edges") or reason not in ("site", "unknown", "title", "unavailable"):
            mode, reason = "edges", "unavailable"
        if self.observed is not None and (now < self.observed or now-self.observed > 1.5):
            self.pending = None
        self.observed = now
        if mode == self.mode:
            self.pending = None
            self.reason = reason
        elif self.pending is None or self.pending[0] != mode:
            self.pending = mode, now
            self.reason = "pending"
        elif now-self.pending[1] >= self.WAIT-1.e-9:
            self.mode, self.reason = mode, reason
            self.pending = None
        return self.mode, self.reason

    @property
    def result(self):
        return self.mode, self.reason
