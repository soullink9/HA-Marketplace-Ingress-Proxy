#!/usr/bin/env bash
# Installs what the checks need, the same way on Gitea, on GitHub and on your own machine:
#   - ruff, at the version and wheel hashes pinned in requirements-ci.txt (pip refuses anything else);
#   - Node, for the panel's tests, only when there isn't one already. GitHub's runners have one; Gitea's job runs
#     in Debian's Python image, which hasn't, so it comes from Debian's own packages (no third-party source).
# Used by every workflow:  scripts/install_tools.sh
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -m pip install --quiet --require-hashes --only-binary=:all: -r requirements-ci.txt

if ! command -v node >/dev/null; then
  apt-get update -qq
  apt-get install -qq -y --no-install-recommends nodejs >/dev/null
fi
echo "ruff $(ruff --version | cut -d' ' -f2), node $(node --version), $(python3 --version)"
