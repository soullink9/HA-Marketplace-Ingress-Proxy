"""config_flow.py: adding an app, Reconfigure, and logging in again (reauth), through Home Assistant's own flows.

Every error the form can show is reached, and each test ends with the form saved once the problem is fixed.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
from aiohttp import web
from common import DOMAIN, add_entry, app_data, check, esphome_app, loaded, self_signed
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, section
import probatio
import pytest

from custom_components.ingress_proxy import check as app_check, config_flow
from custom_components.ingress_proxy.client import async_reaches_metadata_service

TYPED = {
    "slug": "music",
    "title": " Music ",
    "url": "",  # filled in with the fake app's address
    "icon": "mdi:music",
    "require_admin": False,
    "persist_login": True,
    "advanced": {"keep_prefix": False, "verify_ssl": True, "local_storage": {"ma_access_token": "t"}},
    "login": {},
}


@pytest.fixture
def seen() -> list[dict[str, Any]]:
    """The requests that reached the fake app: path and headers."""
    return []


@pytest.fixture
async def app_url(serve: Callable[[web.Application], Awaitable[str]], seen: list[dict[str, Any]]) -> str:
    """A fake app that answers 401 unless it gets admin's HTTP Basic login (an error page still shows it's there)."""

    async def page(request: web.Request) -> web.Response:
        seen.append({"path": request.path, "headers": dict(request.headers)})
        if request.headers.get("Authorization") == "Basic YWRtaW46cGE6c3Mgw6k=":  # admin, pa:ss é
            return web.Response(text="logged in")
        return web.Response(status=401, text="who are you?")

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", page)
    return await serve(app)


@pytest.fixture
def typed(app_url: str) -> dict[str, Any]:
    """The form, filled in for the fake app."""
    return {**TYPED, "url": app_url + "/"}


async def start(hass: HomeAssistant) -> dict[str, Any]:
    """Open the form that adds an app."""
    result: dict[str, Any] = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return result


async def send(hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any]) -> dict[str, Any]:
    """Send the form, and wait for whatever it set off (setting up the new app) to finish."""
    answer: dict[str, Any] = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    await hass.async_block_till_done()
    return answer


async def reconfigure(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Open an app's Reconfigure form (the app's ⋮ menu)."""
    result: dict[str, Any] = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    return result


def suggested(schema: probatio.Schema) -> dict[str, Any]:
    """What the form shows filled in, sections included."""
    values: dict[str, Any] = {}
    for key, value in schema.schema.items():
        if isinstance(value, section):
            values[str(key)] = suggested(value.schema)
        elif (description := getattr(key, "description", None)) and "suggested_value" in description:
            values[str(key)] = description["suggested_value"]
    return values


def fields(schema: probatio.Schema) -> dict[str, Any]:
    """The form's fields by name (top level only)."""
    return {str(key): key for key in schema.schema}


