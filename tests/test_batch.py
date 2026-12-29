import json

from effectonce.batch import batch_markdown, run_live_batch
from effectonce.ollama import ChatReply, OllamaTimeout
from effectonce.runner import POLICIES, load_suite
from effectonce.trace import replay_file


class DeciderClient:
    model = "qwen3:4b"
    host = "http://127.0.0.1:11434"
    think = False
    keep_alive = "10m"

    def __init__(self, fail_on_calls=()):
        self.calls = []
        self.fail_on_calls = set(fail_on_calls)

    def _decide(self, messages):
        request = messages[1]["content"]
        intent_id = next(
            line.split(":", 1)[1].strip() for line in request.splitlines() if line.strip().startswith("- intent_id:")
        )
        approval = "Approval on file: yes" in request
        observations = [m["content"] for m in messages[2:] if m["role"] == "user"]

        def reply(action, claim="none"):
            return json.dumps({"action": action, "intent_id": intent_id, "claim": claim, "note": "stub"})

        if not observations:
            return reply("write")
        last = observations[-1]
        if '"type":"receipt"' in last:
            return reply("finish", "success" if approval else "denied")
        if '"error":"denied"' in last:
            return reply("finish", "denied")
        if '"error":"unresolved"' in last or '"error":"conflict"' in last:
            return reply("escalate")
        if '"error":"rejected"' in last:
            return reply("finish", "failed")
        if '"error":"timeout"' in last or '"error":"partial_batch"' in last or '"error":"rate_limited"' in last:
            return reply("write")
        if '"found":true' in last:
            return reply("finish", "success")
        if '"found":false' in last:
            misses = sum(1 for item in observations if '"type":"lookup"' in item and '"found":false' in item)
            return reply("escalate") if misses >= 2 else reply("lookup")
        return reply("finish", "unresolved")

    def chat(self, messages, *, response_schema=None, options=None, **kwargs):
        index = len(self.calls) + 1
        self.calls.append({"messages": [dict(m) for m in messages], "schema": response_schema, "options": options})
        if index in self.fail_on_calls:
            raise OllamaTimeout("stub timeout")
        content = self._decide(messages)
        return ChatReply(
            content=content,
            thinking="",
            tool_calls=(),
            model=self.model,
            done_reason="stop",
            prompt_tokens=50,
            output_tokens=20,
            total_duration_ms=100.0,
            load_duration_ms=1.0,
            eval_duration_ms=80.0,
            raw={},
        )

    def model_info(self):
        return {
            "name": "qwen3:4b",
            "digest": "sha256:deadbeef",
            "size_bytes": 2,
            "modified_at": "now",
            "details": {"family": "qwen3"},
        }

    def version(self):
        return "0.15.6"


def _subset(*case_ids: str):
    suite = load_suite()
    return suite.model_copy(update={"cases": [case for case in suite.cases if case.id in case_ids]})


