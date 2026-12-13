"""What the tests share besides fixtures: the integration's files, saved apps, and a browser logged in to Home Assistant."""

import datetime
import ipaddress
import json
from pathlib import Path
import ssl
import tempfile
from types import MappingProxyType
from typing import Any

import aiohttp
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from homeassistant.auth.models import User
from homeassistant.config_entries import SOURCE_USER, ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "ingress_proxy"
DOMAIN = "ingress_proxy"
MANIFEST = json.loads((INTEGRATION / "manifest.json").read_text())
TRANSLATIONS = json.loads((INTEGRATION / "translations" / "en.json").read_text())


def check(name: str, condition: object, detail: object = "") -> None:
    """One named check: fails the test with its name (and what was found) when `condition` is false."""
    assert condition, f"{name} ({detail})" if detail != "" else name


async def access_token(hass: HomeAssistant, who: User) -> str:
    """A token for Home Assistant's API, as the frontend gets one when someone logs in."""
    refresh_token = await hass.auth.async_create_refresh_token(who, client_id="http://127.0.0.1/")
    return hass.auth.async_create_access_token(refresh_token)


def app_data(slug: str, url: str, **changes: Any) -> dict[str, Any]:
    """A saved app, exactly as the setup form writes it."""
    data: dict[str, Any] = {
        "slug": slug,
        "title": slug.title(),
        "url": url,
        "icon": "mdi:application",
        "require_admin": True,
        "persist_login": True,
        "keep_prefix": False,
        "verify_ssl": True,
        "headers": {},
        "local_storage": {},
        "username": "",
        "password": "",
        "login_method": "basic",
    }
    data.update(changes)
    return data


async def add_entry(hass: HomeAssistant, data: dict[str, Any], *, disabled: bool = False) -> ConfigEntry:
    """Add a saved app to Home Assistant, as if it had been added before, and set it up unless it's disabled."""
    entry = ConfigEntry(
        data=data,
        disabled_by=ConfigEntryDisabler.USER if disabled else None,
        discovery_keys=MappingProxyType({}),
        domain=DOMAIN,
        minor_version=1,
        options={},
        source=SOURCE_USER,
        subentries_data=None,
        title=data["title"],
        unique_id=data["slug"],
        version=1,
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    return entry


def loaded(entry: ConfigEntry) -> bool:
    """Whether an entry's app is set up (its panel is in the sidebar)."""
    return entry.state is ConfigEntryState.LOADED


class Browser:
    """A browser logged in to Home Assistant: it opens panels the way panel.js does, and loads apps through them."""

    def __init__(self, hass: HomeAssistant, hass_url: str, token: str) -> None:
        """Start with an empty cookie jar."""
        self.hass = hass
        self.hass_url = hass_url
        self.token = token
        self.http = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True), auto_decompress=False)
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._next_id = 1

    async def command(self, message: dict[str, Any]) -> dict[str, Any]:
        """Send a command on Home Assistant's websocket API, logged in, and return the answer."""
        if self._ws is None:
            self._ws = await self.http.ws_connect(f"{self.hass_url}/api/websocket")
            assert (await self._ws.receive_json())["type"] == "auth_required"
            await self._ws.send_json({"type": "auth", "access_token": self.token})
            assert (await self._ws.receive_json())["type"] == "auth_ok"
        message = {"id": self._next_id, **message}
        self._next_id += 1
        await self._ws.send_json(message)
        while True:
            answer: dict[str, Any] = await self._ws.receive_json()
            if answer.get("id") == message["id"]:
                return answer

    async def open_panel(self, slug: str) -> dict[str, Any]:
        """Ask for the app's session, and keep it as a cookie for the app's path, as panel.js does."""
        answer = await self.command({"type": "ingress_proxy/session", "slug": slug})
        assert answer["success"], answer
        result: dict[str, Any] = answer["result"]
        self.http.cookie_jar.update_cookies(
            {result["cookie"]: result["session"]},
            response_url=aiohttp.client.URL(f"{self.hass_url}{result['path']}/"),
        )
        return result

    def url(self, slug: str, path: str = "") -> str:
        """The address of a page of the app, through the proxy."""
        return f"{self.hass_url}/api/ingress_proxy/{slug}/{path}"

    async def close(self) -> None:
        """Log out: close the websocket and the client."""
        if self._ws is not None:
            await self._ws.close()
        await self.http.close()


