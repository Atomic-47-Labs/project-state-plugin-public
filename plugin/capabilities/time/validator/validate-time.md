# validate-time — the time capability's validator

Run `python3 capabilities/time/validator/scripts/check.py <project-state> [--json] [--strict] [--no-history]`.
Composed with the core validator; it fails only records in the `time` namespace. The checks are listed in the
script's docstring and in docs/TIMEKEEPING-SPEC.md §9.1. The rules that never bend:

- A worklog line, once committed, is never changed or removed. Corrections supersede.
- `attested_by` is the person whose time it is. Nobody attests for anyone else; an agent never attests.
- Agent time is recorded on the event and costed; it is never a person's entry.
- An event has an evidence pointer unless it is manual.
- Allocation resolves: milestone (or `unassigned`), work package, and only the profile's reference schemes.
