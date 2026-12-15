# tuner

Measures of a project's code: size, complexity, health and trends. Readings, not gates; the gates live in `standards`.

## Check passes

Run checks from this checkout using the Standards revision pinned by CI.
Set `STANDARDS` to a separate checkout at the revision listed in the
[Standards workflow](.github/workflows/standards.yml), then use the same
runner to record and verify passes.

```sh
uv run --frozen --all-packages --project "$STANDARDS/checks" python -I -m checks run
uv run --frozen --all-packages --project "$STANDARDS/checks" python -I -m checks verify
```
