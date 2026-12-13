# Contributing to IPROXY

Thanks for helping out. [Development](docs/Development.md) explains how Ingress Proxy works inside and where to change
what; this page says how to check, commit and release a change.

## Checking a change

```sh
python3 -m pip install --require-hashes --only-binary=:all: -r requirements-ci.txt
python3 -m pip install -r requirements_test.txt
ruff check && ruff format --check
python3 -m mypy
python3 -m coverage run -m pytest && python3 -m coverage report
python3 tests/test_release.py
node --test tests/frontend/*.test.mjs
python3 scripts/build_package.py
```

`scripts/check.sh` runs all of these in one go (after `scripts/install_tools.sh`), and it's exactly what the Gitea and
GitHub workflows run. They need Python 3.14, the Python Home Assistant 2026.12 runs on (the code uses syntax older
Pythons don't have), and Node for the panel's tests. Where the system Python is older:
`uv venv -p 3.14 --seed .venv`, then run the commands with `.venv/bin/python`.

- **mypy** checks the integration's types strictly, with Home Assistant's own settings (`pyproject.toml`), as Home
  Assistant's quality scale asks of a Platinum integration.
- **pytest** runs the tests on a real Home Assistant, the version `hacs.json` asks for (`requirements_test.txt`),
  with fake apps on 127.0.0.1 and no network: real HTTP and websockets through the proxy, Home Assistant's own flows,
  set-up, reauth and diagnostics. **coverage** then fails the check below 95% overall, or below 100% for
  `config_flow.py`, as the quality scale asks. `scripts/check.sh` runs that second check too.

On GitHub, Home Assistant's `hassfest` and the Marketplace's own checks run too; they come from GitHub and can only
run there. [tests/README.md](tests/README.md) lists what each test checks.

The tests run a real Home Assistant, but not a real browser or your apps. Try changes on a real installation too,
with an app or two you use, before releasing.

## Standards for every change

- **Readable over clever.** Write code a newcomer can follow on the first read. Prefer a few plain lines with a named
  variable to a dense one-liner, a nested conditional expression, or a trick that needs a comment to decode.
- **Comment the why.** Every function and class has a docstring. Comments explain why the code does something
  non-obvious (a quirk of an app, a Home Assistant rule, a deliberate trade-off), not what each line does.
- **Keep names consistent.** The same words for the same things, Home Assistant's conventions for config entries,
  `snake_case` for Python names and `camelCase` for JavaScript.
- **Keep the docs in step.** README, `docs/`, docstrings, comments and the CHANGELOG change in the same commit as the
  code they describe.
- **Keep the tests green.** Every change keeps existing behaviour and passes every check. When you fix a bug, add the
  situation that caused it to the tests so it stays fixed.
- **No new dependencies without approval.** `requirements` in the manifest stays empty; nothing new in CI either
  (tools or actions) without asking in an issue first.
- **Validate everything from outside**, and keep requests explicit: a timeout on each, no redirects followed by Home
  Assistant itself, certificates checked unless the user turns it off.
- **Security trade-offs are written down** in [Development](docs/Development.md#security-trade-offs) when a hardening
  step is deliberately skipped.
- **No telemetry, ever**, in the integration, the workflows or any tool they run (see Releasing).

### Test layout

```
tests/
  README.md                 table: file and what it checks
  conftest.py               fixtures: a real Home Assistant, users, browsers, fake apps, fake DNS, no network
  common.py                 what the tests share: saved apps, the browser, a fake ESPHome Device Builder, check()
  test_config_flow.py       adding, Reconfigure and reauth, every error path, duplicate slugs
  test_init.py              start-up, set-up, unload, removal, ConfigEntryNotReady / ConfigEntryAuthFailed / ConfigEntryError
  test_<module>.py          one per module with rules of its own: proxy, websocket, diagnostics, rewrite, cookies, ...
  test_files.py             manifest, translations, panel script, icons, quality_scale.yaml
  test_release.py           the release scripts, version agreement, pinned tools, the workflows and test_no_telemetry()
  frontend/<module>.test.mjs  node --test tests for the panel's decisions, no npm packages and no browser
```

Set apps up the way Home Assistant does: through the setup form, or `add_entry()` for one saved earlier. Fake apps
are aiohttp servers on 127.0.0.1 (the `serve` fixture); never reach anything else. Every bug fix adds the situation
that caused it as a test. The panel keeps its decisions in exported functions so `tests/frontend/` can import them
without a browser; keep the custom element thin.

`pytest-homeassistant-custom-component`, the usual helper for this, has no build for Home Assistant 2026.12 yet (its
newest brings 2026.10 and fails to load on 2026.12), so `conftest.py` starts Home Assistant itself and
`requirements_test.txt` pins Home Assistant directly. Raise it there together with `hacs.json`.

### The Marketplace

`hacs.json` at the root is the Marketplace's file: the name it lists, and the oldest Home Assistant the integration
works with, Home Assistant 2026.12 or newer. That version is also on the README's and
[Installation](docs/Installation.md)'s **Needs** lines and here; `test_release.py` fails if they differ.

The Marketplace installs `custom_components/ingress_proxy/` from the release's tag, not the release's zip. Don't set
`zip_release`: the Marketplace unzips a release asset straight into `custom_components/ingress_proxy/`, so the zip
(which holds an `ingress_proxy/` folder, for installing by hand) would end up one folder too deep and fail with "no
usable manifest.json" (1.4.0 did), and the catalog refuses `zip_release` repositories altogether.

Users add Ingress Proxy as a custom repository (the README's button does that); it isn't submitted to the
Marketplace's default list.

### Only the latest Home Assistant

Only the latest Home Assistant release is supported, and there is no code for older ones. When a new release comes
out, raise `homeassistant` in `hacs.json`, the **Needs** lines and `requirements_test.txt` to it (with the
`home-assistant-frontend` that release asks for), take up any new behaviour it offers straight away, and delete
anything kept only for older releases rather than adding fallbacks.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/): a type, then a short summary in the imperative, lower
case. A release commit ends its subject with `, release <version>`. The body is a sentence or two on what changed for
the user and why, then a `- ` list; wrap near 72 to 80 columns.

```
feat: log in to apps for the user, release 2026.11.29

Home Assistant can now log in to an app itself, so nobody is asked for
the app's password in the browser:
- HTTP Basic for most apps
- the token login of ESPHome Device Builder
```

```
fix: keep the app's cookies under its own path
docs: explain the Login section
ci: update the pinned actions
test: cover a redirect that climbs out of the app
refactor: split the proxy view's checks into steps
chore: update ruff
```

Types: `feat`, `fix`, `ci`, `docs`, `refactor`, `test`, `chore`. A breaking change adds `!` (`feat!: ...`) and a
`BREAKING CHANGE:` paragraph, and needs the maintainer's approval first. The only trailer used is `Co-authored-by:`
for a contributor whose work is applied.

## Releasing

Gitea is the main copy of this repository. It push-mirrors to GitHub, the public copy: the Marketplace installs from
GitHub, so every link in the docs and release notes points there.

**Versions are dates**, in `manifest.json` only: `YYYY.M.D` without leading zeros (`2026.11.5`, not
`2026.11.05`), the release date in US Eastern time. A second release on the same day adds a
fourth number from 2: `2026.11.29.2`, `2026.11.29.3`. That's Home Assistant's own format, and it sorts correctly in
the Marketplace; a suffix such as `-R2` would sort as a pre-release, below the plain date. There are no
pre-releases. The changelog keeps the 1.x headings from before the switch.

To cut a release:

1. Make the change, with its docs and tests.
2. Set `version` in `custom_components/ingress_proxy/manifest.json` to today's date version.
3. Add `## <version>` at the top of [CHANGELOG.md](CHANGELOG.md): user-facing bullets first, developer-only changes
   under `### Repository` (move anything under `## Unreleased` into it). A maintenance-only release opens with
   "Nothing changes in how IPROXY works."
4. Run every check above (`scripts/check.sh`), and try the release with an app or two you use.
5. Commit on `main` (`..., release <version>`), and tag it: `git tag -a v<version> -m "IPROXY <version>"`.
6. Push `main` with the tag, never the tag alone: `git push origin main v<version>`.

A change that touches only documentation (README, `docs/`, this file and the other root `.md` files) is not
released: commit it as `docs: ...` on `main`, with a bullet under `## Unreleased` → `### Repository` in the changelog
if it's worth a reader's notice, and no version or tag.

What happens after the push:

- Gitea's **Release** workflow (`.gitea/workflows/release.yml`) checks the tag is a date version matching the
  manifest and `CHANGELOG.md` (`scripts/release_notes.py`), runs every check, builds `ingress_proxy.zip` and checks
  it installs (`scripts/build_package.py`), and publishes the Gitea release with the zip and notes
  (`scripts/publish_gitea_release.py`). If anything fails, nothing is published; running it again for the same
  version updates the release. **Actions → Release → Run workflow** with the version does the same without a pushed
  tag, and creates the tag.
- Gitea's push mirror sends the commits and the tag to GitHub, when it syncs (on every push, and every 8 hours). Every
  push from it starts GitHub's **Release** workflow (`.github/workflows/release.yml`), which publishes each version tag
  that has no GitHub release yet, with the same files (the builds are repeatable, byte for byte), title and notes. The
  Marketplace picks it up from there.
- **When a release doesn't appear on GitHub:** check the mirror synced (Gitea: **Settings → Repository → Mirror
  settings → Synchronize now**), then run GitHub's **Release** workflow by hand (**Actions → Release → Run
  workflow**); it publishes every missing release. More than three tags arriving at once start no tag workflow on
  GitHub, which is why it also runs on every push to `main`.

