# sufficiency-gate

An evidence-sufficiency gate for AI-assisted research software. It audits
whether a claim — typically *"the LLM-generated tests pass, so the code is
correct"* — is actually warranted by its evidence, and refuses to judge
when the evidence is not enough.

Verdicts are deterministic: **supported**, **contradicted**, or
**withheld** (with the missing evidence listed as targeted questions).
Every verdict carries a hash-locked receipt.

## The problem: the oracle problem, amplified by agents

A test needs an oracle: a source of expected behaviour independent of the
code under test. When the same agent writes the implementation and then
the tests in one session, the oracle is the code itself. The tests encode
what the code *does*, not what it *should* do, so a green run can mask
defects instead of revealing them — error propagation from generated code
into generated tests is documented in recent empirical work, and CI
cannot see it, because CI only knows the tests passed.

sufficiency-gate sits at the exit where conclusions are drawn. It does
not ask "did the tests pass?" but "**is this evidence, given where it
came from, sufficient to support this claim?**" Evidence independence —
who or what generated the code, the tests, and the spec, and whether the
test author saw the implementation — is a first-class input, not metadata.

## Quickstart (5 minutes)

Requires Python 3.10+. No runtime dependencies (standard library only).
Installing still uses setuptools build isolation, so `pip install -e .`
may need network access or a cached setuptools; offline, run it in place
with `python -m sufficiency_gate ...` instead. Use a virtualenv:
installing into a system Python managed by your OS package manager will
hit PEP 668 (`externally-managed-environment`) and refuse.

```bash
git clone https://github.com/liuyang2013/sufficiency-gate.git
cd sufficiency-gate
python3 -m venv .venv
. .venv/bin/activate
pip install -e .

# A claim whose tests were written by the same agent session as the code:
sufficiency-gate check examples/withheld-same-source.json
echo "exit=$?"
```

Real output:

```text
Verdict: WITHHELD
Claim: The data-cleaning function handles missing values correctly, as shown by its tests.

Findings:
  [SG-IND-01] (missing) Tests are recorded as sharing a source with the code (same generator/session): the test oracle may be contaminated, so a green run may only prove the code does what the tests ask. A derived_from_spec declaration does not cure a same-source record.
  [SG-FTP-01] (missing) No fail-to-pass evidence: no check has been shown to fail on the old code and pass on the new code.

Missing evidence — answer these before claiming:
  ? Is there a check written independently of the code (from the spec, by a different author/model, or blind to the implementation)?
  ? Does at least one check fail before the change and pass after it?

Receipt: sha256:2776cc257b5caa35e4e2b5204c4fe40e4a6100e5ba76cc5816f44c85b94f6b2d  (rules 1.0.2)
A receipt proves integrity/replay of this judgment, not that the claim is true.
exit=2
```

```bash
sufficiency-gate check examples/supported.json        # exit 0
sufficiency-gate check examples/contradicted.json     # exit 3
sufficiency-gate check examples/withheld-missing-spec.json --json

# Zero-config: extract signals from a git repo and gate them.
# Without --run-tests the verdict is provisional (prompt only, not a gate):
sufficiency-gate scan --repo /path/to/repo
sufficiency-gate scan --repo /path/to/repo --commit HEAD~3
# CI mode: actually run the suite at the target, and overlay the
# target's tests onto the base/parent code for fail-to-pass.
# WARNING: --run-tests EXECUTES the repo's test code. Never run it on
# untrusted code (e.g. fork pull requests) without isolation:
sufficiency-gate scan --repo /path/to/repo --base main --run-tests
# Merge external evidence (e.g. an independent review with recorded
# provenance) into the scan case — how a co-changed PR cures the
# independence finding:
sufficiency-gate scan --repo /path/to/repo --base main --run-tests \
    --evidence review-evidence.json
```

Exit codes: `0` supported (or out-of-scope scan), `2` withheld,
`3` contradicted, `1` error — including CLI usage errors, so CI can tell
"evidence insufficient" apart from "command written wrong".

**Scan's stance as a CI gate, plainly:** plain `scan` executes nothing
and is a prompt, never a gate. `scan --run-tests` produces real evidence
and *can* gate, but its heuristics are shallow and normal PRs often
cannot reach `supported` from scan signals alone (co-changed code+tests
with unknown provenance is withheld until provenance or an independent
review is supplied via `--evidence`). Treat scan in CI as **advisory**
(`continue-on-error`) unless your workflow records provenance and
supplies it; this repo's own CI runs an advisory self-scan job that way,
dogfooding openly without going red. `check` on a harness-produced case
file is the stricter gate.

## How verdicts work

A case is JSON: a claim plus evidence items (specification, test run,
fail-to-pass result, boundary coverage, mutation score, independent
review), each with provenance. Cases are schema-validated strictly
([docs/schema.md](docs/schema.md) has the field reference and a
template); malformed evidence is an error, not weak evidence. All
evidence items count: any failing run contradicts, one good
specification satisfies, the lowest mutation score governs. The engine
applies the documented rules in [docs/rules.md](docs/rules.md).
Headline rules:

