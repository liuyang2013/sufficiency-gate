"""Zero-config extraction of a case from a local git repository.

Heuristics only, Python/pytest focus. The scan collects signals (code and
tests changed together, weak assertions, pre-existing specification
documentation, boundary-test evidence from actual test code) and hands
them to the gate. Commit authorship is NOT treated as generation
provenance: co-change is reported as possible oracle contamination,
never as fact.

Without ``run_tests`` the scan does not execute anything, so its verdict
is provisional — a prompt to collect real evidence, not a CI gate. With
``run_tests`` it runs the repository's test suite in a temporary
worktree at the scanned ref. For fail-to-pass it overlays the target's
test files onto the base/parent worktree and runs those tests there, so
the *same check* is observed failing on old code and passing on new
code (the whole-suite result at each ref is kept as additional info).
For a code-only change with unchanged tests, pass-on-both is recorded
as pass-to-pass regression evidence instead.

WARNING: ``run_tests`` EXECUTES the repository's test code. Never run it
on untrusted code — in particular not on fork pull requests — without
isolation. The runner prefers the project's own environment
(``.venv/bin/python -m pytest``, then the current interpreter's pytest,
then a ``pytest`` on PATH) so results reflect the project environment.

Specification signal comes only from documentation that pre-exists the
scanned commit/range unchanged: a README written in the same commit as
the code is not an independent spec. Boundary evidence is detected from
test code via AST (boundary-named test functions, boundary literals
such as 0/-1/None/""/[]), never from comments, string fixtures, or
field names.

External evidence (e.g. an independent review with recorded provenance)
can be merged into the scan case via ``extra_evidence`` /
``scan --evidence case.json`` — that is how a co-changed PR can cure the
independence finding.

If the scanned change touches no Python code or tests, there is no gated
claim: scan returns ``(None, observations)`` instead of inventing a
"tests pass so the code is correct" claim nobody made.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .schema import validate_case

WEAK_PATTERNS = [
    re.compile(r"^\s*assert\s+True\b"),
    re.compile(r"assertIsNotNone\s*\("),
    re.compile(r"^\s*assert\s+\w+\s*$"),  # bare truthiness assert
]
ASSERTION_RE = re.compile(r"^\s*assert\b|assert\w+\s*\(")
BOUNDARY_NAME_TOKENS = {"boundary", "edge", "empty", "zero", "negative",
                        "invalid", "overflow", "limit", "maximum", "minimum"}
SPEC_HINT = re.compile(r"(spec|requirement|issue|#\d+|ticket|rfc)", re.I)
ISSUE_REF = re.compile(r"(#\d+|\bissue\b|\bticket\b|\brfc\b)", re.I)
DOC_SUFFIXES = {".md", ".rst", ".txt"}

RUN_TESTS_WARNING = (
    "WARNING: --run-tests EXECUTES this repository's test code. Never run "
    "it on untrusted code (e.g. fork pull requests) without isolation.")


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


# --- assertion strength + boundary evidence from test code (AST) ---

def _is_weak_assert(node: ast.AST) -> bool:
    if isinstance(node, ast.Assert):
        test = node.test
        if isinstance(test, ast.Constant):
            return bool(test.value)  # assert True / assert 1
        if isinstance(test, ast.Name):
            return True  # bare truthiness: assert result
        if isinstance(test, ast.Compare) and len(test.ops) == 1 \
                and isinstance(test.ops[0], ast.IsNot) \
                and isinstance(test.comparators[0], ast.Constant) \
                and test.comparators[0].value is None:
            return True  # assert x is not None
        return False
    if isinstance(node, ast.Call):
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else \
            func.id if isinstance(func, ast.Name) else ""
        if name in {"assertIsNotNone", "assert_is_not_none"}:
            return True
        if name in {"assertTrue", "assert_true"} and node.args:
            arg = node.args[0]
            return isinstance(arg, (ast.Name, ast.Constant))
    return False


def count_assertions(content: str) -> tuple[int, int]:
    """(total, weak), each assertion counted exactly once.

    ``assert True`` matches several textual weak patterns; counting per
    pattern double-counts it (ratio 2.0). AST counting cannot.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        total = weak = 0
        for line in content.splitlines():
            if ASSERTION_RE.search(line):
                total += 1
                if any(p.search(line) for p in WEAK_PATTERNS):
                    weak += 1
        return total, weak
    total = weak = 0
    for node in ast.walk(tree):
        is_assert = isinstance(node, ast.Assert)
        is_assert_call = isinstance(node, ast.Call) and (
            (isinstance(node.func, ast.Attribute)
             and node.func.attr.startswith("assert"))
            or (isinstance(node.func, ast.Name)
                and node.func.id.startswith("assert")))
        if is_assert or is_assert_call:
            total += 1
            if _is_weak_assert(node):
                weak += 1
    return total, weak


