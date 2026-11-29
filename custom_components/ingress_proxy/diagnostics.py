"""Diagnostics for one app (Settings > Devices & services > Ingress Proxy > the app > Download diagnostics).

Bug reports need to know how an app is set up, not where it is or how to log in to it: the address, the login, the
extra headers and the browser storage entries are redacted, and only whether they're set is shown.
"""

from typing import Any
from urllib.parse import urlsplit

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import IngressProxyConfigEntry
from .const import CONF_HEADERS, CONF_LOCAL_STORAGE
from .models import DATA_KEY

# Everything that says where the app is, or holds a credential or token.
TO_REDACT = {CONF_URL, CONF_USERNAME, CONF_PASSWORD, CONF_HEADERS, CONF_LOCAL_STORAGE}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: IngressProxyConfigEntry) -> dict[str, Any]:
    """The app's settings (redacted) and what the proxy holds for it right now."""
    app = entry.runtime_data
    data = hass.data[DATA_KEY]
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "app": {
            "url_scheme": urlsplit(app.url).scheme,  # http or https: whether certificates come into it
            "has_path": urlsplit(app.url).path not in ("", "/"),
            "logs_in": bool(app.username),
            "header_names": len(app.headers),
            "local_storage_entries": len(app.local_storage),
            "panel_loaded": app.slug in data.apps,
            "open_sessions": data.sessions.count(app.slug),
        },
    }
