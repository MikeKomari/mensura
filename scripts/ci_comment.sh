#!/usr/bin/env bash
# Create or update one Mensura comment per suite and target on a pull request.
# Env: GH_TOKEN, PR, REPO, SUMMARY, MARKER. A failure here never changes the verdict.
set -uo pipefail
[ -s "$SUMMARY" ] || { echo "no summary to post"; exit 0; }
body="$(printf '%s\n%s' "$MARKER" "$(cat "$SUMMARY")")"
existing="$(gh api "repos/$REPO/issues/$PR/comments?per_page=100" \
  --jq "[.[] | select(.body | startswith(\"$MARKER\"))][0].id" 2>/dev/null || true)"
if [ -n "$existing" ] && [ "$existing" != "null" ]; then
  gh api -X PATCH "repos/$REPO/issues/comments/$existing" -f body="$body" > /dev/null \
    || echo "::warning::could not update the Mensura comment"
else
  gh api -X POST "repos/$REPO/issues/$PR/comments" -f body="$body" > /dev/null \
    || echo "::warning::could not post the Mensura comment (fork pull requests get a read-only token)"
fi
