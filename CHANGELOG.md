# Changelog

## 2026.12.20

Dependency maintenance. **Needs Home Assistant 2026.12.3 or newer**, the version it is now tested on. Ingress Proxy
itself depends on nothing outside Home Assistant, and none of its code changed.

### Repository

- Tests run on Home Assistant 2026.12.3 (was 2026.12.2) with its frontend 20261125.7 (was 20261125.5).
- mypy 2.5.0 (was 2.4.1) and ruff 0.17.8 (was 0.17.7, pinned by its new wheel hashes).
- Gitea's jobs run in the current `python:3.14-trixie` image (new digest).
- pytest 9.2.0, pytest-asyncio 1.5.0, coverage 7.18.0, `actions/checkout` 7.0.1, `actions/setup-python` 7.1.0, hassfest
  and the HACS action were checked and are still the latest; their pins are unchanged.

## 2026.12.13

Ingress Proxy now meets the Platinum tier of Home Assistant's
[integration quality scale](https://www.home-assistant.io/docs/quality_scale/), the highest: every rule from Bronze to
Platinum is met, or doesn't apply, with the reason written down. What that changes for you:

- **A panel only appears once its app answers.** When Home Assistant starts, or an app is added or changed, Home
  Assistant checks the app first. An app that's down or still starting shows **Failed to set up, will retry** under
  **Settings → Devices & services → Ingress Proxy** and is retried by itself; its panel appears once it answers.
- **Log in again when an app refuses the login.** If an app's password changes, Home Assistant asks for the new one
  with a notification, instead of the panel showing an error until you find **Reconfigure**. For an ESPHome Device
  Builder this also happens when it refuses Home Assistant's login later on.
- **An app that stops answering is logged**, once, at info level, and once more when it's back, instead of only in
  the debug log.
- Every error Home Assistant shows for an app comes from the integration's translations.
- Fixed: a websocket's close code from the browser now reaches the app. Home Assistant ends the request as soon as
  the browser closes, which cut the proxy off before it passed the code on, so the app always saw 1000.
- Fixed: an empty slug is refused on the form (it would have put the panel at `/proxy-`).
- New page, [How It Works](docs/How-It-Works.md): what Ingress Proxy does, use cases, how pages reach you and when a
  panel appears, and the known limitations.

### Repository

- The tests run on a real Home Assistant 2026.12.2 with pytest, replacing the stand-in scripts: Home Assistant's own
  flows, set-up, reauth, diagnostics, and the proxy over real HTTP and websockets, with fake apps on 127.0.0.1 and a
  guard that fails any test reaching the network. Coverage is checked: over 95% overall (99% now) and 100% for the
  setup form. `pytest-homeassistant-custom-component` has no build for 2026.12 yet, so the fixtures are our own.
- `mypy --strict` with Home Assistant's own settings checks every file of the integration.
- New test tools, pinned exactly in `requirements_test.txt`: Home Assistant 2026.12.2 and its frontend, pytest 9.2.0,
  pytest-asyncio 1.5.0, coverage 7.18.0 and mypy 2.4.1. None has telemetry ([Privacy](docs/Privacy.md#telemetry)).
- `quality_scale.yaml` lists every rule; `manifest.json` declares `"quality_scale": "platinum"`.

## 2026.12.12

Security maintenance. Ingress Proxy itself depends on nothing outside Home Assistant, and none of its code was
affected by the advisories below; this release moves it, and the tools that check and build it, onto the fixed
versions.

- **Needs Home Assistant 2026.12.2 or newer**, the critical security update that replaces orjson (Trail of Bits'
  advisory of 2026-12-10: code execution when serializing untrusted data, altered parsing of untrusted JSON). Tested
  on Home Assistant 2026.12.2. Only the latest release is supported, as before.

### Repository

- Gitea's jobs run in the latest `python:3.14-trixie` image (Python 3.14.11, built 2026-12-08), with the fixes for
  CVE-2026-16052 (`http.cookies` header injection), CVE-2026-124249 (cookiejar), CVE-2026-115791 (tar/gzip/zipfile
  command lines), CVE-2026-115559 (IMAP STARTTLS), CVE-2026-107784, CVE-2026-119170 (hashlib FIPS regression) and
  the bundled libexpat 2.11.0. The integration parses cookies itself and uses none of these modules.
- ruff 0.17.7 (pinned by its new wheel hashes). No advisories against ruff.
- GitHub's `actions/checkout` 7.0.1, `actions/setup-python` 7.1.0, `hassfest` and the HACS action were checked and
  are still the latest; their pins are unchanged.

## 2026.11.29

Ingress Proxy moves to date versions: this release is 2026.11.29, the day it was made, as Home Assistant numbers
its own releases. The Marketplace offers it as an update to 1.5.1 like any other.

- **Download diagnostics.** **Settings → Devices & services → Ingress Proxy → the app → ⋮ → Download diagnostics**
  gives the app's settings for a bug report, with its address, login, extra headers and browser storage entries
  redacted.
- The App address field's examples, and the error shown when an app's address leads to a cloud metadata service,
  now come from the integration's translations, as Home Assistant expects.
- **Licence:** Ingress Proxy is now under the MIT License (it was GPL-3.0).

### Repository

- Versions are release dates (`YYYY.M.D`, with `.2` for a second release the same day); tags are checked strictly
  and there are no pre-releases. Release titles are `V<version>`, tag messages `IPROXY <version>`.
- Every workflow runs with bash, switches off telemetry (`GH_TELEMETRY`, `DO_NOT_TRACK`), and runs the same
  `scripts/install_tools.sh` and `scripts/check.sh`. Gitea's jobs run in one Python image pinned by digest, take Node
  from Debian's packages, and hand the token to git through the environment only. GitHub's CI and its hassfest job
  fetch with plain git instead of `actions/checkout`, and use the runner's Node.
- ruff is pinned by version and wheel hashes in `requirements-ci.txt`.
- The panel's logic is tested with Node's own test runner (`tests/frontend/`).
- `test_release.py` also checks the workflows (no telemetry, bash, no actions on Gitea, pinned actions) and that
  `hacs.json`, the README, Installation and CONTRIBUTING name the same Home Assistant; the release zip check requires
  the licence and both brand icons at their sizes.
- Docs follow one layout: [Settings](docs/Settings.md) (was Configuration) and [Privacy](docs/Privacy.md) (was
  Privacy and Security, now with a table of everything sent and a Telemetry section), a reworked
  [Development](docs/Development.md) with the file layout, security trade-offs and quality-scale notes, a new
  [SECURITY.md](SECURITY.md), and CONTRIBUTING.md rewritten around checking, committing and releasing.

## 1.5.1 (2026-11-25)

Maintenance: nothing changes in Home Assistant. The integration still depends on nothing outside Home Assistant
2026.11.

- The checks and releases run on the latest tools: GitHub's `actions/checkout` 7.0.1, `actions/setup-python` 7.1.0
  and `actions/setup-node` 7.1.0, the latest `hassfest`, and on Gitea the `python:3.14-trixie` and `node:26-trixie`
  images (Debian 13).
- The panel script is checked on Node 26, the current LTS, instead of Node 20, which reached its end of life.

## 1.5.0 (2026-11-22)

Security hardening, from an outside security review. **Read before updating:** remembered app logins are now kept
for each Home Assistant user, so everyone logs in to such apps once more after updating.

- **Remembered logins are per user.** With **Remember the app's login in Home Assistant** on, each Home Assistant user
  now has their own login to the app: one user's login (an administrator's, say) is never sent on another user's
  requests, and logging out of the app logs out only you. The shared logins kept by earlier versions are deleted when
  Home Assistant starts, since nobody can tell whose they are. Deleting a Home Assistant user deletes theirs.
- **Changes to a Home Assistant user apply at once.** The proxy checks the user behind a panel session on every
  request, so a user who is deleted, deactivated, or no longer an administrator (for an administrators-only app) is
  shut out straight away instead of when their session runs out.
- **Redirects stay inside the app.** A redirect from the app to another site, to another part of Home Assistant, or
  climbing out with `..`, is refused with a 502 instead of being followed by the browser.
- **The app's cookies stay inside the app.** A cookie's path is always kept under the app's own path (also with **Keep
  the /api/ingress_proxy/slug path** on), and cookies named `__Host-…` or `__Secure-…` are dropped.
- **Each app has its own session cookie** (`ingress_proxy_session_<slug>`), and no session cookie ever reaches an app.
- **Home Assistant's own browser storage keys can't be set.** Browser storage entries named like Home Assistant's
  login (`hassTokens`) or settings are refused by the form, and never written by the panel.
- **Cloud metadata services can't be proxied.** An app address that is, or looks up to, `169.254.169.254` or
  `fd00:ec2::254` is refused. Every other address, including private ones on your network, still works.
- **Limits**, so one app or page can't tie up Home Assistant: at most 100 requests and 25 websockets open per app (503
  past that), websocket messages up to 16 MiB (was unlimited), websockets pinged every 30 seconds so dead ones close,
  and a reply that sends nothing for 5 minutes is given up on.
