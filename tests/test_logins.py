"""logins.py: HTTP Basic, and logging in to an ESPHome Device Builder for its token."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import aiohttp
from aiohttp import web
from common import check, esphome_app
import pytest

from custom_components.ingress_proxy import logins
from custom_components.ingress_proxy.models import ProxiedApp

MUSIC = ProxiedApp(slug="music", title="Music", url="http://music:8095")
WITH_LOGIN = ProxiedApp(slug="esp", title="ESPHome", url="http://esphome:6052", username="admin", password="pa:ss é")


def test_basic_and_server_info():
    """The Basic header, the password kept out of repr, and reading the Device Builder's first message."""
    check(
        "basic: username:password in UTF-8, base64",
        logins.basic_authorization("admin", "pa:ss é") == "Basic YWRtaW46cGE6c3Mgw6k=",
    )
    check("password left out of the app's repr", "pa:ss" not in repr(WITH_LOGIN))
    check("esphome: server info asking for a login", logins.esphome_wants_login('{"requires_auth": true}'))
    for message in ('{"requires_auth": false}', "{}", "[]", "not json", '{"requires_auth": "yes"}'):
        check(f"esphome: no login asked by {message!r}", not logins.esphome_wants_login(message))


@pytest.fixture
async def client() -> AsyncIterator[aiohttp.ClientSession]:
    """The kind of client the proxy uses."""
    session = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
    yield session
    await session.close()


@pytest.fixture
async def esphome(serve: Callable[[web.Application], Awaitable[str]]) -> tuple[dict[str, Any], ProxiedApp]:
    """A fake Device Builder with a password, and the app that logs in to it."""
    state: dict[str, Any] = {}
    url = await serve(esphome_app(state))
    app = ProxiedApp(slug="esp", title="ESPHome", url=url, username="admin", password="hunter2", login_method="esphome")
    return state, app


async def test_without_websocket(client):
    """No username: no login. HTTP Basic: sent as is, no websocket needed."""
    store = logins.UpstreamLogins()
    check("no username: no login", await store.async_authorization(client, MUSIC) is None)
    check("basic: sent as is", await store.async_authorization(client, WITH_LOGIN) == "Basic YWRtaW46cGE6c3Mgw6k=")


async def test_esphome_login(client, esphome):
    """One login for many requests at once, a token per login, and refusals not retried at once."""
    state, app = esphome
    store = logins.UpstreamLogins()
    results = await asyncio.gather(*(store.async_authorization(client, app) for _ in range(5)))
    check("esphome: bearer token", results == ["Bearer token1"] * 5, results)
    check("esphome: one login for many requests at once", state["logins"] == [("admin", "hunter2")])
    store.forget("esp")
    check("esphome: forget logs in again", await store.async_authorization(client, app) == "Bearer token2")

    state["password"] = "other"
    store.forget("esp")
    with pytest.raises(logins.LoginRefused) as refused:
        await store.async_authorization(client, app)
    check("esphome: wrong password refused, without saying it", "hunter2" not in str(refused.value), refused.value)

    state["password"] = "hunter2"
    state["logins"].clear()
    with pytest.raises(logins.LoginRefused):
        await store.async_authorization(client, app)
    check("esphome: a refusal isn't retried straight away", state["logins"] == [])
    store.forget("esp")
    check("esphome: forget tries again at once", await store.async_authorization(client, app) == "Bearer token3")

    store.forget("esp")
    state["password"] = None
    check("esphome: no password set, nothing to send", await store.async_authorization(client, app) is None)


@pytest.mark.parametrize(
    "first",
    [None, b"\x00binary", "not json", "[1, 2]", '{"server_version": "1"}'],
    ids=["says hello", "binary", "not JSON", "not an object", "no requires_auth"],
)
async def test_not_a_device_builder(client, esphome, first):
    """Something that answers /ws, but not as a Device Builder does."""
    state, app = esphome
    if first is None:
        state["speaks"] = False
    else:
        state["first"] = first
    with pytest.raises(logins.NotEsphome):
        await logins.UpstreamLogins().async_authorization(client, app)


async def test_no_websocket_at_all(client, simple_app):
    """An app with no websocket at /ws (a 404 to the upgrade) isn't a Device Builder."""
    app = ProxiedApp(slug="esp", title="x", url=simple_app, username="admin", password="x", login_method="esphome")
    with pytest.raises(logins.NotEsphome):
        await logins.async_esphome_login(client, app)


async def test_waiting_for_another_login(client, esphome, monkeypatch):
    """Another request's login that never finishes: waiting for it gives up instead of queueing for ever."""
    state, app = esphome
    store = logins.UpstreamLogins()
    store.forget("esp")
    busy = store._locks.setdefault("esp", asyncio.Lock())
    await busy.acquire()
    monkeypatch.setattr(logins, "LOGIN_WAIT_SECONDS", 0.05)
    with pytest.raises(TimeoutError):
        await store.async_authorization(client, app)
    check("esphome: waiting for another login times out", state["logins"] == [])
    busy.release()
    check(
        "esphome: and the lock still works afterwards", await store.async_authorization(client, app) == "Bearer token1"
    )
