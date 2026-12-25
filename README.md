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

Requires Python 3.10+. No dependencies.

```bash
git clone <this-repo> sufficiency-gate
cd sufficiency-gate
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
  [SG-IND-01] (missing) Tests and code share a source (same generator/session): the test oracle is contaminated, so a green run may only prove the code does what the tests ask.
  [SG-FTP-01] (missing) No fail-to-pass evidence: no check has been shown to fail on the old code and pass on the new code.

Missing evidence — answer these before claiming:
  ? Is there a check written independently of the code (from the spec, by a different author/model, or blind to the implementation)?
  ? Does at least one check fail before the change and pass after it?

Receipt: sha256:78d078bc93478d08110a75e4632b4853e1e1b2ae194dcc55922fd53f1ca0f328  (rules 1.0.0)
A receipt proves integrity/replay of this judgment, not that the claim is true.
exit=2
```

```bash
sufficiency-gate check examples/supported.json        # exit 0
sufficiency-gate check examples/contradicted.json     # exit 3
sufficiency-gate check examples/withheld-missing-spec.json --json

# Zero-config: extract provenance signals from a git repo and gate them
sufficiency-gate scan --repo /path/to/repo
sufficiency-gate scan --repo /path/to/repo --base main --json
```

Exit codes: `0` supported, `2` withheld, `3` contradicted, `1` error —
so it drops into CI or a pre-commit hook as a gate.

## How verdicts work

A case is JSON: a claim plus evidence items (specification, test run,
fail-to-pass result, boundary coverage, mutation score, independent
review), each with provenance. The engine applies the documented rules
in [docs/rules.md](docs/rules.md). Headline rules:

- **SG-IND-01 (independence):** tests sharing a generator/session with
  the code do not count as an oracle unless an independent check exists.
- **SG-SPEC-01:** intended behaviour must be stated independently of
  the implementation.
- **SG-FTP-01:** at least one check must fail on the old code and pass
  on the new code; a check that passes on both proves nothing.
- **SG-WEAK-01 / SG-BOUND-01 / SG-MUT-01:** weak assertions, missing
  boundary coverage, and low mutation scores downgrade or contradict.

`scan` mode needs no case file: it inspects a commit (or `base..HEAD`)
for code+test co-changes, weak assertions, and missing spec references,
builds a case internally, and gates it. Scan does not run your tests,
so a scan verdict is at best a prompt to collect real evidence.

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
  signal of possible contamination, not proof of it.
- The gate is only as honest as the provenance you feed it. Garbage
  provenance in, confident verdict out.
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