def _boundary_literal(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant):
        v = node.value
        if isinstance(v, bool):
            return None
        if v is None:
            return "None literal"
        if isinstance(v, (int, float)):
            if v == 0:
                return "zero literal (0)"
            if abs(v) >= 1_000_000:
                return f"large-value literal ({v})"
        if isinstance(v, str) and v == "":
            return "empty-string literal"
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) \
            and isinstance(node.operand, ast.Constant) \
            and isinstance(node.operand.value, (int, float)) \
            and not isinstance(node.operand.value, bool):
        if node.operand.value == 1:
            return "negative literal (-1)"
        if abs(node.operand.value) >= 1_000_000:
            return f"large negative literal (-{node.operand.value})"
        return None
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and not node.elts:
        return "empty-collection literal"
    if isinstance(node, ast.Dict) and not node.keys:
        return "empty-dict literal"
    if isinstance(node, ast.Attribute) and node.attr in {"inf", "nan"}:
        return f"{node.attr} literal"
    return None


def boundary_signals(content: str) -> list[str]:
    """Boundary evidence from actual test code, via AST.

    Comments, docstrings/string fixtures, field names such as
    ``boundary_coverage``, and strings like ``test@example.invalid``
    cannot satisfy this: only boundary-named test functions and
    boundary literals inside test functions count.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    signals: list[str] = []

    def add(signal: str) -> None:
        if signal not in signals:
            signals.append(signal)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test"):
            continue
        tokens = set(node.name.lower().split("_"))
        for token in sorted(tokens & BOUNDARY_NAME_TOKENS):
            add(f"{token} test ({node.name})")
        if "max" in tokens:
            add(f"max test ({node.name})")
        if "min" in tokens:
            add(f"min test ({node.name})")
        for sub in ast.walk(node):
            # String constants are fixtures, not boundary evidence
            # (except the empty string, handled as a literal).
            literal = _boundary_literal(sub)
            if literal:
                add(f"{literal} in {node.name}")
    return signals


# --- test execution ---

def _python_candidates(repo: Path) -> list[str]:
    """Absolute interpreter paths, project venv first.

    The test subprocess runs with cwd inside a temporary worktree, so a
    relative candidate such as ``.venv/bin/python`` (from a relative
    ``--repo``, including the default ``.``) would not exist there and
    crash with ENOENT. ``os.path.abspath`` absolutizes without
    resolving the venv interpreter symlink itself, which would lose
    the venv's site-packages.
    """
    repo = Path(os.path.abspath(repo))
    candidates = []
    for venv in (".venv", "venv"):
        py = repo / venv / "bin" / "python"
        # A non-executable placeholder is not a candidate: fall through
        # to the next interpreter instead of reporting could-not-start.
        if py.exists() and os.access(py, os.X_OK):
            candidates.append(str(py))
    candidates.append(sys.executable)
    return candidates


def _python_works(python: str) -> bool:
    """True only if the interpreter actually starts and exits cleanly.

    An executable-but-broken shim (stale wrapper exiting 127 with no
    output) passes an existence/executable check yet cannot run tests;
    treating its exit as a test failure would report infrastructure
    failure as the claim being contradicted.
    """
    try:
        proc = subprocess.run([python, "-c", "pass"],
                              capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _has_pytest(python: str) -> bool:
    try:
        proc = subprocess.run([python, "-c", "import pytest"],
                              capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _commands(repo: Path, worktree: Path,
              test_files: list[str] | None) -> tuple[list[list[str]], str]:
    """Prefer the project environment's pytest; PATH pytest is last."""
    usable = [p for p in _python_candidates(repo) if _python_works(p)]
    if not usable:
        return [], "no working Python interpreter found"
    for python in usable:
        if _has_pytest(python):
            cmd = [python, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            if test_files:
                cmd += test_files
            return [cmd], f"pytest via {python}"
    pytest_bin = shutil.which("pytest")
    if pytest_bin:
        cmd = [pytest_bin, "-q", "-p", "no:cacheprovider"]
        if test_files:
            cmd += test_files
        return [cmd], "pytest from PATH"
    python = usable[0]
    if test_files:
        cmds = []
        for tf in test_files:
            directory = str(Path(tf).parent)
            cmds.append([python, "-m", "unittest", "discover",
                         "-s", directory, "-p", Path(tf).name, "-q"])
        return cmds, "unittest discover (targeted)"
    if (worktree / "tests").is_dir():
        return [[python, "-m", "unittest", "discover", "-s", "tests", "-q"]], \
            "unittest discover"
    return [[python, "-m", "unittest", "discover", "-q"]], "unittest discover"


def _run_at_ref(repo: Path, ref: str, timeout: int,
                overlay: dict[str, str] | None = None,
                test_files: list[str] | None = None) -> tuple[str, str]:
    """Run tests at ``ref`` in a temp worktree.

    With ``overlay``, those files (the target's test files) are written
    into the worktree first — the same check against the old code.
    Returns (result, detail): passing / failing / unknown.
    """
    with tempfile.TemporaryDirectory() as tmp:
        worktree = Path(tmp) / "wt"
        add = subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", "--detach",
             str(worktree), ref], capture_output=True, text=True)
        if add.returncode != 0:
            return "unknown", f"could not create worktree at {ref}: {add.stderr.strip()[:200]}"
        try:
            for rel, content in (overlay or {}).items():
                dest = worktree / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
            cmds, runner = _commands(repo, worktree, test_files)
            if not cmds:
                return "unknown", f"{runner} at {ref[:12]}; test outcome unknown"
            combined = ""
            for cmd in cmds:
                try:
                    proc = subprocess.run(cmd, cwd=worktree, capture_output=True,
                                          text=True, timeout=timeout)
                except subprocess.TimeoutExpired:
                    return "unknown", f"{runner} timed out after {timeout}s at {ref[:12]}"
                except OSError as exc:
                    return "unknown", f"{runner} could not start at {ref[:12]}: {exc}"
                combined += proc.stdout + proc.stderr
                if proc.returncode != 0:
                    # Infrastructure failure is not refutation: a runner
                    # that cannot start (126/127), pytest usage/internal
                    # errors (2/3/4), or a nonzero exit with no output at
                    # all says nothing about the claim -> unknown.
                    if proc.returncode in (126, 127) or not combined.strip():
                        return "unknown", (f"{runner} could not run at "
                                           f"{ref[:12]} (exit {proc.returncode}, "
                                           "no test output); outcome unknown")
                    if "pytest" in runner and proc.returncode in (2, 3, 4):
                        return "unknown", (f"{runner} errored at {ref[:12]} "
                                           f"(pytest exit {proc.returncode}); "
                                           "outcome unknown")
                    if "pytest" in runner and proc.returncode == 5:
                        return "unknown", f"pytest collected no tests at {ref[:12]}"
                    if "Ran 0 tests" in combined:
                        return "unknown", f"unittest found no tests at {ref[:12]}"
                    tail = combined.strip().splitlines()
                    summary = tail[-1][:200] if tail else ""
                    return "failing", f"{runner} failed at {ref[:12]}: {summary}"
            if "Ran 0 tests" in combined:
                return "unknown", f"unittest found no tests at {ref[:12]}"
            tail = combined.strip().splitlines()
            summary = tail[-1][:200] if tail else ""
            return "passing", f"{runner} passed at {ref[:12]}: {summary}"
        finally:
            subprocess.run(["git", "-C", str(repo), "worktree", "remove",
                            "--force", str(worktree)],
                           capture_output=True, text=True)


