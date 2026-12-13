"""Checking that Home Assistant can reach an app, and log in to it: when it is added or changed, and at set-up.

The setup form turns what goes wrong into a message on the form (config_flow.py); set-up turns it into "retry later"
or "log in again" (__init__.py), so a panel only appears for an app that answers.
"""

import aiohttp
from homeassistant.core import HomeAssistant

from .client import async_get_client
from .const import CHECK_TIMEOUT_SECONDS, LOGIN_BASIC, LOGIN_ESPHOME
from .logins import LoginRefused, UpstreamLogins, async_esphome_login, basic_authorization
from .models import ProxiedApp
from .rewrite import with_authorization


class CannotConnect(Exception):
    """The app didn't answer at its address: refused, timed out, or not there at all."""


class CertificateInvalid(Exception):
    """The app answered over https, with a certificate that can't be verified (self-signed, say)."""


async def async_check_app(hass: HomeAssistant, app: ProxiedApp, logins: UpstreamLogins | None = None) -> None:
    """Ask the app for its front page, then check the login if there is one. Returns when all is well.

    Any reply at all, even an error page, shows the address works. With a username, a 401 to HTTP Basic means the
    app refused it, and an ESPHome Device Builder is logged in to for real: through `logins` when given, so the
    token it hands out is kept for the proxy, otherwise just to see that it works.

    Raises CannotConnect, CertificateInvalid, LoginRefused (logins.py) or NotEsphome (logins.py).
    """
    client = async_get_client(hass, app.verify_ssl)
    uses_basic = bool(app.username) and app.login_method == LOGIN_BASIC
    uses_esphome = bool(app.username) and app.login_method == LOGIN_ESPHOME
    authorization = basic_authorization(app.username, app.password) if uses_basic else None
    headers = with_authorization(list(app.headers.items()), authorization)
    try:
        async with client.get(
            app.url + "/",
            headers=headers,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=CHECK_TIMEOUT_SECONDS),
        ) as response:
            status = response.status
    except aiohttp.ClientConnectorCertificateError as err:
        raise CertificateInvalid(str(err)) from err
    except (aiohttp.ClientError, TimeoutError) as err:
        raise CannotConnect(repr(err)) from err
    if uses_basic and status == 401:
        raise LoginRefused("the app answered 401 to the username and password")

    if uses_esphome:
        try:
            if logins is None:
                await async_esphome_login(client, app)
            else:
                await logins.async_authorization(client, app)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(repr(err)) from err
