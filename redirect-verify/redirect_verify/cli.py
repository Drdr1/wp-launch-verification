from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from .checker import Checker
from .loader import find_conflicts, load_csv, load_keep_list, load_redirection_json
from .model import GONE, KEEP, REDIRECT
from .roundtrip import compare


def _load(map_file: str):
    return load_csv(map_file) if map_file.lower().endswith(".csv") else load_redirection_json(map_file)


def cmd_check(args) -> int:
    rules, skipped = _load(args.map)
    if args.keep:
        rules += load_keep_list(args.keep)
    hosts = frozenset(h.lower() for h in args.site_host)

    conflicts = find_conflicts(rules, hosts)
    counts = Counter(r.kind for r in rules)
    print(f"Map: {counts[REDIRECT]} redirects, {counts[GONE]} retired, {counts[KEEP]} unchanged; {len(skipped)} need a manual check")
    for line in conflicts:
        print(f"  MAP PROBLEM  {line}")

    checker = Checker(
        args.base,
        site_hosts=hosts,
        timeout=args.timeout,
        workers=args.workers,
        delay=args.delay,
        variants=tuple(v for v in args.variants.split(",") if v),
        expect_indexable=args.expect_indexable,
    )
    result = checker.run(rules, progress=lambda n, total: print(f"  checked {n}/{total}", file=sys.stderr))

    by_check = Counter(f.check for f in result.failures)
    for f in result.failures[: args.show]:
        print(f"  FAIL  {f.source}  [{f.check}]  expected {f.expected}; got {f.actual}")
    if len(result.failures) > args.show:
        print(f"  ... and {len(result.failures) - args.show} more (see the report file)")
    for s in skipped[: args.show]:
        print(f"  MANUAL  {s.source}: {s.reason}")

    if args.report:
        Path(args.report).write_text(
            json.dumps(
                {
                    "base": args.base,
                    "checked": result.checked,
                    "failures": [f.as_dict() for f in result.failures],
                    "map_problems": conflicts,
                    "manual": [s.__dict__ for s in skipped],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        with Path(args.report).with_suffix(".csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["source", "kind", "check", "expected", "actual"])
            for f in result.failures:
                writer.writerow([f.source, f.kind, f.check, f.expected, f.actual])

    failed = len(result.failures) + len(conflicts)
    summary = ", ".join(f"{n} {name}" for name, n in by_check.most_common()) or "none"
    print(f"Checked {result.checked} URLs against {args.base}: {len(result.failures)} failures ({summary}), {len(conflicts)} map problems")
    print("RESULT: PASS" if failed == 0 else "RESULT: FAIL")
    return 0 if failed == 0 else 1


def cmd_roundtrip(args) -> int:
    intended, _ = _load(args.source)
    actual, _ = _load(args.export)
    diff = compare(intended, actual)
    for name in ("missing", "extra", "changed"):
        for line in diff[name][: args.show]:
            print(f"  {name.upper()}  {line}")
    total = sum(len(v) for v in diff.values())
    print(f"Intended {len(intended)} rules, loaded {len(actual)}: {len(diff['missing'])} missing, {len(diff['extra'])} extra, {len(diff['changed'])} changed")
    print("RESULT: PASS" if total == 0 else "RESULT: FAIL")
    return 0 if total == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="redirect-verify", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="request every URL in the map and verify the answer")
    check.add_argument("--map", required=True, help="Redirection export (.json) or a source,code,target .csv")
    check.add_argument("--keep", help="text file of URLs that keep their address (one per line)")
    check.add_argument("--base", required=True, help="site to test, e.g. https://staging.example.com")
    check.add_argument("--site-host", action="append", default=[], help="production hostname used inside the map (repeatable)")
    check.add_argument("--variants", default="slash,query", help="extra forms of each URL to test: slash,query (empty for none)")
    check.add_argument("--expect-indexable", action="store_true", help="fail unchanged pages that carry noindex (use after launch)")
    check.add_argument("--workers", type=int, default=8)
    check.add_argument("--delay", type=float, default=0.0, help="seconds between requests, to be gentle on a live site")
    check.add_argument("--timeout", type=float, default=15.0)
    check.add_argument("--report", help="write full results to this .json file (and a .csv beside it)")
    check.add_argument("--show", type=int, default=25, help="how many failures to print")
    check.set_defaults(func=cmd_check)

    rt = sub.add_parser("roundtrip", help="compare the intended map with the plugin's export after import")
    rt.add_argument("--source", required=True)
    rt.add_argument("--export", required=True)
    rt.add_argument("--show", type=int, default=25)
    rt.set_defaults(func=cmd_roundtrip)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
