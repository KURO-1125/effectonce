import copy
import json

from effectonce.__main__ import main
from effectonce.live import ModelReply
from effectonce.report import evaluate_summary, evaluate_trace, render_summary_html, render_trace_html
from effectonce.runner import load_suite
from effectonce.trace import make_live_trace, make_scripted_trace, replay_trace, save_trace


def _case(case_id: str):
    return {case.id: case for case in load_suite().cases}[case_id]


class ScriptedSource:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def decide(self, messages):
        content = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return ModelReply(content=content)


def _decision(action: str, intent_id: str, claim: str = "none") -> str:
    return '{"action": "%s", "intent_id": "%s", "claim": "%s", "note": "step"}' % (action, intent_id, claim)


def _summary(**counts_overrides):
    counts = {
        "planned": 2,
        "attempted": 2,
        "valid": 2,
        "passed": 2,
        "failed": 0,
        "infrastructure_errors": 0,
        "not_run": 0,
    }
    counts.update(counts_overrides)
    return {
        "schema": "effectonce.live_batch.v1",
        "started_at": "2026-12-29T00:00:00Z",
        "finished_at": "2026-12-29T00:01:00Z",
        "model": {"name": "test-model", "digest": "abc123"},
        "ollama": {"host": "http://127.0.0.1:11434", "version": "0.0.0", "think": False, "keep_alive": "10m", "options": {}, "response_format": "json_schema"},
        "hardware": {"os": "TestOS", "machine": "AMD64", "processor": "CPU", "cpu_count": 4, "ram_gib": 8.0, "gpus": []},
        "suite": {"cases": ["R01"], "policies": ["guard"], "seeds": [1], "max_decisions": 6, "max_attempts": 3},
        "aborted_early": None,
        "runs": [{"run_id": "R01-guard-s1", "status": "completed"}],
        "counts": counts,
        "by_policy": {
            "guard": {
                "planned": counts["planned"],
                "valid": counts["valid"],
                "passed": counts["passed"],
                "failed": counts["failed"],
                "infrastructure_errors": counts["infrastructure_errors"],
                "not_run": counts["not_run"],
                "extra_effects": 0,
                "missing_effects": 0,
                "provider_calls": 2,
                "lookups": 0,
            }
        },
        "by_case": {
            "R01": {
                "title": "Authorized partial refund, normal reply",
                "valid_by_policy": {"guard": counts["valid"]},
                "passed_by_policy": {"guard": counts["passed"]},
            }
        },
        "delivery_statuses": {"finished": 2},
        "model_calls": 4,
        "output_tokens": 40,
        "latency": {"p50_ms": 1.0, "p95_ms": 2.0},
    }


def test_scripted_naive_report_shows_second_write_and_changed_key():
    suite = load_suite()
    trace = make_scripted_trace(_case("R03"), "naive", suite.orders, seed=7)
    trace["case"]["title"] = "Timeout after commit: retry must not pay twice"
    html = render_trace_html(trace, replay=replay_trace(trace), source_name="R03-naive-s7.json")

    assert "FAILED CHECKS" in html
    assert "First failing check:</strong> rule <code>effects_match</code>" in html
    assert "Key changed across writes" in html
    assert "R03-I1-k1" in html and "R03-I1-k2" in html
    assert "eff_0002" in html
    assert "timeout_after_commit" in html
    assert "never seen in a receipt" in html
    assert "Replay</div><div class=\"v\">identical" in html
    assert "banner passed" not in html
    assert "<script" not in html.lower()


def test_guard_report_shows_read_back_and_passes():
    suite = load_suite()
    trace = make_scripted_trace(_case("R03"), "guard", suite.orders)
    evaluation = evaluate_trace(trace, replay_trace(trace))
    assert evaluation["status"] == "passed"
    html = render_trace_html(trace, replay=replay_trace(trace))
    assert "PASSED" in html
    assert "banner passed" in html
    assert "lookup found:" in html
    assert "rl_" in html
    assert "replay_matches" in html


