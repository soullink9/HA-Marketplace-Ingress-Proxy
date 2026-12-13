"""Release scripts: the version check and notes (scripts/release_notes.py), building and checking the zip
(scripts/build_package.py, scripts/check_package.py), and publishing on Gitea (scripts/publish_gitea_release.py)
against a fake Gitea server. These run in both release workflows, so a mistake here would stop or spoil a release.

Run:  python3 tests/test_release.py   (Python's standard library only; prints PASS/FAIL per check)
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

sys.dont_write_bytecode = True  # keep __pycache__ out of the repository (and out of the zip built below)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_package  # noqa: E402,I001  (scripts/ is put on the path just above)
import check_package  # noqa: E402
import plan_github_releases  # noqa: E402
import release_notes  # noqa: E402

DOMAIN = "ingress_proxy"
REPO = "soullink9/HA-Marketplace-Ingress-Proxy"
ZIP = f"{DOMAIN}.zip"
FAILURES = []
TMP = Path(tempfile.mkdtemp())
VERSION = json.loads((ROOT / "custom_components" / DOMAIN / "manifest.json").read_text())["version"]


def check(ok, message):
    """Print one result and remember failures."""
    print(("PASS " if ok else "FAIL ") + message)
    if not ok:
        FAILURES.append(message)


# --- release_notes.py: the tag must match every version in the project, and the notes give the zip's address ---
def notes_script(tag, root=ROOT):
    """Run release_notes.py (from `root`, a copy of the repository when a test changes files) for a tag."""
    notes = TMP / "notes.md"
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "release_notes.py"), tag, REPO, str(notes)],
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout, result.stderr


def repository_copy():
    """The files release_notes.py reads, copied somewhere a test can change them."""
    copy = Path(tempfile.mkdtemp(dir=TMP))
    paths = ["scripts/release_notes.py", "CHANGELOG.md", f"custom_components/{DOMAIN}/manifest.json"]
    paths += [path for path, _ in release_notes.VERSION_FILES]
    for path in paths:
        (copy / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, copy / path)
    return copy


def test_notes():
    """The version check, the notes and the release's title."""
    code, out, err = notes_script(f"v{VERSION}")
    notes = (TMP / "notes.md").read_text() if code == 0 else ""
    check(
        code == 0 and f"title=V{VERSION}" in out and f"tag=v{VERSION}" in out and "prerelease" not in out,
        f"the integration's own version: notes written, tag and title given to the workflow ({out.strip()!r} {err.strip()!r})",
    )
    zip_url = f"https://github.com/{REPO}/releases/download/v{VERSION}/{ZIP}"
    check(
        zip_url in notes and "Marketplace" in notes,
        "notes say how to install: the Marketplace, or the zip's own address",
    )
    check(
        "## What's in it" in notes and release_notes.changelog_section(VERSION) is not None,
        "…then that version's changelog",
    )
    check(
        not re.search(r"\]\((?!https?:|#)", notes),
        "every link in the notes is absolute, so it works on the release page",
    )
    check(notes_script(f"V{VERSION}")[0] == 0, "a capital V works too")

    code, _, err = notes_script("v2026.1.1")
    check(code != 0 and "isn't the integration's version" in err, f"another version: refused ({err.strip()})")

    copy = repository_copy()
    manifest = copy / "custom_components" / DOMAIN / "manifest.json"
    data = json.loads(manifest.read_text())
    data["version"] = "2026.1.1"
    manifest.write_text(json.dumps(data))
    code, _, err = notes_script("v2026.1.1", copy)
    if release_notes.VERSION_FILES:
        check(code != 0 and "disagree" in err, f"one version changed and not the others: refused ({err.strip()[:90]})")
    else:
        check(
            code != 0 and "no section for 2026.1.1" in err,
            f"a version with no changelog section: refused ({err.strip()})",
        )

    copy = repository_copy()
    changelog = copy / "CHANGELOG.md"
    changelog.write_text(changelog.read_text().replace(f"## {VERSION}\n", f"## {VERSION}.2\n", 1))
    code, _, err = notes_script(f"v{VERSION}", copy)
    check(
        code != 0 and "no section" in err,
        f"only a {VERSION}.2 section: {VERSION} isn't taken for it ({err.strip()})",
    )

    good = ["v2026.11.29", "V2026.11.29", "v2026.1.5", "v2026.12.31", "v2026.11.29.2", "v2026.11.29.10"]
    bad = [
        "v1.5.1",  # the old X.Y.Z versions
        "v2026.01.05",  # leading zeros: Python would read it as 2026.1.5, and the tag would no longer match
        "v2026.11.29-R2",  # AwesomeVersion sorts a suffix as a pre-release, below the plain date
        "v2026.11.29-beta",
        "v2026.11.29.1",  # the first release of a day has no fourth number
        "v2026.11.29.02",
        "v2026.13.1",
        "v2026.11.32",
        "v2026.11.0",
        "2026.11.29",
        "v2026.11.29 ",
        "v2026.11.29\n",
        "v2026.11.29/../x",
        "latest",
    ]
    check(all(release_notes.is_version_tag(tag) for tag in good), f"date versions accepted: {', '.join(good)}")
    accepted = [tag for tag in bad if release_notes.is_version_tag(tag)]
    check(not accepted, f"anything else refused, whole tag matched: {accepted or 'none accepted'}")
    code, _, err = notes_script("v1.5.1")
    check(
        code != 0 and "isn't a release version" in err,
        f"an old-style tag: refused before anything else ({err.strip()})",
    )
    check(release_notes.release_title("2026.11.29.2") == "V2026.11.29.2", "release titles: V2026.11.29.2")


