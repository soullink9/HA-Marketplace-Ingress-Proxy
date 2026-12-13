"""cookies.py: Set-Cookie parsing, the rewrite for the browser, and the jar of cookies kept in Home Assistant."""

from datetime import UTC, datetime
from typing import Any

from common import check

from custom_components.ingress_proxy import cookies
from custom_components.ingress_proxy.const import session_cookie_name

SESSION_COOKIE = session_cookie_name("music")


class FakeStore:
    """Home Assistant's Store, in memory: what was saved last, and how many times."""

    def __init__(self) -> None:
        self.saved: Any = None
        self.saves = 0

    async def async_load(self) -> Any:
        return self.saved

    def async_delay_save(self, data_func: Any, delay: float = 0) -> None:
        self.saved = data_func()
        self.saves += 1


def test_cookies():
    """Set-Cookie parsing, the browser rewrite, and the kept-cookie jar."""
    now = datetime(2026, 11, 1, tzinfo=UTC)
    cookie = cookies.SetCookie.parse("sid=abc; Path=/; Expires=Wed, 21 Oct 2037 07:28:00 GMT; Priority=High; HttpOnly")
    check("parse: one cookie despite Priority", cookie.name == "sid" and cookie.value == "abc")
    check("parse: attributes kept", cookie.get("priority") == "High" and cookie.get("HttpOnly") == "")
    check(
        "parse: not a cookie",
        cookies.SetCookie.parse("no equals sign") is None and cookies.SetCookie.parse("=x") is None,
    )
    check("deletion: future expiry is not", not cookie.is_deletion(now))
    check("deletion: empty value", cookies.SetCookie.parse("sid=; Path=/").is_deletion(now))
    check("deletion: Max-Age=0", cookies.SetCookie.parse("sid=a; Max-Age=0").is_deletion(now))
    check(
        "deletion: Expires in the past",
        cookies.SetCookie.parse("sid=a; Expires=Thu, 01 Jan 1970 00:00:00 GMT").is_deletion(now),
    )
    check(
        "deletion: Max-Age wins over Expires",
        not cookies.SetCookie.parse("sid=a; Max-Age=60; Expires=Thu, 01 Jan 1970 00:00:00 GMT").is_deletion(now),
    )
    check(
        "deletion: a Max-Age that isn't a number leaves it to Expires",
        cookies.SetCookie.parse("sid=a; Max-Age=soon; Expires=Thu, 01 Jan 1970 00:00:00 -0000").is_deletion(now),
    )
    check("deletion: bad Expires is not", not cookies.SetCookie.parse("sid=a; Expires=soon").is_deletion(now))

    rewritten = cookies.rewrite_for_browser(
        "sid=1; Domain=music; Path=/; HttpOnly; SameSite=Lax", "/api/ingress_proxy/music", False
    )
    check(
        "browser: domain dropped, path moved",
        rewritten == "sid=1; Path=/api/ingress_proxy/music; HttpOnly; SameSite=Lax",
        rewritten,
    )
    rewritten = cookies.rewrite_for_browser("sid=1; path=/app", "/api/ingress_proxy/music", False)
    check(
        "browser: sub-path moved under the prefix", rewritten == "sid=1; path=/api/ingress_proxy/music/app", rewritten
    )
    rewritten = cookies.rewrite_for_browser("sid=1; Path=/api/ingress_proxy/music", "/api/ingress_proxy/music", True)
    check("browser: keep_prefix leaves the path", rewritten == "sid=1; Path=/api/ingress_proxy/music", rewritten)
    for path in ("/", "/config", "/api/ingress_proxy/musicbox", "relative", "", "/api/ingress_proxy/music/../.."):
        rewritten = cookies.rewrite_for_browser(f"sid=1; Path={path}", "/api/ingress_proxy/music", True)
        check(
            f"browser: keep_prefix pins Path={path} to the prefix",
            rewritten == "sid=1; Path=/api/ingress_proxy/music",
            rewritten,
        )
    for path in ("relative", "", "/../.."):
        rewritten = cookies.rewrite_for_browser(f"sid=1; Path={path}", "/api/ingress_proxy/music", False)
        check(
            f"browser: Path={path} becomes the prefix", rewritten == "sid=1; Path=/api/ingress_proxy/music", rewritten
        )
    for name in ("__Host-sid", "__Secure-sid", "__host-sid", "__SECURE-sid"):
        check(
            f"browser: {name} dropped",
            cookies.rewrite_for_browser(f"{name}=1; Path=/; Secure", "/api/ingress_proxy/music", False) is None,
        )
    check("browser: no Path stays without one", cookies.rewrite_for_browser("a=1", "/p", False) == "a=1")
    check(
        "cookie values: every value of a name, in order",
        cookies.values_named(["a=1; s=new; b=2; s=old", "s=third"], "s") == ["new", "old", "third"],
    )
    check("cookie values: none", cookies.values_named([], "s") == [] and cookies.values_named(["sx=1; x=s"], "s") == [])
    for name in (SESSION_COOKIE, session_cookie_name("other"), "ingress_proxy_session"):
        check(
            f"browser: the proxy's own cookie {name} can't be overwritten",
            cookies.rewrite_for_browser(f"{name}=evil", "/p", False) is None,
        )


