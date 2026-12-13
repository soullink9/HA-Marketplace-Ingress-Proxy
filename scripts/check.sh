#!/usr/bin/env bash
# Every check a change has to pass, the same on Gitea, on GitHub and on your own machine (CONTRIBUTING.md).
#   scripts/check.sh          everything
#   scripts/check.sh lint     ruff only (lint and format)
#   scripts/check.sh tests    strict typing, the tests (on a real Home Assistant, with coverage), the release
#                             scripts' tests, the panel's tests, and building and checking the release zip
# Home Assistant's hassfest and the Marketplace's checks aren't here: they only run on GitHub (.github/workflows/).
set -euo pipefail
cd "$(dirname "$0")/.."
part="${1:-all}"

if [[ "$part" == "all" || "$part" == "lint" ]]; then
  ruff check
  ruff format --check
fi

if [[ "$part" == "all" || "$part" == "tests" ]]; then
  python3 -m mypy
  # Coverage as Home Assistant's quality scale asks: over 95% overall (pyproject.toml), every line of the form.
  python3 -m coverage run -m pytest
  python3 -m coverage report
  python3 -m coverage report --fail-under=100 --include="custom_components/ingress_proxy/config_flow.py"
  python3 tests/test_release.py
  node --test tests/frontend/*.test.mjs
  python3 scripts/build_package.py
fi

if [[ "$part" != "all" && "$part" != "lint" && "$part" != "tests" ]]; then
  echo "Unknown part '$part': use all, lint or tests" >&2
  exit 2
fi
