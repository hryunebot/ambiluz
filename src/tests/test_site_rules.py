"""Synthetic host strings only. No browser, DNS lookup or saved configuration."""
import pytest

from ambiluz.site_rules import BUILTINS, address_host, match_site, normalize_domain, valid_rules


def test_only_confirmed_top_pages_and_their_subdomains():
    anime = {"anitube.in.ua", "anihub.in.ua", "animevost.org", "yummyanime.tv",
             "old.yummyani.me", "old.yummy-ani.me"}
    movies = {"filmix.gg", "filmix.me", "hdrezka.ag", "rezka.ag"}
    assert set(BUILTINS) == anime | movies
    for name in anime | movies:
        mode = "anime" if name in anime else "edges"
        assert match_site(name.upper() + ".", {}) == mode
        assert match_site("www.m." + name, {}) == mode
        assert match_site("unrelated-" + name, {}) is None
        assert match_site(name + ".example", {}) is None
    for site in ("yummyani.me", "ru.yummyani.me", "yummy-anime.ru", "yummyanime.club",
                 "player.example", "media.example", "in.ua", "example.org", None):
        assert match_site(site, {}) is None


def test_exact_and_longest_suffix_priority():
    rules = {"IN.ua": "edges", "AnimeVost.ORG.": "edges", "tv.animevost.org": "anime",
             "FILMIX.GG": "anime", "preview.filmix.gg": "edges"}
    assert match_site("xx.in.ua", rules) == "edges"
    assert match_site("a.anihub.in.ua", rules) == "anime"
    assert match_site("animevost.org", rules) == "edges"
    assert match_site("x.tv.animevost.org", rules) == "anime"
    assert match_site("x.not-tv.animevost.org", rules) == "edges"
    assert match_site("www.filmix.gg", rules) == "anime"
    assert match_site("preview.filmix.gg", rules) == "edges"
    assert match_site("FILMIX.GG", {}) == "edges"


def test_ascii_and_idna_roundtrip():
    key = "xn--e1afmkfd.xn--p1ai"
    assert normalize_domain(" ПРИМЕР.РФ. ") == key
    assert normalize_domain(key.upper()) == key
    assert normalize_domain("СаЙт.укр") == normalize_domain("саи\u0306т.укр")
    assert match_site("поддомен.ПРИМЕР.рф.", {key: "anime"}) == "anime"
    assert match_site(key, {"ПРИМЕР.РФ": "edges"}) == "edges"
    assert address_host("https://ПРИМЕР.РФ.:8443/кино?фильм=1") == key
    assert match_site("аnitube.in.ua", {}) is None  # Cyrillic 'а'
    assert normalize_domain("23.A-b.X1.") == "23.a-b.x1"


def test_dns_wire_limits():
    longest = ".".join(["a"*63]*3 + ["b"*61])
    assert len(normalize_domain(longest)) == 253
    for invalid in (longest + "b", "a"*64 + ".in.ua", "ю"*63 + ".example"):
        with pytest.raises(ValueError):
            normalize_domain(invalid)


@pytest.mark.parametrize("name", [
    None, 1, True, {}, [], "", " ", "org", "localhost", "example..", ".a.org",
    "foo..example", "a.org..", "a-.org", "-a.org", "foo_bar.org", "a.org:443",
    "a.org/name", "http://a.org", "https://a.org/", "user@a.org", "a.org?x", "a.org#x",
    "a .org", "a.\torg", "animevost.org\n", "foo\n.animevost.org", "a\u00a0b.org",
    "a\0.org", "a%2eorg", "*.*", ".*\\.org", "*.anitube.in.ua", "a[0].net",
    "127.0.0.1", "10.0x7f", "127.1", "::1", "[::1]", "a.123", "0x7f000001",
    "xn--.org", "xn--a.org", "anime\u200bvost.org", "anime\u00advost.org",
    "\u202efoo.me", "\u0301a.org", "ａｎｉｍｅｖｏｓｔ.org", "a\ud800.org", "a"*1025,
])
def test_not_a_site_name(name):
    with pytest.raises(ValueError):
        normalize_domain(name)
    assert match_site(name, {}) is None