- Requests waiting for Home Assistant to log in to an ESPHome Device Builder give up after 20 seconds instead of
  queueing behind an app that hangs.
- Debug logs no longer include query strings, where apps sometimes put tokens.
- [Privacy and Security](docs/Privacy-and-Security.md) describes all of the above, and which addresses an app can have.

### Repository

- GitHub's workflows pin every action, including the Marketplace's checks and `hassfest`, to a commit, and check out
  without keeping the token. The GitHub release workflow has no permissions by default; only its release job may
  publish.

## 1.4.1 (2026-11-15)

- Fixed: updating to 1.4.0 from the Marketplace failed with "The installed content has no usable manifest.json where
  Home Assistant looks for it". 1.4.0 told the Marketplace to install the release's zip, which it unpacks one folder
  too deep. The Marketplace now installs the integration from the release's tag again, as 1.3.0 did. Skip 1.4.0 and
  update straight to 1.4.1.

## 1.4.0 (2026-11-15)

**Needs Home Assistant 2026.11 or newer.** Only the latest Home Assistant release is supported from now on; the
Marketplace keeps offering 1.3.0 to older installations.

- Made for the Home Assistant 2026.11 Marketplace: it installs the release's checked `ingress_proxy.zip` (this broke
  installing from the Marketplace; fixed in 1.4.1), and a first install needs no restart, going straight to adding
  your first app.