- **SG-IND-01 (independence):** tests recorded as sharing a
  generator/session with the code do not count as an oracle unless
  independent evidence exists. Provenance beats declarations:
  `derived_from_spec: true` does not cure a same-source record, a
  check/review from the code's own generator is not independent however
  it is labelled, `check_generated_independently: false` always wins,
  and unknown provenance defaults to *not* independent — a fail-to-pass
  check counts only when its recorded generator is demonstrably
  different from the code/test generator.
- **SG-SPEC-01:** intended behaviour must be stated independently of
  the implementation. In `scan`, only documentation unchanged in the
  scanned commit/range counts; a README written alongside the code is
  not an independent spec.
- **SG-FTP-01:** at least one check must fail on the old code and pass
  on the new code. Scan overlays the target's tests onto the
  base/parent code so the *same check* is observed on both. Passing on
  both proves nothing for a behaviour change, but for a code-only
  refactor with unchanged tests it is recorded as pass-to-pass
  regression evidence. Greenfield/new-module work (no prior
  implementation) and initial commits have no old code to fail against.
- **SG-SCOPE-01:** evidence must be scoped to match the claim. Broad or
  universal claim language ("the entire system is correct for all
  customers…") or a declared broad `scope` requires specification and
  test evidence explicitly scoped to match; otherwise withheld.
- **SG-REF-01:** supported requires artefact references (`ref`: CI run
  URL, commit, spec link) on the specification and a passing test run,
  so a reviewer can inspect the evidence claimed.
- **SG-WEAK-01 / SG-BOUND-01 / SG-MUT-01:** predominantly weak
  assertions, missing boundary coverage (detected in scan from test
  code via AST — boundary literals and boundary-named tests, never
  comments or string fixtures; `covered: true` must name its cases),
  and low mutation scores withhold. Low mutation is weak evidence, not
  refutation: it never contradicts on its own.

`scan` mode needs no case file: it inspects a commit (`--commit REF`,
default HEAD, or `base..target`) for code+test co-changes (a possible-
contamination signal, never stated as fact; commit author is not
generator provenance), assertion-strength ratio, boundary evidence in
test code, and pre-existing specification documentation, builds a case
internally, and gates it. A change touching no Python code or tests is
out of scope — no claim is invented for it. Without `--run-tests` the
verdict is provisional; with it, the suite runs at the target and the
target's tests are overlaid on the base/parent code, so the verdict can
be supported or contradicted on real results. The test runner prefers
the project environment (`.venv/bin/python -m pytest`, then the current
interpreter's pytest, then `pytest` on PATH). **Warning:
`--run-tests` executes the repository's test code — never run it on
untrusted code, in particular fork pull requests, without isolation.**

## Evaluation

```bash
python eval/run_eval.py
# Synthetic eval: 36/36 passed (100.0%)
```

The 36 eval cases are synthetic and their expected verdicts are true by
construction. **That proves implementation consistency, not real-world
accuracy.** Measuring false-withheld and false-supported rates on real
pull requests is future work, and the honest open question for this tool.

## Limitations, plainly

- A receipt proves integrity and replay of a judgment. It does **not**
  prove the claim is true.
- The rules encode one view of sufficient evidence and can be wrong;
  they are versioned (`rules_version`) so judgments stay reproducible
  when rules change.
- Scan heuristics are Python/pytest-focused and shallow: co-change is a
  signal of possible contamination, not proof of it; pre-existing
  documentation presence counts as a specification signal without
  assessing quality; boundary evidence is AST-detected literals/names
  in test code, which can still be gamed by writing boundary-looking
  tests that assert nothing meaningful.
- **Provenance is self-reported, and that cannot be fixed inside the
  tool.** Changing `generated_by` to `"human-reviewer"` flips verdicts;
  the gate refuses declarations that contradict recorded provenance and
  defaults unknown provenance to not-independent, but dishonestly
  recorded provenance still produces a confident verdict. Without a
  harness recording provenance, `check` mode is a structured checklist,
  not a proof. Recommended setup: the CI/agent harness that runs the
  tests writes the case file (provenance, refs, results) itself, so
  the evidence is recorded by the workflow rather than hand-filled
  afterwards.
- Withheld is a feature, but an over-eager gate that withholds
  everything is useless; thresholds (e.g. mutation score) are initial
  guesses awaiting real-world calibration.

## Origin and disclosure

This project evolved from the Evidence-First Ontology Reasoning Pack
submitted to the Knolo open-source challenge
(https://github.com/HiveForensics-AI/knolo-core/pull/3266), which
packaged evidence-sufficiency gating, refusal on insufficient
information, and receipt traceability as agent skills. sufficiency-gate
is the standalone, runnable tool form of that method, aimed at
AI-assisted research software. All cases and examples here are
synthetic and original.

Developed with AI assistance; the human maintainer reviewed the content,
confirmed the licence and originality, and approved publication.

## Licence

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