**Keep every tag on Gitea, and never move one.** The mirror makes GitHub's tags match Gitea's, so a tag deleted on
Gitea is deleted on GitHub and its release turns into a draft. Fix a bad release with a new one. Never create tags or
releases on GitHub itself.

**Pinning.** GitHub's actions are pinned to a full commit, with the version or branch (and date) in a comment; Gitea's
image is pinned by digest; ruff by version and every wheel's hash in `requirements-ci.txt`; the test tools by exact
version in `requirements_test.txt` (`test_release.py` checks both). To update one: look up the
new commit (`git ls-remote https://github.com/<owner>/<repo>.git`), digest (Docker Hub's registry) or hashes
(`https://pypi.org/pypi/ruff/<version>/json`), read what changed, replace every occurrence (`grep -rn` the old value),
and ship it as a maintenance release. `actions/checkout` is used only in GitHub's release workflow, which never runs
on pull requests; the others fetch with plain `git`.

**No telemetry.** Every workflow's `env:` starts with `GH_TELEMETRY: "false"` and `DO_NOT_TRACK: "1"`, and
`test_release.py` checks it. When adding or updating a tool, action or dependency, check whether it sends telemetry,
turn it off, and add it to the table in [Privacy](docs/Privacy.md#telemetry).

**Gitea's runner.** The Gitea workflows use no actions, run with bash, and fetch the code with plain `git`, so they
keep working when GitHub is down. When the runner's jobs can't reach Gitea at its public address, set an Actions
variable `GITEA_INTERNAL_URL` (`http://gitea-server:3000`, say). If your Gitea ignores workflow `permissions:`, set the
repository's default Actions token to read-only and give the release job a `RELEASE_TOKEN` secret that can only
create releases.

## Reporting bugs

[Open an issue](https://github.com/soullink9/HA-Marketplace-Ingress-Proxy/issues/new/choose) with your Home Assistant
version, the integration's version, what you did and what you expected, and the log (with debug logging on, see
[Troubleshooting](docs/Troubleshooting.md)). Report a vulnerability privately instead: [SECURITY.md](SECURITY.md).

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
