# Tests

Run everything from the repository root, after `python3 -m pip install -r requirements_test.txt`. The integration's
tests use pytest on a real Home Assistant (the version pinned in `requirements_test.txt`, the one `hacs.json` asks
for); the release scripts' tests are a plain script that needs nothing but Python; the panel's tests use Node's own
test runner. These are the commands the workflows run (through `scripts/check.sh tests`):

```sh
python3 -m mypy
python3 -m coverage run -m pytest
python3 -m coverage report
python3 tests/test_release.py
node --test tests/frontend/*.test.mjs
```

Every test starts its own Home Assistant (`conftest.py`) with only what Ingress Proxy needs, and fake apps on
127.0.0.1. Any connection that leaves the machine fails the test, so the tests pass offline and prove the integration
contacts nothing but the apps it is given.

| File | What it checks |
|---|---|
| `conftest.py` | Fixtures: a running Home Assistant with its web server on 127.0.0.1, an administrator and a user, browsers logged in as each, fake apps, fake DNS, and the guard that keeps the tests off the network |
| `common.py` | What the tests share: saved apps (`app_data`, `add_entry`), the browser that opens panels as `panel.js` does, a fake ESPHome Device Builder, a self-signed certificate, `check()` |
| `test_config_flow.py` | Adding an app, Reconfigure and logging in again (reauth), through Home Assistant's own flows: every error the form shows, each followed by a successful save; cloud metadata addresses refused; what the form tidies |
| `test_init.py` | Start-up (kept cookies read, the old shared file deleted, the panel script served), YAML refused, set-up and its panel, unload, reload, removal, a deleted user; set-up retried while the app is down or its certificate fails, reauth for a refused login, set-up refused for a metadata address or something that isn't a Device Builder |
| `test_proxy.py` | The proxy over real HTTP and websockets: who gets in, redirects, kept and passed-on cookies, headers, odd paths, a 1 MiB upload, gzip, streaming, an app breaking off mid-reply, security headers, websockets (subprotocols, binary, close codes both ways, the size limit), limits, an app going down and coming back (logged once), HTTP Basic and ESPHome Device Builder logins, a refused login starting reauth, no query strings in the logs |
| `test_websocket.py` | The `ingress_proxy/session` command: unknown apps and admins-only apps refused with translated errors, the answer the panel stores, Home Assistant's own storage keys never sent |
| `test_diagnostics.py` | Download diagnostics, through Home Assistant: address, login, headers and storage entries redacted, the useful facts there |
| `test_rewrite.py` | Every rule for what passes between the browser and the app, both ways (`rewrite.py`) |
| `test_cookies.py` | Set-Cookie parsing, the rewrite for the browser, and the kept-cookie jar (`cookies.py`) |
| `test_sessions.py` | The panel session tokens (`sessions.py`) |
| `test_logins.py` | HTTP Basic, and logging in to a fake ESPHome Device Builder (`logins.py`) |
| `test_files.py` | The manifest, the translations (every error and exception has words, no URLs), the panel script and icons, and `quality_scale.yaml` against Home Assistant's list of rules |
| `test_release.py` | The release scripts in `scripts/`: the date-version check and notes, building and checking the zip, publishing to a fake Gitea server, and working out which releases GitHub still needs; that every place naming the Home Assistant version agrees; the pinned tools; and the workflows (`test_no_telemetry()`, bash, no actions on Gitea, pinned actions, no `actions/checkout` on pull requests) |
| `frontend/panel.test.mjs` | The sidebar panel's decisions: the element name for a version, the session cookie, when to renew, the error text |

[CONTRIBUTING.md](../CONTRIBUTING.md#checking-a-change) says what to run for a change. The tests run a real Home
Assistant, but not a real browser or your apps: try changes with an app or two you use before releasing.
