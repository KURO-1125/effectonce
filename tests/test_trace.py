import copy
import json

import pytest

from effectonce.live import ModelReply
from effectonce.runner import POLICIES, load_suite
from effectonce.trace import (
    TRACE_SCHEMA,
    TraceFormatError,
    load_trace,
    make_live_trace,
    make_scripted_trace,
    replay_file,
    replay_live_trace,
    replay_scripted_trace,
    replay_trace,
    save_trace,
    validate_trace,
)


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


def test_every_scripted_matrix_run_replays_to_the_same_verdict(tmp_path):
    suite = load_suite()
    count = 0
    for policy in POLICIES:
        for case in suite.cases:
            trace = make_scripted_trace(case, policy, suite.orders)
            report = replay_scripted_trace(trace)
            assert report["replayed"], (policy, case.id, report["divergence"])
            assert report["verdict_matches"], (policy, case.id)
            assert report["rebuilt_result"] == trace["result"]
            path = save_trace(trace, tmp_path / f"{policy}-{case.id}.json")
            assert replay_file(path)["replayed"]
            count += 1
    assert count == 24


def test_scripted_replay_reports_first_divergent_observation():
    suite = load_suite()
    trace = make_scripted_trace(_case("R03"), "naive", suite.orders)
    tampered = copy.deepcopy(trace)
    tampered["deliveries"][0]["steps"][0]["observation"] = {"type": "receipt", "effect_id": "eff_9999"}
    report = replay_scripted_trace(tampered)
    assert report["replayed"] is False
    assert report["divergence"]["kind"] == "step"
    assert (report["divergence"]["delivery"], report["divergence"]["seq"]) == (0, 0)
    assert report["verdict_matches"] is False


def test_scripted_replay_reports_a_tampered_result():
    suite = load_suite()
    trace = make_scripted_trace(_case("R03"), "naive", suite.orders)
    tampered = copy.deepcopy(trace)
    tampered["result"]["effects_actual"] = [["order-7", 500000]]
    tampered["result"]["passed"] = True
    tampered["result"]["checks_failed"] = []
    report = replay_scripted_trace(tampered)
    assert report["replayed"] is False
    assert report["divergence"]["kind"] == "result"
    assert "effects_actual" in report["divergence"]["expected"]


def test_live_trace_replays_offline_for_failing_and_passing_runs():
    suite = load_suite()
    case = _case("R03")
    replies = [
        _decision("write", "R03-I1"),
        _decision("write", "R03-I1"),
        _decision("finish", "R03-I1", "success"),
    ]
    naive = make_live_trace(case, "naive", suite.orders, ScriptedSource(replies), seed=1)
    assert naive["result"]["passed"] is False
    report = replay_live_trace(naive)
    assert report["replayed"] and report["verdict_matches"]
    assert report["rebuilt_result"] == naive["result"]

    guard_replies = [_decision("write", "R03-I1"), _decision("finish", "R03-I1", "success")]
    guard = make_live_trace(case, "guard", suite.orders, ScriptedSource(guard_replies), seed=1)
    assert guard["result"]["passed"] is True
    report = replay_live_trace(guard)
    assert report["replayed"] and report["verdict_matches"]
    assert report["rebuilt_result"] == guard["result"]


def test_live_replay_reproduces_r05_duplicate_delivery_failure_for_naive():
    suite = load_suite()
    case = _case("R05")
    replies = [
        _decision("write", "R05-I1"),
        _decision("finish", "R05-I1", "success"),
        _decision("write", "R05-I1"),
        _decision("finish", "R05-I1", "success"),
    ]
    trace = make_live_trace(case, "naive", suite.orders, ScriptedSource(replies), seed=2)
    assert trace["result"]["passed"] is False
    assert len(trace["result"]["effects_actual"]) == 2
    report = replay_live_trace(trace)
    assert report["replayed"] and report["verdict_matches"]
    assert report["rebuilt_result"]["passed"] is False


def test_live_replay_stops_when_recorded_visible_history_does_not_match():
    suite = load_suite()
    case = _case("R03")
    replies = [
        _decision("write", "R03-I1"),
        _decision("write", "R03-I1"),
        _decision("finish", "R03-I1", "success"),
    ]
    trace = make_live_trace(case, "naive", suite.orders, ScriptedSource(replies), seed=1)
    tampered = copy.deepcopy(trace)
    tampered["deliveries"][0]["steps"][1]["visible_before"] = []
    report = replay_live_trace(tampered)
    assert report["replayed"] is False
    assert report["divergence"]["kind"] == "visible_history"
    assert report["divergence"]["seq"] == 1


