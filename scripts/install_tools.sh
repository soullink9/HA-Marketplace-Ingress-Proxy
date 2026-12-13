#!/usr/bin/env bash
# Installs what the checks need, the same way on Gitea, on GitHub and on your own machine:
#   - ruff, at the version and wheel hashes pinned in requirements-ci.txt (pip refuses anything else);
#   - what the tests and the type check need, pinned in requirements_test.txt: Home Assistant itself (the tests run
#     on a real one), its frontend, pytest, pytest-asyncio, coverage and mypy. Left out for `lint`, which needs ruff
#     only;
#   - Node, for the panel's tests, only when there isn't one already. GitHub's runners have one; Gitea's job runs
#     in Debian's Python image, which hasn't, so it comes from Debian's own packages (no third-party source).
# Used by every workflow:  scripts/install_tools.sh [lint]
set -euo pipefail
cd "$(dirname "$0")/.."
part="${1:-all}"

python3 -m pip install --quiet --require-hashes --only-binary=:all: -r requirements-ci.txt

if [[ "$part" != "lint" ]]; then
  python3 -m pip install --quiet -r requirements_test.txt
  if ! command -v node >/dev/null; then
    apt-get update -qq
    apt-get install -qq -y --no-install-recommends nodejs >/dev/null
  fi
  echo "node $(node --version), mypy $(python3 -m mypy --version | cut -d' ' -f2), pytest $(python3 -m pytest --version | cut -d' ' -f2)"
fi
echo "ruff $(ruff --version | cut -d' ' -f2), $(python3 --version)"
