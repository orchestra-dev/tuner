from typing import Final

from standards_runtime.collections import FrozenList

TABLES: Final = FrozenList((
    "create table if not exists runs (repo text, run_id bigint primary key, workflow text, event text, head_branch text, head_sha text, pr int, created_at timestamptz, started_at timestamptz, completed_at timestamptz, conclusion text)",
    "create table if not exists jobs (repo text, job_id bigint primary key, run_id bigint, name text, created_at timestamptz, started_at timestamptz, completed_at timestamptz, conclusion text)",
    "create table if not exists units (repo text, run_id bigint, job_id bigint, commit text, language text, kind text, unit text, scope text, tier text, key text, status text, seconds double, findings int)",
    "create table if not exists pulls (repo text, number int, title text, base text, head text, created_at timestamptz, merged_at timestamptz, closed_at timestamptz, additions int, deletions int, primary key (repo, number))",
    "create table if not exists queue_events (repo text, pr int, event text, occurred_at timestamptz, reason text)",
    "create table if not exists issue_events (repo text, issue int, field text, value text, occurred_at timestamptz)",
    "create table if not exists agent_sessions (session_id text primary key, parent_session text, project text, description text, started_at timestamptz, ended_at timestamptz, tool_calls int, input_tokens bigint, output_tokens bigint, cache_read_tokens bigint)",
    "create table if not exists cursors (source text primary key, position text)",
))

UTC: Final = "set TimeZone = 'UTC'"

CURSOR_READ: Final = "select position from cursors where source = ?"

CURSOR_WRITE: Final = "insert or replace into cursors values (?, ?)"
