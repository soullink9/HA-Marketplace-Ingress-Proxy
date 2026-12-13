"""proxy.py: the reverse proxy, over real HTTP and websockets, on Home Assistant's own web server.

A fake app and a fake ESPHome Device Builder run on 127.0.0.1; the browser only ever talks to Home Assistant.
"""

import asyncio
import base64
from collections.abc import Awaitable, Callable
import gzip
import json
import logging
from typing import Any

import aiohttp
from aiohttp import web
from common import DOMAIN, add_entry, app_data, check, esphome_app, loaded
from homeassistant.core import HomeAssistant
import pytest

from custom_components.ingress_proxy import proxy
from custom_components.ingress_proxy.const import session_cookie_name
from custom_components.ingress_proxy.models import DATA_KEY, IngressProxyData

BIG_BODY = bytes(range(256)) * 4096  # 1 MiB
GZIPPED = gzip.compress(b"compressed " * 1000)


def make_app(seen: dict[str, Any]) -> web.Application:
    """An app with a page for each behaviour the proxy has to get right. `seen` collects what reached it."""
    routes = web.RouteTableDef()

    @routes.get("/")
    async def home(request: web.Request) -> web.Response:
        return web.Response(text="home")

    @routes.get("/login")
    async def login(request: web.Request) -> web.Response:
        # A full URL to the app's own address, as many apps send.
        response = web.Response(status=302, headers={"Location": f"http://{request.host}/dashboard"})
        response.headers.add("Set-Cookie", "sid=abc; Path=/; Priority=High; HttpOnly")
        response.headers.add("Set-Cookie", "lang=en; Path=/")
        return response

    @routes.get("/away")
    async def away(request: web.Request) -> web.Response:
        # An open redirect: the app sends the browser wherever ?to= says.
        return web.Response(status=302, headers={"Location": request.query.get("to", "https://elsewhere.example/")})

    @routes.get("/logout")
    async def logout(request: web.Request) -> web.Response:
        response = web.Response(text="bye")
        response.headers.add("Set-Cookie", "sid=; Path=/; Max-Age=0")
        return response

    @routes.get("/whoami")
    async def whoami(request: web.Request) -> web.Response:
        seen["headers"] = dict(request.headers)
        seen["raw_path"] = request.raw_path
        return web.json_response({"cookies": dict(request.cookies)})

    @routes.get("/odd/{tail:.*}")
    async def odd(request: web.Request) -> web.Response:
        seen["raw_path"] = request.raw_path
        return web.Response(text="ok")

    @routes.post("/echo")
    async def echo(request: web.Request) -> web.Response:
        body = await request.read()
        seen["upload"] = {
            "length": len(body),
            "intact": body == BIG_BODY,
            "content_length": request.headers.get("Content-Length"),
            "chunked": request.headers.get("Transfer-Encoding"),
        }
        return web.Response(text=str(len(body)))

    @routes.get("/gzip")
    async def gzipped(request: web.Request) -> web.Response:
        return web.Response(body=GZIPPED, headers={"Content-Encoding": "gzip", "Content-Type": "text/plain"})

    @routes.get("/stream")
    async def stream(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse()
        await response.prepare(request)
        for index in range(5):
            await response.write(f"part {index}\n".encode())
            await asyncio.sleep(0.02)
        await response.write_eof()
        return response

    @routes.get("/break")
    async def broken(request: web.Request) -> web.StreamResponse:
        # Promise 100 kB, send 10 kB, then drop the connection.
        response = web.StreamResponse(headers={"Content-Length": "100000"})
        await response.prepare(request)
        await response.write(b"x" * 10000)
        await asyncio.sleep(0.05)
        assert request.transport is not None
        request.transport.close()
        return response

    @routes.get("/framed")
    async def framed(request: web.Request) -> web.Response:
        return web.Response(
            text="framed",
            headers={
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
                "Strict-Transport-Security": "max-age=31536000",
            },
        )

    @routes.get("/ws")
    async def websocket(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(protocols=("v2.app",))
        await ws.prepare(request)
        seen["ws_protocol"] = ws.ws_protocol
        await ws.send_str("hello from the app")
        async for message in ws:
            if message.type is aiohttp.WSMsgType.TEXT:
                if message.data == "close with 4001":
                    await ws.close(code=4001)
                    break
                await ws.send_str("echo: " + message.data)
            elif message.type is aiohttp.WSMsgType.BINARY:
                await ws.send_bytes(message.data[::-1])
        seen["ws_close_code"] = ws.close_code
        return ws

    @routes.get("/api")
    async def token_websocket(request: web.Request) -> web.WebSocketResponse:
        # Like Zigbee2MQTT's frontend server with an auth_token: accept the websocket, then close it with 4401
        # unless the token is in the query string. The web page shows its login form only on that close code.
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if request.query.get("token") != "z2m-secret":
            await ws.close(code=4401, message=b"Unauthorized")
            return ws
        await ws.send_str('{"topic": "bridge/state", "payload": {"state": "online"}}')
        await ws.close()
        return ws

    @routes.get("/basic")
    async def basic(request: web.Request) -> web.Response:
        # An app behind HTTP Basic, like the older ESPHome dashboard with a password.
        expected = "Basic " + base64.b64encode(b"admin:hunter2").decode()
        if request.headers.get("Authorization") != expected:
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="app"'})
        return web.Response(text="logged in")

    app = web.Application(client_max_size=8 * 1024 * 1024)  # aiohttp's default (1 MiB) would refuse BIG_BODY
    app.add_routes(routes)
    return app


class Apps:
    """The fake apps, set up in Home Assistant, with what reached them."""

    def __init__(self, hass: HomeAssistant, url: str, esphome_url: str) -> None:
        """Keep the addresses; `seen` and `esphome` fill in as requests arrive."""
        self.hass = hass
        self.url = url
        self.esphome_url = esphome_url
        self.seen: dict[str, Any] = {}
        self.esphome: dict[str, Any] = {}

    @property
    def data(self) -> IngressProxyData:
        """What the integration holds."""
        return self.hass.data[DATA_KEY]


@pytest.fixture
async def apps(hass: HomeAssistant, serve: Callable[[web.Application], Awaitable[str]]) -> Apps:
    """The fake app as `app` (kept logins, admins only), `open` (no kept logins, for everyone), `basic` (HTTP Basic),
    and the fake Device Builder as `esp`."""
    seen: dict[str, Any] = {}
    esphome: dict[str, Any] = {}
    url = await serve(make_app(seen))
    esphome_url = await serve(esphome_app(esphome))
    apps = Apps(hass, url, esphome_url)
    apps.seen, apps.esphome = seen, esphome
    headers = {"X-App-Token": "from-settings"}
    await add_entry(hass, app_data("app", url, headers=headers))
    await add_entry(hass, app_data("open", url, headers=headers, persist_login=False, require_admin=False))
    await add_entry(hass, app_data("basic", url, username="admin", password="hunter2"))
    await add_entry(hass, app_data("esp", esphome_url, username="admin", password="hunter2", login_method="esphome"))
    return apps


async def test_who_gets_in(hass, apps, browser, user_browser, admin):
    """No session, another app's session, a user on an admins-only app: 401, and nothing reaches the app."""
    async with browser.http.get(browser.url("nope")) as response:
        check("unknown app: 404", response.status == 404)
    async with browser.http.get(browser.url("app")) as response:
        check("no session: 401", response.status == 401 and "sidebar" in await response.text())
    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
        await browser.http.ws_connect(browser.url("app", "ws"))
    check("no session: websocket refused", refused.value.status == 401)

    open_session = (await user_browser.open_panel("open"))["session"]
    headers = {"Cookie": f"{session_cookie_name('app')}={open_session}"}
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as plain:
        async with plain.get(browser.url("app"), headers=headers) as response:
            check("another app's session: 401", response.status == 401)
        async with plain.get(
            browser.url("app"), headers={"Cookie": f"{session_cookie_name('app')}=made-up"}
        ) as response:
            check("a made-up session: 401", response.status == 401)
    check("nothing reached the app", apps.seen == {})

    # A user's session for an admins-only app (made while it was open to users, say).
    user_session = apps.data.sessions.create("app", (await hass.auth.async_get_users())[-1].id)
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as plain:
        async with plain.get(
            browser.url("app"), headers={"Cookie": f"{session_cookie_name('app')}={user_session}"}
        ) as response:
            check("a user's session on an admins-only app: 401", response.status == 401)

    # The user behind a session is checked on every request.
    await browser.open_panel("app")
    async with browser.http.get(browser.url("app")) as response:
        check("admin: in", response.status == 200)
    await hass.auth.async_update_user(admin, group_ids=["system-users"])
    async with browser.http.get(browser.url("app")) as response:
        check("demoted administrator: 401 at once", response.status == 401)
    await hass.auth.async_update_user(admin, group_ids=["system-admin"])
    await hass.auth.async_deactivate_user(admin)
    async with browser.http.get(browser.url("app")) as response:
        check("deactivated: 401 at once", response.status == 401)
    await hass.auth.async_activate_user(admin)
    hass.auth._store._users.pop(admin.id)  # noqa: SLF001  (gone without the user_removed event, which ends sessions)
    async with browser.http.get(browser.url("app")) as response:
        check("deleted: 401", response.status == 401)


async def test_pages(hass, apps, browser, hass_url):
    """Redirects, cookies, headers, paths, uploads, compression, streaming and security headers."""
    await browser.open_panel("app")
    browser.http.cookie_jar.update_cookies({"browser_pref": "1"}, response_url=aiohttp.client.URL(browser.url("app")))
    async with browser.http.get(f"{hass_url}/api/ingress_proxy/app?a=1", allow_redirects=False) as response:
        check(
            "bare prefix: redirect to the trailing /",
            response.status == 307 and response.headers["Location"] == "/api/ingress_proxy/app/?a=1",
            response.headers,
        )
    async with browser.http.get(browser.url("app")) as response:
        check("front page", response.status == 200 and await response.text() == "home")

    async with browser.http.get(browser.url("app", "login"), allow_redirects=False) as response:
        check(
            "login redirect rewritten",
            response.status == 302 and response.headers["Location"] == "/api/ingress_proxy/app/dashboard",
            response.headers.get("Location"),
        )
        check("login cookies kept away from the browser", "Set-Cookie" not in response.headers)
    admin_id = [u for u in await hass.auth.async_get_users() if u.name == "Ann Admin"][0].id
    check(
        "login cookies kept in Home Assistant, for that user, Priority not taken for a cookie",
        apps.data.cookie_jar.cookies_for("app", admin_id) == {"sid": "abc", "lang": "en"},
        apps.data.cookie_jar.cookies_for("app", admin_id),
    )

    async with browser.http.get(browser.url("app", "whoami")) as response:
        body = await response.json()
    headers = apps.seen["headers"]
    check(
        "app gets the kept and the browser's cookies, not the session",
        body["cookies"] == {"browser_pref": "1", "sid": "abc", "lang": "en"},
        body,
    )
    check("app gets its own address as Host", headers.get("Host") == apps.url.removeprefix("http://"))
    check(
        "app gets the prefix and forwarded headers",
        headers.get("X-Ingress-Path") == "/api/ingress_proxy/app"
        and headers.get("X-Forwarded-Host") == hass_url.removeprefix("http://")
        and headers.get("X-Forwarded-For") == "127.0.0.1",
        headers,
    )
    check("app gets the token from the settings", headers.get("X-App-Token") == "from-settings")
    check("app gets no Origin or Referer", "Origin" not in headers and "Referer" not in headers)

    async with browser.http.get(browser.url("app", "odd/a%2Fb%20c;x=1?q=%26&r=1")) as response:
        check(
            "odd path and query reach the app exactly",
            apps.seen["raw_path"] == "/odd/a%2Fb%20c;x=1?q=%26&r=1",
            apps.seen["raw_path"],
        )
    # encoded=True: sent exactly as written (a browser would tidy it away, but a hand-made request needn't).
    async with browser.http.get(aiohttp.client.URL(browser.url("app", "odd/%2e%2e/secret"), encoded=True)) as response:
        check("encoded .. refused", response.status == 400)

    async with browser.http.post(browser.url("app", "echo"), data=BIG_BODY) as response:
        await response.read()
        check("1 MiB upload accepted", response.status == 200, response.status)
    upload = apps.seen.get("upload", {})
    check("1 MiB upload arrives whole", upload.get("intact"), upload)
    check(
        "upload keeps its Content-Length (not chunked)",
        upload.get("content_length") == str(len(BIG_BODY)) and upload.get("chunked") is None,
        upload,
    )

    async with browser.http.get(browser.url("app", "gzip"), headers={"Accept-Encoding": "gzip"}) as response:
        raw = await response.read()
        check("gzip passes through untouched", raw == GZIPPED and response.headers.get("Content-Encoding") == "gzip")
        check("gzip keeps its Content-Length", response.headers.get("Content-Length") == str(len(GZIPPED)))
    async with browser.http.head(browser.url("app", "gzip")) as response:
        check("HEAD works", response.status == 200 and response.headers.get("Content-Length") == str(len(GZIPPED)))

    async with browser.http.get(browser.url("app", "stream")) as response:
        parts = [chunk async for chunk in response.content.iter_any()]
        text = b"".join(parts).decode()
        check("streamed reply arrives whole", text == "".join(f"part {i}\n" for i in range(5)), text)
        check("streamed reply arrives in pieces", len(parts) > 1, len(parts))

    outcome = "complete"
    try:
        # Left open, the browser would wait forever for the rest; the timeout turns that into a failure.
        async with browser.http.get(browser.url("app", "break"), timeout=aiohttp.ClientTimeout(total=5)) as response:
            await response.read()
    except aiohttp.ClientPayloadError:
        outcome = "cut off"
    except TimeoutError:
        outcome = "left hanging"
    check("a reply the app broke off is cut off for the browser too", outcome == "cut off", outcome)

    async with browser.http.get(browser.url("app", "framed")) as response:
        check(
            "X-Frame-Options and HSTS dropped",
            "X-Frame-Options" not in response.headers and "Strict-Transport-Security" not in response.headers,
        )
        check(
            "frame-ancestors dropped from the policy",
            response.headers.get("Content-Security-Policy") == "default-src 'self'",
        )

    async with browser.http.get(browser.url("app", "logout")) as response:
        await response.read()
    check("logout deletes the kept cookie", apps.data.cookie_jar.cookies_for("app", admin_id) == {"lang": "en"})

    async with browser.http.get(browser.url("app", "away"), allow_redirects=False) as response:
        check("redirect to another site refused", response.status == 502 and "outside" in await response.text())
    async with browser.http.get(browser.url("app", "away?to=/config"), allow_redirects=False) as response:
        check(
            "redirect from the app's root kept inside the app",
            response.status == 302 and response.headers["Location"] == "/api/ingress_proxy/app/config",
            response.headers.get("Location"),
        )


async def test_stale_session_cookies(hass, apps, browser):
    """A browser can hold the session cookie for two paths and sends both; any valid one gets in."""
    session = (await browser.open_panel("app"))["session"]
    name = session_cookie_name("app")
    for header in (
        f"{name}={session}; {name}=left-over; ingress_proxy_session=from-an-older-version",
        f"{name}=left-over; {name}={session}",
    ):
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as plain:
            async with plain.get(browser.url("app", "whoami"), headers={"Cookie": header + "; theme=dark"}) as response:
                body = await response.json()
                check(f"a valid session among stale ones gets in ({header[:40]}...)", response.status == 200)
                check("and no session cookie reaches the app", body["cookies"] == {"theme": "dark"}, body)


async def test_without_kept_logins(hass, apps, user_browser):
    """An app with persist login off: the browser keeps its cookies, under the app's path; Home Assistant none."""
    await user_browser.open_panel("open")
    async with user_browser.http.get(user_browser.url("open", "login"), allow_redirects=False) as response:
        cookies = response.headers.getall("Set-Cookie", [])
        check(
            "persist login off: cookies go to the browser, under the app's path",
            "sid=abc; Path=/api/ingress_proxy/open; Priority=High; HttpOnly" in cookies,
            cookies,
        )
    async with user_browser.http.get(user_browser.url("open", "whoami")) as response:
        body = await response.json()
        check("persist login off: the browser sends them back", body["cookies"].get("sid") == "abc", body)
    check("persist login off: Home Assistant keeps none", apps.data.cookie_jar._cookies.get("open") is None)


async def test_websockets(hass, apps, browser):
    """Subprotocols, text and binary both ways, close codes both ways, the size limit, and tokens in the query."""
    await browser.open_panel("app")
    async with browser.http.ws_connect(browser.url("app", "ws"), protocols=("v1.app", "v2.app")) as ws:
        check(
            "websocket: subprotocol agreed end to end",
            ws.protocol == "v2.app" and apps.seen["ws_protocol"] == "v2.app",
            ws.protocol,
        )
        check("websocket: app speaks first", (await ws.receive(timeout=2)).data == "hello from the app")
        await ws.send_str("hi")
        check("websocket: text both ways", (await ws.receive(timeout=2)).data == "echo: hi")
        await ws.send_bytes(b"\x00\x01\x02")
        check("websocket: binary both ways", (await ws.receive(timeout=2)).data == b"\x02\x01\x00")
        await ws.close(code=4000)
    await asyncio.sleep(0.1)
    check("websocket: browser's close code reaches the app", apps.seen.get("ws_close_code") == 4000, apps.seen)

    async with browser.http.ws_connect(browser.url("app", "ws")) as ws:
        await ws.receive(timeout=2)
        await ws.send_str("close with 4001")
        message = await ws.receive(timeout=2)
        check(
            "websocket: app's close code reaches the browser",
            message.type is aiohttp.WSMsgType.CLOSE and ws.close_code == 4001,
            (message.type, ws.close_code),
        )

    async with browser.http.ws_connect(browser.url("app", "api")) as ws:
        await ws.receive(timeout=2)
        check("token websocket: 4401 reaches the page, so it asks for the token", ws.close_code == 4401, ws.close_code)
    async with browser.http.ws_connect(browser.url("app", "api?token=z2m-secret")) as ws:
        message = await ws.receive(timeout=2)
        check("token websocket: the token in the query reaches the app", "online" in str(message.data), message)

    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
        await browser.http.ws_connect(browser.url("app", "no-websocket-here"))
    check("app refuses the upgrade: 502", refused.value.status == 502)


async def test_websocket_size_limit(hass, apps, browser, monkeypatch):
    """A message bigger than the limit closes the websocket (1009: too big) instead of being relayed."""
    monkeypatch.setattr(proxy, "WEBSOCKET_MAX_MESSAGE_BYTES", 1024)
    await browser.open_panel("app")
    async with browser.http.ws_connect(browser.url("app", "ws")) as ws:
        await ws.receive(timeout=2)
        await ws.send_str("small")
        check("websocket: a message within the limit is relayed", (await ws.receive(timeout=2)).data == "echo: small")
        await ws.send_str("x" * 2048)
        message = await ws.receive(timeout=2)
        check(
            "websocket: a message over the limit closes it, unrelayed",
            message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED) and ws.close_code == 1009,
            (message, ws.close_code),
        )


async def test_limits(hass, apps, browser, monkeypatch):
    """Too many requests or websockets open for one app: 503 with Retry-After; nothing left counted afterwards."""
    await browser.open_panel("app")
    monkeypatch.setattr(proxy, "MAX_REQUESTS_PER_APP", 0)
    async with browser.http.get(browser.url("app")) as response:
        check("limits: too many requests: 503", response.status == 503 and response.headers["Retry-After"] == "5")
    monkeypatch.setattr(proxy, "MAX_REQUESTS_PER_APP", 100)
    monkeypatch.setattr(proxy, "MAX_WEBSOCKETS_PER_APP", 0)
    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
        await browser.http.ws_connect(browser.url("app", "ws"))
    check("limits: too many websockets: 503", refused.value.status == 503)
    async with browser.http.get(browser.url("app")) as response:
        check("limits: an app with room gets in", response.status == 200)


async def test_app_down(hass, apps, browser, caplog, closed_url, serve):
    """An app that stops answering: 502 for the browser, logged once at info, and once more when it's back."""
    await browser.open_panel("app")
    caplog.set_level(logging.INFO, logger="custom_components.ingress_proxy")
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, "app")
    app = apps.data.apps["app"]
    # The app goes away: point the loaded app at an address where nothing answers.
    apps.data.apps["app"] = type(app)(**{**vars(app), "url": closed_url})
    for _ in range(3):
        async with browser.http.get(browser.url("app")) as response:
            check(
                "app down: 502 that names it",
                response.status == 502 and "App can't be reached" in await response.text(),
            )
    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
        await browser.http.ws_connect(browser.url("app", "ws"))
    check("app down: websocket 502", refused.value.status == 502)
    down = [r for r in caplog.records if "can't be reached" in r.getMessage()]
    check(
        "app down: logged once, at info",
        len(down) == 1 and down[0].levelno == logging.INFO,
        [r.getMessage() for r in down],
    )
    check("app down: the log doesn't give the address", closed_url.split(":")[-1] not in down[0].getMessage())

    apps.data.apps["app"] = app
    for _ in range(2):
        async with browser.http.get(browser.url("app")) as response:
            check("back: 200", response.status == 200)
    back = [r for r in caplog.records if "can be reached again" in r.getMessage()]
    check("back: logged once", len(back) == 1 and back[0].levelno == logging.INFO)
    check("the entry stays loaded throughout", loaded(entry))

    # A Device Builder that goes away between its token running out and the next login.
    await browser.open_panel("esp")
    esp = apps.data.apps["esp"]
    apps.data.apps["esp"] = type(esp)(**{**vars(esp), "url": closed_url})
    apps.data.logins.forget("esp")
    async with browser.http.get(browser.url("esp", "devices")) as response:
        check("esphome down while logging in: 502", response.status == 502)
    check("esphome down while logging in: counted as unreachable", "esp" in apps.data.unreachable)
    apps.data.apps["esp"] = esp

    # A websocket that the app refuses still shows the app is there.
    apps.data.unreachable.add("app")
    with pytest.raises(aiohttp.WSServerHandshakeError):
        await browser.http.ws_connect(browser.url("app", "no-websocket-here"))
    check("refused upgrade: the app counts as back", "app" not in apps.data.unreachable)


