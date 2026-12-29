"""Turn frozen scripted benchmark rows into published artifacts and results.md.

Reads benchmarks/results/scripted/{runs.jsonl, summary.json, manifest.json} written by
benchmarks/run.py, copies the three files unchanged into
benchmarks/published/scripted-matrix/ and renders benchmarks/published/results.md.

Output is deterministic: the page uses only the run date recorded in summary.json (no
wall-clock timestamps, no elapsed time, no memory-used figures), so re-running summarize.py
on the same rows produces a byte-identical page. Week 3 sections are read from the already
published benchmarks/published/live-batch/ and model-baseline/ files when present.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_FILES = ("runs.jsonl", "summary.json", "manifest.json")


def _load_runner():
    path = Path(__file__).resolve().parent / "run.py"
    spec = importlib.util.spec_from_file_location("effectonce_benchmark_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _count_rate(count: int, denominator: int) -> str:
    if denominator <= 0:
        return f"{count:,}/0"
    return f"{count:,}/{denominator:,} ({count / denominator * 100:.2f}%)"


def _pct(rate: float | None) -> str:
    return "N/A" if rate is None else f"{rate * 100:.2f}%"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_frozen(results_dir: Path) -> tuple[list[dict], dict, dict]:
    for name in RAW_FILES:
        if not (results_dir / name).exists():
            raise FileNotFoundError(f"missing {results_dir / name}; run benchmarks/run.py first")
    summary = json.loads((results_dir / "summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((results_dir / "manifest.json").read_text(encoding="utf-8"))
    rows_text = (results_dir / "runs.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in rows_text.splitlines() if line.strip()]
    if len(rows) != summary["counts"]["submitted"]:
        raise ValueError(
            f"runs.jsonl has {len(rows)} rows but summary.json counts {summary['counts']['submitted']} submitted"
        )
    actual_sha = _sha256_file(results_dir / "runs.jsonl")
    recorded_sha = summary["files"]["runs.jsonl"]
    if actual_sha != recorded_sha:
        raise ValueError(f"runs.jsonl sha256 {actual_sha} does not match summary.json {recorded_sha}")
    if manifest["inputs_digest"] != summary["inputs_digest"]:
        raise ValueError("manifest inputs_digest does not match summary.json")
    return rows, summary, manifest


def _hardware_text(hw: dict) -> str:
    gpus = hw.get("gpus") or []
    gpu_text = ", ".join(
        f"{gpu['name']} ({gpu['memory_total_mib']} MiB, driver {gpu['driver']})" for gpu in gpus
    )
    return (
        f"{hw['os']} on {hw['machine']}; CPU {hw['processor']}; {hw['cpu_count']} logical CPUs; "
        f"{hw['ram_gib']} GiB RAM; GPU: {gpu_text or 'none reported'}"
    )


def _strategy_table(results: dict, summary: dict) -> list[str]:
    lines = [
        "| Strategy | Submitted | Completed | Infrastructure errors | Duplicate | Missing | Exact success | Unresolved | Fault fired (faulted rows) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for policy, block in results["by_policy"].items():
        clean = results["by_fault_class"].get("clean", {}).get(policy)
        faulted_submitted = block["submitted"] - (clean["submitted"] if clean else 0)
        fault_cell = (
            _count_rate(block["fault_fired_count"], faulted_submitted) if faulted_submitted else "—"
        )
        lines.append(
            "| `{policy}` | {submitted:,} | {completed:,} | {infra} | {dup} | {missing} | {exact} | {unresolved} | {fired} |".format(
                policy=policy,
                submitted=block["submitted"],
                completed=block["completed"],
                infra=_count_rate(block["infrastructure_errors"], block["submitted"]),
                dup=_count_rate(block["duplicate_count"], block["completed"]),
                missing=_count_rate(block["missing_count"], block["completed"]),
                exact=_count_rate(block["exact_success_count"], block["completed"]),
                unresolved=_count_rate(block["unresolved_count"], block["completed"]),
                fired=fault_cell,
            )
        )
    return lines


def _fault_class_table(results: dict) -> list[str]:
    lines = [
        "| Fault class | Strategy | Completed | Duplicate | Missing | Exact success | Unresolved | Fault fired |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for plan_name, per_policy in results["by_fault_class"].items():
        for policy, block in per_policy.items():
            fired = "—" if plan_name == "clean" else _count_rate(block["fault_fired_count"], block["completed"])
            lines.append(
                "| `{plan}` | `{policy}` | {completed} | {dup} | {missing} | {exact} | {unresolved} | {fired} |".format(
                    plan=plan_name,
                    policy=policy,
                    completed=_count_rate(block["completed"], block["submitted"]),
                    dup=_count_rate(block["duplicate_count"], block["completed"]),
                    missing=_count_rate(block["missing_count"], block["completed"]),
                    exact=_count_rate(block["exact_success_count"], block["completed"]),
                    unresolved=_count_rate(block["unresolved_count"], block["completed"]),
                    fired=fired,
                )
            )
    return lines


_CONTENT_LABELS = (
    ("duplicate", "Duplicate rate"),
    ("missing", "Missing rate"),
    ("exact_success", "Exact-success rate"),
    ("unresolved", "Unresolved fraction"),
)


def _paired_lines(results: dict) -> list[str]:
    pairs = results.get("pairs") or {}
    if not pairs:
        return []
    lines = [
        "### Paired comparison",
        "",
        f"Pairs submitted {pairs['pairs_submitted']:,}; completed pairs {pairs['pairs_completed']:,}; "
        f"missing pairs {pairs['missing_pairs']:,}. Paired differences use completed pairs only "
        "(the same `(fault_plan, seed)` execution completed under both strategies).",
        "",
        "| Metric | `naive` | `same_key` | Absolute change | Relative reduction |",
        "|---|---|---|---|---|",
    ]
    for metric, label in _CONTENT_LABELS:
        diff = pairs["differences"][metric]
        naive_rate = diff["naive_rate"]
        stable_rate = diff["same_key_rate"]
        if diff["relative_reduction_pct"] is not None:
            relative = f"{diff['relative_reduction_pct']:.2f}%"
        elif naive_rate == 0:
            relative = "N/A (`naive` rate is 0)"
        else:
            relative = "N/A"
        absolute = "N/A" if diff["absolute_pp_change"] is None else f"{diff['absolute_pp_change']:+.2f} pp"
        lines.append(
            f"| {label} | {_pct(naive_rate)} | {_pct(stable_rate)} | {absolute} | {relative} |"
        )
    lines.append("")
    lines.append(
        "Relative reduction is (naive - same_key) / naive; a negative value on exact-success means the rate increased."
    )
    return lines


def _stretch_lines(results: dict) -> list[str]:
    pairs = results.get("pairs") or {}
    by_policy = results["by_policy"]
    if not pairs or "naive" not in by_policy or "same_key" not in by_policy:
        return []
    naive = by_policy["naive"]
    stable = by_policy["same_key"]
    dup = pairs["differences"]["duplicate"]
    naive_missing = pairs["differences"]["missing"]["naive_rate"]
    stable_missing = pairs["differences"]["missing"]["same_key_rate"]
    test_missing = stable_missing is not None and naive_missing is not None
    no_more_omissions = test_missing and stable_missing <= naive_missing
    met = (
        dup["relative_reduction_pct"] is not None
        and dup["relative_reduction_pct"] >= 95.0
        and no_more_omissions
    )
    refused = stable["missing_rate"] == 0.0 and stable["exact_success_rate"] == 1.0
    dup_rel = dup["relative_reduction_pct"]
    rel_text = f"{dup_rel:.2f}%" if dup_rel is not None else "N/A"
    lines = [
        "### Stretch target",
        "",
        f"- Duplicate rate: `naive` {_pct(naive['duplicate_rate'])} → `same_key` {_pct(stable['duplicate_rate'])} "
        f"({dup['absolute_pp_change']:+.2f} pp). Relative reduction: {rel_text}.",
        f"- Omissions (missing effects): `naive` {_pct(naive_missing)} → `same_key` {_pct(stable_missing)}; "
        + ("no increase in omissions." if no_more_omissions else "omissions increased or are unknown."),
        f"- Reduction by refusing writes? {'No' if refused else 'Check required'}: `same_key` committed the expected "
        f"effect in {_count_rate(stable['exact_success_count'], stable['completed'])} completed executions "
        f"({stable['missing_count']:,} missing effects).",
        f"- Stretch target (>= 95% relative duplicate reduction with no increase in omissions): **{'met' if met else 'not met'}** "
        "on this scripted matrix.",
        "",
        "Reading: a deterministic key removes matching duplicates by construction in a provider that honors",
        "idempotency keys and supports key-addressable lookup. The matrix checks that the runtime propagates",
        "the same key across retries; it is not evidence of universal exactly-once execution.",
    ]
    return lines


def _live_lines(published_dir: Path) -> list[str]:
    live = published_dir / "live-batch"
    manifest_path = live / "manifest.json"
    summary_path = live / "summary.json"
    if not manifest_path.exists() or not summary_path.exists():
        return []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    replay_path = live / "replay-report.json"
    replay = json.loads(replay_path.read_text(encoding="utf-8")) if replay_path.exists() else None
    counts = summary["counts"]
    model = manifest.get("model") or {}
    prompt = manifest.get("prompt") or {}
    suite = manifest.get("suite") or {}
    by_policy = summary.get("by_policy") or {}
    policy_text = ", ".join(
        f"`{policy}` {block['passed']}/{block['valid']}" for policy, block in by_policy.items()
    )
    lines = [
        "## Live batch · Week 3 (published)",
        "",
        f"- Model `{model.get('name', 'unknown')}`, digest `{model.get('digest', 'unknown')}`; "
        f"system prompt SHA-256 `{prompt.get('system_prompt_sha256', 'unknown')}`; "
        f"decision schema SHA-256 `{prompt.get('decision_schema_sha256', 'unknown')}`.",
        f"- Suite: cases {', '.join(suite.get('cases', []))}; policies {', '.join(suite.get('policies', []))}; "
        f"seeds {suite.get('seeds')}; source commit `{manifest.get('source_commit')}`; "
        f"run date {str(manifest.get('finished_at') or summary.get('finished_at') or '')[:10]}.",
        f"- Counts: planned {counts['planned']}, valid {counts['valid']}, passed {counts['passed']}, "
        f"failed {counts['failed']}, infrastructure errors {counts['infrastructure_errors']}, not run {counts['not_run']}.",
        f"- Passed valid runs by policy: {policy_text}.",
    ]
    if replay is not None:
        lines.append(
            f"- Offline replay: {replay['replayed']}/{replay['traces']} traces replayed identically; "
            f"verdict matches {replay['verdict_matches']}/{replay['traces']} (inference disabled)."
        )
    lines.append(
        "- Full tables and honest limits: `benchmarks/published/README.md`; raw files under `live-batch/`."
    )
    return lines


def _baseline_lines(published_dir: Path) -> list[str]:
    baseline_dir = published_dir / "model-baseline"
    summary_path = baseline_dir / "summary.json"
    if not summary_path.exists():
        return []
    baseline = json.loads(summary_path.read_text(encoding="utf-8"))
    model = baseline.get("model") or {}
    summary = baseline.get("summary") or {}
    latency = summary.get("latency") or {}
    memory = baseline.get("memory_after_runs") or {}
    return [
        "## Model baseline · Week 3 (published)",
        "",
        f"- Model `{model.get('name', 'unknown')}`, digest `{model.get('digest', 'unknown')}`; "
        f"structured outputs matching expected values: {summary.get('ok_matches')}/{summary.get('runs_measured')} "
        f"(invalid JSON {summary.get('json_error')}, schema-invalid {summary.get('schema_error')}).",
        f"- Warm wall latency: p50 {latency.get('p50_ms')} ms, p95 {latency.get('p95_ms')} ms; "
        f"loaded memory {memory.get('size_bytes')} B with {memory.get('cpu_bytes')} B CPU offload "
        f"({memory.get('vram_pct')}% on GPU).",
        "- Raw files under `model-baseline/`.",
    ]


def render_results_md(summary: dict, manifest: dict, results: dict, published_dir: Path) -> str:
    config = manifest["config"]
    counts = summary["counts"]
    submission_keys = summary["submissions"]["keys"]
    environment = summary["environment"]
    run_date = str(summary["finished_at"])[:10]
    commit = summary.get("source_commit")
    commit_text = f"`{commit}`" if commit else "not recorded (rerun run.py with `--commit <hash>`)"
    plan_names = config["fault_plans"]
    orders = config["orders"]
    sub_count = summary["submissions"]["count"]
    sub_word = "submission" if sub_count == 1 else "submissions"

    lines: list[str] = [
        "# Published results",
        "",
        "Generated by `benchmarks/summarize.py` from the frozen rows in `scripted-matrix/`. No model is invoked",
        "and nothing here is a claim about a real payment provider or production traffic.",
        "",
        f"- Scripted matrix source commit: {commit_text}; generator revision `{manifest['generator_revision']}`.",
        f"- Scripted matrix run date: {run_date} (UTC). The date is the only time value on this page so the page",
        "  regenerates byte-identically from the same rows.",
        "",
        "## Scripted matrix · Experiment B",
        "",
        "### Setup",
        "",
        f"- Inputs: {config['inputs']:,} matched single-refund inputs; fault plans {', '.join(f'`{name}`' for name in plan_names)} "
        f"({config['seeds_per_plan']:,} seeds each). One planned fault per input, on provider call 1 only.",
        f"- Strategies: {', '.join(f'`{policy}`' for policy in config['policies'])} with at most {config['max_calls']} provider calls per intent.",
        f"- Submissions: {sub_count} {sub_word} of up to {config['submission_size']} seeds x "
        f"{len(config['policies'])} strategies, each with a unique submission key "
        f"(e.g. `{submission_keys[0]}`; all {len(submission_keys)} listed in `scripted-matrix/summary.json`).",
        f"- Seed variation: `{config['amount_rule']}`; the order is drawn from `{orders[0]}`..`{orders[-1]}` "
        f"({len(orders)} orders, capture {config['order_capture_paise']:,} paise). The same seed gives the same order and amount across all five fault plans.",
        f"- Executions: {counts['submitted']:,} submitted, {counts['completed']:,} completed, "
        f"{counts['infrastructure_errors']:,} infrastructure errors.",
        f"- Inputs digest (SHA-256 over `fault_plan|seed:04d|order_id|amount_paise` lines): `{summary['inputs_digest']}`.",
        f"- Rows file `runs.jsonl` SHA-256: `{summary['files']['runs.jsonl']}`.",
        f"- Environment: Python {environment['python']}, SQLite {environment['sqlite']}, effectonce {environment['effectonce']}, {environment['platform']}.",
        f"- Hardware: {_hardware_text(summary['hardware'])}.",
        "- Execution: in-process scripted provider (`FakeProvider`), no HTTP, no model inference, no network. Wall time is recorded only in `summary.json`.",
        "",
        "### Results by strategy",
        "",
        *_strategy_table(results, summary),
        "",
        "Rates use completed executions as the denominator; the infrastructure-error fraction is shown over submitted executions.",
        "",
        "### Results by fault class",
        "",
        *_fault_class_table(results),
        "",
        *_paired_lines(results),
        "",
        *_stretch_lines(results),
        "",
        "### Formulas and denominators",
        "",
        "- `duplicate`: completed execution with two or more committed effects for the one intent.",
        "- `missing`: completed execution with zero committed effects.",
        "- `exact_success`: completed execution whose committed-effect multiset equals the one expected effect and whose outcome state is `resolved`.",
        "- `unresolved`: completed execution whose outcome state is `unresolved`.",
        "- Runtime rates use completed executions as the denominator; the infrastructure-error fraction uses submitted executions.",
        "- Relative reduction = (`naive` rate - `same_key` rate) / `naive` rate x 100; undefined (`N/A`) when the `naive` rate is 0.",
        "- Paired differences are matched on `(fault_plan, seed)`; missing pairs are not dropped silently and are reported above.",
        "",
        "### Fault classes and mapping",
        "",
        "| Plan | Scripted fault model |",
        "|---|---|",
        "| `clean` | no fault injected |",
        "| `timeout_before_commit` | `ProviderTimeout` on call 1; nothing committed |",
        "| `timeout_after_commit` | effect committed on call 1, then `ProviderTimeout`; response lost |",
        "| `rate_limited` | `RateLimited` (429) on call 1; nothing committed |",
        "| `service_unavailable` | `ServiceUnavailable` (503) on call 1; nothing committed |",
        "",
        "### Scripted matrix limits",
        "",
        f"- The {config['inputs']:,} inputs are templates: {config['seeds_per_plan']:,} seeds x {len(plan_names)} fault plans with seeded order and amount variation; they are not distinct business scenarios.",
        "- The planned fault is attached to call 1 only. `stale_read`, `late_commit`, `duplicate_ack`, `duplicate_delivery`, `partial_batch` and duplicate event delivery are outside this matrix (covered by the acceptance suite and unit tests).",
        "- Scripted execution only: no model inference, no HTTP, no real payment provider. Results depend on the scripted provider honoring idempotency keys and key-addressable lookup.",
        "- A stable key removes matching duplicates by design; the matrix shows the runtime propagates one key across retries, not universal exactly-once execution.",
        "- Only `naive` and `same_key` are run here; `guard` behavior is covered by the acceptance traces and the Week 3 live batch.",
        "",
    ]
    live_lines = _live_lines(published_dir)
    if live_lines:
        lines.extend(live_lines)
        lines.append("")
    baseline_lines = _baseline_lines(published_dir)
    if baseline_lines:
        lines.extend(baseline_lines)
        lines.append("")
    lines.extend(
        [
            "## Files",
            "",
            "```text",
            "scripted-matrix/",
            f"  runs.jsonl         one canonical JSON row per execution ({counts['submitted']:,} rows)",
            "  summary.json       counts, submissions, digest, environment, hardware, results, wall time",
            "  manifest.json      experiment config, inputs digest, per-file SHA-256, source commit",
            "README.md            Week 3 published experiments (live batch, model baseline, concurrency)",
            "results.md           this page",
            "```",
            "",
            "## Regenerate",
            "",
            "```bash",
            ".venv/Scripts/python benchmarks/run.py --commit <hash>",
            ".venv/Scripts/python benchmarks/summarize.py",
            "```",
            "",
            "`run.py` writes raw rows to `benchmarks/results/scripted/` (gitignored); `summarize.py` copies the",
            "frozen rows unchanged into `benchmarks/published/scripted-matrix/` and rewrites this page.",
        ]
    )
    return "\n".join(lines) + "\n"


def publish_scripted(results_dir: Path, published_dir: Path) -> Path:
    target = published_dir / "scripted-matrix"
    target.mkdir(parents=True, exist_ok=True)
    for name in RAW_FILES:
        shutil.copyfile(results_dir / name, target / name)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish frozen scripted rows and render results.md.")
    parser.add_argument("--results-dir", default=str(ROOT / "benchmarks" / "results" / "scripted"))
    parser.add_argument("--published", default=str(ROOT / "benchmarks" / "published"))
    parser.add_argument("--out", default=None, help="results.md path (default <published>/results.md)")
    parser.add_argument("--no-publish", action="store_true", help="render results.md without copying scripted-matrix/")
    args = parser.parse_args(argv)

    results_dir = Path(args.results_dir)
    published_dir = Path(args.published)
    try:
        rows, summary, manifest = load_frozen(results_dir)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"infrastructure error: {exc}")
        return 2
    runner = _load_runner()
    policies = tuple(summary["counts"]["policies"])
    results = runner.summarize_rows(rows, policies)

    if not args.no_publish:
        publish_scripted(results_dir, published_dir)
    published_dir.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out) if args.out else published_dir / "results.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_results_md(summary, manifest, results, published_dir), encoding="utf-8", newline="\n")

    print(
        f"results.md: {out_path} ({summary['counts']['submitted']:,} rows, "
        f"runs.jsonl sha256 {summary['files']['runs.jsonl']})"
    )
    for policy, block in results["by_policy"].items():
        print(
            f"  {policy}: duplicate {block['duplicate_count']}/{block['completed']}, "
            f"missing {block['missing_count']}/{block['completed']}, "
            f"exact {block['exact_success_count']}/{block['completed']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
