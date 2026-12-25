#!/usr/bin/env python3
"""Run the synthetic evaluation set and print pass rate + confusion summary.

These cases are synthetic and their expected verdicts are true by
construction. A high pass rate proves implementation consistency only;
it says nothing about real-world accuracy.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sufficiency_gate.engine import evaluate  # noqa: E402


def main() -> int:
    data = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    confusion: Counter = Counter()
    failures = []
    for entry in cases:
        got = evaluate(entry["case"]).verdict
        confusion[(entry["expected"], got)] += 1
        if got != entry["expected"]:
            failures.append((entry["name"], entry["expected"], got))
    passed = len(cases) - len(failures)
    print(f"Synthetic eval: {passed}/{len(cases)} passed ({passed / len(cases):.1%})")
    print("Confusion (expected -> got):")
    for (expected, got), n in sorted(confusion.items()):
        print(f"  {expected:>12} -> {got:<12} {n}")
    for name, expected, got in failures:
        print(f"FAIL {name}: expected {expected}, got {got}")
    print("Note: synthetic cases prove implementation consistency, not real-world accuracy.")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
