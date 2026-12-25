"""Zero-config extraction of a case from a local git repository.

Heuristics only, Python/pytest focus. The scan never proves a claim; it
collects provenance signals (code and tests changed together, weak
assertions, missing spec references) and hands them to the gate.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

WEAK_PATTERNS = [
    re.compile(r"^\s*assert\s+True\b", re.M),
    re.compile(r"assertIsNotNone\s*\("),
    re.compile(r"^\s*assert\s+\w+\s*$", re.M),  # bare truthiness assert
]
SPEC_HINT = re.compile(r"(spec|requirement|issue|#\d+|ticket|rfc)", re.I)


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args],
                         capture_output=True, text=True, check=True)
    return out.stdout


def is_test_file(path: str) -> bool:
    name = Path(path).name
    return (name.startswith("test_") or name.endswith("_test.py")
            or "/tests/" in f"/{path}" or path.startswith("tests/")) and path.endswith(".py")


def is_code_file(path: str) -> bool:
    return path.endswith(".py") and not is_test_file(path)


def scan_repo(repo: str | Path, base: str | None = None) -> tuple[dict, list[str]]:
    """Return (case, observations) for HEAD, or for base..HEAD if base given."""
    repo = Path(repo)
    if base:
        changed = _git(repo, "diff", "--name-only", f"{base}..HEAD").splitlines()
        message = _git(repo, "log", "--format=%B", f"{base}..HEAD")
        author = _git(repo, "log", "-1", "--format=%an").strip()
    else:
        changed = _git(repo, "show", "--pretty=format:", "--name-only", "HEAD").splitlines()
        message = _git(repo, "log", "-1", "--format=%B")
        author = _git(repo, "log", "-1", "--format=%an").strip()
    changed = [c.strip() for c in changed if c.strip()]

    code_files = [c for c in changed if is_code_file(c)]
    test_files = [c for c in changed if is_test_file(c)]
    observations: list[str] = []

    same_commit = bool(code_files and test_files)
    if same_commit:
        observations.append(
            f"Code and tests changed in the same commit ({len(code_files)} code, "
            f"{len(test_files)} test file(s)): oracle independence is in question.")
    if code_files and not test_files:
        observations.append("Code changed with no test files changed.")
    if test_files and not code_files:
        observations.append("Only test files changed.")

    weak = False
    assertion_count = 0
    for tf in test_files:
        try:
            content = _git(repo, "show", f"HEAD:{tf}")
        except subprocess.CalledProcessError:
            continue
        assertion_count += len(re.findall(r"\bassert\b|assert\w+\s*\(", content))
        if any(p.search(content) for p in WEAK_PATTERNS):
            weak = True
            observations.append(f"Weak assertion pattern found in {tf}.")
    if test_files and assertion_count == 0:
        weak = True
        observations.append("Changed test files contain no assertions.")

    spec_ref = bool(SPEC_HINT.search(message)) or any(
        Path(c).suffix in {".md", ".rst", ".txt"} and SPEC_HINT.search(c) for c in changed)
    if not spec_ref:
        observations.append("No spec/issue reference found in commit message or changed docs.")

    evidence: list[dict] = []
    if spec_ref:
        evidence.append({"type": "specification", "present": True,
                         "source": "commit message / changed docs"})
    if test_files:
        evidence.append({
            "type": "test_run",
            "result": "unknown",  # scan does not run tests
            "generated_by": author or None,
            "same_session_as_code": same_commit,
            "weak_assertions": weak,
        })
    case = {
        "claim": {
            "statement": "The changed code is correct, as shown by its tests.",
            "type": "code_correctness",
            "code_generated_by": author or None,
            "changed_files": changed,
        },
        "evidence": evidence,
    }
    return case, observations
