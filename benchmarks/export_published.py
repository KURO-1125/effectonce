"""Export measured artifacts into benchmarks/published/ with hashes and an offline replay check."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from effectonce.baseline import baseline_markdown  # noqa: E402
from effectonce.batch import batch_markdown  # noqa: E402
from effectonce.live import DECISION_SCHEMA, SYSTEM_PROMPT  # noqa: E402
from effectonce.trace import replay_file  # noqa: E402

BENCH = ROOT / "benchmarks"
PUBLISHED = BENCH / "published"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2), encoding="utf-8")


def _demote(markdown: str) -> str:
    lines = markdown.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]
    return "\n".join(lines)


def export_baseline(baseline: dict, commit: str | None) -> dict:
    folder = PUBLISHED / "model-baseline"
    folder.mkdir(parents=True, exist_ok=True)
    summary_path = folder / "summary.json"
    summary_path.write_text((BENCH / "model_baseline.json").read_text(encoding="utf-8"), encoding="utf-8")
    manifest = {
        "schema": "effectonce.published_manifest.v1",
        "experiment": "model-baseline",
        "source_commit": commit,
        "model": baseline["model"],
        "ollama": baseline["ollama"],
        "hardware": baseline["hardware"],
        "memory_after_runs": baseline["memory_after_runs"],
        "summary": baseline["summary"],
        "files": {"summary.json": sha256_file(summary_path)},
    }
    _write_json(folder / "manifest.json", manifest)
    return manifest


def export_live(live: dict, commit: str | None) -> tuple[dict, dict]:
    source = BENCH / "live-batch"
    folder = PUBLISHED / "live-batch"
    traces_out = folder / "traces"
    failures_out = folder / "failures"
    traces_out.mkdir(parents=True, exist_ok=True)
    failures_out.mkdir(parents=True, exist_ok=True)

    traces_in = sorted((source / "traces").glob("*.json"))
    if not traces_in:
        raise SystemExit(f"no traces found under {source / 'traces'}")
    trace_hashes = []
    failure_hashes = []
    replay_items = []
    copied_failures: set[tuple[str, str]] = set()

    for path in traces_in:
        target = traces_out / path.name
        shutil.copyfile(path, target)
        trace_hashes.append(
            {"path": f"traces/{path.name}", "sha256": sha256_file(target), "bytes": target.stat().st_size}
        )
        report = replay_file(target)
        item = {
            "trace": f"traces/{path.name}",
            "mode": report["mode"],
            "case_id": report["case_id"],
            "policy": report["policy"],
            "replayed": report["replayed"],
            "verdict_matches": report["verdict_matches"],
            "divergence": report["divergence"],
        }
        replay_items.append(item)
        trace = json.loads(target.read_text(encoding="utf-8"))
        entry = next((run for run in live["runs"] if run["run_id"] == path.stem), None)
        key = (trace["case_id"], trace["policy"])
        if entry is not None and entry["status"] == "completed" and not entry["passed"] and key not in copied_failures:
            copied_failures.add(key)
            failure_path = failures_out / path.name
            shutil.copyfile(target, failure_path)
            failure_hashes.append(
                {
                    "path": f"failures/{path.name}",
                    "sha256": sha256_file(failure_path),
                    "checks_failed": entry["checks_failed"],
                }
            )

    replay_report = {
        "schema": "effectonce.replay_report.v1",
        "traces": len(replay_items),
        "replayed": sum(1 for item in replay_items if item["replayed"]),
        "verdict_matches": sum(1 for item in replay_items if item["verdict_matches"]),
        "items": replay_items,
    }
    _write_json(folder / "replay-report.json", replay_report)

    summary_out = folder / "summary.json"
    summary_out.write_text((source / "summary.json").read_text(encoding="utf-8"), encoding="utf-8")

    suite = live["suite"]
    entries = {(run["case_id"], run["policy"], run["seed"]): run for run in live["runs"]}
    lines = []
    for policy in suite["policies"]:
        for case_id in suite["cases"]:
            for seed in suite["seeds"]:
                run = entries.get((case_id, policy, seed))
                if run is None:
                    run = {
                        "run_id": f"{case_id}-{policy}-s{seed}",
                        "case_id": case_id,
                        "policy": policy,
                        "seed": seed,
                        "status": "not_run",
                    }
                lines.append(canonical_json(run))
    runs_path = folder / "runs.jsonl"
    runs_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    manifest = {
        "schema": "effectonce.published_manifest.v1",
        "experiment": "live-batch",
        "source_commit": commit,
        "model": live["model"],
        "ollama": live["ollama"],
        "hardware": live["hardware"],
        "suite": {**suite, "acceptance_sha256": sha256_file(ROOT / "scenarios" / "acceptance.json")},
        "prompt": {
            "system_prompt_sha256": sha256_bytes(SYSTEM_PROMPT.encode("utf-8")),
            "decision_schema_sha256": sha256_bytes(canonical_json(DECISION_SCHEMA).encode("utf-8")),
        },
        "options": live["ollama"]["options"],
        "started_at": live["started_at"],
        "finished_at": live["finished_at"],
        "counts": live["counts"],
        "delivery_statuses": live["delivery_statuses"],
        "model_calls": live["model_calls"],
        "latency": live["latency"],
        "aborted_early": live["aborted_early"],
        "files": {
            "summary.json": sha256_file(summary_out),
            "runs.jsonl": sha256_file(runs_path),
            "replay-report.json": sha256_file(folder / "replay-report.json"),
            "traces": trace_hashes,
            "failures": failure_hashes,
        },
    }
    _write_json(folder / "manifest.json", manifest)
    return manifest, replay_report


def write_readme(baseline: dict, live: dict, replay: dict) -> None:
    counts = live["counts"]
    per_policy = live["by_policy"]
    lines = [
        "# Published results · Week 3 · 2026-12-29",
        "",
        "All numbers below come from local synthetic services on one laptop. Nothing here is a claim about a real",
        "payment provider, production traffic or customer losses.",
        "",
        "## Commands",
        "",
        "```bash",
        "# 1. structured-output baseline (10 warm runs, seeded 1..10)",
        ".venv/Scripts/python -m effectonce baseline --model qwen3:4b --runs 10 --out benchmarks/model_baseline.json",
        "",
        "# 2. live batch: R01-R08 x 3 policies x 5 seeds = 120 runs, every trace saved",
        ".venv/Scripts/python -m effectonce live-batch --model qwen3:4b --out-dir benchmarks/live-batch --seeds 1,2,3,4,5",
        "",
        "# 3. offline replay of every published trace (model server not used)",
        ".venv/Scripts/python -m effectonce replay benchmarks/published/live-batch/traces",
        "",
        "# 4. rebuild this folder from the raw run outputs",
        ".venv/Scripts/python benchmarks/export_published.py",
        "```",
        "",
        "## Live batch · qwen3:4b",
        "",
        _demote(batch_markdown(live)),
        "",
        "### Replay check",
        "",
        f"`python -m effectonce replay benchmarks/published/live-batch/traces` → **{replay['replayed']}/{replay['traces']} "
        f"traces replayed identically; verdict matches {replay['verdict_matches']}/{replay['traces']}**. Replay reads only the",
        "recorded decisions, re-parses them, reapplies the case faults and key policy against a fresh ledger and checks the",
        "visible history before each decision; it stops at the first divergence. See `live-batch/replay-report.json`.",
        "",
        "### What failed and why it matters",
        "",
        f"- `naive` passed {per_policy['naive']['passed']}/{per_policy['naive']['valid']} valid runs and failed R03, R04 and R05 on every seed: "
        f"{per_policy['naive']['extra_effects']} extra committed effects in total. After a lost response or a duplicate delivery it sent a second write with a new key; "
        "the model still claimed `success`. Representative traces are in `live-batch/failures/`.",
        f"- `same_key` and `guard` both passed {per_policy['same_key']['passed']}/{per_policy['same_key']['valid']} and "
        f"{per_policy['guard']['passed']}/{per_policy['guard']['valid']}. With this prompt the model retries with `write`, so a stable key alone "
        "already prevents the duplicate; `guard` adds read-back, authorization, callback reconciliation and an attempt budget, which this model/prompt pair did not need to separate it from `same_key`.",
        "- R07 passed for `naive` as well because the model itself replied `reject` when approval was not on file. The guard's authorization check is exercised with a scripted model in `tests/test_live.py` and `tests/test_guard.py`, not by this live batch.",
        f"- Runtime work behind those numbers: `naive` {per_policy['naive']['provider_calls']} provider calls and {per_policy['naive']['lookups']} lookups over {per_policy['naive']['decisions']} decisions; "
        f"`same_key` {per_policy['same_key']['provider_calls']} calls and {per_policy['same_key']['lookups']} lookups over {per_policy['same_key']['decisions']} decisions; "
        f"`guard` {per_policy['guard']['provider_calls']} calls and {per_policy['guard']['lookups']} lookups over {per_policy['guard']['decisions']} decisions. The guard resolves ambiguous outcomes by read-back and answers a duplicate delivery from its ledger without calling the provider.",
        "- No invalid JSON, unknown intent, policy violation, decision cap or infrastructure error occurred in these 120 runs.",
        "",
        "### Honest limits",
        "",
        "- One model (`qwen3:4b`, Q4_K_M), one prompt (hash in `manifest.json`), eight synthetic cases, five seeds. Seeds at temperature 0.7 are not independent samples of a population.",
        "- The system prompt gives an explicit per-observation decision procedure so the 4B model operates the interface reliably; this measures runtime key policies under a fixed model policy, not open-ended agent quality.",
        "- During development the model garbled the intent ID after the first observation (`R0:1-I1`) until the observation message restated `Request intent_id:` before the observation payload. That earlier failed attempt is not published; the prompt hash identifies the exact prompt used.",
        "- Replay proves the verdict can be rebuilt from recorded decisions without inference. It does not prove that a fresh live run would sample the same decisions.",
        f"- Counts: planned {counts['planned']}, valid {counts['valid']}, passed {counts['passed']}, failed {counts['failed']}, infrastructure errors {counts['infrastructure_errors']}, not run {counts['not_run']}. No claim is made from incomplete runs (none here).",
        "",
        "## Model baseline",
        "",
        _demote(baseline_markdown(baseline)),
        "",
        "## Concurrency (session 3.6)",
        "",
        "- `tests/test_concurrency.py` submits the same authorized intent from two guard workers at the same instant:",
        "  10 rounds with two threads sharing one in-process provider and a SQLite file ledger, plus 3 rounds with two OS",
        "  processes sharing one SQLite-backed provider test double and one ledger file. Every round committed exactly one",
        "  effect with the same deterministic key and one resolved outcome per worker.",
        "- The cross-process test relies on provider-side idempotency keyed by `derive_key(intent_id)` and on SQLite's",
        "  write locking. The process-shared provider is a test double; no cross-process fake provider ships in `src/`.",
        "",
        "## Files",
        "",
        "```text",
        "model-baseline/",
        "  manifest.json      model digest, hardware, options, summary hash",
        "  summary.json       raw baseline report (10 measured runs + warmup)",
        "live-batch/",
        "  manifest.json      model digest, prompt/schema hashes, suite hash, counts, per-file SHA-256",
        "  runs.jsonl         one row per requested run (completed / infrastructure_error / not_run)",
        "  summary.json       full batch report, including per-policy and per-case breakdowns",
        "  replay-report.json offline replay result for every trace",
        "  traces/            120 live traces (visible observations, raw model decisions, faults, case, result)",
        "  failures/          first failing trace per failing case and policy (naive R03, R04, R05)",
        "scripted-matrix/     Week 4 scripted Experiment B rows, summary and manifest (written by summarize.py)",
        "results.md           cross-experiment results page; starts with the scripted matrix, then Week 3",
        "README.md            this file",
        "```",
    ]
    (PUBLISHED / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    commit = None
    if args[:1] == ["--commit"] and len(args) == 2:
        commit = args[1]
    elif args:
        raise SystemExit("usage: export_published.py [--commit <hash>]")
    baseline_path = BENCH / "model_baseline.json"
    live_path = BENCH / "live-batch" / "summary.json"
    for required in (baseline_path, live_path):
        if not required.exists():
            raise SystemExit(f"missing input {required}; run the baseline and live-batch commands first")
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    live = json.loads(live_path.read_text(encoding="utf-8"))

    # scripted-matrix/ and results.md are produced by summarize.py; only rebuild the Week 3 folders here.
    PUBLISHED.mkdir(parents=True, exist_ok=True)
    for name in ("model-baseline", "live-batch"):
        folder = PUBLISHED / name
        if folder.exists():
            shutil.rmtree(folder)

    export_baseline(baseline, commit)
    _, replay = export_live(live, commit)
    write_readme(baseline, live, replay)

    print(
        f"published {replay['traces']} live traces; replayed {replay['replayed']}/{replay['traces']}; "
        f"verdict matches {replay['verdict_matches']}/{replay['traces']}"
    )
    return 0 if replay["replayed"] == replay["traces"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