async def test_basic_login(hass, apps, browser):
    """Home Assistant's HTTP Basic login replaces the browser's; an app without one still challenges the browser."""
    await browser.open_panel("basic")
    await browser.open_panel("app")
    async with browser.http.get(
        browser.url("basic", "basic"), headers={"Authorization": "Basic d3Jvbmc6d3Jvbmc="}
    ) as response:
        check(
            "basic login: the app lets the browser in on Home Assistant's login",
            response.status == 200 and await response.text() == "logged in",
            response.status,
        )
    async with browser.http.get(browser.url("app", "basic")) as response:
        check(
            "basic login: an app without a login still gets its challenge to the browser",
            response.status == 401 and "WWW-Authenticate" in response.headers,
        )


async def test_esphome_login(hass, apps, browser):
    """The Device Builder is logged in to once; after Log out, both REST and the websocket log in again."""
    await browser.open_panel("esp")
    check("esphome: logged in at set-up", apps.esphome["issued"] == ["token1"], apps.esphome)
    async with browser.http.get(browser.url("esp", "devices")) as response:
        check("esphome: logged in, REST works", response.status == 200 and await response.json() == ["kitchen"])
    async with browser.http.ws_connect(browser.url("esp", "ws")) as ws:
        info = json.loads((await ws.receive(timeout=2)).data)
        check("esphome: websocket logged in, so no login screen", info.get("requires_auth") is False, info)
        await ws.send_str(json.dumps({"command": "devices/list", "message_id": "1"}))
        reply = json.loads((await ws.receive(timeout=2)).data)
        check("esphome: commands work over it", reply.get("result") == "ok", reply)
    check("esphome: one login for all of that", apps.esphome["issued"] == ["token1"], apps.esphome)

    apps.esphome["tokens"].clear()  # someone pressed Log out in the Device Builder
    async with browser.http.ws_connect(browser.url("esp", "ws")) as ws:
        info = json.loads((await ws.receive(timeout=2)).data)
        check("esphome: after Log out the websocket logs in again", info.get("requires_auth") is False, info)
    async with browser.http.get(browser.url("esp", "devices")) as response:
        check("esphome: and REST uses the new token", response.status == 200)
    check("esphome: logged in twice in all", apps.esphome["issued"] == ["token1", "token2"], apps.esphome)

    apps.esphome["tokens"].clear()
    async with browser.http.get(browser.url("esp", "devices")) as response:
        check("esphome: a refused token goes through as it is", response.status == 401)
    async with browser.http.get(browser.url("esp", "devices")) as response:
        check("esphome: and the next request logs in again", response.status == 200)