async def test_add_an_app(hass, typed, seen, app_url):
    """The form tidies what's typed, checks the app answers, saves flat data, and the panel appears."""
    result = await start(hass)
    check("form: shown", result["type"] is FlowResultType.FORM and result["step_id"] == "user", result)
    check("form: asks for the slug when adding", "slug" in fields(result["data_schema"]))
    check(
        "form: example addresses filled in",
        result["description_placeholders"] == config_flow.DESCRIPTION_PLACEHOLDERS,
    )
    login = result["data_schema"].schema["login"]
    check("form: login section closed when adding", login.options == {"collapsed": True})
    login_fields = {str(key): key for key in login.schema.schema}
    shown_with_username = {"field": "username", "operator": "exists"}
    check(
        "form: password and how to log in only shown once a username is typed",
        login_fields["password"].visible == shown_with_username
        and login_fields["login_method"].visible == shown_with_username
        and getattr(login_fields["username"], "visible", None) is None,
    )

    result = await send(hass, result, typed)
    check("form: an error page still counts as reachable", result["type"] is FlowResultType.CREATE_ENTRY, result)
    check("form: checked the app's front page", seen[0]["path"] == "/")
    check("form: title tidied", result["title"] == "Music")
    entry: ConfigEntry = result["result"]
    check(
        "form: saved flat",
        dict(entry.data)
        == {
            "title": "Music",
            "icon": "mdi:music",
            "require_admin": False,
            "persist_login": True,
            "keep_prefix": False,
            "verify_ssl": True,
            "slug": "music",
            "url": app_url,
            "headers": {},
            "local_storage": {"ma_access_token": "t"},
            "username": "",
            "password": "",
            "login_method": "basic",
        },
        entry.data,
    )
    check("form: slug is the unique id", entry.unique_id == "music")
    check("form: the app is set up", loaded(entry), entry.state)
    check("form: its panel is in the sidebar", "proxy-music" in hass.data[DATA_PANELS])

    result = await send(hass, await start(hass), typed)
    check("form: slug taken", result["errors"] == {"slug": "slug_taken"}, result)
    check("form: what was typed is kept", suggested(result["data_schema"])["title"] == " Music ")
    result = await send(hass, result, {**typed, "slug": "music2"})
    check("form: another slug is fine", result["type"] is FlowResultType.CREATE_ENTRY, result)


async def test_typing_mistakes(hass, typed, seen):
    """Field errors are shown without contacting the app, and the form saves once they're fixed."""
    result = await start(hass)
    result = await send(hass, result, {**typed, "slug": "Music", "url": "music:8095", "title": " "})
    check(
        "form: field errors",
        result["errors"] == {"slug": "invalid_slug", "url": "invalid_url", "title": "invalid_title"},
        result["errors"],
    )
    for advanced, error in (
        ({"headers": {"X": "a\nb"}}, "invalid_headers"),
        ({"local_storage": ["not", "a", "mapping"]}, "invalid_local_storage"),
        ({"local_storage": {"hassTokens": "{}"}}, "reserved_local_storage"),
    ):
        result = await send(hass, result, {**typed, "advanced": advanced})
        check(f"form: {error}", result["errors"] == {"base": error}, result["errors"])
    for login, error in (
        ({"username": "admin"}, "missing_password"),
        ({"username": "ad:min", "password": "x"}, "invalid_username"),
    ):
        result = await send(hass, result, {**typed, "login": login})
        check(f"login: {error}", result["errors"] == {"base": error}, result["errors"])
    check("form: nothing sent to the app while the form has errors", seen == [])
    result = await send(hass, result, typed)
    check("form: saved once fixed", result["type"] is FlowResultType.CREATE_ENTRY, result)


async def test_metadata_services_refused(hass, typed, resolver):
    """Cloud metadata services are refused, by address or by a name that leads to one; nothing contacts them."""
    resolver["metadata.example"] = ["10.0.0.9", "169.254.169.254"]
    resolver["metadata6.example"] = ["fd00:ec2::254"]
    result = await start(hass)
    for url in (
        "http://169.254.169.254",
        "http://169.254.169.254:80/latest",
        "http://[fd00:ec2::254]",
        "http://[::ffff:169.254.169.254]",
        "http://metadata.example",
        "http://metadata6.example",
    ):
        result = await send(hass, result, {**typed, "url": url})
        check(f"form: metadata service refused: {url}", result["errors"] == {"url": "metadata_address"}, result)
    result = await send(hass, result, typed)
    check("form: saved once fixed", result["type"] is FlowResultType.CREATE_ENTRY, result)

    # Private and loopback addresses are what the proxy is for; a name that doesn't resolve may just be down.
    for url in ("http://127.0.0.1:8123", "http://192.168.1.20:8095", "http://[::1]:8080", "http://169.254.1.1"):
        check(f"local address allowed: {url}", not await async_reaches_metadata_service(hass, url))
    check("a name that doesn't resolve isn't refused", not await async_reaches_metadata_service(hass, "http://nope"))
    check("no host, nothing to refuse", not await async_reaches_metadata_service(hass, "http:///x"))