def esphome_app(state: dict[str, Any]) -> web.Application:
    """Enough of an ESPHome Device Builder: REST takes a Bearer token, and /ws logs in in-band ("auth/login").

    `state` says how it behaves and records what happened:
      password   the Device Builder's password ("hunter2"), or None for one with no password set
      speaks     False: something that isn't a Device Builder answers /ws, and says "hello"
      first      if set, the first message /ws sends instead of the server info (a binary one if bytes)
      tokens     the tokens it accepts; clearing them is what pressing Log out does
      issued     every token handed out, in order
      logins     the (username, password) of every login command
    """
    state.setdefault("password", "hunter2")
    state.setdefault("speaks", True)
    state.setdefault("tokens", set())
    state.setdefault("issued", [])
    state.setdefault("logins", [])
    routes = web.RouteTableDef()

    def bearer(request: web.Request) -> str | None:
        header = request.headers.get("Authorization", "")
        return header.removeprefix("Bearer ") if header.startswith("Bearer ") else None

    def logged_in(request: web.Request) -> bool:
        return state["password"] is None or bearer(request) in state["tokens"]

    @routes.get("/")
    async def home(request: web.Request) -> web.Response:
        return web.Response(text="ESPHome")

    @routes.get("/devices")
    async def devices(request: web.Request) -> web.Response:
        if not logged_in(request):
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="ESPHome Device Builder"'})
        return web.json_response(["kitchen"])

    @routes.get("/ws")
    async def websocket(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if "first" in state:
            first = state["first"]
            await (ws.send_bytes(first) if isinstance(first, bytes) else ws.send_str(first))
            await ws.close()
            return ws
        if not state["speaks"]:
            await ws.send_str("hello")
            await ws.close()
            return ws
        await ws.send_str(json.dumps({"server_version": "1.28.1", "requires_auth": not logged_in(request)}))
        async for message in ws:
            command = json.loads(message.data)
            if command["command"] == "auth/login":
                args = command["args"]
                state["logins"].append((args["username"], args["password"]))
                # Something else first, to show the proxy waits for the reply to its own command.
                await ws.send_str(json.dumps({"message_id": "other", "event": "noise"}))
                if (args["username"], args["password"]) == ("admin", state["password"]):
                    token = f"token{len(state['issued']) + 1}"
                    state["issued"].append(token)
                    state["tokens"].add(token)
                    reply = {"message_id": command["message_id"], "result": {"token": token, "expires_at": 0}}
                else:
                    reply = {
                        "message_id": command["message_id"],
                        "error_code": "not_authenticated",
                        "details": "Invalid",
                    }
            elif logged_in(request):
                reply = {"message_id": command["message_id"], "result": "ok"}
            else:
                reply = {"message_id": command["message_id"], "error_code": "not_authenticated"}
            await ws.send_str(json.dumps(reply))
        return ws

    app = web.Application()
    app.add_routes(routes)
    return app


def self_signed() -> ssl.SSLContext:
    """A server certificate for 127.0.0.1 that nobody signed, as many apps on a home network have."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "app")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
        .sign(key, hashes.SHA256())
    )
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(*_write_pair(certificate, key))
    return context


def _write_pair(certificate: x509.Certificate, key: ec.EllipticCurvePrivateKey) -> tuple[str, str]:
    folder = tempfile.mkdtemp()
    cert_path, key_path = f"{folder}/cert.pem", f"{folder}/key.pem"
    with open(cert_path, "wb") as file:
        file.write(certificate.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as file:
        file.write(
            key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
    return cert_path, key_path
