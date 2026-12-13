"""Fixtures for the tests: a real Home Assistant (the version in requirements_test.txt) with Ingress Proxy, its users,
fake apps on 127.0.0.1, a browser, and a guard that keeps every test off the network.

Home Assistant is set up the way it starts, minus the integrations a real installation adds by default: only `http`
(on a free local port), and whatever Ingress Proxy itself depends on when an app is added.
"""

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
import ipaddress
from pathlib import Path
import socket
from typing import Any

from aiohttp import web
from common import Browser, access_token
from homeassistant import bootstrap, loader
from homeassistant.auth.models import User
from homeassistant.config_entries import (
    ConfigEntries,
)
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.setup import async_setup_component
import pytest


# ---------------------------------------------------------------- no network
class NetworkUsed(AssertionError):
    """A test tried to reach something other than this machine."""


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Refuse every connection that isn't to 127.0.0.1 or ::1, and fail the test that tried.

    The tests must pass offline, and must show the integration never contacts anything but the apps it is given
    (no telemetry, ever). Fake apps listen on 127.0.0.1; names are resolved by the `resolver` fixture, never DNS.
    """
    attempts: list[str] = []
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def allowed(sock: socket.socket, address: Any) -> bool:
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return True  # unix sockets and socket pairs (the event loop's own)
        if sock.type == socket.SOCK_DGRAM:
            # Connecting a UDP socket sends nothing: Home Assistant's network integration does it to learn which of
            # this machine's addresses faces the network (network.util.async_get_source_ip).
            return True
        host = str(address[0]).split("%", 1)[0]
        if ipaddress.ip_address(host).is_loopback:
            return True
        attempts.append(host)
        return False

    def connect(sock: socket.socket, address: Any) -> None:
        if not allowed(sock, address):
            raise ConnectionRefusedError(f"the tests may not connect to {address[0]}")
        original_connect(sock, address)

    def connect_ex(sock: socket.socket, address: Any) -> int:
        if not allowed(sock, address):
            raise ConnectionRefusedError(f"the tests may not connect to {address[0]}")
        return original_connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    yield attempts
    if attempts:
        raise NetworkUsed(f"tried to connect to {attempts}")


# ---------------------------------------------------------------- Home Assistant
@pytest.fixture
async def hass(tmp_path: Path, unused_tcp_port: int) -> AsyncIterator[HomeAssistant]:
    """A running Home Assistant with its web server on 127.0.0.1, and Ingress Proxy installed (not yet set up)."""
    # Home Assistant finds Ingress Proxy in the repository's custom_components/, which pytest puts on the path
    # (pythonpath in pyproject.toml), the same files the tests import.
    config_dir = tmp_path / "config"
    config_dir.mkdir()

    hass = HomeAssistant(str(config_dir))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    config: dict[str, Any] = {
        "homeassistant": {},
        "http": {"server_host": ["127.0.0.1"], "server_port": unused_tcp_port},
    }
    hass.config_entries = ConfigEntries(hass, config)
    await loader.async_get_custom_components(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    for domain in bootstrap.CORE_INTEGRATIONS:
        assert await async_setup_component(hass, domain, config)
    await async_process_ha_core_config(hass, config["homeassistant"])
    assert await async_setup_component(hass, "http", config)
    # The first user made is the owner, who can't be deleted; the tests' own users come after.
    await hass.auth.async_create_user("Owner", group_ids=["system-admin"])
    await hass.async_start()
    await hass.async_block_till_done()
    yield hass
    await hass.async_stop(force=True)


@pytest.fixture
def hass_url(hass: HomeAssistant) -> str:
    """Home Assistant's own address, as a browser on this machine reaches it."""
    return f"http://127.0.0.1:{hass.http.server_port}"


@pytest.fixture
async def admin(hass: HomeAssistant) -> User:
    """A Home Assistant administrator."""
    return await hass.auth.async_create_user("Ann Admin", group_ids=["system-admin"])


@pytest.fixture
async def user(hass: HomeAssistant) -> User:
    """A Home Assistant user who isn't an administrator."""
    return await hass.auth.async_create_user("Ulla User", group_ids=["system-users"])


# ---------------------------------------------------------------- apps
Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


@pytest.fixture
async def serve() -> AsyncIterator[Callable[[web.Application], Awaitable[str]]]:
    """Start fake apps: `await serve(app)` serves an aiohttp app on 127.0.0.1 and returns its address."""
    runners: list[web.AppRunner] = []

    async def start(app: web.Application) -> str:
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        runners.append(runner)
        port = runner.addresses[0][1]
        return f"http://127.0.0.1:{port}"

    yield start
    for runner in runners:
        await runner.cleanup()


@pytest.fixture
async def simple_app(serve: Callable[[web.Application], Awaitable[str]]) -> str:
    """An app that answers every request with a short page."""

    async def page(request: web.Request) -> web.Response:
        return web.Response(text="home")

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", page)
    return await serve(app)


@pytest.fixture
def closed_url(unused_tcp_port_factory: Callable[[], int]) -> str:
    """An address on this machine where nothing listens: an app that is down."""
    return f"http://127.0.0.1:{unused_tcp_port_factory()}"


@pytest.fixture
def resolver(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """Fake DNS for the integration's own look-ups: map a name to its addresses. Unknown names don't resolve."""
    names: dict[str, list[str]] = {}
    original = hass.loop.getaddrinfo

    async def getaddrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> Any:
        if host in names:
            return [
                (socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))
                for address in names[host]
            ]
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known") from None
        return await original(host, port, *args, **kwargs)

    monkeypatch.setattr(hass.loop, "getaddrinfo", getaddrinfo)
    return names


# ---------------------------------------------------------------- the browser
@pytest.fixture
async def browser(hass: HomeAssistant, hass_url: str, admin: User) -> AsyncIterator[Browser]:
    """A browser where the administrator is logged in to Home Assistant."""
    opened = Browser(hass, hass_url, await access_token(hass, admin))
    yield opened
    await opened.close()


@pytest.fixture
async def user_browser(hass: HomeAssistant, hass_url: str, user: User) -> AsyncIterator[Browser]:
    """A browser where a user who isn't an administrator is logged in to Home Assistant."""
    opened = Browser(hass, hass_url, await access_token(hass, user))
    yield opened
    await opened.close()
