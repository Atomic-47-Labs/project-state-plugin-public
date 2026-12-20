---
name: time-onboarding
description: "Turn on timekeeping — 'set up timesheets', 'enable time tracking'. Asks for lead, period and billable default; never guesses them."
map:
  tier: capability
  stage: ingest
  requires: [memory]
  inputs: [operator]
  reads: [manifest, milestones, people]
  writes: [manifest, time, state]
  calls: [project-state]
---

# time-onboarding — enable `time` on a project

> **When to use — full trigger description.** Enables the time capability on one project and writes its time
> profile (docs/TIMEKEEPING-SPEC.md §9). Trigger on 'set up timekeeping / timesheets / time tracking for this
> project', 'enable time', 'who is the time lead', 'change the time lead', 'add a person to the time profile',
> 'what does the client see of our time'. Not for logging or attesting time (time-log, time-attest).

Everything goes through `project-state`, the memory layer: the local server for a project on disk, the
Project State connector for a project homed on the server. Never write the files yourself.

## Method

1. **Already on?** Read `manifest.yaml → capabilities.time`. Enabled with a complete profile → offer to change
   the profile (step 5) instead. Enabled with lead, period or billable_default unset → setup is pending: ask for
   what is missing (step 2) and finish it (step 3).
2. **Ask for the three required settings, and never fill them in yourself.** Each is a fact only the
   project knows; a guess produces confidently wrong invoices.
   - `lead`: the person who approves each period (a person id from `people/`). The lead runs backfills,
     sees coverage and closes periods; never sees anyone's evidence and never attests for anyone.
   - `period`: `cadence` (weekly, fortnightly, monthly) and `first_start` (a date). For a client contract,
     the invoicing clause sets it; ask, do not infer.
   - `billable_default`: whether a milestone is billable unless marked otherwise.
   Missing any → stop and list what is missing; never fill one in.
3. **Enable** through the memory layer's `enable` verb with those values (skills/project-state/SKILL.md,
   *Enable*). Time may already be on with its setup pending (an admin enabled it from the Admin screen with no
   settings): then do not enable again; give the three with `time_setup` on a cloud project, or write them into
   step 4's profile on disk. Until all three are set, time does no work. It writes the manifest block, scaffolds `time/`, creates `state/time.json` and logs
   `capability.enabled`. On the server an org admin enables it (`admin_capability`), and it must be
   offered by the org; say so if the caller is not an admin. The capability is **draft**: say that it is
   not yet offered generally.
4. **Write `time/profile.yaml`** from `capabilities/time/templates/profile.yaml` with `entity_put`:
   - `lead` as a dated row `{person, from: today, to: null}`; `period`; `billable_default`; `gate: period`
     unless the operator asks for `none` (internal projects).
   - `people`: each person working on the project, their roles, and their attest cadence (daily or weekly).
     Rates and budget markers only if the operator gives them.
   - `milestones`: overrides such as `{M01-x: {billable: false}}` for internal or pre-contract scopes.
   - `reference_schemes`: the client's identifier schemes (`jira`, `req`, `sow` …). Ask which the client uses.
   - `client_visibility`: default `[invoice_pack]`.
   - Browser domains, VPN and the folder map stay empty: each person turns local lanes on for themselves
     (spec §3), and on a client-controlled machine only after the client agrees.
5. **Standing activities.** Offer the pack's list (`packs/time-default/manifest.yaml → defaults.standing_activities`)
   as work packages with `kind: activity` under the milestone each belongs to. Write each as a workload
   record only on the operator's yes, through `entity_put` (`workloads/W-NN.yaml`, the next free number).
6. **Daily jobs.** Tell the lead the nightly draft (04:00) and morning tick (06:00) are on, and what each does; ask
   whether to keep them on. On a no, switch them off with `time_automation` (time-tick, "Switching the daily jobs").
   On a project kept on disk, a yes also needs a host to fire them: offer `/project-scheduler host setup --phase time`.
7. **Validate:** `python3 capabilities/time/validator/scripts/check.py <project-state> --no-history` where the
   project is on disk. Report the profile written, the activities recorded, and what nobody has turned on yet.

## Never

- Guess the lead, the period or the billable default.
- Put a client's terms (rates, ceilings, contract clauses) anywhere but this project's `time/profile.yaml`.
- Turn on browser-history or VPN lanes for someone else.
