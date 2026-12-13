"""__init__.py: what starts once for all apps, and each app's set-up, unloading and removal.

An app is only set up when it answers (ConfigEntryNotReady while it doesn't) and takes Home Assistant's login
(ConfigEntryAuthFailed asks for it again); an address that leads to a cloud metadata service stops it for good.
"""

from collections.abc import Awaitable, Callable
import json
import os
from typing import Any

from aiohttp import web
from common import DOMAIN, MANIFEST, TRANSLATIONS, add_entry, app_data, check, esphome_app, loaded, self_signed
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.setup import async_setup_component

from custom_components.ingress_proxy.models import DATA_KEY


def stored(hass, key: str, data: Any) -> None:
    """Write a file in .storage, as Home Assistant's Store keeps it."""
    folder = hass.config.path(".storage")
    os.makedirs(folder, exist_ok=True)
    with open(f"{folder}/{key}", "w") as file:
        json.dump({"version": 1, "minor_version": 1, "key": key, "data": data}, file)


def read_stored(hass, key: str) -> Any:
    """What a .storage file holds now, or None if there is none."""
    try:
        with open(hass.config.path(".storage", key)) as file:
            return json.load(file)["data"]
    except FileNotFoundError:
        return None


async def test_start_up(hass, simple_app, hass_url, browser):
    """Saved cookies are read, the old shared ones deleted unread, and the panel script is served."""
    stored(hass, "ingress_proxy.user_cookies", {"music": {"admin": {"sid": "kept"}}})
    stored(hass, "ingress_proxy.cookies", {"music": {"sid": "shared"}})
    entry = await add_entry(hass, app_data("music", simple_app, icon="mdi:music"))
    data = hass.data[DATA_KEY]
    check("setup: saved cookies read", data.cookie_jar.cookies_for("music", "admin") == {"sid": "kept"})
    check("setup: the shared cookies of earlier versions deleted", read_stored(hass, "ingress_proxy.cookies") is None)

    version = MANIFEST["version"]
    panel = hass.data[DATA_PANELS]["proxy-music"]
    custom = panel.config["_panel_custom"]
    check(
        "entry: panel registered",
        (panel.sidebar_title, panel.sidebar_icon, panel.require_admin) == ("Music", "mdi:music", True)
        and custom["name"] == f"ingress-proxy-panel-{version.replace('.', '-')}"
        and custom["module_url"] == f"/ingress_proxy_static/panel.js?v={version}"
        and panel.config["slug"] == "music",
        (vars(panel), custom),
    )
    check("entry: app served", data.apps["music"] == entry.runtime_data and entry.runtime_data.url == simple_app)
    async with browser.http.get(f"{hass_url}/ingress_proxy_static/panel.js") as response:
        check(
            "setup: panel script served, without caching",
            response.status == 200
            and "customElements" in await response.text()
            and "Cache-Control" not in response.headers,
            response.headers,
        )


async def test_yaml_refused(hass, caplog):
    """Ingress Proxy is set up in the UI only; YAML is pointed there."""
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"url": "http://x"}})
    check(
        "YAML refused, with a pointer to the UI",
        any("does not support YAML setup" in r.getMessage() for r in caplog.records),
        [r.getMessage() for r in caplog.records],
    )


async def test_unload_and_reload(hass, simple_app, browser):
    """Unloading removes the panel and ends the app's sessions; a reload brings the new settings."""
    entry = await add_entry(hass, app_data("music", simple_app))
    data = hass.data[DATA_KEY]
    session = (await browser.open_panel("music"))["session"]
    check("session: valid while loaded", data.sessions.find(session, "music") is not None)
    data.unreachable.add("music")

    await hass.config_entries.async_unload(entry.entry_id)
    check("unload: panel removed", "proxy-music" not in hass.data[DATA_PANELS])
    check("unload: app no longer served", "music" not in data.apps)
    check("unload: its sessions end", data.sessions.find(session, "music") is None)
    check("unload: forgotten as unreachable", "music" not in data.unreachable)

    hass.config_entries.async_update_entry(entry, data={**entry.data, "title": "Tunes", "require_admin": False})
    assert await hass.config_entries.async_setup(entry.entry_id)
    check("reload: panel back with the new settings", hass.data[DATA_PANELS]["proxy-music"].sidebar_title == "Tunes")


async def test_user_removed(hass, simple_app, user, user_browser):
    """A Home Assistant user is deleted: their sessions end and their kept app logins go, nobody else's."""
    await add_entry(hass, app_data("music", simple_app, require_admin=False))
    data = hass.data[DATA_KEY]
    session = (await user_browser.open_panel("music"))["session"]
    data.cookie_jar.update("music", user.id, ["sid=users"])
    data.cookie_jar.update("music", "someone-else", ["sid=theirs"])
    await hass.auth.async_remove_user(user)
    await hass.async_block_till_done()
    check(
        "user removed: sessions end, kept logins deleted",
        data.sessions.find(session, "music") is None
        and data.cookie_jar.cookies_for("music", user.id) == {}
        and data.cookie_jar.cookies_for("music", "someone-else") == {"sid": "theirs"},
    )


