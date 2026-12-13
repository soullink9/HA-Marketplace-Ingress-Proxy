"""The files around the code: the manifest, translations, the panel script, the icons and quality_scale.yaml."""

import json
import re

from common import INTEGRATION, MANIFEST, TRANSLATIONS, check
from homeassistant.util.yaml import load_yaml_dict

from custom_components.ingress_proxy import config_flow

# Home Assistant's quality scale rules, by tier, as Home Assistant 2026.12's hassfest lists them
# (script/hassfest/quality_scale.py). Platinum means every rule of every tier is done or exempt.
QUALITY_SCALE_RULES = {
    "bronze": [
        "action-setup",
        "appropriate-polling",
        "brands",
        "common-modules",
        "config-flow",
        "config-flow-test-coverage",
        "dependency-transparency",
        "docs-actions",
        "docs-conditions",
        "docs-high-level-description",
        "docs-installation-instructions",
        "docs-removal-instructions",
        "docs-triggers",
        "entity-event-setup",
        "entity-unique-id",
        "has-entity-name",
        "runtime-data",
        "test-before-configure",
        "test-before-setup",
        "unique-config-entry",
    ],
    "silver": [
        "action-exceptions",
        "config-entry-unloading",
        "docs-configuration-parameters",
        "docs-installation-parameters",
        "entity-unavailable",
        "integration-owner",
        "log-when-unavailable",
        "parallel-updates",
        "reauthentication-flow",
        "test-coverage",
    ],
    "gold": [
        "devices",
        "diagnostics",
        "discovery",
        "discovery-update-info",
        "docs-data-update",
        "docs-examples",
        "docs-known-limitations",
        "docs-supported-devices",
        "docs-supported-functions",
        "docs-troubleshooting",
        "docs-use-cases",
        "dynamic-devices",
        "entity-category",
        "entity-device-class",
        "entity-disabled-by-default",
        "entity-translations",
        "exception-translations",
        "icon-translations",
        "reconfiguration-flow",
        "repair-issues",
        "stale-devices",
    ],
    "platinum": ["async-dependency", "inject-websession", "strict-typing"],
}
TIERS = list(QUALITY_SCALE_RULES)


def all_strings(node):
    """Every string in a translations file."""
    if isinstance(node, dict):
        for value in node.values():
            yield from all_strings(value)
    elif isinstance(node, str):
        yield node


def test_manifest():
    """Config flow, no requirements, the dependencies it imports, and the tier it claims."""
    check("manifest: config flow, no requirements", MANIFEST["config_flow"] is True and MANIFEST["requirements"] == [])
    check(
        "manifest: depends on what it imports",
        set(MANIFEST["dependencies"]) == {"frontend", "http", "panel_custom", "websocket_api"},
    )
    check("manifest: a code owner (Silver and up need one)", MANIFEST["codeowners"] == ["@soullink9"])
    check(
        "manifest: keys sorted as hassfest wants",
        list(MANIFEST)[:2] == ["domain", "name"] and list(MANIFEST)[2:] == sorted(list(MANIFEST)[2:]),
    )


def test_quality_scale():
    """quality_scale.yaml lists every rule once, in hassfest's shape, and reaches the tier the manifest claims."""
    rules = load_yaml_dict(str(INTEGRATION / "quality_scale.yaml"))["rules"]
    known = [rule for tier in TIERS for rule in QUALITY_SCALE_RULES[tier]]
    check("quality scale: every rule listed", set(rules) == set(known), set(rules) ^ set(known))
    for name, value in rules.items():
        if isinstance(value, str):
            check(f"quality scale: {name} is done or todo", value in ("done", "todo"), value)
            continue
        status, comment = value.get("status"), value.get("comment")
        check(f"quality scale: {name} has only status and comment", set(value) == {"status", "comment"}, value)
        check(f"quality scale: {name} has a known status", status in ("done", "todo", "exempt"), status)
        check(f"quality scale: {name} says why", isinstance(comment, str) and len(comment) > 10, comment)

    def status(name):
        value = rules[name]
        return value if isinstance(value, str) else value["status"]

    claimed = MANIFEST["quality_scale"]
    for tier in TIERS[: TIERS.index(claimed) + 1]:
        open_rules = [name for name in QUALITY_SCALE_RULES[tier] if status(name) == "todo"]
        check(f"quality scale: no {tier} rule left to do for {claimed}", not open_rules, open_rules)


