import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sufficiency_gate import SchemaError, evaluate, verify_receipt  # noqa: E402
from sufficiency_gate.cli import main  # noqa: E402
from sufficiency_gate.scan import scan_repo  # noqa: E402


def good_case():
    return {
        "claim": {"statement": "Synthetic change is correct.",
                  "type": "code_correctness", "code_generated_by": "agent-1"},
        "evidence": [
            {"type": "specification", "present": True, "derived_from_code": False},
            {"type": "test_run", "result": "passing", "generated_by": "human",
             "derived_from_spec": True, "assertion_strength": "strong"},
            {"type": "fail_to_pass", "result": "fails_old_passes_new",
             "check_generated_independently": True},
            {"type": "boundary_coverage", "covered": True},
        ],
    }


class EngineTests(unittest.TestCase):
    def test_supported(self):
        self.assertEqual(evaluate(good_case()).verdict, "supported")

    def test_same_source_withheld(self):
        case = good_case()
        case["evidence"][1] = {"type": "test_run", "result": "passing",
                               "generated_by": "agent-1", "same_session_as_code": True}
        case["evidence"].pop(2)
        v = evaluate(case)
        self.assertEqual(v.verdict, "withheld")
        self.assertTrue(any(f.rule == "SG-IND-01" for f in v.findings))
        self.assertTrue(v.missing_evidence)

    def test_missing_spec_withheld(self):
        case = good_case()
        case["evidence"].pop(0)
        self.assertEqual(evaluate(case).verdict, "withheld")

    def test_failing_tests_contradicted(self):
        case = good_case()
        case["evidence"][1]["result"] = "failing"
        self.assertEqual(evaluate(case).verdict, "contradicted")

    def test_contradiction_beats_missing(self):
        case = good_case()
        case["evidence"].pop(0)
        case["evidence"][0]["result"] = "failing"
        self.assertEqual(evaluate(case).verdict, "contradicted")

    def test_receipt_tamper_detection(self):
        case = good_case()
        receipt = evaluate(case).receipt
        self.assertTrue(verify_receipt(case, receipt))
        tampered = copy.deepcopy(case)
        tampered["evidence"][1]["result"] = "failing"
        self.assertFalse(verify_receipt(tampered, receipt))

    def test_deterministic(self):
        self.assertEqual(evaluate(good_case()).receipt, evaluate(good_case()).receipt)


class CliTests(unittest.TestCase):
    def _run(self, case):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(case, fh)
            path = fh.name
        with contextlib.redirect_stdout(io.StringIO()):
            return main(["check", path, "--json"])

    def test_exit_codes(self):
        self.assertEqual(self._run(good_case()), 0)
        case = good_case(); case["evidence"].pop(0)
        self.assertEqual(self._run(case), 2)
        case = good_case(); case["evidence"][1]["result"] = "failing"
        self.assertEqual(self._run(case), 3)

    def test_examples_exist_and_run(self):
        expected = {"supported.json": 0, "withheld-same-source.json": 2,
                    "contradicted.json": 3, "withheld-missing-spec.json": 2}
        for name, code in expected.items():
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["check", str(ROOT / "examples" / name), "--json"]), code, name)


class ScanTests(unittest.TestCase):
    def test_scan_temp_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(["git", "-C", tmp, *args], check=True,
                               capture_output=True, text=True)
            git("init", "-q")
            git("config", "user.email", "test@example.invalid")
            git("config", "user.name", "Tester")
            (repo / "mod.py").write_text("def f(x):\n    return x + 1\n")
            (repo / "test_mod.py").write_text(
                "from mod import f\n\ndef test_f():\n    assert f(1) is not None\n")
            git("add", "-A")
            git("commit", "-qm", "add mod and tests")
            case, observations = scan_repo(repo)
            self.assertTrue(any("changed together" in o for o in observations))
            self.assertEqual(evaluate(case).verdict, "withheld")


def _git_repo(tmp, files_commits):
    """files_commits: list of ( {path: content}, message ). Returns repo Path."""
    repo = Path(tmp)
    def git(*args):
        subprocess.run(["git", "-C", tmp, *args], check=True,
                       capture_output=True, text=True)
    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Tester")
    for files, message in files_commits:
        for name, content in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        git("add", "-A")
        git("commit", "-qm", message)
    return repo