- In an app's **Login** settings, **Password** and **How to log in** now appear only once a username is typed.
- "Saved" after Reconfigure now uses Home Assistant's own wording.

### Repository

- Built for Home Assistant 2026.11 only, with nothing kept for older releases: Python 3.14 syntax throughout (no
  `from __future__ import annotations`, enforced by ruff's pyupgrade rules), probatio instead of voluptuous, a typed
  `HassKey` for the shared data, and the form's conditional fields.
- Every check runs on Python 3.14, and `test_release.py` checks `hacs.json` against the README and the built zip.
- Installation, update and removal steps describe the Marketplace.

## 1.3.0 (2026-11-15)

- New: a **Login** section in the app's settings. Give an app's username and password and Home Assistant logs in to
  it itself, so the app never asks for them in the browser, and the password never reaches the browser. **HTTP
  Basic** suits most apps and the older ESPHome dashboard; **ESPHome Device Builder** logs in to the dashboard of newer
  ESPHome releases and sends the token it gets on every request and websocket. Saving checks the login, and
  Reconfigure keeps the saved password unless a new one is typed.

### Repository

- Gitea is the main copy: its runner checks every push and publishes releases (`.gitea/workflows/`), with nothing
  downloaded from GitHub, so it keeps working when GitHub can't be reached. Gitea push-mirrors to GitHub, and every
  push from it publishes on GitHub the releases GitHub doesn't have yet, with the same files and notes, where the
  Marketplace installs from.
- The release helpers live in `scripts/` and are used by both: the version check and notes, building the zip, and
  publishing on Gitea. Every release's notes now start with how to install it.
- The release's zip is now always `ingress_proxy.zip` (it had the version in its name), so
  `.../releases/latest/download/ingress_proxy.zip` always gets the newest. Each zip is checked before it's published.

## 1.2.0 (2026-11-04)

- Moved to its own repository, [HA-Marketplace-Ingress-Proxy](https://github.com/soullink9/HA-Marketplace-Ingress-Proxy), so it can be installed and updated
  from the Home Assistant Marketplace (Home Assistant 2026.11 and newer). Installing by hand works as before.
- Lists its categories, so it shows up in the right place when browsing the Marketplace. No other changes to how
  the integration works.

## 1.1.1 (2026-11-02)

- Fixed: an app could refuse to open with "no valid session" in a browser or app web view (such as the Lena
  wall display) that still held the session cookie from an older Ingress Proxy. The proxy now checks every value
  of the session cookie the browser sends, and the panel deletes the old cookie.

## 1.1.0 (2026-11-01)

Initial release.

- Show the web page of an app on your network as a Home Assistant sidebar panel, served from Home Assistant's own
  address so the app's port needn't be open to your network.
- Only people logged in to Home Assistant get through; administrators only unless you choose otherwise. Sessions open
  one app, are renewed while the panel is open, and end when the app is changed or removed.
- Set up in the UI, one entry per app, with Reconfigure to change everything but the slug. Home Assistant checks it can
  reach the app before saving.
- HTTP and websockets: uploads and replies are streamed, compressed replies pass through untouched, websocket
  subprotocols and close codes are kept both ways, and a reply the app breaks off is cut off for the browser too.
- The app's login can be kept in Home Assistant (log in once, on every device), or left to each browser under the
  app's own path.
- Extra request headers (an API token, say) and browser storage entries for apps that keep their login there.
- Redirects back into the app are rewritten; headers that would act on Home Assistant itself (HSTS, Clear-Site-Data,
  Service-Worker-Allowed) and anything that would stop the app showing in its panel are removed.
- The panel shows why an app can't be opened, renews its session after a Home Assistant restart, and only shows its
  menu button when the sidebar is hidden.
- Brand icons, and tests with and without aiohttp.
