---
kind: research-promotion
target: intel
proposes: entity
proposed_by: research-mandate
candidate: RES-L-NNN
mandate: RES-M-NNN
name: "<the candidate's name>"
entity_type: competitor            # the intel entity type it would become
priority: P2                       # from the score band: ≥80% of the top score P1, ≥50% P2, else P3 — never P0
matches: ~                         # an INT-E id when intel already holds a player of this name
findings: []                       # the established findings that cross with it, as its first claims
proposed_at: YYYY-MM-DD
---

<!-- Dropped into documents/inbox/research-promotion-<RES-L id>.md by research-mandate promote, for a candidate a
     person shortlisted. intel-ingest drains it: it creates the entity (or updates the one it matches), writes one
     intel claim per finding listed under "Findings that cross", and leaves the pages under "Pages read" for
     intel-monitor watch to propose as sources. research-mandate then records a became: edge on the candidate and
     on each finding. Inbox-only and human-gated: nothing here writes intel's schema. -->

# Research promotion — <name> as an intel entity

**Who:** <name> (also known as: <aliases>)

**Proposed as:** type <type> · priority <priority> · status watch — <match>.

**Profile recorded in research:**
<profile>

**Scores under the mandate's criteria** (total <total>):

| Criterion | Score | Justification | Findings |
|---|---|---|---|
<scores>

**Findings that cross** (established, current; each becomes one intel claim about this entity):
<findings>

**Findings that stay in research** (cited by the scores, not established or no longer current):
<held>

**Pages read** (candidates for intel's watch list; `intel-monitor watch` proposes them once the claims cite them):
<urls>

**Provenance:** research candidate <RES-L id> in mandate <RES-M id>.
