"""Command line entry: `python -m replaylab matrix` and `python -m replaylab overhead`."""
from __future__ import annotations

import argparse

from .benchmarks import measure_overhead, overhead_markdown
from .runner import POLICIES, load_suite, matrix_markdown, run_matrix


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="replaylab", description="Local refund recovery harness (working name)"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    matrix = sub.add_parser("matrix", help="run the acceptance suite under each policy")
    matrix.add_argument("--suite", default=None, help="path to acceptance.json (default: scenarios/acceptance.json)")
    matrix.add_argument("--policy", choices=POLICIES, action="append", help="limit to one or more policies")
    matrix.add_argument("--max-attempts", type=int, default=3)

    overhead = sub.add_parser("overhead", help="measure in-process instrumentation overhead")
    overhead.add_argument("--calls", type=int, default=10_000)

    args = parser.parse_args(argv)

    if args.cmd == "matrix":
        suite = load_suite(args.suite)
        policies = tuple(args.policy) if args.policy else POLICIES
        results = run_matrix(suite, policies, args.max_attempts)
        print(matrix_markdown(results))
        guard_results = [r for r in results if r.policy == "guard"]
        return 0 if all(r.passed for r in guard_results) else 1

    if args.cmd == "overhead":
        report = measure_overhead(args.calls)
        print(overhead_markdown(report))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
