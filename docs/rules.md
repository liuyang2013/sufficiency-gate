# Rules (version 1.0.1)

Each rule produces a finding with severity `contradiction` (verdict
becomes **contradicted**), `missing` (verdict becomes **withheld**, with a
question naming the missing evidence), or `note`. Contradiction beats
missing beats supported.

Cases are schema-validated before any rule runs (see
[schema.md](schema.md)): unknown fields, wrong types, and out-of-range
values are errors, not weak evidence.

**Aggregation.** Multiple evidence items of one type all count:
contradictions are worst-case (any failing test run contradicts, however
many pass), requirements are best-case (one good specification satisfies
SG-SPEC-01 even alongside a derived one), and strength metrics are
worst-case (the lowest mutation score governs).

**Provenance beats declarations.** Independence is judged from recorded
provenance fields. A self-declared independence flag that contradicts
them is ignored: `derived_from_spec: true` does not cure tests recorded
as same-session with the code, and a check or review recorded as coming
from the code's generator/session is not an independent oracle.

## Claim scope

### SG-CLAIM-01 — Judged claim types
Only `code_correctness` and `test_evidence` claims are judged. Any other
`claim.type` is withheld with an explicit reason; test evidence cannot
warrant, say, an aesthetic judgment.

## Independence rules (the headline)

### SG-IND-01 — Oracle independence
*Rationale:* a test only checks behaviour if its expected values come
from somewhere other than the implementation. When code and tests share
a generator or session, faults in the code are systematically replicated
in the tests, and a green run masks defects.
*Triggered when:* test evidence is recorded as same generator/session as
the code, or code and tests merely changed together with provenance
unknown (reported as *possible* contamination — a signal, not proof;
human TDD and squash merges look the same), **and** no independent
evidence is present.
*Satisfied by:* passing tests from a different recorded generator,
tests recorded as predating the code change, a discriminating
fail-to-pass check whose recorded provenance differs from the code/test
generator, or an approving review whose reviewer's recorded provenance
differs from the code/test generator. An approving review with no
recorded reviewer does not count.

### SG-PROV-01 — Provenance known
*Rationale:* independence cannot be assessed if nobody recorded where the
tests came from. Unknown provenance is treated as missing evidence, not
as innocence. (Not raised when a co-change finding already covers it, or
when independence is otherwise established.)
*Satisfied by:* `generated_by` on test evidence (a person, a model, a
session id — anything that lets a reviewer judge independence).

### SG-SPEC-01 — Independent specification
*Rationale:* "correct" is meaningless without intended behaviour stated
independently of the code. A spec reverse-engineered from the
implementation cannot act as an oracle.
*Satisfied by:* any `specification` evidence item with `present: true`
and `derived_from_code` not set (issue, requirements note, acceptance
criteria written from the task). In `scan`, repository documentation
(README/docs) counts as a specification *signal* — presence only,
quality not assessed.

## Evidence-strength rules

### SG-TEST-01 — Tests exist and pass
No test-run evidence → missing. Any failing run → contradiction: the
claim is refuted by its own evidence, and a passing run elsewhere does
not outvote it. No passing run recorded → missing.

### SG-FTP-01 — Fail-to-pass discrimination
*Rationale:* a check only counts as evidence for a change if it fails
before and passes after. Passing on both proves nothing; failing on the
new code contradicts the claim.
*Satisfied by:* any `fail_to_pass` with `result: "fails_old_passes_new"`,
or `result: "not_applicable"` with a recorded greenfield reason **and**
an independent specification and independent tests (greenfield work has
no old code to fail against, but still needs an independent oracle).

### SG-WEAK-01 — Assertion strength
Weak only when weak assertions dominate: a measured
`weak_assertion_ratio` above 0.5, or an unmeasured
`weak_assertions: true` / `assertion_strength: "weak"` declaration, on
every passing run. One bare `assert result` among many concrete
assertions does not make a suite weak; the ratio is reported.
*Satisfied by:* concrete expected values derived from the spec.

### SG-BOUND-01 — Boundary coverage
Empty, zero, limit, and error-path cases are where research code usually
breaks. No `boundary_coverage` evidence with `covered: true` → missing.
In `scan`, boundary signals are test names/cases mentioning boundary,
edge, empty, zero, negative, max, min, invalid, overflow, or limit.

### SG-MUT-01 — Mutation score (when present)
Lowest score governs. < 0.30 → contradiction (most injected faults
survive; the suite cannot support a correctness claim). 0.30–0.60 →
missing. ≥ 0.60 → note. Thresholds are initial guesses awaiting
calibration on real projects.

## Contradiction rules

### SG-CONTRA-01 — Explicit contradicting evidence
Any evidence item with `result: "contradicts_claim"` (e.g. a replication
that diverged) contradicts the claim.

### SG-REV-01 — Independent review
An approving review with checked-independent provenance can satisfy
SG-IND-01. A rejecting review contradicts the claim and cannot be
outvoted by other evidence.

## Scan verdicts

`scan` without `--run-tests` executes nothing: its verdict is
**provisional**, a prompt to collect real evidence, not a CI gate.
`scan --run-tests` is the CI mode: it runs the suite (pytest if
available, else unittest) in a temporary worktree at the scanned ref
and at the base/parent ref, producing real pass/fail and suite-level
fail-to-pass evidence. Only run it on repositories whose test code you
trust. A change touching no Python code or tests has no gated claim and
is reported out of scope instead of withheld.

## Receipts

Receipt = `sha256:` + SHA-256 of canonical JSON
`{claim, evidence, verdict, findings, rules_version}` — it binds the
judgment actually made, so a receipt for a withheld verdict cannot be
presented as proof of a supported one. Verify with
`sufficiency-gate check case.json --verify-receipt <receipt>
[--claimed-verdict supported|contradicted|withheld]`.
A receipt proves the judgment can be replayed against exactly this
evidence under exactly these rules. It does not prove the claim is true,
and it does not prove the evidence itself is honest.
