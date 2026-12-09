# Runbook

What to do when Mensura breaks. Commands assume you are in the repository root with `uv` installed. Placeholders are in `<angle brackets>`.

**Status:** the `mensura` subcommands and flags below are the planned interface from the [TSD](TSD.md). Today only `mensura version` works; every other command exits 2.

## Deploy
Mensura is not a running service. A release is a git tag on this repository.
1. CI is green on `main`.
2. Tag: `git tag v<x.y.z> && git push origin v<x.y.z>`.
3. Consumer repos update their pinned ref in the workflow (`uses: <owner>/mensura@v<x.y.z>`).

v1 is distributed through git tags only; there is no PyPI package.

## Roll back
1. In the consumer repo, change the pin back: `uses: <owner>/mensura@v<previous>`.
2. Re-run the failed check.
3. Confirm: the action log prints `mensura version` = the previous version, and the verdict matches a local run of the same version.

## Provider errors or rate limits
- **Symptom:** verdict ERROR; report lists errored cases with HTTP 429 or 5xx, or timeouts.
- **Check:** `grep -c '"error"' .mensura/runs/<run_id>/results.jsonl`, and look at the error text in the HTML report.
- **Fix:** wait and re-run; finished calls come from the cache. For 429, lower `concurrency` in the target file (PR).
- **Roll back if the fix fails:** none needed; nothing was released.
- **Escalate to:** the provider status page; if persistent, discuss a higher quota.

## Target errors
- **Symptom:** ERROR with connection errors or non-zero exits from the system under test.
- **Check:** run the target by hand with one case's input (for a shell target: `echo '<request json>' | <argv>`; for HTTP: `curl -X <method> <url> -d '<body>'`).
- **Fix:** fix the target or its mapping in `targets/<name>.yaml` (PR).
- **Roll back if the fix fails:** revert the target config change.
- **Escalate to:** the owner of the system under test.

## Budget cap reached
- **Symptom:** ERROR, "budget cap reached"; run status `aborted`.
- **Check:** the run's cost section in the report; `.mensura/runs/<run_id>/manifest.json` totals.
- **Fix:** if the spend is expected (bigger suite, more repeats), raise `budget_usd_per_run` in `gate.yaml` (PR). If not, look for retry storms or a prompt that explodes output length.
- **Roll back if the fix fails:** revert the budget change.
- **Escalate to:** whoever owns the API budget.

## Missing or invalid secret
- **Symptom:** ERROR, "NOUS_API_KEY not set" or provider 401/403.
- **Check:** locally, `test -n "$NOUS_API_KEY" && echo set`; in CI, the repository secret exists and the workflow passes it as `env`.
- **Fix:** set the secret; rotate it if it may have leaked.
- **Roll back if the fix fails:** not applicable.
- **Escalate to:** the API key owner.

## Suite hash mismatch
- **Symptom:** ERROR, "suite changed between baseline and candidate".
- **Check:** compare `suite_hash` in both run manifests.
- **Fix:** re-run the baseline on the current suite: `uv run mensura run --suite <suite> --target <baseline-target>`.
- **Roll back if the fix fails:** not applicable.
- **Escalate to:** the author of the suite change.

## Judge not calibrated
- **Symptom:** report's first line says the judge is not used for blocking.
- **Check:** `ls records/calibration/<suite>/`; the latest record's judge model, rubric hash and suite hash must match the current ones.
- **Fix:** label at least 50 outputs in the UI (`uv run mensura serve`, Labelling page) or in a blind CSV sheet (`uv run python scripts/export_label_sheet.py --suite <suite> --rubric <rubric> --run <run_id>:30 --run <run_id>:30 --out labels/<suite>/sheet.csv`), then `uv run mensura calibrate --suite <suite> [--labels <sheet>.csv]`, and commit the new record. Label a mix of good and bad outputs; with only one kind, kappa is undefined and calibration fails. If agreement stays below threshold, improve the rubric and re-label.
- **Roll back if the fix fails:** keep the judge out of the gate; it is already excluded.
- **Escalate to:** the suite owner.

## Gate blocks on noise
- **Symptom:** an unchanged or trivially changed candidate is blocked; report warns tolerance is tighter than the noise floor.
- **Check:** `uv run mensura noise --suite <suite> --target <target>` and compare the A/A interval with `tolerance` in `gate.yaml`.
- **Fix:** raise `tolerance` above the A/A interval (PR, with the noise record), or add cases or repeats to shrink the noise.
- **Roll back if the fix fails:** revert the tolerance change.
- **Escalate to:** the suite owner; changing tolerance is a product decision.

## Cache problems
- **Symptom:** SQLite error opening the cache, or results that look like an older target.
- **Check:** `ls -la .mensura/cache.sqlite`; compare the target `version` and `fingerprint_files` with what changed.
- **Fix:** re-run with `--no-cache`, or delete `.mensura/cache.sqlite` (it only costs calls to rebuild). Bump the target `version` when behaviour changes outside the fingerprinted files.
- **Roll back if the fix fails:** not applicable.
- **Escalate to:** Mensura maintainers if corruption repeats.

## Disk full
- **Symptom:** write errors; ERROR.
- **Check:** `du -sh .mensura/*`.
- **Fix:** delete old run folders under `.mensura/runs/` and old reports, then rebuild the index.
- **Roll back if the fix fails:** not applicable.
- **Escalate to:** whoever owns the machine or runner.

## Rebuild the index
- **Symptom:** runs missing from the UI, or SQLite error in `mensura serve`.
- **Check:** `ls .mensura/runs/` against the Runs page.
- **Fix:** delete `.mensura/index.sqlite`; Mensura rebuilds it from run files and `records/` on the next start of `mensura serve`. OPEN QUESTION: add an explicit `mensura index --rebuild` command if rebuild on start proves slow.
- **Roll back if the fix fails:** not applicable; the gate does not use the index.
- **Escalate to:** Mensura maintainers.

## PR comment missing
- **Symptom:** the check passed or failed but no comment appeared.
- **Check:** the action log for the comment step; the workflow has `pull-requests: write` permission.
- **Fix:** add the permission; re-run. The verdict is unaffected.
- **Roll back if the fix fails:** read `report.md` from the workflow artifacts.
- **Escalate to:** repository admin (permissions).

## Anonymizer asks for review (exit 1)
- **Symptom:** `mensura anonymize` prints "item(s) need a person to check" and exits 1.
- **Check:** open the review report it names under `.mensura/anonymize/`; the "Check these by hand" list shows each long digit run, large number or stray `@` left in the output.
- **Fix:** if an item is personal data, replace it by hand in the output (or add a detector and a synthetic test case); if not (order numbers, reference codes), the output is fine to use. Also skim the output for names with no title, which are never detected.
- **Roll back if the fix fails:** do not commit the output; delete it.
- **Escalate to:** the data owner of the source file.

## Web UI shows "not built" or will not start
- **Symptom:** `mensura serve` prints "web UI not built", or refuses to start on a non-local address.
- **Check:** `ls src/mensura/serve/static/index.html`; for a non-local `--host`, `echo ${MENSURA_SERVE_PASSWORD:+set}`.
- **Fix:** `cd ui && npm ci && npm run export`; to share on a network, set `MENSURA_SERVE_PASSWORD` first. The gate never needs the UI (ADR 0007).
- **Roll back if the fix fails:** use the HTML reports in `.mensura/comparisons/<id>/report.html`.
- **Escalate to:** the Mensura maintainer.
