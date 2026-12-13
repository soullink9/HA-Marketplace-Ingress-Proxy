"""websocket.py: the ingress_proxy/session command decides who may open an app, and tells the panel how."""

from common import add_entry, app_data, check

from custom_components.ingress_proxy.const import SESSION_TTL_SECONDS
from custom_components.ingress_proxy.models import DATA_KEY


async def test_session_command(hass, simple_app, browser, user_browser, admin, user):
    """Unknown apps and admins-only apps refuse; the answer says how to store the session."""
    await add_entry(hass, app_data("music", simple_app, local_storage={"ma_access_token": "secret"}))
    await add_entry(hass, app_data("open", simple_app, require_admin=False))
    data = hass.data[DATA_KEY]

    answer = await browser.command({"type": "ingress_proxy/session", "slug": "nope"})
    check(
        "command: unknown app",
        answer["error"]["code"] == "not_found"
        and answer["error"]["translation_key"] == "app_not_found"
        and answer["error"]["translation_placeholders"] == {"slug": "nope"},
        answer,
    )
    answer = await user_browser.command({"type": "ingress_proxy/session", "slug": "music"})
    check(
        "command: admins-only app refuses a user",
        answer["error"]["code"] == "unauthorized" and answer["error"]["translation_key"] == "admin_only",
        answer,
    )

    result = await browser.open_panel("music")
    check(
        "command: answer tells the panel how to store it",
        result["cookie"] == "ingress_proxy_session_music"
        and result["path"] == "/api/ingress_proxy/music"
        and result["max_age"] == SESSION_TTL_SECONDS
        and result["local_storage"] == {"ma_access_token": "secret"},
        result,
    )
    check(
        "command: token works for the app, for that user",
        data.sessions.find(result["session"], "music").user_id == admin.id,
    )

    result = await user_browser.open_panel("open")
    check(
        "command: an app open to users lets a user in", data.sessions.find(result["session"], "open").user_id == user.id
    )


async def test_home_assistant_storage_keys_never_sent(hass, simple_app, browser):
    """An app saved before the form refused Home Assistant's own storage keys doesn't hand them out."""
    await add_entry(hass, app_data("music", simple_app, local_storage={"hassTokens": "{}", "ma_access_token": "t"}))
    result = await browser.open_panel("music")
    check("command: Home Assistant's storage keys never sent", result["local_storage"] == {"ma_access_token": "t"})
