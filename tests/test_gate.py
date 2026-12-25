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

from sufficiency_gate import evaluate, verify_receipt  # noqa: E402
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
            self.assertTrue(any("same commit" in o for o in observations))
            self.assertEqual(evaluate(case).verdict, "withheld")


if __name__ == "__main__":
    unittest.main()
