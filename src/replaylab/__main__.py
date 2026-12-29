"""Command line entry: `python -m replaylab matrix|overhead|baseline|live-batch|replay`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .baseline import BASELINE_OPTIONS, baseline_markdown, run_baseline
from .batch import DEFAULT_SEEDS, batch_markdown, run_live_batch
from .benchmarks import measure_overhead, overhead_markdown
from .live import LIVE_OPTIONS
from .ollama import DEFAULT_HOST, OllamaClient, OllamaError
from .runner import POLICIES, load_suite, matrix_markdown, run_matrix
from .trace import TraceFormatError, replay_file


def _parse_seeds(text: str) -> tuple[int, ...]:
    seeds = tuple(int(part.strip()) for part in text.split(",") if part.strip())
    if not seeds:
        raise argparse.ArgumentTypeError("at least one seed is required")
    return seeds


def _replay_command(args: argparse.Namespace) -> int:
    target = Path(args.path)
    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = sorted(path for path in target.rglob("*.json") if path.name != "summary.json")
    else:
        files = []
    if not files:
        print(f"no trace files found at {target}")
        return 2

    reports: list[tuple[Path, dict]] = []
    format_errors = 0
    for path in files:
        try:
            report = replay_file(path)
        except TraceFormatError as exc:
            format_errors += 1
            if args.json:
                print(json.dumps({"path": str(path), "replayed": False, "error": str(exc)}, indent=2))
            else:
                print(f"FORMAT ERROR {path}: {exc}")
            continue
        reports.append((path, report))

    if args.json:
        for path, report in reports:
            print(json.dumps({"path": str(path), **report}, indent=2))
    else:
        print("| Trace | Mode | Case | Policy | Replayed | Verdict matches | Divergence |")
        print("|---|---|---|---|---|---|---|")
        for path, report in reports:
            divergence = report["divergence"]
            if divergence is None:
                where = "-"
            else:
                where = f"{divergence['kind']} at delivery {divergence.get('delivery')} seq {divergence.get('seq')}"
            print(
                f"| {path.name} | {report['mode']} | {report['case_id']} | {report['policy']} | "
                f"{'yes' if report['replayed'] else 'NO'} | {'yes' if report['verdict_matches'] else 'NO'} | {where} |"
            )

    replayed_ok = sum(1 for _, report in reports if report["replayed"])
    verdict_ok = sum(1 for _, report in reports if report["verdict_matches"])
    print(
        f"\n{replayed_ok}/{len(files)} traces replayed identically; "
        f"verdict matches {verdict_ok}/{len(files)}."
    )
    if format_errors == len(files):
        return 2
    return 0 if replayed_ok == len(files) else 1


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

    baseline = sub.add_parser("baseline", help="run the local model structured-output baseline via Ollama")
    baseline.add_argument("--model", default="qwen3:4b")
    baseline.add_argument("--host", default=DEFAULT_HOST)
    baseline.add_argument("--runs", type=int, default=10)
    baseline.add_argument("--warmup", type=int, default=1)
    baseline.add_argument("--think", choices=("off", "on"), default="off")
    baseline.add_argument("--temperature", type=float, default=BASELINE_OPTIONS["temperature"])
    baseline.add_argument("--out", default=None, help="write the raw JSON report to this path")
    baseline.add_argument("--timeout", type=float, default=120.0)

    live_batch = sub.add_parser("live-batch", help="run R01-R08 x policies x seeds through the model-backed agent")
    live_batch.add_argument("--model", default="qwen3:4b")
    live_batch.add_argument("--host", default=DEFAULT_HOST)
    live_batch.add_argument("--suite", default=None)
    live_batch.add_argument("--policy", choices=POLICIES, action="append")
    live_batch.add_argument("--seeds", type=_parse_seeds, default=DEFAULT_SEEDS)
    live_batch.add_argument("--out-dir", default="benchmarks/live-batch")
    live_batch.add_argument("--temperature", type=float, default=LIVE_OPTIONS["temperature"])
    live_batch.add_argument("--think", choices=("off", "on"), default="off")
    live_batch.add_argument("--timeout", type=float, default=180.0)
    live_batch.add_argument("--keep-alive", default="10m")
    live_batch.add_argument("--max-decisions", type=int, default=6)
    live_batch.add_argument("--max-attempts", type=int, default=3)
    live_batch.add_argument("--max-consecutive-outages", type=int, default=3)
    live_batch.add_argument("--quiet", action="store_true", help="do not print per-run progress")

    replay = sub.add_parser("replay", help="replay recorded traces offline and compare verdicts")
    replay.add_argument("path", help="a trace file or a directory of traces")
    replay.add_argument("--json", action="store_true", help="print one JSON report per trace")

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

    if args.cmd == "baseline":
        client = OllamaClient(
            model=args.model,
            host=args.host,
            timeout=args.timeout,
            think=args.think == "on",
        )
        options = {**BASELINE_OPTIONS, "temperature": args.temperature}
        try:
            report = run_baseline(client, runs=args.runs, warmup=args.warmup, options=options)
        except OllamaError as exc:
            print(f"infrastructure error: {exc}")
            return 2
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(report, indent=2, sort_keys=False), encoding="utf-8")
        print(baseline_markdown(report))
        return 0

    if args.cmd == "live-batch":
        suite = load_suite(args.suite)
        policies = tuple(args.policy) if args.policy else POLICIES
        client = OllamaClient(
            model=args.model,
            host=args.host,
            timeout=args.timeout,
            think=args.think == "on",
            keep_alive=args.keep_alive,
        )
        try:
            info = client.model_info()
            version = client.version()
        except OllamaError as exc:
            print(f"infrastructure error: {exc}")
            return 2
        total = len(policies) * len(suite.cases) * len(args.seeds)
        seen = 0

        def progress(entry: dict) -> None:
            nonlocal seen
            seen += 1
            if args.quiet:
                return
            if entry["status"] == "completed":
                state = "PASS" if entry["passed"] else "FAIL"
                print(
                    f"[{seen}/{total}] {entry['run_id']} {state} decisions={entry['decisions']} "
                    f"effects={len(entry['effects_actual'])}/{len(entry['effects_expected'])}",
                    file=sys.stderr,
                    flush=True,
                )
            else:
                print(f"[{seen}/{total}] {entry['run_id']} INFRA {entry['outage']}", file=sys.stderr, flush=True)

        options = {**LIVE_OPTIONS, "temperature": args.temperature}
        report = run_live_batch(
            suite,
            client=client,
            out_dir=args.out_dir,
            model_info={**info, "ollama_version": version},
            policies=policies,
            seeds=args.seeds,
            options=options,
            max_decisions=args.max_decisions,
            max_attempts=args.max_attempts,
            max_consecutive_outages=args.max_consecutive_outages,
            progress=progress,
        )
        print(batch_markdown(report))
        if report["counts"]["not_run"]:
            return 2
        return 1 if report["counts"]["infrastructure_errors"] else 0

    if args.cmd == "replay":
        return _replay_command(args)

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