# --- build_package.py and check_package.py: what installs as custom_components/<domain>/ ---------------------
def make_zip(name, files):
    """A zip with the given {name: content}."""
    path = TMP / name
    with zipfile.ZipFile(path, "w") as archive:
        for member, data in files.items():
            archive.writestr(member, data)
    return path


def built_files():
    """The real build's files, as {name: bytes}, to make broken copies of."""
    with zipfile.ZipFile(ROOT / "dist" / ZIP) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_package():
    """The real build passes; every kind of broken zip is refused."""
    first = build_package.build()
    first_bytes = first.read_bytes()
    check(check_package.problems_in(first) == [], f"the real build: dist/{ZIP} passes the install check")
    check(build_package.build().read_bytes() == first_bytes, "building again gives the same zip, byte for byte")
    good = built_files()
    check(all(name.startswith(f"{DOMAIN}/") for name in good), f"everything is inside {DOMAIN}/")
    check(not any("__pycache__" in name for name in good), "no __pycache__ in the zip")

    flat = {name.split("/", 1)[1]: data for name, data in good.items()}
    check(check_package.problems_in(make_zip("flat.zip", flat)) != [], f"files not inside {DOMAIN}/: refused")
    (TMP / "page.zip").write_text("<html>release page</html>")
    check(check_package.problems_in(TMP / "page.zip") != [], "a web page saved as .zip: refused")
    old = dict(good)
    manifest = json.loads(old[f"{DOMAIN}/manifest.json"])
    manifest["version"] = "0.0.1"
    old[f"{DOMAIN}/manifest.json"] = json.dumps(manifest)
    problems = check_package.problems_in(make_zip("old.zip", old))
    check(any("rebuild" in problem for problem in problems), "a zip of another version: refused")
    leftovers = {**good, f"{DOMAIN}/__pycache__/const.cpython-314.pyc": b"\0"}
    check(check_package.problems_in(make_zip("cache.zip", leftovers)) != [], "a zip with __pycache__ in it: refused")
    missing = {name: data for name, data in good.items() if name != f"{DOMAIN}/brand/icon.png"}
    check(check_package.problems_in(make_zip("noicon.zip", missing)) != [], "a zip without the icon: refused")
    wrong_size = dict(good)
    icon = bytearray(good[f"{DOMAIN}/brand/icon@2x.png"])
    icon[16:24] = (256).to_bytes(4, "big") * 2
    wrong_size[f"{DOMAIN}/brand/icon@2x.png"] = bytes(icon)
    problems = check_package.problems_in(make_zip("small.zip", wrong_size))
    check(any("must be 512×512" in problem for problem in problems), f"an icon of the wrong size: refused ({problems})")
    no_licence = {name: data for name, data in good.items() if name != f"{DOMAIN}/LICENSE"}
    check(check_package.problems_in(make_zip("nolicence.zip", no_licence)) != [], "a zip without the licence: refused")
    unsafe = {**good, f"{DOMAIN}/../evil.py": b""}
    check(check_package.problems_in(make_zip("unsafe.zip", unsafe)) != [], "a path climbing out with ..: refused")
    wrong_domain = dict(good)
    manifest = json.loads(good[f"{DOMAIN}/manifest.json"])
    manifest["domain"] = "something_else"
    wrong_domain[f"{DOMAIN}/manifest.json"] = json.dumps(manifest)
    check(
        check_package.problems_in(make_zip("domain.zip", wrong_domain)) != [], "a manifest for another domain: refused"
    )


