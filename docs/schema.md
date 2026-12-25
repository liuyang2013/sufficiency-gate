# Case schema

A case is a JSON object with exactly two top-level fields, `claim` and
`evidence`. Validation is strict: unknown fields, wrong types, string
booleans (`"false"`), string numbers (`"0.9"`), out-of-range scores
(`1.7`), and unknown enum values are all errors (CLI exit 1 with a
message naming the field), never silently weakened verdicts. A case
file must not declare its own `verdict` — verdicts are computed.

## Template

```json
{
  "claim": {
    "statement": "The change is correct, as shown by its tests.",
    "type": "code_correctness",
    "code_generated_by": "agent-session-1"
  },
  "evidence": [
    {"type": "specification", "present": true, "derived_from_code": false,
     "source": "issue #42 acceptance criteria",
     "ref": "https://example.invalid/issues/42"},
    {"type": "test_run", "result": "passing", "generated_by": "human-reviewer",
     "same_session_as_code": false, "derived_from_spec": true,
     "assertion_strength": "strong", "weak_assertion_ratio": 0.05,
     "ref": "https://example.invalid/ci/runs/1"},
    {"type": "fail_to_pass", "result": "fails_old_passes_new",
     "check_generated_independently": true, "generated_by": "human-reviewer"},
    {"type": "boundary_coverage", "covered": true,
     "cases": ["empty input", "zero", "invalid value"]},
    {"type": "mutation", "score": 0.82},
    {"type": "independent_review", "result": "approves",
     "reviewer": "human-reviewer"}
  ]
}
```

## Claim fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `statement` | string | yes | The claim being audited. |
| `type` | string | yes | `code_correctness` or `test_evidence` are judged; any other type is withheld with an explicit reason (SG-CLAIM-01). |
| `code_generated_by` | string or null | no | Who/what generated the code (person, model, session id). Compared against test/check/reviewer provenance. |
| `changed_files` | list of strings | no | Informational; `scan` fills this in. Also used to reject pass-to-pass regression evidence when test files changed. |
| `scope` | `narrow` \| `broad` \| `universal` | no | Declared claim breadth. Broad/universal (declared or detected from statement language) requires specification + test evidence with matching `scope` (SG-SCOPE-01). |

## Evidence types

Every evidence item may carry `ref` (string: CI run URL, commit, spec
link — artefact a reviewer can inspect) and `scope`
(`narrow` | `broad` | `universal`). Supported requires `ref` on the
specification and on a passing test run (SG-REF-01).

Multiple items of the same type are aggregated: contradictions are
worst-case (any failing run contradicts), requirements best-case (one
good specification satisfies SG-SPEC-01), strength metrics worst-case
(the lowest mutation score governs).

### `specification`
`present` (bool), `derived_from_code` (bool), `source` (string),
`generated_by` (string/null), `detail` (string).

### `test_run` — `result` required
`result`: `passing` | `failing` | `unknown` | `contradicts_claim`.
`generated_by` (string/null), `same_session_as_code` (bool),
`derived_from_spec` (bool — recorded, but never cures a same-source
record), `weak_assertions` (bool), `weak_assertion_ratio` (number
0–1; weak only if > 0.5), `assertion_strength`: `weak` | `strong` |
`mixed`, `co_changed_with_code` (bool — code and tests changed
together; a contamination *signal*), `predates_code_change` (bool —
tests existed before the code change), `detail` (string).

### `fail_to_pass` — `result` required
`result`: `fails_old_passes_new` | `passes_on_both` | `fails_on_new` |
`unknown` | `not_applicable` | `contradicts_claim`.
`check_generated_independently` (bool — explicit `false` always wins),
`generated_by` (string/null), `same_session_as_code` (bool), `reason`
(string), `not_applicable_reason`: `greenfield` | `new_module` |
`no_prior_implementation` (for `not_applicable`; synonymous free-text
`reason` also accepted; requires independent spec + tests, unless
`no_parent_commit: true` for an initial commit), `no_parent_commit`
(bool), `regression_evidence` (bool — with `passes_on_both`, counts as
pass-to-pass regression evidence for a code-only change with unchanged
tests), `detail` (string). A check counts as an independent oracle only
when its recorded generator is demonstrably different from the code/test
generator; unknown provenance defaults to not independent.

### `boundary_coverage` — `covered` required
`covered` (bool), `cases` (list of strings — must be non-empty when
`covered: true`, or the gate withholds), `generated_by`, `detail`.

### `mutation` — `score` required
`score` (number 0–1; lowest governs; < 0.60 withholds, never
contradicts), `generated_by`, `detail`.

### `independent_review` — `result` required
`result`: `approves` | `rejects` | `unknown` | `contradicts_claim`.
`reviewer` / `generated_by` (string/null — an approving review counts
as an independent oracle only if the reviewer's recorded provenance
differs from the code/test generator), `same_session_as_code` (bool),
`detail`.

### `replication` — `result` required
`result`: `supports_claim` | `contradicts_claim` | `unknown`.
`generated_by`, `detail`.
