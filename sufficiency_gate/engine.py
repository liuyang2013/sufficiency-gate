"""Deterministic evidence-sufficiency engine.

The engine audits whether a claim is *warranted* by its evidence. It does
not decide whether the claim is true. Three verdicts:

- ``supported``    -- evidence is sufficient and independent enough.
- ``contradicted`` -- evidence actively conflicts with the claim.
- ``withheld``     -- evidence is insufficient; the missing evidence is
                      listed as targeted questions instead of a forced verdict.

Rules are documented in docs/rules.md. Every verdict carries a receipt:
a SHA-256 over the canonical JSON of claim + evidence + rules version.
A receipt proves integrity/replay, not truth.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

RULES_VERSION = "1.0.0"

SUPPORTED = "supported"
CONTRADICTED = "contradicted"
WITHHELD = "withheld"

EXIT_CODES = {SUPPORTED: 0, WITHHELD: 2, CONTRADICTED: 3}


@dataclass
class Finding:
    rule: str
    severity: str  # "contradiction" | "missing" | "note"
    message: str
    question: str | None = None


@dataclass
class Verdict:
    verdict: str
    claim: dict
    findings: list[Finding] = field(default_factory=list)
    receipt: str = ""
    rules_version: str = RULES_VERSION

    @property
    def missing_evidence(self) -> list[str]:
        return [f.question for f in self.findings if f.severity == "missing" and f.question]

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "claim": self.claim,
            "findings": [asdict(f) for f in self.findings],
            "missing_evidence": self.missing_evidence,
            "receipt": self.receipt,
            "rules_version": self.rules_version,
        }


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def make_receipt(case: dict) -> str:
    payload = {
        "claim": case.get("claim", {}),
        "evidence": case.get("evidence", []),
        "rules_version": RULES_VERSION,
    }
    return "sha256:" + hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def verify_receipt(case: dict, receipt: str) -> bool:
    return make_receipt(case) == receipt


def _items(case: dict, type_: str) -> list[dict]:
    return [e for e in case.get("evidence", []) if isinstance(e, dict) and e.get("type") == type_]


def _first(case: dict, type_: str) -> dict | None:
    items = _items(case, type_)
    return items[0] if items else None


def evaluate(case: dict) -> Verdict:
    if not isinstance(case, dict) or "claim" not in case:
        raise ValueError("case must be a JSON object with a 'claim' field")
    claim = case["claim"]
    findings: list[Finding] = []

    def missing(rule, message, question):
        findings.append(Finding(rule, "missing", message, question))

    def contradiction(rule, message):
        findings.append(Finding(rule, "contradiction", message))

    def note(rule, message):
        findings.append(Finding(rule, "note", message))

    spec = _first(case, "specification")
    test_run = _first(case, "test_run")
    ftp = _first(case, "fail_to_pass")
    boundary = _first(case, "boundary_coverage")
    mutation = _first(case, "mutation")
    review = _first(case, "independent_review")

    # SG-CONTRA-01: explicit contradicting evidence.
    for e in case.get("evidence", []):
        if isinstance(e, dict) and e.get("result") == "contradicts_claim":
            contradiction("SG-CONTRA-01",
                          f"Evidence of type '{e.get('type')}' contradicts the claim"
                          + (f": {e['detail']}" if e.get("detail") else "."))

    # SG-SPEC-01: an independent statement of intended behaviour.
    if spec is None or not spec.get("present", True):
        missing("SG-SPEC-01",
                "No specification evidence: intended behaviour is not stated independently of the code.",
                "What should the code do, stated independently of the implementation "
                "(spec, issue, or requirements note)?")
    elif spec.get("derived_from_code"):
        missing("SG-SPEC-01",
                "Specification was derived from the code itself, so it cannot act as an oracle.",
                "Is there a specification written from the task, blind to the implementation?")

    # SG-TEST-01: tests exist and pass.
    if test_run is None:
        missing("SG-TEST-01", "No test-run evidence.",
                "Has any test suite been run against this code, and what was the result?")
    elif test_run.get("result") == "failing":
        contradiction("SG-TEST-01", "Test run is failing; the claim is contradicted by its own tests.")
    elif test_run.get("result") != "passing":
        missing("SG-TEST-01", "Test-run result is unknown or not recorded as passing.",
                "What was the recorded result of the test run?")

    # SG-IND-01: oracle independence (the headline rule).
    code_by = claim.get("code_generated_by")
    test_by = (test_run or {}).get("generated_by")
    same_session = bool((test_run or {}).get("same_session_as_code"))
    same_source = same_session or (code_by is not None and test_by is not None and code_by == test_by)
    independent_oracle = bool(
        (ftp and ftp.get("check_generated_independently"))
        or (review and review.get("result") == "approves")
        or (spec and spec.get("present", True) and not spec.get("derived_from_code")
            and (test_run or {}).get("derived_from_spec"))
    )
    if same_source and not independent_oracle:
        missing("SG-IND-01",
                "Tests and code share a source (same generator/session): the test oracle is "
                "contaminated, so a green run may only prove the code does what the tests ask.",
                "Is there a check written independently of the code (from the spec, by a "
                "different author/model, or blind to the implementation)?")
    elif same_source and independent_oracle:
        note("SG-IND-01",
             "Tests share a source with the code, but an independent oracle is also present.")

    # SG-PROV-01: provenance must be known to judge independence.
    if test_run is not None and test_by is None and not same_session:
        missing("SG-PROV-01",
                "Test provenance is unknown, so oracle independence cannot be assessed.",
                "Who or what generated the tests, and did it see the implementation?")

    # SG-FTP-01: a check that can fail.
    if ftp is None:
        missing("SG-FTP-01",
                "No fail-to-pass evidence: no check has been shown to fail on the old code "
                "and pass on the new code.",
                "Does at least one check fail before the change and pass after it?")
    elif ftp.get("result") == "passes_on_both":
        missing("SG-FTP-01",
                "The check passes on both old and new code, so it proves nothing about the change.",
                "Is there a check that discriminates between the old and new behaviour?")
    elif ftp.get("result") == "fails_on_new":
        contradiction("SG-FTP-01", "The discriminating check fails on the new code.")
    elif ftp.get("result") != "fails_old_passes_new":
        missing("SG-FTP-01", "Fail-to-pass result is unknown or unrecorded.",
                "What was the fail-to-pass result (old code vs new code)?")

    # SG-WEAK-01: assertion strength.
    if test_run is not None and (test_run.get("weak_assertions")
                                 or test_run.get("assertion_strength") == "weak"):
        missing("SG-WEAK-01",
                "Assertions are weak (e.g. assert True / assertIsNotNone only): the tests run "
                "but do not meaningfully check behaviour.",
                "Do the tests assert concrete expected values derived from the spec?")

    # SG-BOUND-01: boundary coverage.
    if boundary is None:
        missing("SG-BOUND-01", "No boundary-coverage evidence.",
                "Were boundary and edge cases (empty, zero, limits, error paths) exercised?")
    elif not boundary.get("covered", False):
        missing("SG-BOUND-01", "Boundary cases were not covered.",
                "Which boundary and error-path cases still need to be exercised?")

    # SG-MUT-01: mutation score, when present.
    if mutation is not None:
        score = mutation.get("score")
        if isinstance(score, (int, float)):
            if score < 0.3:
                contradiction("SG-MUT-01",
                              f"Mutation score {score:.2f} is very low: most injected faults "
                              "survive, so the suite does not support a correctness claim.")
            elif score < 0.6:
                missing("SG-MUT-01",
                        f"Mutation score {score:.2f} is modest; test strength is not yet convincing.",
                        "Can mutation score be raised, or stronger checks added, before claiming correctness?")
            else:
                note("SG-MUT-01", f"Mutation score {score:.2f} supports test strength.")

    # SG-REV-01: independent review can compensate, never override contradiction.
    if review is not None and review.get("result") == "rejects":
        contradiction("SG-REV-01", "Independent review rejected the claim.")

    if any(f.severity == "contradiction" for f in findings):
        verdict = CONTRADICTED
    elif any(f.severity == "missing" for f in findings):
        verdict = WITHHELD
    else:
        verdict = SUPPORTED

    return Verdict(verdict=verdict, claim=claim, findings=findings, receipt=make_receipt(case))
