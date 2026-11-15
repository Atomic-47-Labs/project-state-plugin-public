# validate-pa — the PA capability's validator

Composed with the core validator; may fail only records in the `pa` namespace. The checks marked (script) are implemented in `scripts/pa.py validate`.

1. **Hosting.** The project is private and `capabilities.pa.owner` is its owner. A PA on a team project is a failure.
2. **Enablement.** `owner` and `timezone` present and not `REQUIRED`; `version` compared to the installed plugin, warn on drift.
3. **Profile.** (script) `pa/profile.yaml` has `person.id`, `person.email`, `person.timezone`; every project is `org/project` with a known stance; tier is A, B or C.
4. **Work orders.** (script) Filename equals `id`; `lane`, `state`, `verdict` in their enums; at least one `why` entry; a verdict carries `verdict_at`; `shipped` only after `approved` or `edited`.
5. **Patterns.** (script) `rung` and `class` in their enums; an `external` pattern is never `automatic`; an `irreversible` pattern never goes past `prepared`; any rung from `supervised` up carries `promoted.by`.
6. **Learner record.** (script) Every lesson id exists in the pack catalog; states are `new`, `shown`, `practised` or `learned`.
7. **Minimal storage.** (script) No file under `pa/` contains a field named `body`, `description` (on a signal), `raw`, or an attendee address list.
