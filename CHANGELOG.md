# Changelog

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
