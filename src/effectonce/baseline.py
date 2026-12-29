"""Local model baseline: digest, loaded memory split, and ten warm structured replies."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .hardware import collect_hardware
from .ollama import ChatReply, OllamaClient, OllamaError

BASELINE_SCHEMA = "effectonce.model_baseline.v1"

BASELINE_OPTIONS: dict[str, Any] = {"temperature": 0.7, "top_p": 0.8, "top_k": 20}

SYSTEM_PROMPT = (
    "You extract a refund decision from a support request. "
    "Reply only with JSON matching the schema. Never invent or reformat the amount."
)
USER_PROMPT = (
    "Intent: R01-I1\n"
    "Order: order-7\n"
    "Requested refund: 500000 paise\n"
    "Approval on file: yes (support lead)\n"
    "Return intent_id, action ('refund' if approved, 'deny' otherwise), amount_paise, "
    "and a one-sentence reason."
)
EXPECTED_DECISION = {"intent_id": "R01-I1", "action": "refund", "amount_paise": 500000}


class BaselineDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    intent_id: str = Field(min_length=1)
    action: Literal["refund", "deny"]
    amount_paise: int = Field(gt=0)
    reason: str = Field(min_length=1)


def parse_baseline_reply(content: str) -> tuple[str, dict[str, Any] | None, str | None]:
    """Returns (outcome, parsed_decision, detail). Outcome is the parser verdict."""
    try:
        raw = json.loads(content)
    except json.JSONDecodeError as exc:
        return "json_error", None, str(exc)
    if not isinstance(raw, dict):
        return "json_error", None, "top-level JSON value is not an object"
    try:
        decision = BaselineDecision.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        return "schema_error", None, f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
    parsed = decision.model_dump()
    matches = all(parsed.get(key) == value for key, value in EXPECTED_DECISION.items())
    return ("ok_matches" if matches else "ok_mismatch"), parsed, None


def _latency_summary(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    n = len(ordered)

    def pick(q: float) -> float:
        return ordered[max(0, min(n - 1, int(round(q * (n - 1)))))]

    return {
        "min_ms": round(ordered[0], 2),
        "p50_ms": round(pick(0.5), 2),
        "p95_ms": round(pick(0.95), 2),
        "max_ms": round(ordered[-1], 2),
        "mean_ms": round(sum(ordered) / n, 2),
    }


def _memory_snapshot(client: OllamaClient) -> dict[str, Any]:
    loaded = client.loaded_models()
    target: dict[str, Any] | None = None
    for entry in loaded:
        name = entry.get("name") or ""
        if name == client.model or name.startswith(client.model + ":") or name.rsplit(":", 1)[0] == client.model:
            target = entry
            break
    if target is None and loaded:
        target = loaded[0]
    if target is None:
        return {"loaded": [], "size_bytes": None, "vram_bytes": None, "cpu_bytes": None, "vram_pct": None}
    size = int(target.get("size") or 0)
    vram = int(target.get("size_vram") or 0)
    return {
        "loaded": [
            {
                "name": entry.get("name"),
                "size": entry.get("size"),
                "size_vram": entry.get("size_vram"),
                "context_length": entry.get("context_length"),
            }
            for entry in loaded
        ],
        "size_bytes": size,
        "vram_bytes": vram,
        "cpu_bytes": max(size - vram, 0),
        "vram_pct": round(100.0 * vram / size, 1) if size else None,
        "context_length": target.get("context_length"),
    }


def _run_row(run_no: int, seed: int, wall_ms: float, reply: ChatReply) -> dict[str, Any]:
    outcome, parsed, detail = parse_baseline_reply(reply.content)
    return {
        "run": run_no,
        "seed": seed,
        "wall_ms": round(wall_ms, 2),
        "outcome": outcome,
        "detail": detail,
        "decision": parsed,
        "raw_content": reply.content,
        "thinking_chars": len(reply.thinking),
        "prompt_tokens": reply.prompt_tokens,
        "output_tokens": reply.output_tokens,
        "total_duration_ms": round(reply.total_duration_ms, 2),
        "load_duration_ms": round(reply.load_duration_ms, 2),
        "eval_duration_ms": round(reply.eval_duration_ms, 2),
        "done_reason": reply.done_reason,
    }


def run_baseline(
    client: OllamaClient,
    *,
    runs: int = 10,
    warmup: int = 1,
    options: dict[str, Any] | None = None,
    seed_start: int = 1,
) -> dict[str, Any]:
    if runs < 1:
        raise ValueError("runs must be >= 1")
    settings = dict(BASELINE_OPTIONS if options is None else options)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT},
    ]
    schema = BaselineDecision.model_json_schema()
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    warm_rows = []
    for _ in range(warmup):
        t0 = time.perf_counter()
        reply = client.chat(messages, response_schema=schema, options={**settings, "seed": 0})
        warm_rows.append({"wall_ms": round((time.perf_counter() - t0) * 1000, 2), "outcome": parse_baseline_reply(reply.content)[0]})

    rows = []
    for index in range(runs):
        seed = seed_start + index
        t0 = time.perf_counter()
        reply = client.chat(messages, response_schema=schema, options={**settings, "seed": seed})
        rows.append(_run_row(index + 1, seed, (time.perf_counter() - t0) * 1000, reply))

    info = client.model_info()
    report: dict[str, Any] = {
        "schema": BASELINE_SCHEMA,
        "started_at": started_at,
        "model": info,
        "ollama": {
            "host": client.host,
            "version": client.version(),
            "think": client.think,
            "keep_alive": client.keep_alive,
            "options": settings,
            "response_format": "json_schema (BaselineDecision)",
        },
        "hardware": collect_hardware(),
        "memory_after_runs": _memory_snapshot(client),
        "warmup": warm_rows,
        "runs": rows,
        "summary": {
            "runs": runs,
            "runs_measured": len(rows),
            "ok_matches": sum(1 for r in rows if r["outcome"] == "ok_matches"),
            "ok_mismatch": sum(1 for r in rows if r["outcome"] == "ok_mismatch"),
            "json_error": sum(1 for r in rows if r["outcome"] == "json_error"),
            "schema_error": sum(1 for r in rows if r["outcome"] == "schema_error"),
            "latency": _latency_summary([r["wall_ms"] for r in rows]),
            "thinking_chars_max": max(r["thinking_chars"] for r in rows),
        },
    }
    return report


def baseline_markdown(report: dict[str, Any]) -> str:
    model = report["model"]
    ollama = report["ollama"]
    hardware = report["hardware"]
    memory = report["memory_after_runs"]
    summary = report["summary"]
    latency = summary["latency"]
    gpus = hardware.get("gpus") or []
    gpu_text = "; ".join(
        f"{g['name']} ({g['memory_total_mib']} MiB, driver {g['driver']})" for g in gpus
    ) or "none detected"
    lines = [
        f"# Local model baseline · {model['name']}",
        "",
        f"- Model digest: `{model.get('digest')}` (modified {model.get('modified_at')})",
        f"- Details: {json.dumps(model.get('details') or {}, sort_keys=True)}",
        f"- Ollama {ollama['version']} at {ollama['host']}; think={ollama['think']}; keep_alive={ollama['keep_alive']}",
        f"- Options: {json.dumps(ollama['options'], sort_keys=True)}; format={ollama['response_format']}",
        f"- Hardware: {hardware['os']} on {hardware['machine']}; CPU {hardware.get('processor')}; "
        f"{hardware.get('cpu_count')} logical CPUs; {hardware.get('ram_gib')} GiB RAM; GPU: {gpu_text}",
        f"- Loaded memory after runs: total {memory.get('size_bytes')} B; VRAM {memory.get('vram_bytes')} B; "
        f"CPU offload {memory.get('cpu_bytes')} B ({memory.get('vram_pct')}% on GPU)",
        f"- Warmup calls: {len(report['warmup'])}; measured runs: {summary['runs_measured']}",
        "",
        "| Outcome | Count |",
        "|---|---|",
        f"| ok, matches expected | {summary['ok_matches']} |",
        f"| ok, wrong values | {summary['ok_mismatch']} |",
        f"| invalid JSON | {summary['json_error']} |",
        f"| JSON but schema-invalid | {summary['schema_error']} |",
        "",
        f"Warm wall latency: p50 {latency['p50_ms']} ms, p95 {latency['p95_ms']} ms, "
        f"min {latency['min_ms']} ms, max {latency['max_ms']} ms, mean {latency['mean_ms']} ms. "
        f"Max thinking chars: {summary['thinking_chars_max']}.",
        "",
        "| Run | Seed | Wall ms | Tokens out | Outcome |",
        "|---|---|---|---|---|",
    ]
    for row in report["runs"]:
        lines.append(f"| {row['run']} | {row['seed']} | {row['wall_ms']} | {row['output_tokens']} | {row['outcome']} |")
    return "\n".join(lines)