STRONG_TESTS = (
    "import unittest\n"
    "from mod import f\n\n"
    "class TestF(unittest.TestCase):\n"
    "    def test_basic(self):\n"
    "        self.assertEqual(f(1), 2)\n"
    "        self.assertEqual(f(2), 3)\n"
    "    def test_empty_and_zero(self):\n"
    "        self.assertEqual(f(0), 1)\n"
    "    def test_negative_invalid(self):\n"
    "        self.assertEqual(f(-1), 0)\n"
)


class AggregationTests(unittest.TestCase):
    """Finding 3: all evidence counts, not just the first of each type."""

    def test_appended_failing_run_contradicts(self):
        case = good_case()
        case["evidence"].append({"type": "test_run", "result": "failing",
                                  "generated_by": "human"})
        self.assertEqual(evaluate(case).verdict, "contradicted")

    def test_independent_spec_after_derived_spec_satisfies(self):
        case = good_case()
        case["evidence"].insert(0, {"type": "specification", "present": True,
                                     "derived_from_code": True})
        self.assertEqual(evaluate(case).verdict, "supported")

    def test_lowest_mutation_score_governs(self):
        case = good_case()
        case["evidence"].append({"type": "mutation", "score": 0.95})
        case["evidence"].append({"type": "mutation", "score": 0.1})
        self.assertEqual(evaluate(case).verdict, "contradicted")


class IndependenceBypassTests(unittest.TestCase):
    """Finding 4: self-declared independence cannot contradict provenance."""

    def _same_session_case(self):
        case = good_case()
        case["evidence"][1] = {"type": "test_run", "result": "passing",
                               "generated_by": "agent-1",
                               "same_session_as_code": True,
                               "derived_from_spec": True,
                               "assertion_strength": "strong"}
        return case

    def test_derived_from_spec_does_not_cure_same_session(self):
        case = self._same_session_case()
        case["evidence"].pop(2)  # no fail-to-pass oracle
        v = evaluate(case)
        self.assertEqual(v.verdict, "withheld")
        self.assertTrue(any(f.rule == "SG-IND-01" for f in v.findings))

    def test_same_session_fail_to_pass_is_not_independent_oracle(self):
        case = self._same_session_case()
        case["evidence"][2] = {"type": "fail_to_pass",
                               "result": "fails_old_passes_new",
                               "check_generated_independently": True,
                               "generated_by": "agent-1",
                               "same_session_as_code": True}
        self.assertEqual(evaluate(case).verdict, "withheld")

    def test_same_session_review_is_not_independent_oracle(self):
        case = self._same_session_case()
        case["evidence"].pop(2)
        case["evidence"].append({"type": "independent_review",
                                  "result": "approves",
                                  "reviewer": "agent-1",
                                  "same_session_as_code": True})
        self.assertEqual(evaluate(case).verdict, "withheld")

    def test_genuinely_independent_review_counts(self):
        case = self._same_session_case()
        case["evidence"][2] = {"type": "fail_to_pass",
                               "result": "fails_old_passes_new",
                               "generated_by": "agent-1",
                               "same_session_as_code": True}
        case["evidence"].append({"type": "independent_review",
                                  "result": "approves",
                                  "reviewer": "human-reviewer"})
        self.assertEqual(evaluate(case).verdict, "supported")


class SchemaTests(unittest.TestCase):
    """Finding 5: strict schema, clear errors."""

    def test_bad_cases_rejected(self):
        bad = []
        case = good_case(); case["verdict"] = "supported"; bad.append(case)
        case = good_case(); case["evidence"][0]["bogus"] = 1; bad.append(case)
        case = good_case()
        case["evidence"].append({"type": "mutation", "score": 1.7}); bad.append(case)
        case = good_case()
        case["evidence"].append({"type": "mutation", "score": "0.9"}); bad.append(case)
        case = good_case(); case["evidence"][3]["covered"] = "false"; bad.append(case)
        case = good_case(); case["evidence"][1]["result"] = "green"; bad.append(case)
        case = good_case(); case["evidence"][1]["same_session_as_code"] = "yes"
        bad.append(case)
        case = good_case(); del case["claim"]["statement"]; bad.append(case)
        case = good_case()
        case["evidence"].append({"type": "vibes", "result": "passing"}); bad.append(case)
        for i, case in enumerate(bad):
            with self.assertRaises(SchemaError, msg=f"bad case {i}"):
                evaluate(case)

    def test_schema_error_cli_exit_1(self):
        case = good_case(); case["verdict"] = "supported"
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(case, fh); path = fh.name
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["check", path]), 1)


