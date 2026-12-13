# How It Works

What Ingress Proxy does, what it's good for, how a page gets from the app to you, and what it can't do.

## What it does

For each app you add, Ingress Proxy gives you:

- **A sidebar panel** with the title and icon you chose, showing the app's page under a slim toolbar with its title and
  a button back to Home Assistant.
- **The app at Home Assistant's own address**, at `/api/ingress_proxy/<slug>/`. Your browser only ever talks to Home
  Assistant; Home Assistant fetches everything from the app.
- **Your Home Assistant login in front of it.** Only people logged in to Home Assistant get through, by default only
  administrators, and the user is checked on every request.
- **Everything the app's page does:** pages, forms, uploads, downloads, streaming, server-sent events and websockets.
- **Logins kept for you, if you want.** The app's own login cookies can be kept in Home Assistant for each user, so you
  log in once on every device; or Home Assistant can log in to the app itself, with HTTP Basic or as an ESPHome Device
  Builder expects, so the app never asks.
- **Download diagnostics** for each app, with its address and credentials redacted, for bug reports.

There are no entities, devices or actions: an app is a page, and the panel is where you use it.

## Use cases

- **Home Assistant in Docker, apps in containers next to it.** Home Assistant OS gives its apps "ingress", a sidebar
  panel behind your Home Assistant login. Ingress Proxy brings that to Home Assistant Container and Core: Music
  Assistant, Zigbee2MQTT, the ESPHome dashboard, Node-RED, a file browser, and the like.
- **Apps that shouldn't be on your network.** Leave the app's port unpublished, or bound to `127.0.0.1`, and reach it
  only through Home Assistant: its only door is then your Home Assistant login.
- **One login instead of many.** Apps without a login of their own get Home Assistant's; apps with one can have Home
  Assistant log in for you.
- **Opening Home Assistant from outside.** If you reach Home Assistant through Nabu Casa or your own reverse proxy,
  the apps come along at the same address, with nothing extra to expose.

[Settings](Settings.md#examples) has the settings for some common apps.

## How pages reach you

Nothing is fetched ahead of time and nothing is polled. When you open a panel:

1. The panel asks Home Assistant for a session for that app, over Home Assistant's own connection, and keeps it in a
   cookie for the app's path. It renews it every 20 minutes while the panel is open.
2. Every request the app's page makes goes to Home Assistant, which checks the session and its user, then passes the
   request to the app and streams the reply back as it arrives. Websockets stay open and relay messages both ways, so
   live views update as fast as the app sends.

When Home Assistant starts, or an app is added or changed, Home Assistant first checks that the app answers, and
that it takes the login if there is one:

- **An app that doesn't answer** isn't set up yet: its panel stays out of the sidebar, and Home Assistant tries again
  by itself, waiting longer between tries. The panel appears once the app answers.
- **An app that refuses the login** asks for it again: Home Assistant shows a notification to log in to the app again
  (under **Settings → Devices & services**). The same happens when an ESPHome Device Builder refuses Home Assistant's
  login later.
- **An app that stops answering** while it's set up shows a "can't be reached right now" page in its panel. The log
  says so once, at info level, and once more when the app answers again.

## Known limitations

- **Pages aren't rewritten.** An app whose pages link to their files from the root of the address (`/static/app.js`)
  and has no base-path setting can't be proxied ([which apps work](Settings.md#which-apps-work)).
- **Sign-ins through another site don't work.** An app whose login sends the browser to another site (OAuth) is
  refused, because redirects must stay inside the app.
- **One app login for everyone.** A username and password under **Login** are used for everyone who can open the
  panel. Remembered cookies, by contrast, are kept for each Home Assistant user.
- **Kept cookies ignore their own Path, Domain and expiry dates**: a kept cookie is sent until the app deletes it.
- **The app shares Home Assistant's address**, so its page could do anything your Home Assistant page can. Proxy only
  apps you trust ([why](Privacy.md#proxy-only-apps-you-trust)).
- **An app that's down when Home Assistant starts has no panel until it answers.** That's how Home Assistant handles
  an integration that isn't ready; the panel appears by itself once the app is back.
- **Limits per app:** 100 requests and 25 websockets open at once, websocket messages up to 16 MiB, and a reply that
  sends nothing for 5 minutes is given up on.