# --- publish_gitea_release.py against a fake Gitea ------------------------------------------------------------
class FakeGitea(BaseHTTPRequestHandler):
    """Just enough of Gitea's release API: releases by tag, create, edit, delete and upload attachments."""

    releases = {}
    calls = []
    uploads = {}  # asset id -> (bytes, sent as "attachment", content type)
    next_id = 1

    def log_message(self, *args):
        """Keep the test's output to its results."""

    def reply(self, code, body=None):
        """Send a JSON reply."""
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        """Every method: check the token, then act like Gitea's release endpoints."""
        base = "/api/v1/repos/owner/repo"
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        FakeGitea.calls.append((self.command, self.path, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != "token secret":
            return self.reply(401, {"message": "token is required"})
        if not path.startswith(base):
            return self.reply(404, {"message": "not found"})
        path = path[len(base) :]
        if self.command == "GET" and path.startswith("/releases/tags/"):
            tag = path.rsplit("/", 1)[1]
            found = [release for release in FakeGitea.releases.values() if release["tag_name"] == tag]
            if found:
                return self.reply(200, found[0])
            return self.reply(404, {"message": "release not found"})
        if self.command == "POST" and path == "/releases":
            release = {**json.loads(body), "id": FakeGitea.next_id, "assets": []}
            FakeGitea.releases[release["id"]] = release
            FakeGitea.next_id += 1
            return self.reply(201, release)
        match = re.fullmatch(r"/releases/(\d+)(/assets(?:/(\d+))?)?", path)
        if not match or int(match[1]) not in FakeGitea.releases:
            return self.reply(404, {"message": "not found"})
        release = FakeGitea.releases[int(match[1])]
        if self.command == "PATCH" and not match[2]:
            release.update(json.loads(body))
            return self.reply(200, release)
        if self.command == "DELETE" and match[3]:
            release["assets"] = [asset for asset in release["assets"] if asset["id"] != int(match[3])]
            return self.reply(204)
        if self.command == "POST" and match[2] and not match[3]:
            boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
            part = body.split(b"--" + boundary)[1]
            head, content = part.split(b"\r\n\r\n", 1)
            name = self.path.split("name=")[1]
            asset = {"id": FakeGitea.next_id, "name": name}
            content_type = re.search(rb"Content-Type: ([^\r]+)", head)[1].decode()
            FakeGitea.uploads[asset["id"]] = (content[:-2], b'name="attachment"' in head, content_type)
            FakeGitea.next_id += 1
            release["assets"].append(asset)
            return self.reply(201, asset)
        return self.reply(405, {"message": "method not allowed"})

    do_GET = do_POST = do_PATCH = do_DELETE = handle_any


def test_publish():
    """Create, update, refuse: the Gitea side of a release."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitea)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    gitea_url = f"http://127.0.0.1:{server.server_port}"
    files = [ROOT / "dist" / ZIP] + [ROOT / "dist" / name for _, name in build_package.EXTRA_COPIES]
    env = {**os.environ, "GITHUB_SERVER_URL": gitea_url, "GITHUB_REPOSITORY": "owner/repo", "RELEASE_TOKEN": "secret"}
    notes_script(f"v{VERSION}")
    notes = (TMP / "notes.md").read_text()

    def run_publish(title, extra_env=None, upload=files):
        command = [sys.executable, str(ROOT / "scripts" / "publish_gitea_release.py"), "v2026.1.2", "abc123", title]
        command += [str(TMP / "notes.md")] + [str(path) for path in upload]
        return subprocess.run(command, env={**env, **(extra_env or {})}, capture_output=True, text=True)

    result = run_publish("V2026.1.2")
    release = next(iter(FakeGitea.releases.values()), {})
    check(
        result.returncode == 0
        and release.get("tag_name") == "v2026.1.2"
        and release.get("target_commitish") == "abc123"
        and release.get("name") == "V2026.1.2"
        and release.get("body") == notes
        and release.get("prerelease") is False,
        f"new release: created with its tag on the released commit, title and notes ({result.stdout.strip()!r} {result.stderr.strip()!r})",
    )
    uploaded = {asset["name"]: FakeGitea.uploads[asset["id"]] for asset in release.get("assets", [])}
    check(
        sorted(uploaded) == sorted(path.name for path in files)
        and all(uploaded[path.name][:2] == (path.read_bytes(), True) for path in files),
        f'…and its files uploaded byte for byte, as Gitea\'s "attachment" field ({", ".join(sorted(uploaded))})',
    )
    check(uploaded.get(ZIP, (None, None, ""))[2] == "application/zip", "the zip is sent as application/zip")
    check(all(auth == "token secret" for _, _, auth in FakeGitea.calls), "every call carries the token")

    result = run_publish("V2026.1.2 again")
    check(
        result.returncode == 0
        and len(FakeGitea.releases) == 1
        and release["name"] == "V2026.1.2 again"
        and sorted(asset["name"] for asset in release["assets"]) == sorted(path.name for path in files),
        "run again for the same tag: the release is updated and its files replaced, not doubled",
    )

    result = run_publish("V2026.1.2", {"RELEASE_TOKEN": "wrong"})
    check(
        result.returncode != 0 and "401" in result.stderr,
        f"a token Gitea refuses: stops with Gitea's answer ({result.stderr.strip()[:80]})",
    )
    result = run_publish(
        "V2026.1.2 inside", {"GITHUB_SERVER_URL": "https://gitea.example.invalid", "GITEA_INTERNAL_URL": gitea_url}
    )
    check(
        result.returncode == 0 and release["name"] == "V2026.1.2 inside",
        "public address unreachable from the runner: GITEA_INTERNAL_URL is used instead",
    )
    result = run_publish("V2026.1.2", {"RELEASE_TOKEN": ""})
    check(
        result.returncode != 0 and "RELEASE_TOKEN" in result.stderr, "no token: stops and says which setting is missing"
    )
    result = run_publish("V2026.1.2", upload=[])
    check(
        result.returncode != 0 and "Nothing to upload" in result.stderr, "no files named: stops before touching Gitea"
    )
    server.shutdown()


# --- plan_github_releases.py: which releases GitHub still needs, after a push from Gitea's mirror ---
def test_plan():
    """Missing and draft releases are planned oldest first, by number; "Latest" goes only to the newest version."""
    plan = plan_github_releases.plan
    tags = ["v2026.11.3", "v2026.11.29", "v2026.11.29.10", "v2026.11.29.2", "v2026.12.1", "v1.5.1", "latest"]
    tags += ["v2026.11.29-R2", "v2026.01.05"]
    releases = [{"tagName": "v2026.11.3", "isDraft": False}, {"tagName": "v2026.11.29", "isDraft": True}]
    planned, skipped = plan(tags, releases)
    check(
        [entry["tag"] for entry in planned] == ["v2026.11.29", "v2026.11.29.2", "v2026.11.29.10", "v2026.12.1"]
        and not skipped,
        "every version tag without a published release (a draft counts as missing), oldest first by number; "
        "old 1.x tags and anything else ignored",
    )
    check([entry["tag"] for entry in planned if entry["latest"]] == ["v2026.12.1"], "only the newest version is Latest")
    check(
        plan(["v2026.11.29"], [{"tagName": "v2026.11.29", "isDraft": False}]) == ([], []),
        "every release published: nothing to do",
    )
    planned, _ = plan(["v2026.11.28", "v2026.11.29"], [{"tagName": "v2026.11.29", "isDraft": False}])
    check(planned == [{"tag": "v2026.11.28", "latest": False}], "an older version published late isn't made Latest")
    planned, skipped = plan(["v2026.11.1", "v2026.11.2"], [], buildable=lambda tag: tag != "v2026.11.1")
    check(
        skipped == ["v2026.11.1"] and [entry["tag"] for entry in planned] == ["v2026.11.2"],
        "a tag without the scripts is left out",
    )

    # The script itself, in a real repository: an old tag from before scripts/, then two releases, one published.
    repo = Path(tempfile.mkdtemp(dir=TMP))
    git = ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "old"], check=True)
    subprocess.run([*git, "tag", "v2026.1.1"], check=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "release_notes.py").write_text("")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "scripts"], check=True)
    subprocess.run([*git, "tag", "v2026.1.2"], check=True)
    subprocess.run([*git, "tag", "v2026.1.2.2"], check=True)
    (repo / "releases.json").write_text(json.dumps([{"tagName": "v2026.1.2", "isDraft": False}]))
    outputs = repo / "outputs.txt"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "plan_github_releases.py"), "releases.json", str(outputs)],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    check(
        result.returncode == 0 and outputs.read_text() == 'releases=[{"tag": "v2026.1.2.2", "latest": true}]\n',
        f"the script writes the plan to the step's outputs ({result.stderr.strip() or outputs.read_text().strip()})",
    )
    check("::warning::v2026.1.1" in result.stdout, "…and warns, in the run's log, about the tag it can't build")


# --- hacs.json: what the Marketplace reads ---------------------------------------------------------------------------
def test_marketplace():
    """The Marketplace installs custom_components/<domain>/ from the tag, on the Home Assistant the README asks for."""
    hacs = json.loads((ROOT / "hacs.json").read_text())
    check(hacs.get("name") == release_notes.NAME, "hacs.json: listed under the integration's name")
    # The Marketplace unzips a zip_release asset straight into custom_components/<domain>/; our zip holds a <domain>/
    # folder (for installing by hand), so the manifest would land a folder too deep (what broke 1.4.0).
    check(
        "zip_release" not in hacs and "filename" not in hacs,
        f"hacs.json: no zip_release, the Marketplace takes custom_components/{DOMAIN}/ from the tag",
    )
    folders = [path.name for path in (ROOT / "custom_components").iterdir() if path.is_dir()]
    check(
        folders == [DOMAIN] and (ROOT / "custom_components" / DOMAIN / "manifest.json").is_file(),
        f"custom_components/ holds only {DOMAIN}/, with its manifest.json at the top (where the Marketplace looks)",
    )
    minimum = hacs.get("homeassistant", "")
    check(
        re.fullmatch(r"\d{4}\.\d{1,2}\.\d+", minimum or "") is not None,
        f"hacs.json: a minimum Home Assistant ({minimum})",
    )
    release = minimum.rsplit(".", 1)[0]
    # Every place that names the oldest Home Assistant must agree with hacs.json (README and Installation "Needs"
    # lines, CONTRIBUTING's Marketplace section; blueprints' min_version too, if the project ever has any).
    for path in ("README.md", "docs/Installation.md", "CONTRIBUTING.md"):
        named = set(re.findall(r"Home Assistant (\d{4}\.\d{1,2}) or newer", (ROOT / path).read_text()))
        check(named == {release}, f"{path} asks for the same Home Assistant as hacs.json ({release}): {named}")
    for path in (ROOT / "README.md", ROOT / "docs" / "Installation.md"):
        check(
            f"**Needs:** Home Assistant {release} or newer" in path.read_text(),
            f"{path.relative_to(ROOT)} has the Needs line",
        )
    blueprints = sorted((ROOT / "blueprints").rglob("*.yaml")) if (ROOT / "blueprints").is_dir() else []
    for blueprint in blueprints:
        check(f'min_version: "{minimum}"' in blueprint.read_text(), f"{blueprint.name}: min_version {minimum}")


# --- the workflows: no telemetry, bash, Gitea without actions, pinned actions --------------------------------------
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml")) + sorted(
    (ROOT / ".gitea" / "workflows").glob("*.yml")
)
EXPECTED_WORKFLOWS = 5  # .gitea: test, release; .github: ci, validate, release. Change it when adding one.


def top_level_block(text, key):
    """The lines of a top-level YAML mapping (`key:` at column 0), without comments or blank lines."""
    lines = text.splitlines()
    try:
        start = lines.index(f"{key}:")
    except ValueError:
        return []
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith(" ") and not line.startswith("#"):
            break
        if line.strip() and not line.strip().startswith("#"):
            block.append(line)
    return block


def test_no_telemetry():
    """Every workflow switches off the telemetry of the tools its jobs run, at the top of its env."""
    check(len(WORKFLOWS) == EXPECTED_WORKFLOWS, f"{EXPECTED_WORKFLOWS} workflows ({len(WORKFLOWS)} found)")
    for workflow in WORKFLOWS:
        env = top_level_block(workflow.read_text(), "env")
        check(
            env[:2] == ['  GH_TELEMETRY: "false"', '  DO_NOT_TRACK: "1"'],
            f"{workflow.parent.parent.name}/{workflow.name}: env starts with GH_TELEMETRY and DO_NOT_TRACK",
        )


def test_workflows():
    """bash everywhere, no actions on Gitea, pinned actions on GitHub, and no actions/checkout on pull requests."""
    for workflow in WORKFLOWS:
        text = workflow.read_text()
        name = f"{workflow.parent.parent.name}/{workflow.name}"
        check(top_level_block(text, "defaults") == ["  run:", "    shell: bash"], f"{name}: bash is the default shell")
        uses = re.findall(r"uses:\s*(\S+)", text)
        if workflow.parent.parent.name == ".gitea":
            check(not uses, f"{name}: no actions (they'd be downloaded from GitHub)")
            check("@sha256:" in text, f"{name}: the image is pinned by digest")
        else:
            check(
                all(re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", action) for action in uses),
                f"{name}: every action pinned to a commit ({', '.join(uses) or 'none'})",
            )
        runs_on_pull_requests = re.search(r"^  pull_request", text, re.M) is not None
        if runs_on_pull_requests:
            check("actions/checkout@" not in text, f"{name}: runs on pull requests, so no actions/checkout")
        if "actions/checkout@" in text:
            check(
                text.count("persist-credentials: false") == text.count("actions/checkout@"),
                f"{name}: every checkout drops the token",
            )
    requirements = (ROOT / "requirements-ci.txt").read_text()
    check(
        re.search(r"^ruff==\d+\.\d+\.\d+ \\$", requirements, re.M) is not None
        and requirements.count("--hash=sha256:") >= 10,
        "requirements-ci.txt: ruff pinned by version and wheel hashes",
    )
    pins = [
        line
        for line in (ROOT / "requirements_test.txt").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    check(
        bool(pins) and all(re.fullmatch(r"[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*", line) for line in pins),
        f"requirements_test.txt: every test tool pinned exactly ({', '.join(pins)})",
    )
    hacs_minimum = json.loads((ROOT / "hacs.json").read_text())["homeassistant"]
    check(
        f"homeassistant=={hacs_minimum}" in pins,
        f"requirements_test.txt: the tests run on the Home Assistant hacs.json asks for ({hacs_minimum})",
    )
    for script in sorted((ROOT / "scripts").glob("*.sh")):
        lines = script.read_text().splitlines()
        check(
            lines[0] == "#!/usr/bin/env bash" and "set -euo pipefail" in lines,
            f"scripts/{script.name}: bash with set -euo pipefail",
        )


if __name__ == "__main__":
    try:
        test_notes()
        test_package()
        test_publish()
        test_plan()
        test_marketplace()
        test_no_telemetry()
        test_workflows()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED")
        sys.exit(1)
    print("All checks passed.")