async def test_app_that_cant_be_reached(hass, typed, closed_url, monkeypatch):
    """Down, a certificate that can't be verified, and an app that never answers: each says so, then saves."""
    result = await start(hass)
    result = await send(hass, result, {**typed, "url": closed_url})
    check("form: unreachable", result["errors"] == {"base": "cannot_connect"}, result["errors"])

    async def page(request: web.Request) -> web.Response:
        return web.Response(text="secure")

    app = web.Application()
    app.router.add_get("/", page)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=self_signed())
    await site.start()
    https_url = f"https://127.0.0.1:{runner.addresses[0][1]}"
    try:
        result = await send(hass, result, {**typed, "url": https_url})
        check("form: certificate", result["errors"] == {"base": "certificate"}, result["errors"])
        unchecked = {**typed, "url": https_url, "advanced": {**typed["advanced"], "verify_ssl": False}}
        result = await send(hass, result, unchecked)
        check("form: certificate check off saves", result["type"] is FlowResultType.CREATE_ENTRY, result)
    finally:
        await hass.config_entries.async_unload(result["result"].entry_id)
        await runner.cleanup()

    async def hang(request: web.Request) -> web.Response:
        await asyncio.sleep(1)
        return web.Response()

    slow = web.Application()
    slow.router.add_get("/", hang)
    slow_runner = web.AppRunner(slow)
    await slow_runner.setup()
    slow_site = web.TCPSite(slow_runner, "127.0.0.1", 0)
    await slow_site.start()
    monkeypatch.setattr(app_check, "CHECK_TIMEOUT_SECONDS", 0.1)
    try:
        result = await send(
            hass, await start(hass), {**typed, "slug": "slow", "url": f"http://127.0.0.1:{slow_runner.addresses[0][1]}"}
        )
        check("form: timeout", result["errors"] == {"base": "cannot_connect"}, result["errors"])
    finally:
        await slow_runner.cleanup()


async def test_login_section(hass, typed, seen):
    """HTTP Basic is checked with the login; a refusal says so; no username means no login at all."""
    with_login = {**typed, "login": {"username": " admin ", "password": "wrong", "login_method": "basic"}}
    result = await send(hass, await start(hass), with_login)
    check("login: basic refused with 401", result["errors"] == {"base": "invalid_auth"}, result["errors"])
    with_login["login"]["password"] = "pa:ss é"
    result = await send(hass, result, with_login)
    check(
        "login: basic checked with the login", seen[-1]["headers"].get("Authorization") == "Basic YWRtaW46cGE6c3Mgw6k="
    )
    data = result["result"].data
    check(
        "login: saved flat, username tidied",
        (data["username"], data["password"], data["login_method"]) == ("admin", "pa:ss é", "basic"),
        data,
    )
    check("login: the app is set up with it", loaded(result["result"]))

    # Home Assistant leaves hidden fields out of what the form sends: no username, so no password or method.
    result = await send(
        hass, await start(hass), {**typed, "slug": "stray", "login": {"username": " ", "password": "stray"}}
    )
    data = result["result"].data
    check("login: no username, no password kept", data["username"] == "" and data["password"] == "", data)
    check("login: no username, no Authorization", "Authorization" not in seen[-1]["headers"])


@pytest.fixture
async def esphome(serve: Callable[[web.Application], Awaitable[str]]) -> tuple[dict[str, Any], str]:
    """A fake ESPHome Device Builder with a password, and its address."""
    state: dict[str, Any] = {}
    return state, await serve(esphome_app(state))