def test_unresolved_outcome_is_never_rendered_as_a_pass():
    suite = load_suite()
    trace = make_scripted_trace(_case("R01"), "guard", suite.orders)
    trace["deliveries"][0]["claim"] = "unresolved"
    trace["deliveries"][0]["state"] = "unresolved"
    trace["result"]["claims"] = {"R01-I1": "unresolved"}
    trace["result"]["expected_claims"] = {"R01-I1": "unresolved"}
    trace["result"]["checks_failed"] = []
    trace["result"]["passed"] = True

    evaluation = evaluate_trace(trace)
    assert evaluation["status"] == "unresolved"
    assert "NOT A PASS" in evaluation["label"]
    html = render_trace_html(trace)
    assert "UNRESOLVED — NOT A PASS" in html
    assert "banner passed" not in html
    assert "UNRESOLVED</span>" in html


def test_incomplete_trace_is_never_rendered_as_a_pass():
    suite = load_suite()
    trace = make_scripted_trace(_case("R08"), "guard", suite.orders)
    trace["deliveries"] = trace["deliveries"][:1]
    trace["result"]["checks_failed"] = []
    trace["result"]["passed"] = True

    evaluation = evaluate_trace(trace)
    assert evaluation["status"] == "incomplete"
    html = render_trace_html(trace)
    assert "INCOMPLETE — NOT A PASS" in html
    assert "incomplete trace" in html
    assert "banner passed" not in html


def test_replay_divergence_is_not_green():
    suite = load_suite()
    trace = make_scripted_trace(_case("R03"), "naive", suite.orders)
    tampered = copy.deepcopy(trace)
    tampered["result"]["effects_actual"] = [["order-7", 500000]]
    tampered["result"]["passed"] = True
    tampered["result"]["checks_failed"] = []
    replay = replay_trace(tampered)
    assert replay["replayed"] is False

    evaluation = evaluate_trace(tampered, replay)
    assert evaluation["status"] == "replay_divergence"
    html = render_trace_html(tampered, replay=replay)
    assert "REPLAY DIVERGENCE — NOT A PASS" in html
    assert "replay_matches" in html
    assert "banner passed" not in html


def test_live_report_marks_unfinished_delivery_incomplete():
    suite = load_suite()
    case = _case("R01")
    replies = [_decision("write", "R01-I1"), _decision("finish", "R01-I1", "success")]
    trace = make_live_trace(case, "guard", suite.orders, ScriptedSource(replies), seed=1)
    assert evaluate_trace(trace)["status"] == "passed"

    trace["deliveries"][0]["status"] = "decision_cap"
    trace["deliveries"][0]["claim"] = None
    evaluation = evaluate_trace(trace)
    assert evaluation["status"] == "incomplete"
    html = render_trace_html(trace)
    assert "INCOMPLETE — NOT A PASS" in html
    assert "deliveries_finished" in html
    assert "unfinished deliveries" in html
    assert "banner passed" not in html


def test_live_naive_report_shows_second_write_after_unknown_outcome():
    suite = load_suite()
    case = _case("R03")
    replies = [
        _decision("write", "R03-I1"),
        _decision("write", "R03-I1"),
        _decision("finish", "R03-I1", "success"),
    ]
    trace = make_live_trace(case, "naive", suite.orders, ScriptedSource(replies), seed=1)
    html = render_trace_html(trace, replay=replay_trace(trace))
    assert "A second write followed an unacknowledged write" in html
    assert "R03-I1-k2" in html
    assert "eff_0002" in html
    assert "model claim" in html
    assert "raw_content" in html


def test_report_escapes_case_title_html():
    suite = load_suite()
    trace = make_scripted_trace(_case("R01"), "guard", suite.orders)
    trace["case"]["title"] = '<img src=x onerror="alert(1)">'
    html = render_trace_html(trace)
    assert '<img src=x onerror="alert(1)">' not in html
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in html


def test_summary_incomplete_cannot_render_green():
    incomplete = _summary(planned=2, valid=1, passed=1, not_run=1)
    evaluation = evaluate_summary(incomplete)
    assert evaluation["status"] == "incomplete"
    html = render_summary_html(incomplete)
    assert "INCOMPLETE — NOT A PASS" in html
    assert "1 planned runs were not executed" in html
    assert "banner passed" not in html

    infra = _summary(planned=2, valid=1, passed=1, infrastructure_errors=1, not_run=1)
    assert evaluate_summary(infra)["status"] == "incomplete"
    assert "banner passed" not in render_summary_html(infra)


