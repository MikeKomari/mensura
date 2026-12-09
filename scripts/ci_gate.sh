#!/usr/bin/env bash
# The Mensura gate for CI (used by action.yml; runnable locally for testing).
# Baseline = the target as it is on the base commit; candidate = the working tree.
# Fails closed: anything unexpected ends with exit 2, never 0 (ADR 0002).
#
# Required env: MENSURA_SUITE, MENSURA_TARGET, MENSURA_BASE_REF, MENSURA_OUT
# Optional env: MENSURA_GATE (gate.yaml), MENSURA_RECORDS (records), MENSURA_HOME (Mensura source,
#               default: this script's repo), MENSURA_WORKSPACE (default: current directory)
set -uo pipefail

: "${MENSURA_SUITE:?}" "${MENSURA_TARGET:?}" "${MENSURA_BASE_REF:?}" "${MENSURA_OUT:?}"
GATE="${MENSURA_GATE:-gate.yaml}"
RECORDS="${MENSURA_RECORDS:-records}"
HOME_DIR="${MENSURA_HOME:-$(cd "$(dirname "$0")/.." && pwd)}"
WS="$(cd "${MENSURA_WORKSPACE:-.}" && pwd)"
OUT="$MENSURA_OUT"
STATE="$OUT/state"
BASE_DIR="$OUT/base"
SUMMARY="$OUT/summary.md"
mkdir -p "$OUT"

mensura() { uv run --quiet --project "$HOME_DIR" mensura "$@"; }

finish() {  # $1 = exit code, $2 = message when no report was written
  local code="$1"
  if [ ! -s "$SUMMARY" ]; then
    printf '### Mensura: %s\n\n⚠️ **ERROR**: %s Missing results are not evidence of a pass; see the job log.\n' \
      "$MENSURA_SUITE" "$2" > "$SUMMARY"
  fi
  echo "exit-code=$code" >> "${GITHUB_OUTPUT:-/dev/null}"
  echo "summary=$SUMMARY" >> "${GITHUB_OUTPUT:-/dev/null}"
  exit "$code"
}

cd "$WS" || finish 2 "Workspace $WS not found."
git rev-parse --verify --quiet "$MENSURA_BASE_REF^{commit}" > /dev/null \
  || git fetch --quiet --no-tags origin "$MENSURA_BASE_REF" 2>/dev/null \
  || finish 2 "Could not find the base commit $MENSURA_BASE_REF."
BASE_SHA="$(git rev-parse "$MENSURA_BASE_REF^{commit}" 2>/dev/null)" || finish 2 "Could not resolve $MENSURA_BASE_REF."

rm -rf "$BASE_DIR"
git worktree add --quiet --detach "$BASE_DIR" "$BASE_SHA" || finish 2 "Could not check out the base commit."
trap 'git -C "$WS" worktree remove --force "$BASE_DIR" 2>/dev/null' EXIT

if [ ! -f "$BASE_DIR/$MENSURA_TARGET" ]; then
  finish 2 "The target \`$MENSURA_TARGET\` does not exist on the base commit, so there is no baseline to compare with."
fi

echo "::group::Baseline: $MENSURA_TARGET at ${BASE_SHA:0:12}"
BASELINE_RUN="$(cd "$BASE_DIR" && mensura run --suite "$WS/$MENSURA_SUITE" --target "$MENSURA_TARGET" \
  --state-dir "$STATE" --gate "$WS/$GATE" --records "$WS/$RECORDS" | tail -n 1)"
rc=$?
echo "::endgroup::"
[ "$rc" -eq 0 ] && [ -n "$BASELINE_RUN" ] || finish 2 "The baseline run did not complete."

echo "::group::Candidate and comparison"
mensura compare --suite "$MENSURA_SUITE" --baseline-run "$BASELINE_RUN" --candidate "$MENSURA_TARGET" \
  --state-dir "$STATE" --gate "$GATE" --records "$RECORDS" --markdown-out "$SUMMARY"
code=$?
echo "::endgroup::"
case "$code" in
  0|1|2) finish "$code" "Mensura stopped before writing a report." ;;
  *) finish 2 "Mensura exited with unexpected code $code." ;;
esac
