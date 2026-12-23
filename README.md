# tuner

Tuner reports project health, workflow activity and QA timings.

## QA timings

Run `tuner collect`, then `tuner report qa` for today in UTC. Filter with `--day YYYY-MM-DD` and `--repo OWNER/NAME`. The report shows the original outcome and elapsed seconds. A positive difference is time above the diagnostic target.

Manage targets in the local Tuner database with `tuner query`. The `qa_targets` table stores seconds by category. Use `run` and `queue` for complete commands and `static`, `test`, `command` and `mutation` for individual units. An absent target leaves the comparison blank. Use `qa_timings` to query the underlying readings.

## Check passes

Set `STANDARDS` to a checkout of the revision pinned by the [Standards workflow](.github/workflows/standards.yml). From the Tuner root, verify the integrated change.

```sh
uv run --frozen --all-packages --project "$STANDARDS/checks" python -I -m checks verify
```

If verification reports missing evidence, use the same runner for `checks run` and verify again.