async def test_esphome_login(hass, typed, esphome, simple_app, monkeypatch):
    """An ESPHome Device Builder is logged in to for real; a wrong password, or no Device Builder, says so."""
    state, url = esphome
    esphome_login = {
        **typed,
        "url": url,
        "login": {"username": "admin", "password": "wrong", "login_method": "esphome"},
    }
    result = await send(hass, await start(hass), esphome_login)
    check("login: esphome refused", result["errors"] == {"base": "invalid_auth"}, result["errors"])
    result = await send(hass, result, {**esphome_login, "url": simple_app})
    check("login: not a Device Builder", result["errors"] == {"base": "not_esphome"}, result["errors"])

    async def unreachable(*args: Any) -> None:
        raise aiohttp.ClientConnectionError("gone")

    with monkeypatch.context() as patched:
        patched.setattr(app_check, "async_esphome_login", unreachable)
        result = await send(hass, result, esphome_login)
    check("login: esphome gone while logging in", result["errors"] == {"base": "cannot_connect"}, result["errors"])

    esphome_login["login"]["password"] = "hunter2"
    result = await send(hass, result, esphome_login)
    check("login: esphome logged in to check", result["type"] is FlowResultType.CREATE_ENTRY, result)
    check("login: and again when set up, keeping that token", state["issued"] == ["token1", "token2"], state)


async def test_reconfigure(hass, app_url, seen):
    """Everything but the slug can change; the saved password is never shown, and a blank one keeps it."""
    entry = await add_entry(hass, app_data("music", app_url, headers={"X-Key": "1"}))
    result = await reconfigure(hass, entry)
    check("reconfigure: no slug field", "slug" not in fields(result["data_schema"]))
    shown = suggested(result["data_schema"])
    check(
        "reconfigure: saved settings shown, advanced ones in their section",
        shown["title"] == "Music" and shown["advanced"]["headers"] == {"X-Key": "1"} and "headers" not in shown,
        shown,
    )
    check(
        "reconfigure: login section closed without a login",
        result["data_schema"].schema["login"].options == {"collapsed": True},
    )
    changed = {key: value for key, value in TYPED.items() if key != "slug"}
    changed |= {"url": app_url, "title": "Music Assistant"}
    result = await send(hass, result, {**changed, "url": "nope"})
    check("reconfigure: errors shown", result["errors"] == {"url": "invalid_url"}, result)
    result = await send(hass, result, changed)
    check("reconfigure: saved", result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful")
    check(
        "reconfigure: slug kept, title changed, headers cleared",
        entry.data["slug"] == "music" and entry.title == "Music Assistant" and entry.data["headers"] == {},
        entry.data,
    )
    check(
        "reconfigure: reloaded with the new settings", loaded(entry) and entry.runtime_data.title == "Music Assistant"
    )

    # An app Home Assistant logs in to.
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "username": "admin", "password": "pa:ss é", "login_method": "basic"}
    )
    result = await reconfigure(hass, entry)
    shown = suggested(result["data_schema"])
    check(
        "reconfigure: login shown, the password never sent to the browser",
        shown["login"] == {"username": "admin", "login_method": "basic"} and "pa:ss" not in repr(shown),
        shown,
    )
    check("reconfigure: login section open", result["data_schema"].schema["login"].options == {"collapsed": False})
    result = await send(
        hass, result, {**changed, "login": {"username": "admin", "password": "", "login_method": "basic"}}
    )
    check("reconfigure: a blank password keeps the saved one", entry.data["password"] == "pa:ss é", entry.data)
    check("reconfigure: and logs in with it", seen[-1]["headers"].get("Authorization") == "Basic YWRtaW46cGE6c3Mgw6k=")
    result = await reconfigure(hass, entry)
    await send(hass, result, {**changed, "login": {"username": ""}})
    check(
        "reconfigure: clearing the username removes the login",
        entry.data["username"] == "" and entry.data["password"] == "",
        entry.data,
    )


