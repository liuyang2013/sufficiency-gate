# Rules (version 1.0.0)

Each rule produces a finding with severity `contradiction` (verdict
becomes **contradicted**), `missing` (verdict becomes **withheld**, with a
question naming the missing evidence), or `note`. Contradiction beats
missing beats supported. Rules are versioned; the receipt hashes the
rules version together with claim and evidence.

## Independence rules (the headline)

### SG-IND-01 — Oracle independence
*Rationale:* a test only checks behaviour if its expected values come
from somewhere other than the implementation. When code and tests share
a generator or session, faults in the code are systematically replicated
in the tests, and a green run masks defects.
*Triggered when:* test evidence has `same_session_as_code: true`, or its
`generated_by` equals the claim's `code_generated_by`, **and** no
independent oracle is present.
*Satisfied by:* a fail-to-pass check with
`check_generated_independently: true`, an approving independent review,
or tests `derived_from_spec: true` against a spec not derived from code.

### SG-PROV-01 — Provenance known
*Rationale:* independence cannot be assessed if nobody recorded where the
tests came from. Unknown provenance is treated as missing evidence, not
as innocence.
*Satisfied by:* `generated_by` on test evidence (a person, a model, a
session id — anything that lets a reviewer judge independence).

### SG-SPEC-01 — Independent specification
*Rationale:* "correct" is meaningless without intended behaviour stated
independently of the code. A spec reverse-engineered from the
implementation cannot act as an oracle.
*Satisfied by:* a `specification` evidence item with `present: true` and
`derived_from_code` not set (issue, requirements note, acceptance
criteria written from the task).

## Evidence-strength rules

### SG-TEST-01 — Tests exist and pass
No test-run evidence → missing. Failing tests → contradiction: the claim
is refuted by its own evidence. Unknown result → missing.

### SG-FTP-01 — Fail-to-pass discrimination
*Rationale:* a check only counts as evidence for a change if it fails
before and passes after. Passing on both proves nothing; failing on the
new code contradicts the claim.
*Satisfied by:* `fail_to_pass` with `result: "fails_old_passes_new"`.

### SG-WEAK-01 — Assertion strength
`assert True`, bare truthiness, or `assertIsNotNone`-only suites run
without checking behaviour. Flagged via `weak_assertions: true` or
`assertion_strength: "weak"` → missing.
*Satisfied by:* concrete expected values derived from the spec.

### SG-BOUND-01 — Boundary coverage
Empty, zero, limit, and error-path cases are where research code usually
breaks. No `boundary_coverage` evidence, or `covered: false` → missing.

### SG-MUT-01 — Mutation score (when present)
Score < 0.30 → contradiction (most injected faults survive; the suite
cannot support a correctness claim). 0.30–0.60 → missing. ≥ 0.60 → note.
Thresholds are initial guesses awaiting calibration on real projects.

## Contradiction rules

### SG-CONTRA-01 — Explicit contradicting evidence
Any evidence item with `result: "contradicts_claim"` (e.g. a replication
that diverged) contradicts the claim.

### SG-REV-01 — Independent review
An approving independent review can satisfy SG-IND-01. A rejecting
review contradicts the claim and cannot be outvoted by other evidence.

## Receipts

Receipt = `sha256:` + SHA-256 of canonical JSON
`{claim, evidence, rules_version}`. Verify with
`sufficiency-gate check case.json --verify-receipt <receipt>`.
A receipt proves the judgment can be replayed against exactly this
evidence under exactly these rules. It does not prove the claim is true,
and it does not prove the evidence itself is honest.
