"""The setup form: add an app, and change its settings later with Reconfigure. One config entry per app."""

from collections.abc import Mapping
import re
from typing import Any, override
from urllib.parse import urlsplit

from homeassistant import data_entry_flow
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.data_entry_flow import section
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.field_visibility import ConditionOperator, FieldCondition
from homeassistant.helpers.selector import (
    IconSelector,
    ObjectSelector,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio

from .check import CannotConnect, CertificateInvalid, async_check_app
from .client import async_reaches_metadata_service
from .const import (
    CONF_HEADERS,
    CONF_ICON,
    CONF_KEEP_PREFIX,
    CONF_LOCAL_STORAGE,
    CONF_LOGIN_METHOD,
    CONF_PERSIST_LOGIN,
    CONF_REQUIRE_ADMIN,
    CONF_SLUG,
    CONF_TITLE,
    CONF_VERIFY_SSL,
    DEFAULT_ICON,
    DOMAIN,
    LOGIN_BASIC,
    LOGIN_METHODS,
    RESERVED_LOCAL_STORAGE_KEYS,
)
from .logins import LoginRefused, NotEsphome
from .models import ProxiedApp

# The less common settings sit in a collapsed "Advanced" section of the form.
ADVANCED = "advanced"
ADVANCED_KEYS = (CONF_KEEP_PREFIX, CONF_VERIFY_SSL, CONF_HEADERS, CONF_LOCAL_STORAGE)

# Home Assistant's own login to the app sits in a "Login" section, open when the app has one.
LOGIN = "login"
LOGIN_KEYS = (CONF_USERNAME, CONF_PASSWORD, CONF_LOGIN_METHOD)

# The password and how to log in are only shown once a username is typed: with no username the proxy doesn't log in.
HAS_USERNAME: FieldCondition = {"field": CONF_USERNAME, "operator": ConditionOperator.EXISTS}

# Example addresses shown under the App address field. Home Assistant's checks (hassfest) refuse URLs written into
# translation strings, so they're passed in as placeholders.
DESCRIPTION_PLACEHOLDERS = {"example_url": "http://music-assistant:8095", "example_ip_url": "http://192.168.1.20:8095"}

# A header name is a "token" (RFC 9110, section 5.6.2).
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")


def _schema(include_slug: bool, has_login: bool = False) -> probatio.Schema:
    """The form. The slug is only asked for when adding an app: it is part of the panel's address.

    The Login section starts open when the app already has a username, so it's clear the proxy logs in. Its password
    and login method only appear once a username is typed; while hidden, Home Assistant leaves them out of the input.
    """
    fields: dict[Any, Any] = {}
    if include_slug:
        fields[probatio.Required(CONF_SLUG)] = str
    fields[probatio.Required(CONF_TITLE)] = str
    fields[probatio.Required(CONF_URL)] = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))
    fields[probatio.Required(CONF_ICON, default=DEFAULT_ICON)] = IconSelector()
    fields[probatio.Required(CONF_REQUIRE_ADMIN, default=True)] = bool
    fields[probatio.Required(CONF_PERSIST_LOGIN, default=True)] = bool
    fields[probatio.Required(ADVANCED)] = section(
        probatio.Schema(
            {
                probatio.Required(CONF_KEEP_PREFIX, default=False): bool,
                probatio.Required(CONF_VERIFY_SSL, default=True): bool,
                probatio.Optional(CONF_HEADERS): ObjectSelector(),
                probatio.Optional(CONF_LOCAL_STORAGE): ObjectSelector(),
            }
        ),
        {"collapsed": True},
    )
    fields[probatio.Required(LOGIN)] = section(
        probatio.Schema(
            {
                probatio.Optional(CONF_USERNAME): TextSelector(TextSelectorConfig(autocomplete="username")),
                data_entry_flow.Optional(CONF_PASSWORD, visible=HAS_USERNAME): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="new-password")
                ),
                data_entry_flow.Required(CONF_LOGIN_METHOD, default=LOGIN_BASIC, visible=HAS_USERNAME): SelectSelector(
                    SelectSelectorConfig(
                        options=list(LOGIN_METHODS),
                        translation_key=CONF_LOGIN_METHOD,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        ),
        {"collapsed": not has_login},
    )
    return probatio.Schema(fields)


def _form_values(data: Mapping[str, Any]) -> dict[str, Any]:
    """Saved (flat) settings in the form's shape, with the advanced and login ones inside their sections.

    The saved password is left out: the form would send it to the browser. Left blank, it stays as it is (_tidy).
    """
    values = {key: value for key, value in data.items() if key not in ADVANCED_KEYS and key not in LOGIN_KEYS}
    values[ADVANCED] = {key: data[key] for key in ADVANCED_KEYS if key in data}
    values[LOGIN] = {key: data[key] for key in (CONF_USERNAME, CONF_LOGIN_METHOD) if key in data}
    return values


def clean_url(raw: str) -> str | None:
    """The app's address without spaces or a trailing "/", or None if it isn't a plain http(s) address.

    Any host is allowed, including private and loopback addresses: apps on your own network, or on Home Assistant's
    own host, are what the proxy is for. Only cloud metadata services are refused, by _async_form.
    """
    url = raw.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if parts.query or parts.fragment or parts.username or parts.password:
        return None
    return url


def clean_slug(raw: str) -> str | None:
    """The slug if it is lowercase letters, digits and underscores (Home Assistant's slug rule), otherwise None.

    An empty slug is refused too: Home Assistant's rule lets it through, but it would leave the panel at /proxy-.
    """
    slug = raw.strip()
    if not slug:
        return None
    try:
        return cv.slug(slug)
    except probatio.Invalid:
        return None


def clean_headers(raw: Any) -> dict[str, str] | None:
    """Headers typed as a YAML mapping of name: value, or None if they can't be sent as headers.

    Numbers and true/false are turned into text. Lists, nested mappings and line breaks are refused; a line break
    would let a value smuggle in extra headers.
    """
    if raw in (None, ""):
        return {}
    if not isinstance(raw, Mapping):
        return None
    headers = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name):
            return None
        if isinstance(value, (Mapping, list)) or value is None:
            return None
        text = str(value)
        if "\r" in text or "\n" in text:
            return None
        headers[name] = text
    return headers