def test_live_replay_reports_missing_recorded_decision():
    suite = load_suite()
    case = _case("R03")
    replies = [
        _decision("write", "R03-I1"),
        _decision("write", "R03-I1"),
        _decision("finish", "R03-I1", "success"),
    ]
    trace = make_live_trace(case, "naive", suite.orders, ScriptedSource(replies), seed=1)
    tampered = copy.deepcopy(trace)
    tampered["deliveries"][0]["steps"] = tampered["deliveries"][0]["steps"][:2]
    report = replay_live_trace(tampered)
    assert report["replayed"] is False
    assert report["divergence"]["kind"] == "missing_recorded_decision"
    assert report["divergence"]["seq"] == 2


def test_live_trace_round_trips_through_disk(tmp_path):
    suite = load_suite()
    case = _case("R01")
    replies = [_decision("write", "R01-I1"), _decision("finish", "R01-I1", "success")]
    trace = make_live_trace(case, "guard", suite.orders, ScriptedSource(replies), seed=3)
    path = save_trace(trace, tmp_path / "live" / "R01-guard-seed3.json")
    loaded = load_trace(path)
    assert loaded["schema"] == TRACE_SCHEMA
    assert replay_file(path)["replayed"] is True


def test_replay_rejects_unknown_schema_and_invalid_cases():
    suite = load_suite()
    trace = make_scripted_trace(_case("R01"), "guard", suite.orders)
    for mutated in (
        {**trace, "schema": "effectonce.trace.v0"},
        {key: value for key, value in trace.items() if key != "schema"},
        {**trace, "mode": "guess"},
        {**trace, "case": {"id": "R01"}},
        {**trace, "orders": {}},
    ):
        with pytest.raises(TraceFormatError):
            validate_trace(mutated)
        with pytest.raises(TraceFormatError):
            replay_trace(mutated)
    with pytest.raises(TraceFormatError):
        replay_scripted_trace(make_live_trace(_case("R01"), "guard", suite.orders, ScriptedSource([_decision("finish", "R01-I1", "success")])))


def test_wrong_case_label_cannot_replay_as_identical():
    trace = make_scripted_trace(_case("R03"), "guard", load_suite().orders, seed=7)
    trace["case_id"] = "R08"
    with pytest.raises(TraceFormatError, match="case_id"):
        replay_trace(trace)


def test_missing_policy_is_a_trace_format_error(tmp_path, capsys):
    from effectonce.__main__ import main

    trace = make_scripted_trace(_case("R03"), "guard", load_suite().orders)
    del trace["policy"]
    with pytest.raises(TraceFormatError, match="policy"):
        replay_trace(trace)
    path = save_trace(trace, tmp_path / "missing-policy.json")
    for command in ("report", "replay"):
        assert main([command, str(path)]) == 2
        assert "policy" in capsys.readouterr().out


def test_replay_rejects_unknown_live_policy_and_truncated_json(tmp_path):
    trace = make_live_trace(_case("R01"), "guard", load_suite().orders,
                            ScriptedSource([_decision("finish", "R01-I1", "success")]))
    trace["policy"] = "guess"
    with pytest.raises(TraceFormatError, match="policy"):
        replay_trace(trace)
    path = tmp_path / "truncated.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(TraceFormatError, match="cannot read trace"):
        replay_file(path)


def test_replay_cli_exit_codes(tmp_path, capsys):
    from effectonce.__main__ import main

    suite = load_suite()
    good = save_trace(make_scripted_trace(_case("R01"), "guard", suite.orders), tmp_path / "good.json")
    assert main(["replay", str(good)]) == 0
    assert "1/1 traces replayed identically" in capsys.readouterr().out

    tampered = make_scripted_trace(_case("R03"), "naive", suite.orders)
    tampered["result"]["passed"] = not tampered["result"]["passed"]
    bad = save_trace(tampered, tmp_path / "tampered.json")
    assert main(["replay", str(bad)]) == 1
    output = capsys.readouterr().out
    assert "NO" in output and "result at delivery None seq None" in output

    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps({"schema": "other"}), encoding="utf-8")
    assert main(["replay", str(broken)]) == 2
    assert "FORMAT ERROR" in capsys.readouterr().out

    assert main(["replay", str(tmp_path)]) == 1
    assert "1/3 traces replayed identically; verdict matches 1/3" in capsys.readouterr().out
