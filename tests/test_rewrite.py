"""rewrite.py: every rule for what passes between the browser and the app, both ways."""

from common import check

from custom_components.ingress_proxy import rewrite
from custom_components.ingress_proxy.models import ProxiedApp

MUSIC = ProxiedApp(slug="music", title="Music", url="http://music:8095")
MUSIC_PREFIXED = ProxiedApp(slug="music", title="Music", url="http://music:8095", keep_prefix=True)
WITH_PATH = ProxiedApp(slug="z2m", title="Zigbee", url="http://z2m:8080/ui")
WITH_TOKEN = ProxiedApp(slug="api", title="API", url="http://api:80", headers={"Authorization": "Bearer abc"})
WITH_LOGIN = ProxiedApp(slug="esp", title="ESPHome", url="http://esphome:6052", username="admin", password="pa:ss é")


def test_rewrite():
    """Every rule for what passes between the browser and the app."""
    check("url: path after the prefix", rewrite.upstream_url(MUSIC, "/a/b", "") == "http://music:8095/a/b")
    check("url: empty tail is /", rewrite.upstream_url(MUSIC, "", "") == "http://music:8095/")
    check(
        "url: encoding and query kept exactly",
        rewrite.upstream_url(MUSIC, "/a%2Fb/c%20d", "x=1&y=%26") == "http://music:8095/a%2Fb/c%20d?x=1&y=%26",
    )
    check(
        "url: keep_prefix sends the prefix",
        rewrite.upstream_url(MUSIC_PREFIXED, "/a", "") == "http://music:8095/api/ingress_proxy/music/a",
    )
    check("url: app with a path of its own", rewrite.upstream_url(WITH_PATH, "/x", "") == "http://z2m:8080/ui/x")

    check("parent: plain ..", rewrite.has_parent_segment("/a/../b"))
    check("parent: encoded %2e%2e", rewrite.has_parent_segment("/a/%2e%2E/b"))
    check("parent: ... and a..b are fine", not rewrite.has_parent_segment("/.../a..b/"))

    incoming = [
        ("Host", "ha.example"),
        ("Cookie", "ingress_proxy_session=x"),
        ("Origin", "https://ha.example"),
        ("Referer", "https://ha.example/proxy-music"),
        ("Connection", "keep-alive"),
        ("X-Forwarded-For", "6.6.6.6"),
        ("Accept", "text/html"),
        ("Accept", "image/png"),
        ("Accept-Encoding", "gzip, br"),
        ("Content-Length", "12"),
        ("authorization", "Basic old"),
    ]
    out = rewrite.request_headers(incoming, WITH_TOKEN, {"sid": "1", "lang": "en"}, "ha.example", "https", "10.0.0.5")
    names = [name.lower() for name, _ in out]
    check(
        "request: host, origin, referer, hop-by-hop dropped",
        not {"host", "origin", "referer", "connection"} & set(names),
    )
    check(
        "request: spoofed X-Forwarded-For replaced",
        ("X-Forwarded-For", "10.0.0.5") in out and ("X-Forwarded-For", "6.6.6.6") not in out,
    )
    check("request: repeated headers kept", names.count("accept") == 2)
    check(
        "request: compression and length passed through",
        ("Accept-Encoding", "gzip, br") in out and ("Content-Length", "12") in out,
    )
    check("request: cookies rebuilt", ("Cookie", "sid=1; lang=en") in out and names.count("cookie") == 1)
    check(
        "request: app headers replace the browser's, any case",
        ("Authorization", "Bearer abc") in out and names.count("authorization") == 1,
    )
    check(
        "request: prefix headers",
        ("X-Ingress-Path", "/api/ingress_proxy/api") in out and ("X-Forwarded-Prefix", "/api/ingress_proxy/api") in out,
    )
    check(
        "request: forwarded host and scheme",
        ("X-Forwarded-Host", "ha.example") in out and ("X-Forwarded-Proto", "https") in out,
    )
    no_cookies = rewrite.request_headers([], MUSIC, {}, "h", "http", None)
    check(
        "request: no Cookie or X-Forwarded-For when there are none",
        not any(n in ("Cookie", "X-Forwarded-For") for n, _ in no_cookies),
    )

    reply = [
        ("Content-Type", "text/html"),
        ("Content-Length", "100"),
        ("Content-Encoding", "gzip"),
        ("Set-Cookie", "a=1"),
        ("X-Frame-Options", "DENY"),
        ("Strict-Transport-Security", "max-age=1"),
        ("Clear-Site-Data", '"*"'),
        ("Service-Worker-Allowed", "/"),
        ("Transfer-Encoding", "chunked"),
        ("Location", "http://music:8095/login"),
        ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"),
        ("Link", "</a.css>; rel=preload"),
        ("Link", "</b.js>; rel=preload"),
    ]
    out = rewrite.response_headers(reply, MUSIC, "/api/ingress_proxy/music/x", "ha.example")
    names = [name.lower() for name, _ in out]
    check(
        "response: headers that would act on Home Assistant dropped",
        not {
            "set-cookie",
            "x-frame-options",
            "strict-transport-security",
            "clear-site-data",
            "service-worker-allowed",
            "transfer-encoding",
        }
        & set(names),
    )
    check(
        "response: length and encoding passed through",
        ("Content-Length", "100") in out and ("Content-Encoding", "gzip") in out,
    )
    check("response: Location rewritten", ("Location", "/api/ingress_proxy/music/login") in out)
    check("response: frame-ancestors removed, rest kept", ("Content-Security-Policy", "default-src 'self'") in out)
    check("response: repeated headers kept", names.count("link") == 2)
    only_frame = rewrite.response_headers(
        [("Content-Security-Policy", "frame-ancestors 'self'")], MUSIC, "/api/ingress_proxy/music/", "ha.example"
    )
    check("response: a policy of only frame-ancestors is dropped", only_frame == [])

    # Redirects: (app, Location, what the browser gets). The page asked for is <prefix>/dir/page on ha.example.
    cases = [
        (MUSIC, "/login", "/api/ingress_proxy/music/login"),
        (MUSIC, "http://music:8095/a?b=1", "/api/ingress_proxy/music/a?b=1"),
        (MUSIC, "http://music:8095", "/api/ingress_proxy/music/"),
        (MUSIC, "/api/ingress_proxy/music/x", "/api/ingress_proxy/music/x"),
        (MUSIC, "next", "/api/ingress_proxy/music/dir/next"),
        (MUSIC, "../up?x=1", "/api/ingress_proxy/music/up?x=1"),
        (MUSIC, "?page=2", "/api/ingress_proxy/music/dir/page?page=2"),
        (MUSIC, "https://ha.example/api/ingress_proxy/music/a", "/api/ingress_proxy/music/a"),
        (MUSIC, "//HA.example/api/ingress_proxy/music/a", "/api/ingress_proxy/music/a"),
        (MUSIC, "  /spaced ", "/api/ingress_proxy/music/spaced"),
        (MUSIC_PREFIXED, "/api/ingress_proxy/music/x", "/api/ingress_proxy/music/x"),
        (MUSIC_PREFIXED, "http://music:8095/api/ingress_proxy/music/x", "/api/ingress_proxy/music/x"),
        (WITH_PATH, "/ui/settings", "/api/ingress_proxy/z2m/settings"),
        (WITH_PATH, "http://z2m:8080/ui/a", "/api/ingress_proxy/z2m/a"),
        (WITH_PATH, "/other", "/api/ingress_proxy/z2m/other"),
    ]
    for app, location, expected in cases:
        got = rewrite.rewrite_location(location, app, app.prefix + "/dir/page", "ha.example")
        check(f"location: {app.slug} {location}", got == expected, got)
    outside = [
        (MUSIC, "https://elsewhere.example/x"),
        (MUSIC, "//elsewhere.example/x"),
        (MUSIC, "/\\elsewhere.example/x"),
        (MUSIC, "\\\\elsewhere.example/x"),
        (MUSIC, "http://music:80950/x"),
        (MUSIC, "https://ha.example/config"),
        (MUSIC, "https://ha.example/api/ingress_proxy/musicbox/"),
        (MUSIC, "javascript:alert(1)"),
        (MUSIC, "../../../../config"),
        (MUSIC, "/../../config"),
        (MUSIC, "/%2e%2e/%2e%2e/config"),
        (MUSIC_PREFIXED, "/"),
        (MUSIC_PREFIXED, "/api/ingress_proxy/other/"),
    ]
    for app, location in outside:
        try:
            got = rewrite.rewrite_location(location, app, app.prefix + "/dir/page", "ha.example")
            check(f"location outside the app refused: {app.slug} {location}", False, got)
        except rewrite.RedirectOutsideApp:
            check(f"location outside the app refused: {app.slug} {location}", True)

    check("log: query left out", rewrite.for_log("http://a/b?token=secret") == "http://a/b?…")
    check("log: no query, as is", rewrite.for_log("http://a/b") == "http://a/b")

    check("ws url: http", rewrite.websocket_url("http://a:1/ws?x") == "ws://a:1/ws?x")
    check("ws url: https", rewrite.websocket_url("https://a/ws") == "wss://a/ws")
    try:
        rewrite.websocket_url("ftp://a/ws")
        check("ws url: only from http(s)", False)
    except ValueError:
        pass

    browser_auth = [("Accept", "*/*"), ("authorization", "Basic from-the-browser")]
    check(
        "authorization: no login leaves headers alone", rewrite.with_authorization(browser_auth, None) is browser_auth
    )
    check(
        "authorization: the login replaces the browser's",
        rewrite.with_authorization(browser_auth, "Basic login")
        == [("Accept", "*/*"), ("Authorization", "Basic login")],
    )
    challenge = [("WWW-Authenticate", 'Basic realm="app"'), ("Content-Type", "text/plain")]
    check(
        "www-authenticate: passed on when Home Assistant doesn't log in",
        ("WWW-Authenticate", 'Basic realm="app"') in rewrite.response_headers(challenge, MUSIC, "/", "h"),
    )
    check(
        "www-authenticate: dropped when Home Assistant logs in, so the browser shows no login box",
        rewrite.response_headers(challenge, WITH_LOGIN, "/", "h") == [("Content-Type", "text/plain")],
    )
    for code, expected in (
        (1000, 1000),
        (1001, 1001),
        (1005, 1000),
        (1006, 1000),
        (1011, 1011),
        (4000, 4000),
        (None, 1000),
        (2000, 1000),
    ):
        check(f"close code {code} -> {expected}", rewrite.close_code_to_send(code) == expected)
