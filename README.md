# tuner

Measures of a project's code: size, complexity, health and trends. Readings, not gates; the gates live in `standards`.

## Decisions

Both measures count the decisions each function writes and print one JSON line per function, or one per file that doesn't parse. They exit 0 whatever they read.

Python, for every Python file under each root outside hidden folders:

```bash
uv run --frozen python -m tuner ROOT...
```

Rust, following each crate root's `mod` tree:

```bash
cargo run -q --release --manifest-path rust/decisions/Cargo.toml -- path/to/src/lib.rs
```
