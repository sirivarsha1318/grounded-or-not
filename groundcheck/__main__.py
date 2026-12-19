"""Command line entry point.

    python3 -m groundcheck                         # run every example case
    python3 -m groundcheck --case examples/01_supported.json
    python3 -m groundcheck --reference policy.txt --answer reply.txt
    python3 -m groundcheck --json                  # machine-readable output
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .cases import EXAMPLES_DIR, load_all, load_case
from .checker import check, render


def _run_one(name: str, reference: str, answer: str, aliases: dict, as_json: bool) -> dict:
    report = check(reference, answer, aliases=aliases)
    if as_json:
        return {"name": name, **report}
    print("=" * 72)
    print(name)
    print("=" * 72)
    print(render(report))
    print()
    return {"name": name, **report}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="groundcheck", description=__doc__)
    parser.add_argument("--reference", help="path to the reference document")
    parser.add_argument("--answer", help="path to the AI answer to check")
    parser.add_argument("--case", help="path to a JSON case file")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)

    if bool(args.reference) != bool(args.answer):
        parser.error("--reference and --answer must be given together")

    reports = []
    if args.reference:
        reports.append(
            _run_one(
                f"{Path(args.reference).name} vs {Path(args.answer).name}",
                Path(args.reference).read_text(encoding="utf-8"),
                Path(args.answer).read_text(encoding="utf-8"),
                {},
                args.json,
            )
        )
    else:
        cases = [load_case(args.case)] if args.case else load_all(EXAMPLES_DIR)
        if not cases:
            print(f"no case files found in {EXAMPLES_DIR}", file=sys.stderr)
            return 1
        for case in cases:
            reports.append(
                _run_one(
                    case["name"], case["reference"], case["answer"], case["aliases"], args.json
                )
            )

    if args.json:
        print(json.dumps(reports if len(reports) > 1 else reports[0], indent=2))
    return 0


def _main() -> int:
    # Keeps `python3 -m groundcheck | head` from printing a BrokenPipeError
    # traceback over the output.
    import os

    try:
        code = main()
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    raise SystemExit(_main())
