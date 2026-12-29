import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    path = ROOT / "benchmarks" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"benchmark_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = _load("run")
summarize = _load("summarize")


def test_workflow_inputs_are_matched_across_plans_and_digest_is_stable():
    inputs = run.workflow_inputs(50)
    assert len(inputs) == 50
    per_plan = {}
    for item in inputs:
        per_plan.setdefault(item["fault_plan"], []).append(item)
    assert len(per_plan) == 5
    assert all(len(items) == 10 for items in per_plan.values())
    plan_names = list(per_plan)
    for seed in range(10):
        picks = {
            (next(item["order_id"] for item in per_plan[plan] if item["seed"] == seed),
             next(item["amount_paise"] for item in per_plan[plan] if item["seed"] == seed))
            for plan in plan_names
        }
        assert len(picks) == 1
    assert run.inputs_digest(inputs) == run.inputs_digest(run.workflow_inputs(50))
    assert len({item["intent_id"] for item in inputs}) == 50
    assert len({item["submission_key"] for item in inputs}) == 5


def test_workflow_inputs_rejects_non_multiple_and_zero():
    for bad in (0, 7, -5):
        try:
            run.workflow_inputs(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"workflows={bad} should be rejected")


def test_small_matrix_is_deterministic_and_counts_are_exact(tmp_path):
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    assert run.main(["--workflows", "50", "--out", str(out_a), "--commit", "abc1234"]) == 0
    assert run.main(["--workflows", "50", "--out", str(out_b), "--commit", "abc1234"]) == 0
    rows_a = (out_a / "runs.jsonl").read_text(encoding="utf-8")
    rows_b = (out_b / "runs.jsonl").read_text(encoding="utf-8")
    assert rows_a == rows_b
    assert len(rows_a.strip().splitlines()) == 100
    summary_a = json.loads((out_a / "summary.json").read_text(encoding="utf-8"))
    summary_b = json.loads((out_b / "summary.json").read_text(encoding="utf-8"))
    assert summary_a["results"] == summary_b["results"]
    assert summary_a["inputs_digest"] == summary_b["inputs_digest"]
    assert summary_a["source_commit"] == "abc1234"
    assert summary_a["counts"] == {
        "inputs": 50,
        "policies": ["naive", "same_key"],
        "submitted": 100,
        "completed": 100,
        "infrastructure_errors": 0,
    }
    assert summary_a["files"]["runs.jsonl"] == summary_b["files"]["runs.jsonl"]
    results = summary_a["results"]
    naive = results["by_policy"]["naive"]
    stable = results["by_policy"]["same_key"]
    assert (naive["duplicate_count"], naive["missing_count"], naive["exact_success_count"]) == (10, 0, 40)
    assert (stable["duplicate_count"], stable["missing_count"], stable["exact_success_count"]) == (0, 0, 50)
    assert results["by_fault_class"]["timeout_after_commit"]["naive"]["duplicate_count"] == 10
    assert results["by_fault_class"]["timeout_after_commit"]["same_key"]["duplicate_count"] == 0
    pairs = results["pairs"]
    assert (pairs["pairs_submitted"], pairs["pairs_completed"], pairs["missing_pairs"]) == (50, 50, 0)
    dup = pairs["differences"]["duplicate"]
    assert (dup["naive_rate"], dup["same_key_rate"]) == (0.2, 0.0)
    assert dup["absolute_pp_change"] == -20.0
    assert dup["relative_reduction_pct"] == 100.0
    assert pairs["differences"]["missing"]["relative_reduction_pct"] is None
    manifest = json.loads((out_a / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["experiment"] == "scripted-matrix"
    assert manifest["files"]["runs.jsonl"] == summary_a["files"]["runs.jsonl"]
    run_ids = [json.loads(line)["run_id"] for line in rows_a.strip().splitlines()]
    assert len(set(run_ids)) == 100


def test_unknown_policy_and_bad_workflow_count_return_2(tmp_path):
    assert run.main(["--policies", "bogus", "--out", str(tmp_path / "x")]) == 2
    assert not (tmp_path / "x" / "runs.jsonl").exists()
    assert run.main(["--workflows", "7", "--out", str(tmp_path / "y")]) == 2
    assert not (tmp_path / "y" / "runs.jsonl").exists()


def _row(policy, seed, **overrides):
    row = {
        "run_id": f"clean-s{seed:04d}-{policy}",
        "submission_index": 0,
        "submission_key": "clean-seeds-0000-0001",
        "fault_plan": "clean",
        "seed": seed,
        "policy": policy,
        "intent_id": f"W-clean-{seed:04d}",
        "order_id": "order-1",
        "amount_paise": 100,
        "status": "completed",
        "state": "resolved",
        "claim": "success",
        "effects": [["order-1", 100]],
        "calls": 1,
        "lookups": 0,
        "duplicate": False,
        "missing": False,
        "exact_success": True,
        "unresolved": False,
        "fault_fired": None,
        "infrastructure_error": None,
    }
    row.update(overrides)
    return row


def test_summarize_rows_uses_completed_denominator_and_reports_missing_pairs():
    rows = [
        _row("naive", 0, duplicate=True, exact_success=False, effects=[["order-1", 100], ["order-1", 100]], calls=2),
        _row("naive", 1, status="infrastructure_error", infrastructure_error="RuntimeError: boom"),
        _row("same_key", 0),
        _row("same_key", 1),
    ]
    results = run.summarize_rows(rows, ("naive", "same_key"))
    naive = results["by_policy"]["naive"]
    assert naive["submitted"] == 2
    assert naive["completed"] == 1
    assert naive["infrastructure_errors"] == 1
    assert naive["infrastructure_error_rate"] == 0.5
    assert naive["duplicate_rate"] == 1.0
    pairs = results["pairs"]
    assert (pairs["pairs_submitted"], pairs["pairs_completed"], pairs["missing_pairs"]) == (2, 1, 1)
    assert pairs["differences"]["duplicate"]["naive_rate"] == 1.0
    assert pairs["differences"]["duplicate"]["same_key_rate"] == 0.0
    assert pairs["differences"]["duplicate"]["relative_reduction_pct"] == 100.0


def test_summarize_publishes_rows_and_renders_deterministic_results_md(tmp_path):
    raw = tmp_path / "raw"
    published = tmp_path / "published"
    assert run.main(["--workflows", "50", "--out", str(raw), "--commit", "abc1234"]) == 0
    assert summarize.main(["--results-dir", str(raw), "--published", str(published)]) == 0
    target = published / "scripted-matrix"
    for name in summarize.RAW_FILES:
        assert (target / name).read_bytes() == (raw / name).read_bytes()
    page_path = published / "results.md"
    page = page_path.read_text(encoding="utf-8")
    summary = json.loads((raw / "summary.json").read_text(encoding="utf-8"))
    assert "abc1234" in page
    assert summary["finished_at"][:10] in page
    assert summary["inputs_digest"] in page
    assert summary["files"]["runs.jsonl"] in page
    assert "50 matched single-refund inputs" in page
    assert "10 seeds each" in page
    assert "5 submissions of up to 250 seeds x 2 strategies" in page
    assert "Hardware:" in page
    for required in (
        "Scripted matrix limits",
        "templates",
        "not distinct business scenarios",
        "no model inference",
        "Relative reduction = ",
        "missing pairs",
        "Stretch target (>= 95% relative duplicate reduction with no increase in omissions): **met**",
    ):
        assert required in page, required
    assert page.endswith("\n")
    assert summarize.main(["--results-dir", str(raw), "--published", str(published)]) == 0
    assert page_path.read_text(encoding="utf-8") == page


def test_summarize_rejects_tampered_rows(tmp_path):
    raw = tmp_path / "raw"
    published = tmp_path / "published"
    assert run.main(["--workflows", "50", "--out", str(raw), "--commit", "abc1234"]) == 0
    rows_path = raw / "runs.jsonl"
    rows_path.write_text(rows_path.read_text(encoding="utf-8").replace('"duplicate":true', '"duplicate":false', 1), encoding="utf-8")
    assert summarize.main(["--results-dir", str(raw), "--published", str(published)]) == 2
    assert not (published / "results.md").exists()
    assert not (published / "scripted-matrix").exists()


def test_summarize_renders_existing_week3_sections(tmp_path):
    raw = tmp_path / "raw"
    published = tmp_path / "published"
    assert run.main(["--workflows", "50", "--out", str(raw), "--commit", "abc1234"]) == 0
    live = published / "live-batch"
    live.mkdir(parents=True)
    (live / "manifest.json").write_text(
        json.dumps(
            {
                "model": {"name": "qwen3:4b", "digest": "deadbeef"},
                "prompt": {"system_prompt_sha256": "aaa", "decision_schema_sha256": "bbb"},
                "suite": {"cases": ["R01", "R02"], "policies": ["naive", "guard"], "seeds": [1, 2]},
                "source_commit": "d07e251",
                "finished_at": "2026-12-29T10:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    (live / "summary.json").write_text(
        json.dumps(
            {
                "finished_at": "2026-12-29T10:05:00Z",
                "counts": {
                    "planned": 8,
                    "valid": 8,
                    "passed": 7,
                    "failed": 1,
                    "infrastructure_errors": 0,
                    "not_run": 0,
                },
                "by_policy": {
                    "naive": {"valid": 4, "passed": 3},
                    "guard": {"valid": 4, "passed": 4},
                },
            }
        ),
        encoding="utf-8",
    )
    (live / "replay-report.json").write_text(
        json.dumps({"traces": 8, "replayed": 8, "verdict_matches": 8}), encoding="utf-8"
    )
    baseline = published / "model-baseline"
    baseline.mkdir(parents=True)
    (baseline / "summary.json").write_text(
        json.dumps(
            {
                "model": {"name": "qwen3:4b", "digest": "deadbeef"},
                "summary": {
                    "ok_matches": 10,
                    "runs_measured": 10,
                    "json_error": 0,
                    "schema_error": 0,
                    "latency": {"p50_ms": 835.68, "p95_ms": 888.8},
                },
                "memory_after_runs": {"size_bytes": 123, "cpu_bytes": 0, "vram_pct": 100.0},
            }
        ),
        encoding="utf-8",
    )
    assert summarize.main(["--results-dir", str(raw), "--published", str(published)]) == 0
    page = (published / "results.md").read_text(encoding="utf-8")
    assert "## Live batch · Week 3 (published)" in page
    assert "deadbeef" in page
    assert "`naive` 3/4, `guard` 4/4" in page
    assert "8/8 traces replayed identically; verdict matches 8/8" in page
    assert "## Model baseline · Week 3 (published)" in page
    assert "10/10" in page
