#!/usr/bin/env bash
# Publishes one release on GitHub with the gh tool: the files build_package.py put in dist/, with the title and
# notes release_notes.py wrote. Gitea's own release is published by publish_gitea_release.py instead, since Gitea's
# runners have no gh.
# Used by .github/workflows/release.yml:  scripts/publish_github_release.sh <tag> <title> <notes file> <latest true|false>
# GH_TOKEN must be set (the job's token, allowed to write contents).
set -euo pipefail
tag="$1" title="$2" notes="$3" latest="$4"

# A draft on this tag is what GitHub leaves when a tag goes missing from Gitea for a while: replace it.
if [[ "$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null)" == "true" ]]; then
  gh release delete "$tag" --yes
fi
# --latest only for the newest version, so publishing an older version after a newer one doesn't make it the one
# .../releases/latest/download/ hands out. --verify-tag: publish on the tag Gitea sent, and never create one (the
# mirror deletes tags Gitea doesn't have).
gh release create "$tag" dist/* --verify-tag --title "$title" --notes-file "$notes" --latest="$latest"
