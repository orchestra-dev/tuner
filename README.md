# tuner

Measures of a project's code: size, complexity, health and trends. Readings, not gates; the gates live in `standards`.

## Standards execution history

`tuner collect` retains raw Standards `run`, `check` and `verify` spans for
30 days. It keeps their UTC daily counts and total, fastest and slowest
durations for 365 days, grouped by repository, part, language, check, mode,
environment and outcome. The `standards_check_daily` view combines archived
days with the raw spans still available for trace analysis.

```sh
tuner query "select day, check_name, sum(spans) from standards_check_daily group by all"
```

Tuner removes published `standards/checks-*.ready.jsonl` batches after committing
them and remembers their names for 365 days. Append-only inputs keep their byte
cursors. Metrics and other services keep their existing retention.
