#!/usr/bin/env bash
# Reproduce the README demo numbers end to end. Needs NOUS_API_KEY. Costs about $0.60 from an empty cache
# (target about $0.04 and judge about $0.09 per fresh 150-call run).
#   1. baseline run   2. three A/A noise measurements   3. A/A comparison   4. regression-demo
set -uo pipefail
SUITE=suites/banking77-intents
BASE=targets/banking77-baseline.yaml
BAD=targets/banking77-regression-demo.yaml

echo "\$ mensura run --suite $SUITE --target $BASE"
uv run mensura run --suite "$SUITE" --target "$BASE"; echo "exit $?"
for i in 1 2 3; do
  echo; echo "\$ mensura noise --suite $SUITE --target $BASE   # measurement $i"
  uv run mensura noise --suite "$SUITE" --target "$BASE"; echo "exit $?"
done
echo; echo "\$ mensura compare --suite $SUITE --baseline $BASE --candidate $BASE"
uv run mensura compare --suite "$SUITE" --baseline "$BASE" --candidate "$BASE"; echo "exit $?"
echo; echo "\$ mensura compare --suite $SUITE --baseline $BASE --candidate $BAD"
uv run mensura compare --suite "$SUITE" --baseline "$BASE" --candidate "$BAD" --markdown-out .mensura/regression-demo.md; echo "exit $?"
