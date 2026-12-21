"""Offline selection by top-level website. Never cache or log the address."""
import re
import unicodedata


# Yummy Buffer 3.1.13: top-page matches in manifest.json and anime-list.js.
# Player hosts, media CDNs and the wider catalogue-link parser are excluded.
BUILTINS = {
    "anitube.in.ua": "anime",
    "anihub.in.ua": "anime",
    "animevost.org": "anime",
    "yummyanime.tv": "anime",
    "old.yummyani.me": "anime",
    "old.yummy-ani.me": "anime",
    "filmix.gg": "edges",
    "filmix.me": "edges",
    "hdrezka.ag": "edges",
    "rezka.ag": "edges",
}

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NUMERIC = re.compile(r"(?:[0-9]+|0x[0-9a-f]*)")


def _label(value):
    """Reject IDNA mappings that silently drop or fold unexpected characters."""
    if not 1 <= len(value) <= 63:
        raise ValueError("domain")
    try:
        ascii_label = value.encode("idna").decode("ascii") if not value.isascii() else value
        if not _LABEL.fullmatch(ascii_label):
            raise ValueError("domain")
        if not value.isascii() or ascii_label.startswith("xn--"):
            decoded = ascii_label.encode("ascii").decode("idna")
            if not value.isascii() and decoded != value:
                raise ValueError("domain")
            if (not decoded or decoded[0] == "-" or decoded[-1] == "-"
                    or unicodedata.category(decoded[0]).startswith("M")
                    or any(c != "-" and unicodedata.category(c)[0] not in "LMN"
                           for c in decoded)):
                raise ValueError("domain")
        return ascii_label
    except UnicodeError:
        raise ValueError("domain") from None


def normalize_domain(text):
    """Return a canonical ASCII site name. Rules never contain URLs or ports."""
    if not isinstance(text, str) or not text or len(text) > 1024:
        raise ValueError("domain")
    name = unicodedata.normalize("NFC", text.strip(" ").lower()).removesuffix(".")
    labels = name.split(".")
    if len(labels) < 2 or _NUMERIC.fullmatch(labels[-1]):
        raise ValueError("domain")
    domain = ".".join(_label(label) for label in labels)
    if len(domain) > 253:
        raise ValueError("domain")
    return domain


def valid_rules(data):
    """Validate a detached set of at most 100 literal per-site overrides."""
    if not isinstance(data, dict) or len(data) > 100:
        raise ValueError("rules")
    rules = {}
    for name, mode in data.items():
        key = normalize_domain(name)
        if key in rules or not isinstance(mode, str) or mode not in ("anime", "edges"):
            raise ValueError("rules")
        rules[key] = mode
    return rules


def match_site(domain, rules):
    """Prefer the longest DNS suffix, breaking ties in favour of the user."""
    if domain is None:
        return None
    try:
        host = normalize_domain(domain)
        custom = valid_rules(rules)
    except ValueError:
        return None
    while "." in host:
        mode = custom.get(host, BUILTINS.get(host))
        if mode is not None:
            return mode
        host = host.partition(".")[2]
    return None


def address_host(text):
    """Extract the host only from a trusted browser address field.

    Bound the authority at the first URL delimiter. Avoid caching URL parsers
    so paths, query strings and fragment text do not survive this call.
    """
    if not isinstance(text, str) or not text:
        return None
    text = text.strip(" ")
    if "\\" in text or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    prefix = text[:8].lower()
    start = 8 if prefix == "https://" else 7 if prefix.startswith("http://") else 0
    stop = len(text)
    for delimiter in "/?#":
        at = text.find(delimiter, start, stop)
        if at >= 0:
            stop = at
    host, colon, port = text[start:stop].partition(":")
    if colon and (not port.isascii() or not port.isdecimal() or len(port) > 5
                  or not 1 <= int(port) <= 65535):
        return None
    try:
        return normalize_domain(host)
    except ValueError:
        return None