def test_translations():
    """Every error, step field and exception has words, and none of the words holds a URL."""
    strings = TRANSLATIONS["config"]
    used_errors = {
        "invalid_auth",
        "invalid_username",
        "missing_password",
        "missing_username",
        "not_esphome",
        "invalid_slug",
        "slug_taken",
        "invalid_title",
        "invalid_url",
        "invalid_headers",
        "invalid_local_storage",
        "reserved_local_storage",
        "metadata_address",
        "cannot_connect",
        "certificate",
    }
    check(
        "translations: every error has words", used_errors <= set(strings["error"]), used_errors - set(strings["error"])
    )
    source = "\n".join(path.read_text() for path in INTEGRATION.glob("*.py"))
    form_errors = set(re.findall(r'"(?:base|slug|url|title)"\] = "(\w+)"', source)) | set(
        re.findall(r'\{"base": "(\w+)"\}', source)
    )
    check(
        "translations: the list above has every error the code gives",
        form_errors <= used_errors,
        form_errors - used_errors,
    )
    exceptions = set(re.findall(r'translation_key="(\w+)"', source))
    check(
        "translations: every exception the code raises has words",
        exceptions <= set(TRANSLATIONS["exceptions"]),
        exceptions - set(TRANSLATIONS["exceptions"]),
    )
    for step in ("user", "reconfigure"):
        sections = strings["step"][step]["sections"]
        fields = set(strings["step"][step]["data"]) | set(sections["advanced"]["data"]) | set(sections["login"]["data"])
        expected = {
            "title",
            "url",
            "icon",
            "require_admin",
            "persist_login",
            "keep_prefix",
            "verify_ssl",
            "headers",
            "local_storage",
            "username",
            "password",
            "login_method",
        }
        if step == "user":
            expected.add("slug")
        check(f"translations: {step} labels every field", fields == expected, fields ^ expected)
    reauth = strings["step"]["reauth_confirm"]
    check(
        "translations: reauth labels and explains both fields",
        set(reauth["data"]) == set(reauth["data_description"]) == {"username", "password"},
    )
    methods = TRANSLATIONS["selector"]["login_method"]["options"]
    check("translations: every login method has words", set(methods) == {"basic", "esphome"}, methods)
    # hassfest refuses URLs in translation strings; examples are passed in as description placeholders instead.
    with_urls = [text for text in all_strings(TRANSLATIONS) if re.search(r"https?://", text)]
    check("translations: no URL in any string", not with_urls, with_urls)
    form_placeholders = set()
    for step in ("user", "reconfigure"):
        form_placeholders |= set(re.findall(r"\{(\w+)\}", json.dumps(strings["step"][step])))
    check(
        "translations: the form's placeholders are all filled in by the flow",
        form_placeholders == set(config_flow.DESCRIPTION_PLACEHOLDERS),
        form_placeholders ^ set(config_flow.DESCRIPTION_PLACEHOLDERS),
    )
    check(
        "translations: example addresses are web addresses",
        all(value.startswith("http://") for value in config_flow.DESCRIPTION_PLACEHOLDERS.values()),
    )


def test_panel_and_icons():
    """The panel asks for the command the integration answers, under the element name it registers; icons exist."""
    script = (INTEGRATION / "frontend" / "panel.js").read_text()
    init = (INTEGRATION / "__init__.py").read_text()
    check("panel: asks for the same command", '"ingress_proxy/session"' in script)
    check(
        "panel: element named with the version, as __init__.py registers it (tests/frontend/ checks the name)",
        "ingress-proxy-panel-${" in script and "ingress-proxy-panel-{version.replace('.', '-')}" in init,
    )
    for name in ("brand/icon.png", "brand/icon@2x.png"):
        check(f"brand: {name} exists", (INTEGRATION / name).is_file())