def clean_local_storage(raw: Any) -> dict[str, str] | None:
    """Browser storage entries typed as a YAML mapping of key: value, or None if one isn't plain text.

    Keys are kept exactly as typed, since the app reads them by name. Home Assistant's own keys are checked
    separately (reserved_local_storage_keys), so the form can say which one is the problem.
    """
    if raw in (None, ""):
        return {}
    if not isinstance(raw, Mapping):
        return None
    entries = {}
    for key, value in raw.items():
        if not isinstance(key, str) or isinstance(value, (Mapping, list)) or value is None:
            return None
        entries[key] = str(value)
    return entries


def reserved_local_storage_keys(entries: Mapping[str, str]) -> list[str]:
    """The keys among browser storage entries that Home Assistant's own frontend uses, such as its login."""
    return sorted(key for key in entries if key in RESERVED_LOCAL_STORAGE_KEYS)


def _tidy_login(login: Mapping[str, Any], entry: ConfigEntry | None) -> tuple[str, str, str, str | None]:
    """The login section as (username, password, login method, error or None).

    A blank password keeps the saved one, since the form never shows it. A blank username means no login, and drops
    the password with it.
    """
    username = (login.get(CONF_USERNAME) or "").strip()
    password = login.get(CONF_PASSWORD) or ""
    login_method = login.get(CONF_LOGIN_METHOD) or LOGIN_BASIC
    if login_method not in LOGIN_METHODS:
        login_method = LOGIN_BASIC
    if not username:
        return "", "", login_method, None
    if not password and entry is not None:
        password = entry.data.get(CONF_PASSWORD) or ""
    if ":" in username:
        # HTTP Basic joins the two with a colon, so a colon in the username would split it in the wrong place.
        return username, password, login_method, "invalid_username"
    if not password:
        return username, password, login_method, "missing_password"
    return username, password, login_method, None


class IngressProxyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the app's details, check Home Assistant can reach it, then save it."""

    VERSION = 1

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add an app (Settings > Devices & services > Add integration > Ingress Proxy)."""
        return await self._async_form("user", user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change an app's settings. Everything but the slug can change."""
        return await self._async_form("reconfigure", user_input, self._get_reconfigure_entry())

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The app refused Home Assistant's login (at set-up, or the proxy's ESPHome login): ask for it again."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the app's username and password, check them with the app, then save them and reload.

        Only the login changes here. Clearing it, or choosing another way of logging in, is done with Reconfigure.
        A blank password keeps the saved one, for when the app was what needed fixing.
        """
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            login = {**user_input, CONF_LOGIN_METHOD: entry.data.get(CONF_LOGIN_METHOD)}
            username, password, _, error = _tidy_login(login, entry)
            if not username:
                error = "missing_username"
            if error is not None:
                errors["base"] = error
            else:
                updates = {CONF_USERNAME: username, CONF_PASSWORD: password}
                errors = await self._async_check_reachable({**entry.data, **updates})
                if not errors:
                    return self.async_update_reload_and_abort(entry, data_updates=updates)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_USERNAME): TextSelector(TextSelectorConfig(autocomplete="username")),
                probatio.Optional(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
                ),
            }
        )
        # The username typed (or saved) is filled in; the password never is, since the form would send it to the
        # browser.
        username = (user_input or entry.data).get(CONF_USERNAME) or ""
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(schema, {CONF_USERNAME: username}),
            errors=errors,
            description_placeholders={"title": entry.title},
        )

    async def _async_form(
        self, step_id: str, user_input: dict[str, Any] | None, entry: ConfigEntry | None = None
    ) -> ConfigFlowResult:
        """Show the form; when it's sent, tidy and check it, then create or update the entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = self._tidy(user_input, entry)
            if not errors and await async_reaches_metadata_service(self.hass, data[CONF_URL]):
                errors[CONF_URL] = "metadata_address"
            if not errors:
                errors = await self._async_check_reachable(data)
            if not errors:
                if entry is not None:
                    return self.async_update_reload_and_abort(entry, title=data[CONF_TITLE], data=data)
                await self.async_set_unique_id(data[CONF_SLUG])
                return self.async_create_entry(title=data[CONF_TITLE], data=data)

        # Pre-fill with what was just typed, or with the saved settings when changing an app.
        if user_input is not None:
            suggested = user_input
        elif entry is not None:
            suggested = _form_values(entry.data)
        else:
            suggested = None
        has_login = bool(entry is not None and entry.data.get(CONF_USERNAME))
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                _schema(include_slug=entry is None, has_login=has_login), suggested
            ),
            errors=errors,
            description_placeholders=DESCRIPTION_PLACEHOLDERS,
        )

    def _tidy(self, user_input: dict[str, Any], entry: ConfigEntry | None) -> tuple[dict[str, Any], dict[str, str]]:
        """Turn what was typed into the entry's flat data, and say what's wrong with it, field by field."""
        advanced = user_input.get(ADVANCED, {})
        errors: dict[str, str] = {}
        data: dict[str, Any] = {
            CONF_TITLE: user_input[CONF_TITLE].strip(),
            CONF_ICON: user_input.get(CONF_ICON) or DEFAULT_ICON,
            CONF_REQUIRE_ADMIN: user_input[CONF_REQUIRE_ADMIN],
            CONF_PERSIST_LOGIN: user_input[CONF_PERSIST_LOGIN],
            CONF_KEEP_PREFIX: advanced.get(CONF_KEEP_PREFIX, False),
            CONF_VERIFY_SSL: advanced.get(CONF_VERIFY_SSL, True),
        }

        if entry is None:
            slug = clean_slug(user_input[CONF_SLUG])
            if slug is None:
                errors[CONF_SLUG] = "invalid_slug"
            elif slug in self._async_current_ids(include_ignore=False):
                errors[CONF_SLUG] = "slug_taken"
            data[CONF_SLUG] = slug
        else:
            data[CONF_SLUG] = entry.data[CONF_SLUG]

        if not data[CONF_TITLE]:
            errors[CONF_TITLE] = "invalid_title"

        url = clean_url(user_input[CONF_URL])
        if url is None:
            errors[CONF_URL] = "invalid_url"
        data[CONF_URL] = url

        # Errors inside a section are shown at the top of the form, so they get their own base messages.
        headers = clean_headers(advanced.get(CONF_HEADERS))
        if headers is None:
            errors["base"] = "invalid_headers"
        data[CONF_HEADERS] = headers or {}
        local_storage = clean_local_storage(advanced.get(CONF_LOCAL_STORAGE))
        if local_storage is None:
            errors["base"] = "invalid_local_storage"
        elif reserved_local_storage_keys(local_storage):
            errors["base"] = "reserved_local_storage"
        data[CONF_LOCAL_STORAGE] = local_storage or {}

        username, password, login_method, login_error = _tidy_login(user_input.get(LOGIN, {}), entry)
        if login_error is not None:
            errors["base"] = login_error
        data[CONF_USERNAME] = username
        data[CONF_PASSWORD] = password
        data[CONF_LOGIN_METHOD] = login_method
        return data, errors

    async def _async_check_reachable(self, data: dict[str, Any]) -> dict[str, str]:
        """Check Home Assistant can reach the app and log in to it (check.py), as errors for the form."""
        try:
            await async_check_app(self.hass, ProxiedApp.from_entry_data(data))
        except CertificateInvalid:
            return {"base": "certificate"}
        except CannotConnect:
            return {"base": "cannot_connect"}
        except LoginRefused:
            return {"base": "invalid_auth"}
        except NotEsphome:
            return {"base": "not_esphome"}
        return {}