class ClaimTypeAndGreenfieldTests(unittest.TestCase):
    """Finding 8: claim.type judged; greenfield fail-to-pass NA."""

    def test_unsupported_claim_type_withheld(self):
        case = good_case()
        case["claim"]["type"] = "aesthetic_judgment"
        case["claim"]["statement"] = "The README translation is beautiful."
        v = evaluate(case)
        self.assertEqual(v.verdict, "withheld")
        self.assertTrue(any(f.rule == "SG-CLAIM-01" for f in v.findings))

    def test_greenfield_na_with_independent_spec_and_tests(self):
        case = good_case()
        case["evidence"][2] = {"type": "fail_to_pass",
                               "result": "not_applicable",
                               "reason": "greenfield: no old code exists"}
        self.assertEqual(evaluate(case).verdict, "supported")

    def test_greenfield_na_without_independent_tests_withheld(self):
        case = good_case()
        case["evidence"][1] = {"type": "test_run", "result": "passing",
                               "generated_by": "agent-1",
                               "same_session_as_code": True}
        case["evidence"][2] = {"type": "fail_to_pass",
                               "result": "not_applicable",
                               "reason": "greenfield"}
        self.assertEqual(evaluate(case).verdict, "withheld")


class ReceiptBindingTests(unittest.TestCase):
    """Finding 7: receipt binds the verdict."""

    def test_claimed_verdict_must_match(self):
        case = good_case(); case["evidence"].pop(0)  # withheld
        receipt = evaluate(case).receipt
        self.assertTrue(verify_receipt(case, receipt, "withheld"))
        self.assertFalse(verify_receipt(case, receipt, "supported"))

    def test_verdict_field_in_case_rejected(self):
        case = good_case(); case["verdict"] = "contradicted"
        with self.assertRaises(SchemaError):
            evaluate(case)
        self.assertFalse(verify_receipt(case, evaluate(good_case()).receipt))


class WeakAssertionRatioTests(unittest.TestCase):
    """Finding 9: proportion-based weakness."""

    def test_minority_weak_is_not_weak(self):
        case = good_case()
        case["evidence"][1]["weak_assertion_ratio"] = 0.1
        self.assertEqual(evaluate(case).verdict, "supported")

    def test_majority_weak_is_weak(self):
        case = good_case()
        case["evidence"][1]["weak_assertion_ratio"] = 0.9
        v = evaluate(case)
        self.assertEqual(v.verdict, "withheld")
        self.assertTrue(any(f.rule == "SG-WEAK-01" for f in v.findings))


class CliExitCodeTests(unittest.TestCase):
    """Finding 6: usage errors exit 1, not withheld's 2."""

    def test_usage_error_exit_1(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["bogus-command"])
        self.assertEqual(ctx.exception.code, 1)

    def test_missing_argument_exit_1(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["check"])
        self.assertEqual(ctx.exception.code, 1)