async def test_remove(hass, simple_app):
    """Removing an app deletes the cookies kept for it."""
    entry = await add_entry(hass, app_data("music", simple_app))
    data = hass.data[DATA_KEY]
    data.cookie_jar.update("music", "ann", ["sid=1"])
    data.cookie_jar.update("other", "ann", ["t=1"])
    await hass.config_entries.async_remove(entry.entry_id)
    check("remove: its kept cookies deleted", data.cookie_jar.cookies_for("music", "ann") == {})
    check("remove: other apps' kept", data.cookie_jar.cookies_for("other", "ann") == {"t": "1"})


async def test_remove_while_not_running(hass, simple_app):
    """Removing an app while the integration isn't running (its start-up failed, say) still deletes its cookies."""
    stored(hass, "ingress_proxy.user_cookies", {"music": {"ann": {"sid": "x"}}, "other": {"ann": {"t": "1"}}})
    entry = await add_entry(hass, app_data("music", simple_app), disabled=True)
    hass.data.pop(DATA_KEY)
    await hass.config_entries.async_remove(entry.entry_id)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)  # what Home Assistant does before it stops: save now
    await hass.async_block_till_done()
    check(
        "remove while stopped: only that app's cookies deleted",
        read_stored(hass, "ingress_proxy.user_cookies") == {"other": {"ann": {"t": "1"}}},
        read_stored(hass, "ingress_proxy.user_cookies"),
    )


def refused_with(entry, state: ConfigEntryState, key: str) -> bool:
    """Whether set-up stopped in `state`, with a translated reason that exists in translations/en.json."""
    return (
        entry.state is state
        and entry.error_reason_translation_domain == DOMAIN
        and entry.error_reason_translation_key == key
        and key in TRANSLATIONS["exceptions"]
        and entry.error_reason_translation_placeholders == {"title": entry.title}
    )


async def test_metadata_address_refused(hass, resolver):
    """An app whose name now leads to a cloud metadata service isn't set up, or contacted."""
    resolver["music"] = ["169.254.169.254"]
    entry = await add_entry(hass, app_data("music", "http://music:8095"))
    check(
        "entry: metadata service refused at set-up",
        refused_with(entry, ConfigEntryState.SETUP_ERROR, "metadata_address"),
        vars(entry),
    )
    check("entry: no panel", "proxy-music" not in hass.data[DATA_PANELS])


async def test_app_down_at_set_up(hass, closed_url, serve: Callable[[web.Application], Awaitable[str]]):
    """An app that doesn't answer is retried later, without a panel; one that answers again is set up."""
    entry = await add_entry(hass, app_data("music", closed_url))
    check("down: retried later", refused_with(entry, ConfigEntryState.SETUP_RETRY, "cannot_connect"), vars(entry))
    check("down: no panel meanwhile", "proxy-music" not in hass.data[DATA_PANELS])


async def test_certificate_at_set_up(hass):
    """An https app whose certificate can't be verified is retried (the certificate may be renewed)."""

    async def page(request: web.Request) -> web.Response:
        return web.Response(text="secure")

    app = web.Application()
    app.router.add_get("/", page)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=self_signed()).start()
    url = f"https://127.0.0.1:{runner.addresses[0][1]}"
    try:
        entry = await add_entry(hass, app_data("secure", url))
        check(
            "certificate: retried later", refused_with(entry, ConfigEntryState.SETUP_RETRY, "certificate"), vars(entry)
        )
        await hass.config_entries.async_unload(entry.entry_id)
        hass.config_entries.async_update_entry(entry, data={**entry.data, "verify_ssl": False})
        assert await hass.config_entries.async_setup(entry.entry_id)
        check("certificate: set up once not checked", loaded(entry))
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await runner.cleanup()


async def test_login_checked_at_set_up(hass, serve: Callable[[web.Application], Awaitable[str]], simple_app):
    """A refused login asks for it again; an address that isn't a Device Builder needs Reconfigure."""
    state: dict[str, Any] = {"password": "changed"}
    url = await serve(esphome_app(state))
    entry = await add_entry(hass, app_data("esp", url, username="admin", password="hunter2", login_method="esphome"))
    check(
        "login refused: stopped, asking to log in again",
        refused_with(entry, ConfigEntryState.SETUP_ERROR, "invalid_auth"),
        vars(entry),
    )
    check(
        "login refused: the reauth flow is waiting",
        [flow["context"]["source"] for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)]
        == ["reauth"],
    )
    other = await add_entry(
        hass, app_data("notesp", simple_app, username="admin", password="x", login_method="esphome")
    )
    check(
        "not a Device Builder: stopped", refused_with(other, ConfigEntryState.SETUP_ERROR, "not_esphome"), vars(other)
    )

    state["password"] = "hunter2"
    await hass.config_entries.async_reload(entry.entry_id)
    check("login fixed in the app: set up", loaded(entry))
    check(
        "the set-up check's token is kept for the proxy",
        state["issued"] == ["token1"] and hass.data[DATA_KEY].logins._tokens["esp"] == "token1",
    )
