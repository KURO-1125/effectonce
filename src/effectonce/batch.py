"""Live batch: every case, policy and seed through the model-backed agent, saving every trace."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from .contracts import AcceptanceSuite
from .hardware import collect_hardware
from .live import LIVE_OPTIONS, MAX_DECISIONS, ModelOutage, OllamaDecisionSource
from .ollama import OllamaClient, OllamaError
from .runner import POLICIES
from .trace import make_live_trace, save_trace

BATCH_SCHEMA = "effectonce.live_batch.v1"
DEFAULT_SEEDS = (1, 2, 3, 4, 5)
DELIVERY_STATUSES = ("finished", "invalid_output", "unknown_intent", "policy_violation", "decision_cap")


def run_id(case_id: str, policy: str, seed: int) -> str:
    return f"{case_id}-{policy}-s{seed}"


def _latency_summary(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    n = len(ordered)

    def pick(q: float) -> float:
        return ordered[max(0, min(n - 1, int(round(q * (n - 1)))))]  # type: ignore[union-attr]

    return {
        "min_ms": round(ordered[0], 2),
        "p50_ms": round(pick(0.5), 2),
        "p95_ms": round(pick(0.95), 2),
        "max_ms": round(ordered[-1], 2),
        "mean_ms": round(sum(ordered) / n, 2),
    }


def _effect_balance(actual_pairs: list, expected_pairs: list) -> tuple[int, int]:
    actual = Counter(tuple(pair) for pair in actual_pairs)
    expected = Counter(tuple(pair) for pair in expected_pairs)
    return sum((actual - expected).values()), sum((expected - actual).values())


def run_live_batch(
    suite: AcceptanceSuite,
    *,
    client: OllamaClient,
    out_dir: str | Path,
    model_info: dict[str, Any] | None = None,
    policies: Sequence[str] = POLICIES,
    seeds: Sequence[int] = DEFAULT_SEEDS,
    options: dict[str, Any] | None = None,
    max_decisions: int = MAX_DECISIONS,
    max_attempts: int = 3,
    max_consecutive_outages: int = 3,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    out_root = Path(out_dir)
    (out_root / "traces").mkdir(parents=True, exist_ok=True)
    base_options = dict(LIVE_OPTIONS if options is None else options)
    policies = tuple(policies)
    seeds = tuple(seeds)
    if model_info is None:
        model_info = client.model_info()
    try:
        ollama_version: str | None = client.version()
    except OllamaError:
        ollama_version = None

    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    planned = len(policies) * len(suite.cases) * len(seeds)
    runs: list[dict[str, Any]] = []
    latencies: list[float] = []
    output_tokens = 0
    aborted_early: str | None = None
    consecutive_outages = 0

    for policy in policies:
        if aborted_early:
            break
        for case in suite.cases:
            if aborted_early:
                break
            for seed in seeds:
                rid = run_id(case.id, policy, seed)
                run_options = {**base_options, "seed": seed}
                source = OllamaDecisionSource(client, run_options)
                try:
                    trace = make_live_trace(
                        case,
                        policy,
                        suite.orders,
                        source,
                        seed=seed,
                        model=model_info,
                        options=run_options,
                        max_decisions=max_decisions,
                        max_attempts=max_attempts,
                    )
                except ModelOutage as exc:
                    consecutive_outages += 1
                    entry: dict[str, Any] = {
                        "run_id": rid,
                        "case_id": case.id,
                        "policy": policy,
                        "seed": seed,
                        "status": "infrastructure_error",
                        "outage": str(exc),
                        "cause": type(exc.cause).__name__,
                        "trace": None,
                    }
                    runs.append(entry)
                    if progress:
                        progress(entry)
                    if consecutive_outages >= max_consecutive_outages:
                        aborted_early = f"{consecutive_outages} consecutive model outages; last: {exc}"
                        break
                    continue
                consecutive_outages = 0
                trace_rel = f"traces/{rid}.json"
                save_trace(trace, out_root / trace_rel)
                result = trace["result"]
                steps = [step for delivery in trace["deliveries"] for step in delivery["steps"]]
                latencies.extend(float(step.get("latency_ms") or 0.0) for step in steps)
                output_tokens += sum(int(step.get("output_tokens") or 0) for step in steps)
                entry = {
                    "run_id": rid,
                    "case_id": case.id,
                    "policy": policy,
                    "seed": seed,
                    "status": "completed",
                    "passed": result["passed"],
                    "checks_failed": result["checks_failed"],
                    "effects_actual": result["effects_actual"],
                    "effects_expected": result["effects_expected"],
                    "claims": result["claims"],
                    "expected_claims": result["expected_claims"],
                    "provider_calls": result["provider_calls"],
                    "lookups": result["lookups"],
                    "callbacks": result["callbacks"],
                    "delivery_statuses": [delivery["status"] for delivery in trace["deliveries"]],
                    "decisions": len(steps),
                    "trace": trace_rel,
                }
                runs.append(entry)
                if progress:
                    progress(entry)

    finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    completed = [run for run in runs if run["status"] == "completed"]
    infra = [run for run in runs if run["status"] == "infrastructure_error"]

    counts = {
        "planned": planned,
        "attempted": len(runs),
        "valid": len(completed),
        "passed": sum(1 for run in completed if run["passed"]),
        "failed": sum(1 for run in completed if not run["passed"]),
        "infrastructure_errors": len(infra),
        "not_run": planned - len(runs),
    }

    by_policy: dict[str, dict[str, Any]] = {}
    for policy in policies:
        planned_policy = len(suite.cases) * len(seeds)
        rows = [run for run in runs if run["policy"] == policy]
        done = [run for run in rows if run["status"] == "completed"]
        extra_effects = 0
        missing_effects = 0
        statuses: Counter[str] = Counter()
        for run in done:
            extra, missing = _effect_balance(run["effects_actual"], run["effects_expected"])
            extra_effects += extra
            missing_effects += missing
            statuses.update(run["delivery_statuses"])
        by_policy[policy] = {
            "planned": planned_policy,
            "attempted": len(rows),
            "valid": len(done),
            "passed": sum(1 for run in done if run["passed"]),
            "failed": sum(1 for run in done if not run["passed"]),
            "infrastructure_errors": sum(1 for run in rows if run["status"] == "infrastructure_error"),
            "not_run": planned_policy - len(rows),
            "extra_effects": extra_effects,
            "missing_effects": missing_effects,
            "delivery_statuses": {status: statuses.get(status, 0) for status in DELIVERY_STATUSES},
            "decisions": sum(run["decisions"] for run in done),
            "provider_calls": sum(run["provider_calls"] for run in done),
            "lookups": sum(run["lookups"] for run in done),
        }

    by_case: dict[str, dict[str, Any]] = {}
    for case in suite.cases:
        rows = [run for run in completed if run["case_id"] == case.id]
        by_case[case.id] = {
            "title": case.title,
            "valid": len(rows),
            "valid_by_policy": {policy: sum(1 for run in rows if run["policy"] == policy) for policy in policies},
            "passed_by_policy": {
                policy: sum(1 for run in rows if run["policy"] == policy and run["passed"]) for policy in policies
            },
        }

    all_statuses: Counter[str] = Counter()
    for run in completed:
        all_statuses.update(run["delivery_statuses"])

    report: dict[str, Any] = {
        "schema": BATCH_SCHEMA,
        "started_at": started_at,
        "finished_at": finished_at,
        "model": model_info,
        "ollama": {
            "host": client.host,
            "version": ollama_version,
            "think": client.think,
            "keep_alive": client.keep_alive,
            "options": base_options,
            "response_format": "json_schema (Decision)",
        },
        "hardware": collect_hardware(),
        "suite": {
            "cases": [case.id for case in suite.cases],
            "policies": list(policies),
            "seeds": list(seeds),
            "max_decisions": max_decisions,
            "max_attempts": max_attempts,
        },
        "aborted_early": aborted_early,
        "runs": runs,
        "counts": counts,
        "by_policy": by_policy,
        "by_case": by_case,
        "delivery_statuses": {status: all_statuses.get(status, 0) for status in DELIVERY_STATUSES},
        "model_calls": len(latencies),
        "output_tokens": output_tokens,
        "latency": _latency_summary(latencies) if latencies else {"count": 0},
        "traces_saved": len(completed),
    }
    (out_root / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def batch_markdown(report: dict[str, Any]) -> str:
    model = report.get("model") or {}
    ollama = report["ollama"]
    hardware = report["hardware"]
    suite = report["suite"]
    counts = report["counts"]
    latency = report["latency"]
    gpus = hardware.get("gpus") or []
    gpu_text = "; ".join(
        f"{g['name']} ({g['memory_total_mib']} MiB, driver {g['driver']})" for g in gpus
    ) or "none detected"
    lines = [
        f"# Live batch · {model.get('name', 'unknown model')}",
        "",
        f"- Model digest: `{model.get('digest')}` (modified {model.get('modified_at')})",
        f"- Ollama {ollama.get('version')} at {ollama['host']}; think={ollama['think']}; "
        f"keep_alive={ollama['keep_alive']}; options={json.dumps(ollama['options'], sort_keys=True)}; "
        f"format={ollama['response_format']}",
        f"- Hardware: {hardware['os']} on {hardware['machine']}; GPU: {gpu_text}",
        f"- Cases: {', '.join(suite['cases'])}; policies: {', '.join(suite['policies'])}; "
        f"seeds: {suite['seeds']}; max_decisions={suite['max_decisions']}; max_attempts={suite['max_attempts']}",
        f"- Runs: planned {counts['planned']}, attempted {counts['attempted']}, valid {counts['valid']}, "
        f"passed {counts['passed']}, failed {counts['failed']}, infrastructure errors {counts['infrastructure_errors']}, "
        f"not run {counts['not_run']}",
        f"- Traces saved: {report['traces_saved']} under `traces/`",
        f"- Model calls: {report['model_calls']}",
    ]
    if latency.get("count"):
        lines.append(
            f"- Per-decision latency: p50 {latency['p50_ms']} ms, p95 {latency['p95_ms']} ms, "
            f"min {latency['min_ms']} ms, max {latency['max_ms']} ms, mean {latency['mean_ms']} ms"
        )
    if report.get("aborted_early"):
        lines.append(f"- **Aborted early:** {report['aborted_early']}")
    lines.append("")
    lines.append(
        "| Policy | Planned | Valid | Passed | Failed | Infra errors | Not run | Pass rate (valid) | "
        "Extra effects | Missing effects | Invalid output | Decision cap |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for policy, row in report["by_policy"].items():
        rate = f"{100.0 * row['passed'] / row['valid']:.1f}%" if row["valid"] else "n/a"
        statuses = row["delivery_statuses"]
        lines.append(
            f"| {policy} | {row['planned']} | {row['valid']} | {row['passed']} | {row['failed']} | "
            f"{row['infrastructure_errors']} | {row['not_run']} | {row['passed']}/{row['valid']} ({rate}) | "
            f"{row['extra_effects']} | {row['missing_effects']} | {statuses['invalid_output']} | "
            f"{statuses['decision_cap']} |"
        )
    lines.append("")
    lines.append("| Case | Fault scenario | " + " | ".join(suite["policies"]) + " |")
    lines.append("|---|---|" + "---|" * len(suite["policies"]))
    for case_id, row in report["by_case"].items():
        cells = [
            f"{row['passed_by_policy'][policy]}/{row['valid_by_policy'][policy]}"
            for policy in suite["policies"]
        ]
        lines.append(f"| {case_id} | {row['title']} | " + " | ".join(cells) + " |")
    lines.append("")
    statuses = report["delivery_statuses"]
    lines.append(
        "Delivery statuses across valid runs: "
        + ", ".join(f"{status} {count}" for status, count in statuses.items())
        + "."
    )
    if report["counts"]["infrastructure_errors"]:
        lines.append("")
        lines.append("Infrastructure errors (excluded from valid runs and pass rates):")
        for run in report["runs"]:
            if run["status"] == "infrastructure_error":
                lines.append(f"- {run['run_id']}: {run['cause']}: {run['outage']}")
    if report["counts"]["not_run"]:
        lines.append("")
        lines.append(f"{report['counts']['not_run']} planned runs were not executed; no result is claimed for them.")
    return "\n".join(lines)
