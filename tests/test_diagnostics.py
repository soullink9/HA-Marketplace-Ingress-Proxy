"""diagnostics.py: Download diagnostics tells how an app is set up, never where it is or how to log in to it."""

import json

from common import add_entry, app_data, check

from custom_components.ingress_proxy.diagnostics import TO_REDACT


async def test_download_diagnostics(hass, serve, browser, hass_url):
    """Through Home Assistant's own Download diagnostics: address, login, headers and storage redacted."""
    from aiohttp import web

    async def page(request: web.Request) -> web.Response:
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", page)
    url = await serve(app)
    entry = await add_entry(
        hass,
        app_data(
            "music",
            url + "/base",
            username="ma-user",
            password="ma-pass",
            headers={"Authorization": "Bearer tok3n"},
            local_storage={"ma_access_token": "secret"},
        ),
    )
    await browser.open_panel("music")
    async with browser.http.get(
        f"{hass_url}/api/diagnostics/config_entry/{entry.entry_id}",
        headers={"Authorization": f"Bearer {browser.token}"},
    ) as response:
        check("diagnostics: downloaded", response.status == 200, response.status)
        report = (await response.json())["data"]
    flat = json.dumps(report)
    check(
        "diagnostics: address, login, headers and storage redacted",
        all(value not in flat for value in ("127.0.0.1", "ma-user", "ma-pass", "tok3n", "secret")),
        flat,
    )
    check(
        "diagnostics: every TO_REDACT key is redacted",
        all(report["entry"][key] == "**REDACTED**" for key in TO_REDACT),
        report["entry"],
    )
    check(
        "diagnostics: what helps a bug report is there",
        report["app"]
        == {
            "url_scheme": "http",
            "has_path": True,
            "logs_in": True,
            "header_names": 1,
            "local_storage_entries": 1,
            "panel_loaded": True,
            "open_sessions": 1,
        }
        and report["entry"]["slug"] == "music",
        report,
    )
