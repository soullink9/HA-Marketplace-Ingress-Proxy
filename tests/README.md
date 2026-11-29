# Tests

Run everything from the repository root. Each test is a plain Python script, not a pytest suite: it prints what it
checks and exits non-zero if anything failed. The panel's tests use Node's own test runner. These are the commands the
workflows run (through `scripts/check.sh`):

```sh
python3 tests/test_integration.py
python3 tests/test_release.py
node --test tests/frontend/*.test.mjs
```

`test_live_proxy.py` isn't in the workflows: it needs aiohttp (`pip install aiohttp`). Run it by hand after any
change to `proxy.py`, `client.py` or `logins.py`, and before every release.

| Script | What it checks |
|---|---|
| `test_integration.py` | Checks for the Ingress Proxy integration that need nothing but Python: rules, cookies, sessions, logins, the form, set-up, the session command, diagnostics (nothing secret survives), translations (no URLs), the proxy view |
| `test_live_proxy.py` | End-to-end check of the proxy with real HTTP and websockets: a browser, the proxy and a fake app, all local |
| `test_release.py` | The release scripts in `scripts/`: the date-version check and notes, building and checking the zip, publishing to a fake Gitea server, and working out which releases GitHub still needs; that every place naming the Home Assistant version agrees; and the workflows (`test_no_telemetry()`, bash, no actions on Gitea, pinned actions, no `actions/checkout` on pull requests) |
| `frontend/panel.test.mjs` | The sidebar panel's decisions: the element name for a version, the session cookie, when to renew, the error text |

[CONTRIBUTING.md](../CONTRIBUTING.md#checking-a-change) says which to run for which change.
The tests stand in for Home Assistant (`stubs.py`), so they can't prove the integration works on a real Home
Assistant: try changes on a real installation too.