def test_normalized_rule_copy_and_count():
    data = {"Site.Example.":"anime"}
    clean = valid_rules(data)
    assert clean == {"site.example": "anime"} and valid_rules({}) == {}
    clean.clear()
    assert data == {"Site.Example.":"anime"}
    hundred = {f"{i}.example":"edges" for i in range(100)}
    assert valid_rules(hundred) == hundred
    assert match_site("video.99.example", hundred) == "edges"
    with pytest.raises(ValueError):
        valid_rules({**hundred, "one.more":"anime"})


@pytest.mark.parametrize("data", [
    None, [], 3, "filmix.gg", {"a.org": "auto"}, {"a.org":"ANIME"}, {"a.org":False},
    {"a.org":[]}, {"a.org":None}, {"https://a.org/":"anime"}, {None:"anime"},
    {"A.org": "edges", "a.org.": "anime"},
    {"пример.рф": "anime", "xn--e1afmkfd.xn--p1ai": "anime"},
])
def test_invalid_rule_set_is_not_partially_applied(data):
    with pytest.raises(ValueError):
        valid_rules(data)
    assert match_site("anitube.in.ua", data) is None


@pytest.mark.parametrize(("value","expected"), [
    ("a.example", "a.example"), ("HTTPS://ANITUBE.IN.UA.:443/play#other.example", "anitube.in.ua"),
    ("http://Anihub.in.ua/anime/demo-42/", "anihub.in.ua"),
    ("old.yummy-ani.me/catalog/item/example", "old.yummy-ani.me"),
    ("FILMIX.GG:65535", "filmix.gg"), ("https://a.example:1", "a.example"),
    ("animevost.org.:80/tip/title", "animevost.org"),
    ("https://example.org/https://filmix.gg", "example.org"),
    ("example.org?next=https://anitube.in.ua/", "example.org"),
    ("example.org#@anihub.in.ua", "example.org"),
    ("example.org/path/@animevost.org?url=https://another.example", "example.org"),
    ("https://filmix.gg.example:443/path", "filmix.gg.example"),
    ("https://example.org/?a=filmix.gg:80#title", "example.org"),
])
def test_only_first_authority(value, expected):
    assert address_host(value) == expected


@pytest.mark.parametrize("value", [
    None, [], 3, "", "  ", "//anitube.in.ua/", "/anihub.in.ua", "?animevost.org",
    "#filmix.gg", "file://filmix.me/video", "ftp://anitube.in.ua",
    "about:blank", "blob:https://filmix.gg/abc", "https:///animevost.org/",
    "javascript:filmix.gg", "data:text/html,https://animevost.org",
    "view-source:https://filmix.gg/", "https://filmix.gg@neutral.example",
    "https://name:secret@filmix.gg", "name@anitube.in.ua", "https://@hdrezka.ag",
    "https://example.org\\@anitube.in.ua", "https://anitube.in.ua\\example.org",
    "https://a.example:443@filmix.me", "https://user%40filmix.gg",
    "https://filmix.gg:", "filmix.gg:0", "filmix.gg:-1", "filmix.gg:+1",
    "filmix.gg:6.5", "filmix.gg:65536", "filmix.gg:１２３", "filmix.gg:443:80",
    "http://[::1]:80", "https://127.0.0.1", "a.b see filmix.gg",
    "https://filmix.gg\n.example", "https://filmix\t.gg", "https://filmix.gg\x00.example",
    "https://filmix.gg%2eother.example", "https://filmix.gg\u202e.example",
    "https://filmix.gg／example.org", "https://filmix.gg＠example.org",
])
def test_malformed_or_non_http_address(value):
    assert address_host(value) is None


def test_two_pages_with_a_shared_player():
    shared = "https://player.example/embed/7"
    pages = ["https://anitube.in.ua/42-film.html", "https://filmix.gg/42-film.html",
             "https://unrelated.example/42-film.html"]
    assert [match_site(address_host(p + "?frame=" + shared), {}) for p in pages] == [
        "anime", "edges", None]
    assert match_site(address_host(shared), {}) is None