async def test_esphome_login_refused(hass, apps, browser):
    """The Device Builder's password changed: a 502 that says so, without the password, and a reauth flow."""
    await browser.open_panel("esp")
    apps.esphome["password"] = "changed"
    apps.esphome["tokens"].clear()
    apps.data.logins.forget("esp")
    for path in ("devices", "devices"):
        async with browser.http.get(browser.url("esp", path)) as response:
            text = await response.text()
            check("login refused: 502 that says so", response.status == 502 and "log in" in text, text)
            check("login refused: no password in it", "hunter2" not in text and "changed" not in text)
    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
        await browser.http.ws_connect(browser.url("esp", "ws"))
    check("login refused: websocket 502", refused.value.status == 502)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    check(
        "login refused: one reauth flow asks for the login again",
        [f["context"]["source"] for f in flows] == ["reauth"],
        flows,
    )


async def test_esphome_websocket_refused_after_log_out(hass, apps, browser):
    """Logged out, and the new login refused while opening the websocket: a 502 that says so."""
    await browser.open_panel("esp")
    apps.esphome["tokens"].clear()
    apps.esphome["password"] = "changed"
    with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
        await browser.http.ws_connect(browser.url("esp", "ws"))
    check("websocket login refused: 502", refused.value.status == 502)


async def test_esphome_not_a_device_builder_any_more(hass, apps, browser, monkeypatch):
    """Whatever answers no longer speaks like a Device Builder: a 502, but no reauth (Reconfigure fixes that)."""
    await browser.open_panel("esp")
    apps.data.logins.forget("esp")
    apps.esphome["speaks"] = False
    async with browser.http.get(browser.url("esp", "devices")) as response:
        check("not a Device Builder: 502", response.status == 502)
    check("not a Device Builder: no reauth", hass.config_entries.flow.async_progress_by_handler(DOMAIN) == [])


async def test_esphome_websocket_first_message_not_text(hass, apps, browser):
    """A Device Builder websocket whose first message isn't text is relayed as it is."""
    await browser.open_panel("esp")
    apps.esphome["first"] = b"\x01binary"
    async with browser.http.ws_connect(browser.url("esp", "ws")) as ws:
        message = await ws.receive(timeout=2)
        check(
            "first binary message relayed", message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.BINARY), message
        )


async def test_logs_leave_the_query_out(hass, apps, browser, caplog):
    """Debug logs name each request without its query string, which can hold tokens."""
    await browser.open_panel("app")
    caplog.set_level(logging.DEBUG, logger="custom_components.ingress_proxy")
    async with browser.http.get(browser.url("app", "whoami?token=s3cret")) as response:
        await response.read()
    messages = [r.getMessage() for r in caplog.records if r.name.endswith("proxy")]
    check("log: requests logged", any("/whoami?…" in message for message in messages), messages)
    check("log: no query string in them", not any("s3cret" in message for message in messages), messages)
