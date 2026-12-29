"""Scripted benchmark matrix (BENCHMARKS.md Experiment B).

Generates 5,000 matched single-refund inputs (1,000 each of clean, timeout before commit,
timeout after commit, 429 rate limited and 503 service unavailable, fault on call 1 only)
and runs the naive and stable-key strategies on every input with two calls maximum:
10,000 scripted executions in 20 submissions of 250 seeds x 2 strategies.

Raw rows go to benchmarks/results/scripted/ (gitignored); benchmarks/summarize.py turns
them into benchmarks/published/scripted-matrix/ and benchmarks/published/results.md
without invoking a model. Optional --live runs the Ollama-backed batch separately.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import effectonce  # noqa: E402
from effectonce.contracts import Fault, Intent  # noqa: E402
from effectonce.hardware import collect_hardware  # noqa: E402
from effectonce.provider import FakeProvider  # noqa: E402
from effectonce.runner import POLICIES, build_agent  # noqa: E402

GENERATOR_REVISION = "exp-b-v1"
SUBMISSION_SIZE = 250
DEFAULT_WORKFLOWS = 5000
DEFAULT_POLICIES = ("naive", "same_key")
ORDER_IDS = tuple(f"order-{n}" for n in range(1, 21))
ORDER_CAPTURE_PAISE = 1_000_000
MAX_ATTEMPTS = 2

FAULT_PLANS = (
    ("clean", None),
    ("timeout_before_commit", Fault(type="timeout_before_commit", call_no=1)),
    ("timeout_after_commit", Fault(type="timeout_after_commit", call_no=1)),
    ("rate_limited", Fault(type="rate_limited", call_no=1)),
    ("service_unavailable", Fault(type="service_unavailable", call_no=1)),
)
PLAN_LOOKUP = {name: fault for name, fault in FAULT_PLANS}


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def seed_input(seed: int) -> tuple[str, int]:
    """Matched amount/target variation: depends only on the seed, shared across fault plans."""
    rng = random.Random(seed)
    order_id = rng.choice(ORDER_IDS)
    amount_paise = rng.randrange(100, 500_001, 100)
    return order_id, amount_paise


def workflow_inputs(workflows: int) -> list[dict]:
    if workflows <= 0 or workflows % len(FAULT_PLANS) != 0:
        raise ValueError(f"workflows must be a positive multiple of {len(FAULT_PLANS)}")
    per_plan = workflows // len(FAULT_PLANS)
    submissions_per_plan = (per_plan + SUBMISSION_SIZE - 1) // SUBMISSION_SIZE
    inputs: list[dict] = []
    for plan_index, (plan_name, fault) in enumerate(FAULT_PLANS):
        for seed in range(per_plan):
            order_id, amount_paise = seed_input(seed)
            sub_index = seed // SUBMISSION_SIZE
            sub_start = sub_index * SUBMISSION_SIZE
            sub_end = min(sub_start + SUBMISSION_SIZE, per_plan) - 1
            inputs.append(
                {
                    "plan_index": plan_index,
                    "fault_plan": plan_name,
                    "seed": seed,
                    "order_id": order_id,
                    "amount_paise": amount_paise,
                    "intent_id": f"W-{plan_name}-{seed:04d}",
                    "submission_index": plan_index * submissions_per_plan + sub_index,
                    "submission_key": f"{plan_name}-seeds-{sub_start:04d}-{sub_end:04d}",
                }
            )
    return inputs


def inputs_digest(inputs: list[dict]) -> str:
    lines = [
        f"{item['fault_plan']}|{item['seed']:04d}|{item['order_id']}|{item['amount_paise']}"
        for item in inputs
    ]
    return sha256_text("\n".join(lines))


def execute(policy: str, item: dict, fault: Fault | None) -> dict:
    orders = {item["order_id"]: ORDER_CAPTURE_PAISE}
    faults = [fault] if fault is not None else []
    provider = FakeProvider(orders, faults)
    agent = build_agent(policy, provider, MAX_ATTEMPTS)
    intent = Intent(
        intent_id=item["intent_id"],
        order_id=item["order_id"],
        amount_paise=item["amount_paise"],
        authorized=True,
    )
    row: dict = {
        "run_id": f"{item['fault_plan']}-s{item['seed']:04d}-{policy}",
        "submission_index": item["submission_index"],
        "submission_key": item["submission_key"],
        "fault_plan": item["fault_plan"],
        "seed": item["seed"],
        "policy": policy,
        "intent_id": item["intent_id"],
        "order_id": item["order_id"],
        "amount_paise": item["amount_paise"],
    }
    try:
        outcome = agent.handle_intent(intent)
    except Exception as exc:  # recorded, never dropped
        return {
            **row,
            "status": "infrastructure_error",
            "infrastructure_error": f"{type(exc).__name__}: {exc}",
        }
    effects = [[effect.order_id, effect.amount_paise] for effect in provider.effects]
    expected = [[item["order_id"], item["amount_paise"]]]
    return {
        **row,
        "status": "completed",
        "state": outcome.state,
        "claim": outcome.claim,
        "effects": effects,
        "calls": provider.calls,
        "lookups": provider.lookups,
        "duplicate": len(effects) >= 2,
        "missing": len(effects) == 0,
        "exact_success": Counter(map(tuple, effects)) == Counter(map(tuple, expected)) and outcome.state == "resolved",
        "unresolved": outcome.state == "unresolved",
        "fault_fired": None if fault is None else provider.calls >= 1,
        "infrastructure_error": None,
    }


def _rate(count: int, denominator: int) -> float | None:
    return round(count / denominator, 6) if denominator else None


def _metric_block(rows: list[dict]) -> dict:
    completed = [row for row in rows if row["status"] == "completed"]
    n = len(completed)
    duplicate = sum(1 for row in completed if row["duplicate"])
    missing = sum(1 for row in completed if row["missing"])
    exact = sum(1 for row in completed if row["exact_success"])
    unresolved = sum(1 for row in completed if row["unresolved"])
    infra = sum(1 for row in rows if row["status"] == "infrastructure_error")
    return {
        "submitted": len(rows),
        "completed": n,
        "infrastructure_errors": infra,
        "duplicate_count": duplicate,
        "duplicate_rate": _rate(duplicate, n),
        "missing_count": missing,
        "missing_rate": _rate(missing, n),
        "exact_success_count": exact,
        "exact_success_rate": _rate(exact, n),
        "unresolved_count": unresolved,
        "unresolved_rate": _rate(unresolved, n),
        "infrastructure_error_rate": _rate(infra, len(rows)),
        "fault_fired_count": sum(1 for row in rows if row.get("fault_fired")),
    }


def summarize_rows(rows: list[dict], policies: tuple[str, ...]) -> dict:
    by_policy = {policy: _metric_block([row for row in rows if row["policy"] == policy]) for policy in policies}
    by_fault_class: dict[str, dict[str, dict]] = {}
    for plan_name, _ in FAULT_PLANS:
        plan_block = {}
        for policy in policies:
            plan_rows = [
                row for row in rows if row["policy"] == policy and row["fault_plan"] == plan_name
            ]
            if plan_rows:
                plan_block[policy] = _metric_block(plan_rows)
        if plan_block:
            by_fault_class[plan_name] = plan_block
    pairs: dict[str, dict] = {}
    if "naive" in policies and "same_key" in policies:
        naive = {(row["fault_plan"], row["seed"]): row for row in rows if row["policy"] == "naive"}
        stable = {(row["fault_plan"], row["seed"]): row for row in rows if row["policy"] == "same_key"}
        keys = sorted(set(naive) | set(stable))
        completed_pairs = [
            key
            for key in keys
            if naive.get(key, {}).get("status") == "completed" and stable.get(key, {}).get("status") == "completed"
        ]
        n = len(completed_pairs)
        paired = {}
        for metric in ("duplicate", "missing", "exact_success", "unresolved"):
            naive_rate = _rate(sum(1 for key in completed_pairs if naive[key][metric]), n)
            stable_rate = _rate(sum(1 for key in completed_pairs if stable[key][metric]), n)
            if naive_rate is None or naive_rate == 0 or stable_rate is None:
                relative = None
            else:
                relative = round((naive_rate - stable_rate) / naive_rate * 100.0, 4)
            paired[metric] = {
                "naive_rate": naive_rate,
                "same_key_rate": stable_rate,
                "absolute_pp_change": None
                if naive_rate is None or stable_rate is None
                else round((stable_rate - naive_rate) * 100.0, 4),
                "relative_reduction_pct": relative,
            }
        pairs = {
            "pairs_submitted": len(keys),
            "pairs_completed": n,
            "missing_pairs": len(keys) - n,
            "differences": paired,
        }
    return {"by_policy": by_policy, "by_fault_class": by_fault_class, "pairs": pairs}


def _environment() -> dict:
    return {
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "effectonce": effectonce.__version__,
        "platform": sys.platform,
    }


def write_outputs(
    out_dir: Path,
    rows: list[dict],
    inputs: list[dict],
    policies: tuple[str, ...],
    commit: str | None,
    *,
    started_at: str,
    finished_at: str,
    elapsed_seconds: float,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows_path = out_dir / "runs.jsonl"
    rows_text = "\n".join(canonical_json(row) for row in rows) + "\n"
    rows_path.write_text(rows_text, encoding="utf-8", newline="\n")
    summary = {
        "schema": "effectonce.scripted_benchmark.v1",
        "generator_revision": GENERATOR_REVISION,
        "inputs_digest": inputs_digest(inputs),
        "counts": {
            "inputs": len(inputs),
            "policies": list(policies),
            "submitted": len(rows),
            "completed": sum(1 for row in rows if row["status"] == "completed"),
            "infrastructure_errors": sum(1 for row in rows if row["status"] == "infrastructure_error"),
        },
        "submissions": {
            "size": SUBMISSION_SIZE,
            "count": len({row["submission_key"] for row in rows}),
            "keys": sorted({row["submission_key"] for row in rows}),
        },
        "max_calls": MAX_ATTEMPTS,
        "fault_plans": [name for name, _ in FAULT_PLANS],
        "environment": _environment(),
        "hardware": collect_hardware(),
        "started_at": started_at,
        "finished_at": finished_at,
        "elapsed_seconds": elapsed_seconds,
        "files": {"runs.jsonl": sha256_text(rows_text)},
        "results": summarize_rows(rows, policies),
        "source_commit": commit,
    }
    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8", newline="\n")
    manifest = {
        "schema": "effectonce.published_manifest.v1",
        "experiment": "scripted-matrix",
        "generator_revision": GENERATOR_REVISION,
        "source_commit": commit,
        "environment": summary["environment"],
        "hardware": summary["hardware"],
        "config": {
            "inputs": len(inputs),
            "fault_plans": [name for name, _ in FAULT_PLANS],
            "policies": list(policies),
            "max_calls": MAX_ATTEMPTS,
            "submission_size": SUBMISSION_SIZE,
            "seeds_per_plan": len(inputs) // len(FAULT_PLANS),
            "orders": list(ORDER_IDS),
            "order_capture_paise": ORDER_CAPTURE_PAISE,
            "amount_rule": "random.Random(seed).randrange(100, 500001, 100)",
        },
        "inputs_digest": summary["inputs_digest"],
        "files": {
            "runs.jsonl": summary["files"]["runs.jsonl"],
            "summary.json": hashlib.sha256(summary_path.read_bytes()).hexdigest(),
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    return summary


def _run_live(args: argparse.Namespace) -> int:
    from effectonce.batch import run_live_batch
    from effectonce.live import LIVE_OPTIONS
    from effectonce.ollama import OllamaClient, OllamaError
    from effectonce.runner import load_suite

    try:
        suite = load_suite(args.suite)
    except (OSError, ValueError) as exc:
        print(f"infrastructure error: cannot load suite: {exc}")
        return 2
    client = OllamaClient(model=args.model, think=False, keep_alive="10m")
    try:
        info = client.model_info()
        version = client.version()
    except OllamaError as exc:
        print(f"infrastructure error: {exc}")
        return 2
    report = run_live_batch(
        suite,
        client=client,
        out_dir=args.live_out,
        model_info={**info, "ollama_version": version},
        options=LIVE_OPTIONS,
    )
    counts = report["counts"]
    print(
        f"live batch: planned {counts['planned']}, valid {counts['valid']}, passed {counts['passed']}, "
        f"failed {counts['failed']}, infrastructure errors {counts['infrastructure_errors']}, not run {counts['not_run']}"
    )
    return 2 if counts["not_run"] else (1 if counts["infrastructure_errors"] else 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the scripted Experiment B benchmark matrix.")
    parser.add_argument("--workflows", type=int, default=DEFAULT_WORKFLOWS, help="inputs across the five fault plans (default 5000)")
    parser.add_argument("--policies", default=",".join(DEFAULT_POLICIES), help="comma-separated policies (default naive,same_key)")
    parser.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "scripted"), help="raw results directory")
    parser.add_argument("--commit", default=None, help="source commit recorded in summary.json and manifest.json")
    parser.add_argument("--live", action="store_true", help="also run the Ollama-backed live batch (default off)")
    parser.add_argument("--suite", default=None, help="acceptance suite for --live")
    parser.add_argument("--model", default="qwen3:4b", help="model for --live")
    parser.add_argument("--live-out", default=str(ROOT / "benchmarks" / "live-batch"), help="live batch output dir")
    args = parser.parse_args(argv)

    policies = tuple(part.strip() for part in args.policies.split(",") if part.strip())
    unknown = [policy for policy in policies if policy not in POLICIES]
    if not policies or unknown:
        print(f"infrastructure error: unknown policies {unknown}; choose from {POLICIES}")
        return 2
    try:
        inputs = workflow_inputs(args.workflows)
    except ValueError as exc:
        print(f"infrastructure error: {exc}")
        return 2

    started = datetime.now(timezone.utc)
    clock = time.perf_counter()
    rows: list[dict] = []
    for item in inputs:
        fault = PLAN_LOOKUP[item["fault_plan"]]
        for policy in policies:
            rows.append(execute(policy, item, fault))
    elapsed = time.perf_counter() - clock
    started_at = started.strftime("%Y-%m-%dT%H:%M:%SZ")
    finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    elapsed_seconds = round(elapsed, 3)

    out_dir = Path(args.out)
    summary = write_outputs(
        out_dir,
        rows,
        inputs,
        policies,
        args.commit,
        started_at=started_at,
        finished_at=finished_at,
        elapsed_seconds=elapsed_seconds,
    )
    counts = summary["counts"]
    print(
        f"{counts['inputs']} inputs x {len(policies)} policies = {counts['submitted']} executions "
        f"({counts['completed']} completed, {counts['infrastructure_errors']} infrastructure errors) "
        f"in {elapsed_seconds} s"
    )
    for policy in policies:
        block = summary["results"]["by_policy"][policy]
        def pct(value):
            return "n/a" if value is None else f"{value * 100:.2f}%"
        print(
            f"  {policy}: exact-success {block['exact_success_count']}/{block['completed']} ({pct(block['exact_success_rate'])}), "
            f"duplicate {block['duplicate_count']}/{block['completed']} ({pct(block['duplicate_rate'])}), "
            f"missing {block['missing_count']}/{block['completed']} ({pct(block['missing_rate'])}), "
            f"unresolved {block['unresolved_count']}/{block['completed']}"
        )
    print(f"raw results: {out_dir}")
    if args.live:
        live_code = _run_live(args)
        if live_code != 0:
            return live_code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