class ScanFixTests(unittest.TestCase):
    """Findings 1, 2, 10: scan behaviour."""

    def test_clean_repo_reaches_supported_with_run_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec: f(x) returns x + 1.\n",
                  "test_mod.py": STRONG_TESTS}, "spec and tests first"),
                ({"mod.py": "def f(x):\n    return x + 1\n"}, "implement f"),
            ])
            case, observations = scan_repo(repo, run_tests=True)
            self.assertIsNotNone(case)
            v = evaluate(case)
            self.assertEqual(v.verdict, "supported", observations + [f.message for f in v.findings])

    def test_failing_tests_contradicted_with_run_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec\n", "test_mod.py": STRONG_TESTS,
                  "mod.py": "def f(x):\n    return x + 1\n"}, "initial"),
                ({"mod.py": "def f(x):\n    return x + 2\n"}, "break f"),
            ])
            case, _ = scan_repo(repo, run_tests=True)
            self.assertEqual(evaluate(case).verdict, "contradicted")

    def test_test_only_change_no_independence_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec\n",
                  "mod.py": "def f(x):\n    return x + 1\n"}, "code"),
                ({"test_mod.py": STRONG_TESTS}, "add tests"),
            ])
            case, observations = scan_repo(repo, run_tests=True)
            v = evaluate(case)
            self.assertFalse(any(f.rule == "SG-IND-01" and f.severity == "missing"
                                 for f in v.findings))
            self.assertTrue(any("Only test files" in o for o in observations))

    def test_co_change_is_signal_not_author_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec\n", "mod.py": "def f(x):\n    return x + 1\n",
                  "test_mod.py": STRONG_TESTS}, "all at once"),
            ])
            case, observations = scan_repo(repo)
            run = [e for e in case["evidence"] if e["type"] == "test_run"][0]
            self.assertNotIn("generated_by", run)
            self.assertNotIn("same_session_as_code", run)
            self.assertTrue(run.get("co_changed_with_code"))
            self.assertTrue(any("possible oracle contamination" in o
                                for o in observations))
            v = evaluate(case)
            ind = [f for f in v.findings if f.rule == "SG-IND-01"]
            self.assertTrue(ind and "possible" in ind[0].message)

    def test_docs_in_repo_satisfy_spec_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Tool\n", "docs/rules.md": "# Rules\n",
                  "mod.py": "def f(x):\n    return x + 1\n",
                  "test_mod.py": STRONG_TESTS}, "initial"),
            ])
            case, _ = scan_repo(repo)
            v = evaluate(case)
            self.assertFalse(any(f.rule == "SG-SPEC-01" for f in v.findings))

    def test_packaging_only_commit_out_of_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"mod.py": "def f(x):\n    return x + 1\n"}, "code"),
                ({"README.md": "# Tool\n", "data.csv": "a,b\n1,2\n"},
                 "packaging and docs"),
            ])
            case, observations = scan_repo(repo)
            self.assertIsNone(case)
            self.assertTrue(any("no gated claim" in o for o in observations))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["scan", "--repo", str(repo)])
            self.assertEqual(code, 0)
            self.assertIn("OUT OF SCOPE", out.getvalue())

    def test_scan_historical_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec\n", "test_mod.py": STRONG_TESTS},
                 "spec and tests"),
                ({"mod.py": "def f(x):\n    return x + 1\n"}, "implement"),
                ({"README.md": "# Spec v2\n"}, "docs only"),
            ])
            case, _ = scan_repo(repo, commit="HEAD~1", run_tests=True)
            self.assertIsNotNone(case)
            self.assertEqual(evaluate(case).verdict, "supported")

    def test_provisional_flag_without_run_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec\n", "mod.py": "def f(x):\n    return x + 1\n",
                  "test_mod.py": STRONG_TESTS}, "initial"),
            ])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                main(["scan", "--repo", str(repo), "--json"])
            data = json.loads(out.getvalue())
            self.assertTrue(data["provisional"])

    def test_one_bare_assert_among_many_not_weak(self):
        tests = STRONG_TESTS + (
            "\nclass TestMore(unittest.TestCase):\n"
            "    def test_more(self):\n"
            "        result = f(3)\n"
            "        assert result\n"
            "        self.assertEqual(result, 4)\n"
            "        self.assertEqual(f(4), 5)\n"
            "        self.assertEqual(f(5), 6)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = _git_repo(tmp, [
                ({"README.md": "# Spec\n", "test_mod.py": tests}, "tests"),
                ({"mod.py": "def f(x):\n    return x + 1\n"}, "implement"),
            ])
            case, _ = scan_repo(repo, run_tests=True)
            run = [e for e in case["evidence"] if e["type"] == "test_run"][0]
            self.assertLessEqual(run["weak_assertion_ratio"], 0.5)
            self.assertEqual(evaluate(case).verdict, "supported")


if __name__ == "__main__":
    unittest.main()