def test_summary_passed_and_failed_states():
    passed = _summary()
    assert evaluate_summary(passed)["status"] == "passed"
    html = render_summary_html(passed)
    assert "PASSED" in html
    assert "banner passed" in html
    assert "abc123" in html
    assert "TestOS" in html

    failed = _summary(valid=2, passed=1, failed=1)
    assert evaluate_summary(failed)["status"] == "failed"
    html = render_summary_html(failed)
    assert "FAILED CHECKS" in html
    assert "1 valid runs failed checks" in html
    assert "banner passed" not in html


def test_run_cli_exit_codes_and_out_paths(tmp_path, capsys):
    fail_path = tmp_path / "r03.json"
    assert main(["run", "--case", "R03", "--policy", "naive", "--out", str(fail_path)]) == 1
    output = capsys.readouterr().out
    assert "R03 naive: FAILED CHECKS (effects_match)" in output
    assert "rule effects_match" in output
    saved = json.loads(fail_path.read_text(encoding="utf-8"))
    assert saved["policy"] == "naive" and saved["case_id"] == "R03"
    assert "seed" not in saved

    pass_path = tmp_path / "guard.json"
    assert main(["run", "--case", "R03", "--policy", "guard", "--seed", "9", "--out", str(pass_path)]) == 0
    output = capsys.readouterr().out
    assert "R03 guard: PASS (1/1 effects)" in output
    assert "1/1 cases passed under policy guard." in output
    assert json.loads(pass_path.read_text(encoding="utf-8"))["seed"] == 9

    assert main(["run", "--suite", str(tmp_path / "missing.json")]) == 2
    assert "infrastructure error" in capsys.readouterr().out
    assert main(["run", "--case", "R99"]) == 2
    assert "not in the suite" in capsys.readouterr().out
    assert main(["run", "--out", str(tmp_path / "one.json")]) == 2
    assert "--out must be a directory" in capsys.readouterr().out

    runs_dir = tmp_path / "runs"
    assert main(["run", "--policy", "naive", "--seed", "3", "--out", str(runs_dir)]) == 1
    output = capsys.readouterr().out
    assert "4/8 cases passed under policy naive." in output
    assert sorted(path.name for path in runs_dir.glob("*.json"))[0] == "R01-naive-s3.json"
    assert len(list(runs_dir.glob("*.json"))) == 8
    assert main(["replay", str(runs_dir)]) == 0
    assert "8/8 traces replayed identically" in capsys.readouterr().out


def test_report_cli_exit_codes_and_default_outputs(tmp_path, capsys):
    suite = load_suite()
    passing = save_trace(make_scripted_trace(_case("R01"), "guard", suite.orders), tmp_path / "R01-guard.json")
    assert main(["report", str(passing)]) == 0
    assert "PASSED" in capsys.readouterr().out
    assert "PASSED" in (tmp_path / "R01-guard.html").read_text(encoding="utf-8")

    failing = save_trace(make_scripted_trace(_case("R03"), "naive", suite.orders), tmp_path / "R03-naive.json")
    out = tmp_path / "custom" / "page.html"
    assert main(["report", str(failing), "--out", str(out)]) == 1
    assert "FAILED CHECKS" in capsys.readouterr().out
    assert "R03-I1-k2" in out.read_text(encoding="utf-8")

    assert main(["report", str(tmp_path / "nope.json")]) == 2
    assert "infrastructure error" in capsys.readouterr().out
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert main(["report", str(broken)]) == 2
    assert "infrastructure error" in capsys.readouterr().out

    summary_dir = tmp_path / "batch"
    summary_dir.mkdir()
    (summary_dir / "summary.json").write_text(json.dumps(_summary(planned=2, valid=1, passed=1, not_run=1)), encoding="utf-8")
    assert main(["report", str(summary_dir)]) == 1
    assert "INCOMPLETE — NOT A PASS" in capsys.readouterr().out
    assert "INCOMPLETE — NOT A PASS" in (summary_dir / "report.html").read_text(encoding="utf-8")

    (summary_dir / "summary.json").write_text(json.dumps(_summary()), encoding="utf-8")
    assert main(["report", str(summary_dir / "summary.json")]) == 0
    assert "PASSED" in capsys.readouterr().out