async def test_cookie_jar():
    """The kept-cookie jar: per app and per user, saved in one write, and kept across a restart."""
    now = datetime(2026, 11, 1, tzinfo=UTC)
    store = FakeStore()
    jar = cookies.UpstreamCookieJar(store)
    await jar.async_load()
    check("jar: empty to start", jar.cookies_for("music", "ann") == {})
    jar.update("music", "ann", ["sid=1; Path=/", "lang=en", f"{SESSION_COOKIE}=evil", "junk"], now)
    check("jar: kept", jar.cookies_for("music", "ann") == {"sid": "1", "lang": "en"})
    check(
        "jar: one save for a login's cookies",
        store.saves == 1 and store.saved == {"music": {"ann": {"sid": "1", "lang": "en"}}},
    )
    check("jar: another user doesn't get them", jar.cookies_for("music", "bob") == {})
    jar.update("music", "bob", ["sid=bob"], now)
    check(
        "jar: each user has their own",
        jar.cookies_for("music", "ann")["sid"] == "1" and jar.cookies_for("music", "bob") == {"sid": "bob"},
    )
    jar.cookies_for("music", "ann")["sid"] = "changed"
    check("jar: callers get a copy", jar.cookies_for("music", "ann")["sid"] == "1")
    saves = store.saves
    jar.update("music", "ann", [], now)
    check("jar: no Set-Cookie, no save", store.saves == saves)
    jar.update("music", "bob", ["sid=; Max-Age=0"], now)
    check(
        "jar: one user's logout leaves the other logged in",
        jar.cookies_for("music", "bob") == {} and jar.cookies_for("music", "ann")["sid"] == "1",
    )
    jar.update("music", "ann", ["sid=; Max-Age=0", "lang=; Max-Age=0"], now)
    check("jar: deleted cookies forgotten, app removed", jar.cookies_for("music", "ann") == {} and store.saved == {})
    jar.update("music", "ann", ["sid=2"], now)
    jar.update("other", "ann", ["t=9"], now)
    jar.update("other", "bob", ["t=8"], now)
    jar.forget_app("music")
    check("jar: forget one app", store.saved == {"other": {"ann": {"t": "9"}, "bob": {"t": "8"}}})
    saves = store.saves
    jar.forget_app("music")
    check("jar: forgetting an unknown app doesn't save", store.saves == saves)
    jar.forget_user("bob")
    check("jar: forget one user", store.saved == {"other": {"ann": {"t": "9"}}})
    saves = store.saves
    jar.forget_user("nobody")
    check("jar: forgetting an unknown user doesn't save", store.saves == saves)
    reloaded = cookies.UpstreamCookieJar(store)
    await reloaded.async_load()
    check("jar: survives a restart", reloaded.cookies_for("other", "ann") == {"t": "9"})
