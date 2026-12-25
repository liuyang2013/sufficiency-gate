"""Command-line interface: `sufficiency-gate check|scan`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .engine import EXIT_CODES, evaluate, verify_receipt
from .scan import scan_repo


def _render(verdict_dict: dict, observations: list[str] | None = None) -> str:
    lines = [f"Verdict: {verdict_dict['verdict'].upper()}",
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
    parser = argparse.ArgumentParser(
        prog="sufficiency-gate",
        description="Audit whether a claim is warranted by its evidence.")
    parser.add_argument("--version", action="version", version=f"sufficiency-gate {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="gate a case JSON file")
    p_check.add_argument("case", help="path to case JSON")
    p_check.add_argument("--json", action="store_true", help="machine-readable output")
    p_check.add_argument("--verify-receipt", metavar="RECEIPT",
                         help="verify a receipt against this case and exit (0 ok, 1 mismatch)")

    p_scan = sub.add_parser("scan", help="extract a case from a git repo and gate it")
    p_scan.add_argument("--repo", default=".", help="path to git repository (default: .)")
    p_scan.add_argument("--base", default=None, help="base ref; scan base..HEAD instead of HEAD")
    p_scan.add_argument("--json", action="store_true", help="machine-readable output")

    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
            if args.verify_receipt:
                ok = verify_receipt(case, args.verify_receipt)
                print("receipt OK" if ok else "receipt MISMATCH")
                return 0 if ok else 1
            verdict = evaluate(case)
            observations = None
        else:
            case, observations = scan_repo(args.repo, args.base)
            verdict = evaluate(case)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # git failures etc.
        print(f"error: {exc}", file=sys.stderr)
        return 1

    data = verdict.to_dict()
    if observations is not None:
        data["scan_observations"] = observations
        data["case"] = case
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json
          else _render(data, observations))
    return EXIT_CODES[verdict.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