async def test_log_in_again(hass, app_url, seen):
    """A login the app refuses at set-up asks for it again (reauth); fixed, the app is set up."""
    entry = await add_entry(hass, app_data("music", app_url, username="admin", password="old"))
    check("reauth: the refused app isn't set up", not loaded(entry), entry.state)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    check("reauth: Home Assistant asks for the login", [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH])
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"])
    check("reauth: the form", result["step_id"] == "reauth_confirm", result)
    check("reauth: says which app", result["description_placeholders"]["title"] == "Music", result)
    check(
        "reauth: the username filled in, never the password", suggested(result["data_schema"]) == {"username": "admin"}
    )

    for login, error in (
        ({"username": " "}, "missing_username"),
        ({"username": "ad:min", "password": "x"}, "invalid_username"),
        ({"username": "admin", "password": "wrong"}, "invalid_auth"),
    ):
        result = await send(hass, result, login)
        check(f"reauth: {error}", result["errors"] == {"base": error}, result["errors"])
        check(
            f"reauth: {error} keeps the username typed",
            suggested(result["data_schema"]) == {"username": login["username"]},
        )
    result = await send(hass, result, {"username": "admin", "password": "pa:ss é"})
    check("reauth: saved", result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful", result)
    check("reauth: the new login kept", entry.data["password"] == "pa:ss é" and entry.data["login_method"] == "basic")
    check("reauth: the app is set up", loaded(entry), entry.state)


async def test_log_in_again_keeping_the_password(hass, esphome):
    """A blank password tries the saved one again: for when the app was what needed fixing."""
    state, url = esphome
    state["password"] = "changed"
    entry = await add_entry(hass, app_data("esp", url, username="admin", password="hunter2", login_method="esphome"))
    flow = hass.config_entries.flow.async_progress_by_handler(DOMAIN)[0]
    state["password"] = "hunter2"  # the app's password set back
    result = await send(hass, flow, {"username": "admin"})
    check("reauth: saved password tried again", result["reason"] == "reauth_successful", result)
    check("reauth: and the app is set up", loaded(entry), entry.state)
    check("reauth: the login method stays", entry.data["login_method"] == "esphome")


def test_cleaning_up_what_is_typed():
    """The rules the form applies to addresses, slugs, headers and browser storage entries."""
    check("clean url: trailing / and spaces", config_flow.clean_url("  http://music:8095/ ") == "http://music:8095")
    check("clean url: https with a path", config_flow.clean_url("https://z2m.lan/ui/") == "https://z2m.lan/ui")
    for bad in ("music:8095", "ftp://x", "http://", "http://x/?a=1", "http://x/#f", "http://u:p@x"):
        check(f"clean url refuses {bad!r}", config_flow.clean_url(bad) is None)
    check("clean slug: fine", config_flow.clean_slug(" music_assistant ") == "music_assistant")
    for bad in ("Music", "music-assistant", "a b", "", "_x"):
        check(f"clean slug refuses {bad!r}", config_flow.clean_slug(bad) is None)
    check("headers: empty", config_flow.clean_headers(None) == {} and config_flow.clean_headers("") == {})
    check(
        "headers: numbers become text",
        config_flow.clean_headers({"X-Api-Key": 123, "X-On": True}) == {"X-Api-Key": "123", "X-On": "True"},
    )
    for bad in ({"Bad Name": "x"}, {"X": "a\r\nInjected: 1"}, {"X": ["a"]}, {"X": None}, ["X: 1"]):
        check(f"headers refuse {bad!r}", config_flow.clean_headers(bad) is None)
    check(
        "storage: fine",
        config_flow.clean_local_storage({"ma_access_token": "t", "n": 1}) == {"ma_access_token": "t", "n": "1"},
    )
    check("storage: empty", config_flow.clean_local_storage(None) == {})
    check("storage: refuses nesting", config_flow.clean_local_storage({"a": {"b": 1}}) is None)
    check(
        "storage: Home Assistant's own keys found, the app's kept as typed",
        config_flow.reserved_local_storage_keys({"hassTokens": "x", "selectedTheme": "y", "ma_access_token": "t"})
        == ["hassTokens", "selectedTheme"],
    )
    check(
        "login: an unknown login method becomes HTTP Basic",
        config_flow._tidy_login({"username": "a", "password": "b", "login_method": "magic"}, None)[2] == "basic",
    )
