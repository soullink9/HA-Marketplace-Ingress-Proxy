# Disclosure

This project was primarily created for personal use and for my family. While I may provide updates, they are not guaranteed. However, if you've stumbled upon this and find it interesting, feel free to download and use it. I had a great time building this and hope you enjoy it.

Note: Built with the assistance of Claude.ai. I'm putting it here now so you don't have to hunt for it below.

<p align="center">
  <img src="docs/images/logo.png" alt="soullink9 logo" width="200">
</p>

# Ingress Proxy (IPROXY)

Ingress Proxy opens the web pages of the apps running next to Home Assistant (ESPHome, Music Assistant, Zigbee2MQTT
and the like) as sidebar panels, behind your Home Assistant login, without opening their ports to your network. It's
for people who run Home Assistant in Docker and miss the "ingress" that Home Assistant OS gives its apps.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=soullink9&repository=HA-Marketplace-Ingress-Proxy&category=integration)

[![Open your Home Assistant instance and start setting up IPROXY.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ingress_proxy)

- **A sidebar panel for every app**, with the title and icon you choose, showing the app's page.
- **Your Home Assistant login is the only login.** Only people logged in to Home Assistant get through, and by default
  only administrators. The app's own port doesn't need to be published at all.
- **Everything the app does works:** pages, uploads, downloads, live updates over websockets, server-sent events.
- **Stay logged in to the app itself (optional).** For apps with their own login, Home Assistant can remember that
  login for each user, so you log in once and stay logged in on every device. Apps that keep their login in the
  browser's storage can have it written there for them.
- **Home Assistant logs in for you (optional).** Give an app's username and password, and Home Assistant logs in to
  it itself, with HTTP Basic or as an ESPHome Device Builder expects, so the app never asks. The password never
  reaches the browser.
- Setup and settings are done entirely in the UI, with no YAML, API keys or extra packages.

Home Assistant fetches each app's page itself and serves it at its own address, so your browser never talks to the
app directly. Each app is one entry under **Settings → Devices & services → Ingress Proxy**. The app runs on Home
Assistant's own address, so only proxy apps you trust: [Privacy](docs/Privacy.md#proxy-only-apps-you-trust) explains
why.

## Install

**Needs:** Home Assistant 2026.12 or newer.

1. **Download.** Install from the Marketplace (**Settings → Marketplace**), or copy
   [`custom_components/ingress_proxy`](custom_components/ingress_proxy) into `/config/custom_components/` and
   restart.
2. **Add the integration.** **Settings → Devices & services → Add integration → Ingress Proxy**, once for each app.
3. **Configure.** Give the app a slug, a sidebar title and the address Home Assistant reaches it at;
   [Settings](docs/Settings.md) explains every option, with examples for common apps.

## Documentation

The other pages here cover everything else:

| Page | What's in it |
| --- | --- |
| [Installation](docs/Installation.md) | Installing, making the app reachable, adding, changing and removing an app, updating |
| [Settings](docs/Settings.md) | Every option on the form, what the app is told, which apps work, examples for common apps |
| [How It Works](docs/How-It-Works.md) | What it does, use cases, how pages reach you and when a panel appears, known limitations |
| [Troubleshooting](docs/Troubleshooting.md) | Debug logging, blank panels, "no valid session", apps that won't load or log in |
| [Privacy](docs/Privacy.md) | What is sent where, telemetry (none), who can open what, where logins are kept, what to proxy and what not to |
| [Development](docs/Development.md) | How it works inside, the file layout, testing and releasing, for maintainers |

## Privacy and Security

No accounts, API keys or tracking. Home Assistant connects only to the app addresses you enter, and sends them only
what the browser asked the app for, plus the extra headers and login you set for that app. Logins, headers and
browser storage values you enter are kept in the app's config entry, like any integration's credentials; passwords
never reach the browser, and none of them appear in the logs or in diagnostics. There is no telemetry, and every
workflow switches off the GitHub CLI's opt-out telemetry. See [Privacy](docs/Privacy.md), and
[SECURITY.md](SECURITY.md) to report a vulnerability.

## Contributing

Bug reports and pull requests are welcome: [open an issue](https://github.com/soullink9/HA-Marketplace-Ingress-Proxy/issues/new/choose).
[Development](docs/Development.md) explains how it works inside, and [CONTRIBUTING.md](CONTRIBUTING.md) how to check
and release a change.

## Credits

Ingress Proxy uses no data sources or outside services: it only talks to the apps you add.

This is an unofficial community project, not affiliated with or endorsed by the Open Home Foundation, Home Assistant,
or the makers of any app you proxy with it. The icon is original artwork made for this project. Everything else was
written for this project, with help from Claude, Anthropic's AI model.

## License

[MIT License](custom_components/ingress_proxy/LICENSE). You may use, copy, change and share this integration freely,
as long as you keep the copyright notice.
