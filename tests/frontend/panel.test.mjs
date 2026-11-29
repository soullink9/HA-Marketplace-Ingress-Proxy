// Tests for the sidebar panel's decisions (custom_components/ingress_proxy/frontend/panel.js), with Node's own test
// runner and no npm packages or browser:  node --test tests/frontend/
// The element itself needs a browser; everything it decides is a plain function, checked here.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  elementName,
  errorText,
  renewWhenVisible,
  RENEW_EVERY_MS,
  sessionCookies,
  versionFromUrl,
} from "../../custom_components/ingress_proxy/frontend/panel.js";

const manifest = JSON.parse(
  readFileSync(new URL("../../custom_components/ingress_proxy/manifest.json", import.meta.url), "utf8"),
);

test("importing the panel without a browser defines nothing and throws nothing", () => {
  assert.equal(globalThis.customElements, undefined);
});

test("the element name carries the version, as __init__.py registers it", () => {
  assert.equal(elementName("2026.11.29"), "ingress-proxy-panel-2026-11-29");
  assert.equal(elementName("2026.11.29.2"), "ingress-proxy-panel-2026-11-29-2");
  assert.equal(elementName(manifest.version), `ingress-proxy-panel-${manifest.version.replaceAll(".", "-")}`);
  assert.equal(elementName(""), "ingress-proxy-panel-0");
});

test("the version comes from the script's ?v=", () => {
  assert.equal(versionFromUrl("http://ha.local:8123/ingress_proxy_static/panel.js?v=2026.11.29"), "2026.11.29");
  assert.equal(versionFromUrl("http://ha.local:8123/ingress_proxy_static/panel.js"), "0");
});

const answer = {
  session: "abc123",
  cookie: "ingress_proxy_session_music",
  path: "/api/ingress_proxy/music",
  max_age: 3600,
};

test("the session cookie is limited to the app's path, Strict, and Secure on https", () => {
  const cookies = sessionCookies(answer, true);
  assert.equal(
    cookies.at(-1),
    "ingress_proxy_session_music=abc123; Path=/api/ingress_proxy/music; Max-Age=3600; SameSite=Strict; Secure",
  );
  assert.ok(!sessionCookies(answer, false).at(-1).includes("Secure"));
});

test("the shared session cookies of versions before 1.5.0 are deleted first", () => {
  const cookies = sessionCookies(answer, false);
  assert.deepEqual(cookies.slice(0, 2), [
    "ingress_proxy_session=; Path=/api/ingress_proxy; Max-Age=0",
    "ingress_proxy_session=; Path=/api/ingress_proxy/music; Max-Age=0",
  ]);
});

test("a tab coming back renews only when visible and a while after the last renewal", () => {
  const now = 10 * RENEW_EVERY_MS;
  assert.equal(renewWhenVisible("visible", now, now - RENEW_EVERY_MS), true);
  assert.equal(renewWhenVisible("visible", now, now - 60 * 1000), false);
  assert.equal(renewWhenVisible("hidden", now, now - RENEW_EVERY_MS), false);
  assert.equal(renewWhenVisible("visible", now, undefined), true);
});

test("the error text says why the app can't be opened", () => {
  assert.equal(errorText(new Error("Only administrators can open this app")),
    "This app can't be opened: Only administrators can open this app");
  assert.equal(errorText({ code: "not_found", message: "There is no app with this slug" }),
    "This app can't be opened: There is no app with this slug");
  assert.equal(errorText("timeout"), "This app can't be opened: timeout");
});
