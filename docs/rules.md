# Rules (version 1.0.2)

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
`check_generated_independently: false` always wins. Unknown/missing
provenance defaults to *not* independent: a fail-to-pass check counts as
an independent oracle only when its recorded generator is demonstrably
different from the code/test generator (an arbitrary non-empty name that
cannot be compared against an unrecorded code generator proves nothing).

Provenance is ultimately self-reported; no rule inside the tool can fix
dishonestly recorded provenance. Without a harness recording it, `check`
mode is a structured checklist, not a proof. Recommended: the CI/agent
harness writes the case file itself.

## Claim scope

### SG-CLAIM-01 — Judged claim types
Only `code_correctness` and `test_evidence` claims are judged. Any other
`claim.type` is withheld with an explicit reason; test evidence cannot
warrant, say, an aesthetic judgment.

### SG-SCOPE-01 — Evidence scoped to match the claim
Broad/universal claim language ("the entire billing system is correct
for all customers, currencies and tax regimes") or a declared claim
`scope` of `broad`/`universal` requires specification and passing
test-run evidence whose `scope` field matches that breadth. Otherwise
withheld: change-scoped evidence cannot warrant a claim of that breadth.
Narrow claims are unaffected.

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
fail-to-pass check whose recorded generator is demonstrably different
from the code/test generator (explicit
`check_generated_independently: false` or unknown provenance never
counts), or an approving review whose reviewer's recorded provenance
differs from the code/test generator. An approving review with no
recorded reviewer does not count. In `scan`, external evidence such as
an independent review can be merged with `--evidence` to cure a
co-change finding.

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
criteria written from the task). In `scan`, only documentation
*unchanged in the scanned commit/range* counts as a specification
signal (presence only, quality not assessed): a README written in the
same commit as the code is not an independent spec. A spec/issue
reference in the commit message also counts.

## Evidence-strength rules

### SG-TEST-01 — Tests exist and pass
No test-run evidence → missing. Any failing run → contradiction: the
claim is refuted by its own evidence, and a passing run elsewhere does
not outvote it. No passing run recorded → missing.

### SG-FTP-01 — Fail-to-pass discrimination
*Rationale:* a check only counts as evidence for a change if it fails
before and passes after. Passing on both proves nothing; failing on the
new code contradicts the claim.
*Satisfied by:* any `fail_to_pass` with `result: "fails_old_passes_new"`;
or `result: "passes_on_both"` with `regression_evidence: true` for a
code-only change with unchanged tests (pass-to-pass regression:
behaviour preserved, clearly labelled — rejected if the change touches
test files); or `result: "not_applicable"` with
`not_applicable_reason` `greenfield`/`new_module`/
`no_prior_implementation` (synonymous free-text reasons accepted) **and**
an independent specification and independent tests; or an initial commit
with `no_parent_commit: true`, where no old code exists at all. In
`scan --run-tests`, fail-to-pass is measured by overlaying the target's
test files onto the base/parent worktree and running those tests there,
so the same check is observed on old and new code.

### SG-WEAK-01 — Assertion strength
Weak only when weak assertions dominate: a measured
`weak_assertion_ratio` above 0.5, or an unmeasured
`weak_assertions: true` / `assertion_strength: "weak"` declaration, on
every passing run. One bare `assert result` among many concrete
assertions does not make a suite weak; the ratio is reported.
*Satisfied by:* concrete expected values derived from the spec.

### SG-BOUND-01 — Boundary coverage
Empty, zero, limit, and error-path cases are where research code usually
breaks. No `boundary_coverage` evidence with `covered: true` **and a
non-empty `cases` list** → missing (`covered: true` with `cases: []` is
an assertion, not evidence). In `scan`, boundary evidence is detected
from test code via AST: boundary-named test functions and boundary
literals (0, -1, None, "", [], large values) inside test functions.
Comments, string fixtures, field names such as `boundary_coverage`, and
strings like `test@example.invalid` do not count.

### SG-MUT-01 — Mutation score (when present)
Lowest score governs. < 0.60 → missing (very low scores with stronger
wording); ≥ 0.60 → note. Low mutation score is weak evidence, not
refutation — a poor suite does not make the claim false — so mutation
alone never contradicts (changed in 1.0.2; previously < 0.30
contradicted, creating a 0.29/0.30 severity cliff). Thresholds are
initial guesses awaiting calibration on real projects.

### SG-REF-01 — Artefact references
Supported requires a `ref` (CI run URL, commit, spec/issue link) on the
specification evidence and on a passing test run, so a reviewer can
inspect the artefacts claimed. Raised only when the underlying evidence
is present and otherwise satisfying, naming exactly the missing
reference. Scan fills refs from git (`git:<commit>`, `git:<commit>:<doc>`).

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
**provisional**, a prompt to collect real evidence, not a CI gate. An
initial commit (no parent) is treated as greenfield automatically: no
fail-to-pass demand. `scan --run-tests` produces real evidence: it runs
the suite at the scanned ref and overlays the target's tests onto the
base/parent code for fail-to-pass (whole-suite base result kept as
additional info), preferring the project environment
(`.venv/bin/python -m pytest`, then current interpreter, then PATH
pytest). **It executes the repository's test code — never run it on
untrusted code, in particular fork pull requests, without isolation.**
Normal PRs often cannot reach supported from scan signals alone; treat
scan in CI as advisory (`continue-on-error`, as this repo's own CI
does) unless your workflow records provenance and supplies it via
`--evidence`. A change touching no Python code or tests has no gated
claim and is reported out of scope instead of withheld.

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