def scan_repo(repo: str | Path, base: str | None = None,
              commit: str | None = None, run_tests: bool = False,
              timeout: int = 120,
              extra_evidence: list[dict] | None = None
              ) -> tuple[dict | None, list[str]]:
    """Return (case, observations), or (None, observations) if out of scope.

    Scans HEAD by default, ``commit`` if given, and the range
    ``base..target`` if ``base`` is given (otherwise the single target
    commit). With ``run_tests``, executes the suite at the target and
    overlays the target's tests onto the base/parent for fail-to-pass.
    ``extra_evidence`` items are validated and merged into the case.
    """
    if extra_evidence:
        validate_case({"claim": {"statement": "scan", "type": "code_correctness"},
                       "evidence": extra_evidence})
    # Absolutize up front: test execution happens in a temp worktree
    # with a different cwd, so any relative repo/venv path would break
    # there (issue #3). abspath (not resolve) keeps venv symlinks.
    repo = Path(os.path.abspath(Path(repo).expanduser()))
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
    # Only documentation unchanged in the scanned commit/range can be an
    # independent spec; docs written alongside the code cannot.
    preexisting_docs = [d for d in doc_files if d not in changed]
    changed_docs = [d for d in doc_files if d in changed]

    co_changed = bool(code_files and test_files_changed)
    if co_changed:
        observations.append(
            f"Code and tests changed together ({len(code_files)} code, "
            f"{len(test_files_changed)} test file(s)): possible oracle "
            "contamination — a signal, not proof (human TDD and squash "
            "merges look the same; commit author is not generator provenance). "
            "Supply provenance/independent review via --evidence to cure it.")
    if code_files and not test_files_changed:
        observations.append(
            "Code changed with no test files changed"
            + ("; existing tests predate the change." if all_test_files
               else "; the repository has no test files."))
    if test_files_changed and not code_files:
        observations.append("Only test files changed; no code change to contaminate.")

    total_assertions = 0
    weak_count = 0
    boundary: list[str] = []
    for tf in all_test_files:
        content = _show(repo, target, tf)
        total, weak = count_assertions(content)
        total_assertions += total
        weak_count += weak
        for signal in boundary_signals(content):
            if signal not in boundary:
                boundary.append(signal)
    weak_ratio = min(1.0, weak_count / total_assertions) if total_assertions else 1.0
    if all_test_files:
        observations.append(
            f"Assertions in suite: {total_assertions} total, "
            f"{weak_count} weak (ratio {weak_ratio:.2f}).")
    if boundary:
        observations.append(
            f"Boundary evidence in test code: {', '.join(boundary[:8])}.")

    spec_source = None
    spec_ref = None
    if preexisting_docs:
        spec_source = (f"pre-existing repository documentation unchanged in "
                       f"this change ({', '.join(preexisting_docs[:3])}); "
                       "presence only, quality not assessed")
        spec_ref = f"git:{target[:12]}:{preexisting_docs[0]}"
    elif ISSUE_REF.search(message):
        spec_source = "spec/issue reference in commit message"
        spec_ref = f"git:{target[:12]} (commit message)"
    if spec_source:
        observations.append(f"Specification signal: {spec_source}.")
    elif changed_docs:
        observations.append(
            "No independent specification signal: the only documentation "
            f"({', '.join(changed_docs[:3])}) changed in the same "
            "commit/range as the code, so it cannot act as an independent "
            "spec, and the commit message references no issue/spec.")
    else:
        observations.append(
            "No specification signal: no pre-existing README/docs and "
            "no spec/issue reference in the commit message.")

    evidence: list[dict] = []
    if spec_source:
        evidence.append({"type": "specification", "present": True,
                         "source": spec_source, "ref": spec_ref})

    if all_test_files:
        run: dict = {"type": "test_run", "result": "unknown",
                     "weak_assertion_ratio": round(weak_ratio, 4),
                     "ref": f"git:{target[:12]}"}
        if co_changed:
            run["co_changed_with_code"] = True
        if code_files and not test_files_changed:
            run["predates_code_change"] = True
        evidence.append(run)
    elif test_files_changed:
        evidence.append({"type": "test_run", "result": "unknown",
                         "weak_assertion_ratio": 1.0,
                         "ref": f"git:{target[:12]}"})

    if boundary:
        evidence.append({"type": "boundary_coverage", "covered": True,
                         "cases": boundary[:20],
                         "ref": f"git:{target[:12]}"})

    greenfield_na = {
        "type": "fail_to_pass", "result": "not_applicable",
        "not_applicable_reason": "greenfield", "no_parent_commit": True,
        "reason": "initial commit: no parent, no prior implementation",
        "ref": f"git:{target[:12]}",
    }

    if run_tests:
        observations.append(RUN_TESTS_WARNING)
        result, detail = _run_at_ref(repo, target, timeout)
        observations.append(f"Test execution: {detail}")
        for item in evidence:
            if item["type"] == "test_run":
                item["result"] = result
                item["detail"] = detail
        if compare_ref:
            base_result, base_detail = _run_at_ref(repo, compare_ref, timeout)
            observations.append(
                f"Suite at base/parent (additional info): {base_detail}")
            ftp: dict = {"type": "fail_to_pass",
                         "ref": f"git:{compare_ref[:12]}..{target[:12]}"}
            if test_files_changed:
                overlay = {tf: _show(repo, target, tf)
                           for tf in test_files_changed}
                for c in changed:
                    if Path(c).name == "conftest.py":
                        overlay[c] = _show(repo, target, c)
                overlay_result, overlay_detail = _run_at_ref(
                    repo, compare_ref, timeout, overlay=overlay,
                    test_files=test_files_changed)
                observations.append(
                    "Fail-to-pass overlay (target tests on base/parent "
                    f"code): {overlay_detail}")
                if result == "failing":
                    ftp_result = "fails_on_new"
                elif result == "passing" and overlay_result == "failing":
                    ftp_result = "fails_old_passes_new"
                elif result == "passing" and overlay_result == "passing":
                    ftp_result = "passes_on_both"
                else:
                    ftp_result = "unknown"
                ftp["result"] = ftp_result
                ftp["detail"] = (
                    f"overlay of target tests on base/parent: {overlay_result}; "
                    f"target suite: {result}; base/parent suite: {base_result}")
            else:
                if result == "failing":
                    ftp_result = "fails_on_new"
                elif result == "passing" and base_result == "failing":
                    ftp_result = "fails_old_passes_new"
                elif result == "passing" and base_result == "passing":
                    ftp_result = "passes_on_both"
                else:
                    ftp_result = "unknown"
                ftp["result"] = ftp_result
                ftp["detail"] = (f"suite at base/parent: {base_result}; "
                                 f"at target: {result}")
                if ftp_result == "passes_on_both" and code_files \
                        and all_test_files:
                    # Code-only change, unchanged pre-existing tests pass
                    # on both sides: pass-to-pass regression evidence.
                    ftp["regression_evidence"] = True
                    observations.append(
                        "Pass-to-pass regression: unchanged tests pass on "
                        "both sides of a code-only change.")
            evidence.append(ftp)
        else:
            evidence.append(greenfield_na)
    else:
        if compare_ref is None:
            evidence.append(greenfield_na)
            observations.append(
                "Initial commit (no parent): fail-to-pass is not applicable "
                "— there is no old code for a check to fail against.")
        observations.append(
            "Provisional scan: tests were not executed (no --run-tests), so "
            "this verdict is a prompt to collect real evidence, not a CI gate.")

    if extra_evidence:
        evidence.extend(extra_evidence)
        observations.append(
            f"Merged {len(extra_evidence)} external evidence item(s) "
            "supplied via --evidence.")

    if code_files:
        statement = "The changed code is correct, as shown by its tests."
    else:
        statement = "The changed tests correctly check the existing code."
    case = {
        "claim": {
            "statement": statement,
            "type": "code_correctness",
            "scope": "narrow",
            "changed_files": changed,
        },
        "evidence": evidence,
    }
    return case, observations