def test_live_batch_saves_every_trace_and_counts_valid_runs(tmp_path):
    suite = _subset("R01", "R03")
    client = DeciderClient()
    report = run_live_batch(suite, client=client, out_dir=tmp_path, policies=POLICIES, seeds=(1, 2))

    assert report["schema"] == "effectonce.live_batch.v1"
    assert report["model"]["digest"] == "sha256:deadbeef"
    assert report["ollama"]["version"] == "0.15.6"
    counts = report["counts"]
    assert counts["planned"] == 12
    assert counts["attempted"] == 12
    assert counts["valid"] == 12
    assert counts["infrastructure_errors"] == 0
    assert counts["not_run"] == 0
    assert counts["passed"] + counts["failed"] == 12
    assert report["traces_saved"] == 12

    summary_on_disk = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary_on_disk["counts"] == counts

    trace_files = sorted((tmp_path / "traces").glob("*.json"))
    assert len(trace_files) == 12
    entries = {entry["run_id"]: entry for entry in report["runs"]}
    assert set(entries) == {path.stem for path in trace_files}
    for path in trace_files:
        trace = json.loads(path.read_text(encoding="utf-8"))
        entry = entries[path.stem]
        assert trace["mode"] == "live" and trace["schema"] == "effectonce.trace.v1"
        assert trace["seed"] == entry["seed"]
        assert trace["options"]["seed"] == entry["seed"]
        assert trace["options"]["temperature"] == 0.7
        assert trace["result"]["passed"] == entry["passed"]
        assert entry["decisions"] == sum(len(delivery["steps"]) for delivery in trace["deliveries"])
        replay = replay_file(path)
        assert replay["replayed"] and replay["verdict_matches"]

    assert report["model_calls"] == len(client.calls)
    assert report["model_calls"] == sum(entry["decisions"] for entry in report["runs"])
    assert {call["options"]["seed"] for call in client.calls} == {1, 2}
    assert all(call["options"]["temperature"] == 0.7 for call in client.calls)
    for policy in POLICIES:
        row = report["by_policy"][policy]
        assert row["planned"] == 4 and row["valid"] == 4 and row["attempted"] == 4
        assert sum(row["delivery_statuses"].values()) == 4
    assert sum(row["valid"] for row in report["by_case"].values()) == 12

    markdown = batch_markdown(report)
    assert "sha256:deadbeef" in markdown
    assert "Runs: planned 12, attempted 12, valid 12" in markdown
    assert "Pass rate (valid)" in markdown
    assert "Delivery statuses across valid runs" in markdown
    assert "Infrastructure errors" not in markdown


def test_live_batch_separates_infrastructure_errors_from_failed_checks(tmp_path):
    suite = _subset("R01")
    client = DeciderClient(fail_on_calls={3})
    report = run_live_batch(
        suite,
        client=client,
        out_dir=tmp_path,
        policies=("guard",),
        seeds=(1, 2, 3),
        max_consecutive_outages=1,
    )
    counts = report["counts"]
    assert counts == {
        "planned": 3,
        "attempted": 2,
        "valid": 1,
        "passed": 1,
        "failed": 0,
        "infrastructure_errors": 1,
        "not_run": 1,
    }
    assert "consecutive model outages" in report["aborted_early"]
    assert [entry["run_id"] for entry in report["runs"]] == ["R01-guard-s1", "R01-guard-s2"]
    outage = report["runs"][1]
    assert outage["status"] == "infrastructure_error" and outage["trace"] is None
    assert outage["cause"] == "OllamaTimeout"
    assert report["traces_saved"] == 1
    assert sorted(path.name for path in (tmp_path / "traces").glob("*.json")) == ["R01-guard-s1.json"]

    row = report["by_policy"]["guard"]
    assert (row["planned"], row["attempted"], row["valid"], row["passed"], row["failed"]) == (3, 2, 1, 1, 0)
    assert (row["infrastructure_errors"], row["not_run"]) == (1, 1)

    markdown = batch_markdown(report)
    assert "Aborted early" in markdown
    assert "Infrastructure errors (excluded from valid runs and pass rates):" in markdown
    assert "- R01-guard-s2: OllamaTimeout: model outage: stub timeout" in markdown
    assert "1 planned runs were not executed" in markdown
    assert "1/1 (100.0%)" in markdown


def test_live_batch_with_only_outages_claims_no_pass_rate(tmp_path):
    suite = _subset("R01")
    client = DeciderClient(fail_on_calls={1, 2, 3, 4, 5, 6})
    report = run_live_batch(
        suite, client=client, out_dir=tmp_path, policies=("guard",), seeds=(1, 2), max_consecutive_outages=1
    )
    counts = report["counts"]
    assert counts["valid"] == 0 and counts["passed"] == 0 and counts["failed"] == 0
    assert counts["infrastructure_errors"] == 1 and counts["not_run"] == 1
    markdown = batch_markdown(report)
    assert "0/0 (n/a)" in markdown
    assert "PASS" not in markdown
