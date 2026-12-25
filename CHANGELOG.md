# Changelog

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
