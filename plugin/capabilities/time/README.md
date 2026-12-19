# time — the timekeeping capability

Spec: [`docs/TIMEKEEPING-SPEC.md`](../../docs/TIMEKEEPING-SPEC.md). Maturity: **draft** — offered to no project
until a first project closes one live period on it.

| Part | Where |
|---|---|
| Kinds | `schema/entities.yaml`: `time.event`, `time.entry` (the worklog), `time.draft`, `time.period`, `time.profile` |
| Events | `schema/events.yaml` |
| Engine | `scripts/timecore.py`: intervals, the lines an attestation writes, netting, totals, a person's day |
| Validator | `validator/scripts/check.py` |
| Skills | `time-onboarding`, `time-log`, `time-attest` (more arrive with W-313 to W-319) |
| Pack | `packs/time-default` |
| Tests | `python3 scripts/test-time.py` |

The engine never writes. Skills write through the memory layer: events with `entity_put`, worklog lines with
`log_append` and the path `time/worklog/YYYY-MM.ndjson`. Client terms live in each project's `time/profile.yaml`,
never here.
