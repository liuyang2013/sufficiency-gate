"""Strict case-schema validation.

A case that does not match the schema is an error (CLI exit 1), never a
silently weakened verdict. In particular:

- unknown top-level, claim, or evidence fields are rejected (so a stray
  ``"verdict"`` field in a case file is an error, not decoration);
- booleans must be JSON booleans (``"false"`` the string is rejected);
- numeric scores must be numbers in [0, 1] (``"0.9"`` and ``1.7`` are
  rejected);
- enum fields must take one of their documented values.

See docs/schema.md for the full field reference.
"""

from __future__ import annotations

import math


class SchemaError(ValueError):
    """Raised when a case does not match the documented schema."""


CLAIM_FIELDS = {"statement", "type", "code_generated_by", "changed_files", "scope"}

SCOPE_VALUES = {"narrow", "broad", "universal"}

# evidence type -> {field: kind}; kind in
# bool | str | str_or_null | number01 | list_str | ("enum", {...})
EVIDENCE_SCHEMA: dict[str, dict] = {
    "specification": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "present": "bool",
        "derived_from_code": "bool",
        "source": "str",
        "generated_by": "str_or_null",
        "detail": "str",
    },
    "test_run": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "result": ("enum", {"passing", "failing", "unknown", "contradicts_claim"}),
        "generated_by": "str_or_null",
        "same_session_as_code": "bool",
        "derived_from_spec": "bool",
        "weak_assertions": "bool",
        "weak_assertion_ratio": "number01",
        "assertion_strength": ("enum", {"weak", "strong", "mixed"}),
        "co_changed_with_code": "bool",
        "predates_code_change": "bool",
        "detail": "str",
    },
    "fail_to_pass": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "result": ("enum", {"fails_old_passes_new", "passes_on_both",
                            "fails_on_new", "unknown", "not_applicable",
                            "contradicts_claim"}),
        "check_generated_independently": "bool",
        "generated_by": "str_or_null",
        "same_session_as_code": "bool",
        "reason": "str",
        "not_applicable_reason": ("enum", {"greenfield", "new_module",
                                           "no_prior_implementation"}),
        "no_parent_commit": "bool",
        "regression_evidence": "bool",
        "detail": "str",
    },
    "boundary_coverage": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "covered": "bool",
        "cases": "list_str",
        "generated_by": "str_or_null",
        "detail": "str",
    },
    "mutation": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "score": "number01",
        "generated_by": "str_or_null",
        "detail": "str",
    },
    "independent_review": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "result": ("enum", {"approves", "rejects", "unknown", "contradicts_claim"}),
        "generated_by": "str_or_null",
        "reviewer": "str_or_null",
        "same_session_as_code": "bool",
        "detail": "str",
    },
    "replication": {
        "ref": "str",
        "scope": ("enum", SCOPE_VALUES),
        "result": ("enum", {"supports_claim", "contradicts_claim", "unknown"}),
        "generated_by": "str_or_null",
        "detail": "str",
    },
}

REQUIRED_FIELDS = {
    "test_run": {"result"},
    "fail_to_pass": {"result"},
    "boundary_coverage": {"covered"},
    "mutation": {"score"},
    "independent_review": {"result"},
    "replication": {"result"},
}


def _check(kind, value, where: str) -> None:
    if kind == "bool":
        if not isinstance(value, bool):
            raise SchemaError(f"{where} must be a boolean (true/false), got {value!r}")
    elif kind == "str":
        if not isinstance(value, str) or not value.strip():
            raise SchemaError(f"{where} must be a non-empty string, got {value!r}")
    elif kind == "str_or_null":
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise SchemaError(f"{where} must be a non-empty string or null, got {value!r}")
    elif kind == "number01":
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise SchemaError(f"{where} must be a number between 0 and 1, got {value!r}")
    elif kind == "list_str":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise SchemaError(f"{where} must be a list of strings, got {value!r}")
    elif isinstance(kind, tuple) and kind[0] == "enum":
        if value not in kind[1]:
            raise SchemaError(
                f"{where} must be one of {sorted(kind[1])}, got {value!r}")
    else:  # pragma: no cover - internal guard
        raise AssertionError(kind)


def validate_case(case) -> dict:
    """Validate a case dict; return it unchanged or raise SchemaError."""
    if not isinstance(case, dict):
        raise SchemaError("case must be a JSON object with 'claim' and 'evidence'")
    unknown = set(case) - {"claim", "evidence"}
    if unknown:
        raise SchemaError(
            f"unknown top-level field(s) {sorted(unknown)}; "
            "a case has only 'claim' and 'evidence' (a verdict is computed, "
            "never declared in the case file)")
    if "claim" not in case:
        raise SchemaError("case is missing the 'claim' field")
    claim = case["claim"]
    if not isinstance(claim, dict):
        raise SchemaError("'claim' must be an object")
    unknown = set(claim) - CLAIM_FIELDS
    if unknown:
        raise SchemaError(f"unknown claim field(s) {sorted(unknown)}; "
                          f"allowed: {sorted(CLAIM_FIELDS)}")
    _check("str", claim.get("statement"), "claim.statement")
    _check("str", claim.get("type"), "claim.type")
    if "code_generated_by" in claim:
        _check("str_or_null", claim["code_generated_by"], "claim.code_generated_by")
    if "changed_files" in claim:
        _check("list_str", claim["changed_files"], "claim.changed_files")
    if "scope" in claim:
        _check(("enum", SCOPE_VALUES), claim["scope"], "claim.scope")

    evidence = case.get("evidence", [])
    if not isinstance(evidence, list):
        raise SchemaError("'evidence' must be a list")
    for i, item in enumerate(evidence):
        where = f"evidence[{i}]"
        if not isinstance(item, dict):
            raise SchemaError(f"{where} must be an object")
        type_ = item.get("type")
        if type_ not in EVIDENCE_SCHEMA:
            raise SchemaError(
                f"{where}.type must be one of {sorted(EVIDENCE_SCHEMA)}, got {type_!r}")
        allowed = set(EVIDENCE_SCHEMA[type_]) | {"type"}
        unknown = set(item) - allowed
        if unknown:
            raise SchemaError(
                f"unknown field(s) {sorted(unknown)} on {where} ({type_}); "
                f"allowed: {sorted(allowed)}")
        for req in REQUIRED_FIELDS.get(type_, set()):
            if req not in item:
                raise SchemaError(f"{where} ({type_}) is missing required field '{req}'")
        for field_name, kind in EVIDENCE_SCHEMA[type_].items():
            if field_name in item:
                _check(kind, item[field_name], f"{where}.{field_name}")
    return case
