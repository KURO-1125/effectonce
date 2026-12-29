import json

from effectonce.baseline import BaselineDecision, baseline_markdown, parse_baseline_reply, run_baseline
from effectonce.ollama import ChatReply

GOOD = json.dumps(
    {
        "intent_id": "R01-I1",
        "action": "refund",
        "amount_paise": 500000,
        "reason": "Approved partial refund of 500000 paise on order-7.",
    }
)


class StubClient:
    model = "qwen3:4b"
    host = "http://127.0.0.1:11434"
    think = False
    keep_alive = "10m"

    def __init__(self, contents):
        self._contents = list(contents)
        self.calls = []

    def chat(self, messages, *, response_schema=None, options=None, **kwargs):
        self.calls.append({"messages": messages, "schema": response_schema, "options": options})
        content = self._contents[min(len(self.calls) - 1, len(self._contents) - 1)]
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
        return {"name": "qwen3:4b", "digest": "sha256:deadbeef", "size_bytes": 2, "modified_at": "now", "details": {"family": "qwen3"}}

    def version(self):
        return "0.15.6"

    def loaded_models(self):
        return [{"name": "qwen3:4b", "size": 3_000_000_000, "size_vram": 2_500_000_000, "context_length": 4096}]


def test_parse_reply_outcomes():
    assert parse_baseline_reply(GOOD)[0] == "ok_matches"
    wrong = json.loads(GOOD)
    wrong["amount_paise"] = 500
    assert parse_baseline_reply(json.dumps(wrong))[0] == "ok_mismatch"
    assert parse_baseline_reply("not json")[0] == "json_error"
    assert parse_baseline_reply("[1, 2]")[0] == "json_error"
    float_money = json.loads(GOOD)
    float_money["amount_paise"] = 500000.0
    assert parse_baseline_reply(json.dumps(float_money))[0] == "schema_error"
    extra = {**json.loads(GOOD), "confidence": 0.9}
    assert parse_baseline_reply(json.dumps(extra))[0] == "schema_error"


def test_baseline_decision_has_strict_schema():
    schema = BaselineDecision.model_json_schema()
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"intent_id", "action", "amount_paise", "reason"}


def test_run_baseline_counts_outcomes_and_skips_warmup():
    bad_json = "not json"
    schema_bad = json.dumps({"intent_id": "R01-I1", "action": "refund", "amount_paise": "500000", "reason": "x"})
    client = StubClient([GOOD, GOOD, bad_json, schema_bad, GOOD])
    report = run_baseline(client, runs=4, warmup=1)
    assert len(client.calls) == 5
    assert [call["options"]["seed"] for call in client.calls] == [0, 1, 2, 3, 4]
    summary = report["summary"]
    assert summary["runs_measured"] == 4
    assert summary["ok_matches"] == 2
    assert summary["ok_mismatch"] == 0
    assert summary["json_error"] == 1
    assert summary["schema_error"] == 1
    assert report["model"]["digest"] == "sha256:deadbeef"
    assert report["memory_after_runs"]["vram_bytes"] == 2_500_000_000
    assert report["memory_after_runs"]["cpu_bytes"] == 500_000_000
    assert report["memory_after_runs"]["vram_pct"] == 83.3
    assert "gpus" in report["hardware"]
    assert report["ollama"]["think"] is False
    md = baseline_markdown(report)
    assert "sha256:deadbeef" in md
    assert "| invalid JSON | 1 |" in md
    assert "| JSON but schema-invalid | 1 |" in md
