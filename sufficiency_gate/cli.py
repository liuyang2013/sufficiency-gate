"""Command-line interface: `sufficiency-gate check|scan`.

Exit codes: 0 supported (or out-of-scope scan / receipt OK),
2 withheld, 3 contradicted, 1 error — including CLI usage errors, so CI
can tell "evidence insufficient" apart from "command written wrong".
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .engine import EXIT_CODES, evaluate, verify_receipt
from .scan import scan_repo


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # usage errors are exit 1, not withheld (2)
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def _render(verdict_dict: dict, observations: list[str] | None = None,
            provisional: bool = False) -> str:
    lines = [f"Verdict: {verdict_dict['verdict'].upper()}"
             + (" (provisional — tests not executed; prompt only, not a CI gate)"
                if provisional else ""),
             f"Claim: {verdict_dict['claim'].get('statement', '(no statement)')}", ""]
    if observations:
        lines.append("Scan observations:")
        lines += [f"  - {o}" for o in observations]
        lines.append("")
    if verdict_dict["findings"]:
        lines.append("Findings:")
        for f in verdict_dict["findings"]:
            lines.append(f"  [{f['rule']}] ({f['severity']}) {f['message']}")
        lines.append("")
    if verdict_dict["missing_evidence"]:
        lines.append("Missing evidence — answer these before claiming:")
        lines += [f"  ? {q}" for q in verdict_dict["missing_evidence"]]
        lines.append("")
    lines.append(f"Receipt: {verdict_dict['receipt']}  (rules {verdict_dict['rules_version']})")
    lines.append("A receipt proves integrity/replay of this judgment, not that the claim is true.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        prog="sufficiency-gate",
        description="Audit whether a claim is warranted by its evidence.")
    parser.add_argument("--version", action="version", version=f"sufficiency-gate {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    p_check = sub.add_parser("check", help="gate a case JSON file")
    p_check.add_argument("case", help="path to case JSON")
    p_check.add_argument("--json", action="store_true", help="machine-readable output")
    p_check.add_argument("--verify-receipt", metavar="RECEIPT",
                         help="verify a receipt against this case and exit (0 ok, 1 mismatch)")
    p_check.add_argument("--claimed-verdict", metavar="VERDICT",
                         choices=["supported", "contradicted", "withheld"],
                         help="with --verify-receipt: the verdict the receipt is "
                              "claimed to prove; must match the recomputed verdict")

    p_scan = sub.add_parser("scan", help="extract a case from a git repo and gate it")
    p_scan.add_argument("--repo", default=".", help="path to git repository (default: .)")
    p_scan.add_argument("--base", default=None,
                        help="base ref; scan base..target instead of the single target commit")
    p_scan.add_argument("--commit", default=None,
                        help="scan this commit instead of HEAD")
    p_scan.add_argument("--run-tests", action="store_true",
                        help="WARNING: EXECUTES the repo's test code (suite at "
                             "target, target tests overlaid on base/parent for "
                             "fail-to-pass). Never run on untrusted code, e.g. "
                             "fork pull requests, without isolation. This is "
                             "the CI mode; without it the verdict is provisional.")
    p_scan.add_argument("--evidence", default=None, metavar="FILE",
                        help="JSON file with external evidence to merge into "
                             "the scan case (a case object, {'evidence': [...]}, "
                             "or a bare list) — e.g. an independent_review with "
                             "recorded provenance to cure a co-change finding")
    p_scan.add_argument("--timeout", type=int, default=120,
                        help="test execution timeout in seconds (default: 120)")
    p_scan.add_argument("--json", action="store_true", help="machine-readable output")

    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
            if args.verify_receipt:
                ok = verify_receipt(case, args.verify_receipt, args.claimed_verdict)
                print("receipt OK" if ok else "receipt MISMATCH")
                return 0 if ok else 1
            verdict = evaluate(case)
            data = verdict.to_dict()
            print(json.dumps(data, indent=2, ensure_ascii=False) if args.json
                  else _render(data))
            return EXIT_CODES[verdict.verdict]

        extra_evidence = None
        if args.evidence:
            payload = json.loads(Path(args.evidence).read_text(encoding="utf-8"))
            if isinstance(payload, list):
                extra_evidence = payload
            elif isinstance(payload, dict) and isinstance(payload.get("evidence"), list):
                extra_evidence = payload["evidence"]
            else:
                raise ValueError("--evidence file must be a list of evidence "
                                 "items or an object with an 'evidence' list")
        case, observations = scan_repo(args.repo, base=args.base,
                                       commit=args.commit,
                                       run_tests=args.run_tests,
                                       timeout=args.timeout,
                                       extra_evidence=extra_evidence)
        if case is None:
            data = {"verdict": "out_of_scope", "scan_observations": observations}
            if args.json:
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                print("Verdict: OUT OF SCOPE (no gated claim)")
                for o in observations:
                    print(f"  - {o}")
            return 0
        verdict = evaluate(case)
        data = verdict.to_dict()
        data["scan_observations"] = observations
        data["provisional"] = not args.run_tests
        data["case"] = case
        print(json.dumps(data, indent=2, ensure_ascii=False) if args.json
              else _render(data, observations, provisional=not args.run_tests))
        return EXIT_CODES[verdict.verdict]
    except Exception as exc:  # schema, IO, JSON, git failures: all exit 1
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
