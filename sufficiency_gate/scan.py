"""Zero-config extraction of a case from a local git repository.

Heuristics only, Python/pytest focus. The scan collects signals (code and
tests changed together, weak assertions, spec/documentation presence,
boundary-test signals) and hands them to the gate. Commit authorship is
NOT treated as generation provenance: co-change is reported as possible
oracle contamination, never as fact.

Without ``run_tests`` the scan does not execute anything, so its verdict
is provisional — a prompt to collect real evidence, not a CI gate. With
``run_tests`` it runs the repository's test suite in a temporary
worktree at the scanned ref (and at the base/parent ref, for
fail-to-pass), producing real pass/fail evidence. Only run that on
repositories whose test code you trust: it executes it.

If the scanned change touches no Python code or tests, there is no gated
claim: scan returns ``(None, observations)`` instead of inventing a
"tests pass so the code is correct" claim nobody made.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WEAK_PATTERNS = [
    re.compile(r"^\s*assert\s+True\b", re.M),
    re.compile(r"assertIsNotNone\s*\("),
    re.compile(r"^\s*assert\s+\w+\s*$", re.M),  # bare truthiness assert
]
ASSERTION_RE = re.compile(r"^\s*assert\b|assert\w+\s*\(", re.M)
BOUNDARY_RE = re.compile(
    r"(?<![A-Za-z])(boundary|edge|empty|zero|negative|max|min|invalid|"
    r"overflow|limit)(?![A-Za-z])", re.I)
SPEC_HINT = re.compile(r"(spec|requirement|issue|#\d+|ticket|rfc)", re.I)
DOC_SUFFIXES = {".md", ".rst", ".txt"}


def _git(repo: Path, *args: str, check: bool = True) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args],
                         capture_output=True, text=True, check=check)
    return out.stdout


def is_test_file(path: str) -> bool:
    name = Path(path).name
    return (name.startswith("test_") or name.endswith("_test.py")
            or "/tests/" in f"/{path}" or path.startswith("tests/")) and path.endswith(".py")


def is_code_file(path: str) -> bool:
    return path.endswith(".py") and not is_test_file(path)


def _resolve(repo: Path, ref: str) -> str:
    return _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def _parent(repo: Path, ref: str) -> str | None:
    out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify",
                          f"{ref}^"], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else None


def _tree_files(repo: Path, ref: str) -> list[str]:
    return [l for l in _git(repo, "ls-tree", "-r", "--name-only", ref).splitlines() if l]


def _show(repo: Path, ref: str, path: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{path}"],
                         capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else ""


def _run_suite(repo: Path, ref: str, timeout: int) -> tuple[str, str]:
    """Run the test suite at ``ref`` in a temp worktree.

    Returns (result, detail): result is passing / failing / unknown.
    """
    with tempfile.TemporaryDirectory() as tmp:
        worktree = Path(tmp) / "wt"
        add = subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", "--detach",
             str(worktree), ref], capture_output=True, text=True)
        if add.returncode != 0:
            return "unknown", f"could not create worktree at {ref}: {add.stderr.strip()[:200]}"
        try:
            pytest_bin = shutil.which("pytest")
            if pytest_bin:
                cmd = [pytest_bin, "-q", "-p", "no:cacheprovider"]
                runner = "pytest"
            elif (worktree / "tests").is_dir():
                cmd = [sys.executable, "-m", "unittest", "discover",
                       "-s", "tests", "-q"]
                runner = "unittest discover"
            else:
                cmd = [sys.executable, "-m", "unittest", "discover", "-q"]
                runner = "unittest discover"
            try:
                proc = subprocess.run(cmd, cwd=worktree, capture_output=True,
                                      text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                return "unknown", f"{runner} timed out after {timeout}s at {ref[:12]}"
            tail = (proc.stdout + proc.stderr).strip().splitlines()
            summary = tail[-1][:200] if tail else ""
            if proc.returncode == 0:
                return "passing", f"{runner} passed at {ref[:12]}: {summary}"
            if runner == "pytest" and proc.returncode == 5:
                return "unknown", f"pytest collected no tests at {ref[:12]}"
            if "Ran 0 tests" in (proc.stdout + proc.stderr):
                return "unknown", f"unittest found no tests at {ref[:12]}"
            return "failing", f"{runner} failed at {ref[:12]}: {summary}"
        finally:
            subprocess.run(["git", "-C", str(repo), "worktree", "remove",
                            "--force", str(worktree)],
                           capture_output=True, text=True)


def scan_repo(repo: str | Path, base: str | None = None,
              commit: str | None = None, run_tests: bool = False,
              timeout: int = 120) -> tuple[dict | None, list[str]]:
    """Return (case, observations), or (None, observations) if out of scope.

    Scans HEAD by default, ``commit`` if given, and the range
    ``base..target`` if ``base`` is given (otherwise the single target
    commit). With ``run_tests``, executes the suite at the target and at
    the base/parent for fail-to-pass evidence.
    """
    repo = Path(repo)
    target = _resolve(repo, commit or "HEAD")
    if base:
        base_ref = _resolve(repo, base)
        changed = _git(repo, "diff", "--name-only", f"{base_ref}..{target}").splitlines()
        message = _git(repo, "log", "--format=%B", f"{base_ref}..{target}")
        compare_ref: str | None = base_ref
    else:
        parent = _parent(repo, target)
        if parent:
            changed = _git(repo, "diff", "--name-only", f"{parent}..{target}").splitlines()
        else:
            changed = _git(repo, "show", "--pretty=format:", "--name-only",
                           target).splitlines()
        message = _git(repo, "log", "-1", "--format=%B", target)
        compare_ref = parent
    changed = [c.strip() for c in changed if c.strip()]

    code_files = [c for c in changed if is_code_file(c)]
    test_files_changed = [c for c in changed if is_test_file(c)]
    non_python = [c for c in changed if not c.endswith(".py")]
    observations: list[str] = []

    if non_python:
        observations.append(
            f"{len(non_python)} non-Python changed file(s) are out of scope "
            f"for this Python-focused scan: {', '.join(non_python[:8])}"
            + (" …" if len(non_python) > 8 else ""))

    if not code_files and not test_files_changed:
        observations.append(
            "No Python code or test files changed in the scanned range, so "
            "there is no gated claim: nobody claimed 'tests pass, so the "
            "code is correct' for this change.")
        return None, observations

    tree = _tree_files(repo, target)
    all_test_files = [f for f in tree if is_test_file(f)]
    doc_files = [f for f in tree if Path(f).suffix in DOC_SUFFIXES
                 and (Path(f).name.lower().startswith("readme")
                      or f.startswith("docs/") or SPEC_HINT.search(f))]

    co_changed = bool(code_files and test_files_changed)
    if co_changed:
        observations.append(
            f"Code and tests changed together ({len(code_files)} code, "
            f"{len(test_files_changed)} test file(s)): possible oracle "
            "contamination — a signal, not proof (human TDD and squash "
            "merges look the same; commit author is not generator provenance).")
    if code_files and not test_files_changed:
        observations.append(
            "Code changed with no test files changed"
            + ("; existing tests predate the change." if all_test_files
               else "; the repository has no test files."))
    if test_files_changed and not code_files:
        observations.append("Only test files changed; no code change to contaminate.")

    # Assertion strength across the whole suite at the target ref,
    # proportion-based: weak only if weak assertions are the majority.
    total_assertions = 0
    weak_assertions = 0
    boundary_signals: list[str] = []
    for tf in all_test_files:
        content = _show(repo, target, tf)
        total_assertions += len(ASSERTION_RE.findall(content))
        for pattern in WEAK_PATTERNS:
            weak_assertions += len(pattern.findall(content))
        for m in BOUNDARY_RE.finditer(content):
            term = m.group(1).lower()
            if term not in boundary_signals:
                boundary_signals.append(term)
    weak_ratio = (weak_assertions / total_assertions) if total_assertions else 1.0
    if all_test_files:
        observations.append(
            f"Assertions in suite: {total_assertions} total, "
            f"{weak_assertions} weak (ratio {weak_ratio:.2f}).")
    if boundary_signals:
        observations.append(
            f"Boundary-test signals found in test files: {', '.join(boundary_signals)}.")

    # Specification: repository documentation counts as stated intended
    # behaviour (presence only; quality is not assessed), as does a
    # spec/issue reference in the commit message or changed docs.
    spec_source = None
    if doc_files:
        spec_source = (f"repository documentation present "
                       f"({', '.join(doc_files[:3])}); presence only, "
                       "quality not assessed")
    elif SPEC_HINT.search(message) or any(
            Path(c).suffix in DOC_SUFFIXES and SPEC_HINT.search(c) for c in changed):
        spec_source = "commit message / changed docs reference"
    if spec_source:
        observations.append(f"Specification signal: {spec_source}.")
    else:
        observations.append(
            "No specification signal: no README/docs in the repository and "
            "no spec/issue reference in the commit message.")

    evidence: list[dict] = []
    if spec_source:
        evidence.append({"type": "specification", "present": True,
                         "source": spec_source})

    if all_test_files:
        run: dict = {"type": "test_run", "result": "unknown",
                     "weak_assertion_ratio": round(weak_ratio, 4)}
        if co_changed:
            run["co_changed_with_code"] = True
        if code_files and not test_files_changed:
            run["predates_code_change"] = True
        evidence.append(run)
    elif test_files_changed:
        evidence.append({"type": "test_run", "result": "unknown",
                         "weak_assertion_ratio": 1.0})

    if boundary_signals:
        evidence.append({"type": "boundary_coverage", "covered": True,
                         "cases": boundary_signals})

    if run_tests:
        result, detail = _run_suite(repo, target, timeout)
        observations.append(f"Test execution: {detail}")
        for item in evidence:
            if item["type"] == "test_run":
                item["result"] = result
                item["detail"] = detail
        if compare_ref:
            base_result, base_detail = _run_suite(repo, compare_ref, timeout)
            observations.append(f"Fail-to-pass comparison: {base_detail}")
            if result == "failing":
                ftp_result = "fails_on_new"
            elif result == "passing" and base_result == "failing":
                ftp_result = "fails_old_passes_new"
            elif result == "passing" and base_result == "passing":
                ftp_result = "passes_on_both"
            else:
                ftp_result = "unknown"
            evidence.append({
                "type": "fail_to_pass", "result": ftp_result,
                "detail": f"suite at base/parent: {base_result}; at target: {result}",
            })
        else:
            evidence.append({
                "type": "fail_to_pass", "result": "not_applicable",
                "reason": "greenfield: no parent commit to compare against",
            })
    else:
        observations.append(
            "Provisional scan: tests were not executed (no --run-tests), so "
            "this verdict is a prompt to collect real evidence, not a CI gate.")

    if code_files:
        statement = "The changed code is correct, as shown by its tests."
    else:
        statement = "The changed tests correctly check the existing code."
    case = {
        "claim": {
            "statement": statement,
            "type": "code_correctness",
            "changed_files": changed,
        },
        "evidence": evidence,
    }
    return case, observations
