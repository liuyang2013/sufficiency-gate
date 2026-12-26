# Changelog

## 1.0.4 — 2026-12-26

Follow-up on issue #3 (1.0.3 retest). Rules version stays 1.0.2.

- A broken venv interpreter is infrastructure failure, not refutation:
  a non-executable `.venv/bin/python` now falls back to the next
  interpreter candidate instead of reporting could-not-start, and an
  executable-but-broken shim (exits 127 with no output) is detected by
  actually starting each candidate, so it can no longer produce a
  CONTRADICTED verdict. Runner exits 126/127, pytest usage/internal
  errors (2/3/4), and nonzero exits with no test output now report
  `unknown` (withheld), never `failing`.

## 1.0.3 — 2026-12-25

Fixes GitHub issue #3. Rules version stays 1.0.2 (no rule semantics
changed), so 1.0.2 receipts still verify.

- `scan --run-tests` no longer crashes with a relative `--repo` path
  (including the default `.`) when the scanned repo has a `.venv`:
  the repo path and venv interpreter candidates are absolutized
  before test execution in the temporary worktree (previously the
  relative `.venv/bin/python` did not exist there, ENOENT). A runner
  that fails to start now reports `unknown` instead of crashing.

## 1.0.2 — 2026-12-25

Fixes from two public GitHub trial issues against 1.0.1 (#1, #2).
Rules version is now 1.0.2; receipts from earlier versions do not
verify under 1.0.2.

Issue #2 (crash + independence hole):

- Weak-assertion double-count fixed: assertions are counted once each
  via AST (`assert True` matched two textual patterns, ratio 2.0,
  crashing scan on its own schema). Ratio is always 0–1; a half-weak
  suite reports 0.50.
- Fail-to-pass independence hole closed: explicit
  `check_generated_independently: false` always wins; unknown/missing
  provenance defaults to *not* independent; a check counts as an
  independent oracle only when its recorded generator is demonstrably
  different from the code/test generator.
- Scan fail-to-pass now overlays the target's test files onto the
  base/parent worktree and runs those tests there (same check, old vs
  new code); whole-suite base result kept as additional info.
- Greenfield `not_applicable` accepts `not_applicable_reason` enum
  (`greenfield` | `new_module` | `no_prior_implementation`) and
  synonymous free-text reasons, not only the literal word "greenfield".
- Boundary evidence is detected from test code via AST
  (boundary-named tests, literals 0/-1/None/""/[]/large values);
  comments, string fixtures, `boundary_coverage` field names, and
  `test@example.invalid`-style strings no longer satisfy it, and real
  boundary-value tests without keywords now do.
- `boundary_coverage` with `covered: true` and empty `cases` no longer
  satisfies SG-BOUND-01.

Issue #1:

- README quickstart uses a virtualenv (system pip hits PEP 668).
- Specification signal in scan comes only from documentation unchanged
  in the scanned commit/range; same-commit README/docs no longer count
  as an independent spec.
- `scan --evidence FILE` merges external evidence (e.g. independent
  review with provenance) into the scan case, so co-changed PRs can
  cure the independence finding. Code-only refactors with unchanged
  tests passing on both sides record pass-to-pass regression evidence
  satisfying SG-FTP-01 for that change shape. README states scan's
  advisory stance as a CI gate plainly; this repo's CI gained an
  advisory (`continue-on-error`) self-scan job.
- Claim scope is judged (SG-SCOPE-01): broad/universal claim language
  or declared broad `scope` requires specification and test evidence
  scoped to match, otherwise withheld. Narrow claims unaffected.
- Mutation severity cliff removed: low mutation score withholds (weak
  evidence), never contradicts. **Eval expectation change:** the three
  `mutation-low-*` synthetic cases move from `contradicted` to
  `withheld` (confusion now contradicted 5 / supported 8 / withheld
  23) — justified because a poor suite does not refute a claim.
- Evidence artefact references: optional `ref` on every evidence item;
  supported requires refs on specification and a passing test run
  (SG-REF-01). Examples and eval fixtures updated with refs (and
  boundary `cases`, recorded fail-to-pass generators) so their verdicts
  stand under the stricter rules.
- Plain scan of an initial commit no longer demands fail-to-pass that
  cannot exist (no parent → greenfield automatically).
- `--run-tests` prefers the project environment
  (`.venv/bin/python -m pytest`, then current interpreter, then PATH
  pytest) and warns loudly in README, CLI help, and scan output that it
  executes repo test code — never on untrusted fork PRs without
  isolation.
- Provenance self-reporting documented honestly: without a harness
  recording provenance, `check` is a checklist, not a proof; harness-
  recorded provenance recommended. No fake fix claimed.

## 1.0.1 — 2026-12-25

Fixes from an external trial of 1.0.0 (core idea endorsed; scan and
independence handling criticised). Rules version is now 1.0.1; receipts
from 1.0.0 do not verify under 1.0.1.

- `scan --run-tests` actually executes the suite (pytest if available,
  else unittest) in a temporary worktree at the target and base/parent
  refs, producing real pass/fail (fail → contradicted) and suite-level
  fail-to-pass evidence; a clean repo can now reach supported. Without
  it, scan verdicts are labelled provisional and are not a CI gate.
- `scan --commit REF` scans an arbitrary commit; non-Python changes are
  reported out of scope; a change with no Python code/test changes
  returns out-of-scope instead of an invented withheld claim.
- Commit author is no longer treated as generator provenance: co-change
  is a possible-contamination signal, test-only changes raise no
  independence finding, and repository documentation counts as a
  specification signal.
- Evidence aggregation: all items count — any failing run contradicts,
  best specification satisfies, lowest mutation score governs.
- Independence bypasses closed: `derived_from_spec` does not cure a
  same-source record; same-generator fail-to-pass checks and reviews
  are not independent oracles; approving reviews need checked reviewer
  provenance.
- Strict case-schema validation (docs/schema.md): unknown fields,
  string booleans/numbers, out-of-range scores, and bad enums are
  errors with field-level messages.
- CLI usage errors exit 1 (was 2, colliding with withheld).
- Receipts bind verdict + findings; `--claimed-verdict` verification.
- `claim.type` is judged: unsupported types are withheld explicitly.
  Greenfield `fail_to_pass: not_applicable` accepted only with an
  independent specification and independent tests.
- Weak assertions are proportion-based (majority-weak by measured
  ratio, reported in findings); boundary-test signals are detected
  from test files.
- README: real clone URL, install caveat, provisional vs CI scan modes.

## 1.0.0 — 2026-12-25

Initial release.

- Deterministic evidence-sufficiency engine: supported / contradicted /
  withheld verdicts, withheld listing missing evidence as questions.
- Independence rules (SG-IND-01, SG-PROV-01, SG-SPEC-01) treating
  same-source code+tests as a contaminated oracle.
- Hash-locked receipts (SHA-256 over canonical claim+evidence+rules
  version) with tamper verification.
- CLI: `check` a case JSON, `scan` a git repo with zero configuration;
  `--json` output; exit codes 0/2/3 for CI gating.
- Four runnable examples, 36-case synthetic evaluation set, unit tests.
- Python 3.10+, standard library only. Apache-2.0.
