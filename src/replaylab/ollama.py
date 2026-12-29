"""Minimal stdlib client for a local Ollama server. No proxy, no external dependencies."""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_HOST = "http://127.0.0.1:11434"


class OllamaError(Exception):
    """Base class for local model server failures."""


class OllamaUnavailable(OllamaError):
    """The model server could not be reached. Infrastructure error, not a failed check."""


class OllamaTimeout(OllamaError):
    """The model server accepted the request but did not answer in time. Infrastructure error."""


class OllamaResponseError(OllamaError):
    """The server answered with an HTTP error or a body we could not interpret."""


@dataclass(frozen=True)
class ChatReply:
    content: str
    thinking: str
    tool_calls: tuple[dict[str, Any], ...]
    model: str
    done_reason: str | None
    prompt_tokens: int
    output_tokens: int
    total_duration_ms: float
    load_duration_ms: float
    eval_duration_ms: float
    raw: dict[str, Any] = field(repr=False, compare=False)


_UNSET = object()


class OllamaClient:
    def __init__(
        self,
        model: str = "qwen3:4b",
        host: str = DEFAULT_HOST,
        timeout: float = 120.0,
        think: bool | None = False,
        keep_alive: str | int = "10m",
    ):
        self.model = model
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.think = think
        self.keep_alive = keep_alive

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self.host + path
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400] if exc.fp is not None else ""
            raise OllamaResponseError(f"{method} {path}: HTTP {exc.code}: {detail}") from exc
        except (socket.timeout, TimeoutError) as exc:
            raise OllamaTimeout(f"{method} {path}: timed out after {self.timeout:g}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise OllamaTimeout(f"{method} {path}: timed out after {self.timeout:g}s") from exc
            raise OllamaUnavailable(f"{method} {path}: {exc.reason}") from exc
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise OllamaResponseError(f"{method} {path}: response was not JSON") from exc
        if not isinstance(parsed, dict):
            raise OllamaResponseError(f"{method} {path}: response was not a JSON object")
        return parsed

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        response_schema: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: Any = _UNSET,
        keep_alive: Any = _UNSET,
    ) -> ChatReply:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive if keep_alive is _UNSET else keep_alive,
        }
        think_value = self.think if think is _UNSET else think
        if think_value is not None:
            payload["think"] = think_value
        if response_schema is not None:
            payload["format"] = response_schema
        if tools is not None:
            payload["tools"] = tools
        if options:
            payload["options"] = options
        reply = self._request("POST", "/api/chat", payload)
        message = reply.get("message") or {}
        return ChatReply(
            content=message.get("content") or "",
            thinking=message.get("thinking") or "",
            tool_calls=tuple(message.get("tool_calls") or ()),
            model=reply.get("model") or self.model,
            done_reason=reply.get("done_reason"),
            prompt_tokens=int(reply.get("prompt_eval_count") or 0),
            output_tokens=int(reply.get("eval_count") or 0),
            total_duration_ms=float(reply.get("total_duration") or 0) / 1e6,
            load_duration_ms=float(reply.get("load_duration") or 0) / 1e6,
            eval_duration_ms=float(reply.get("eval_duration") or 0) / 1e6,
            raw=reply,
        )

    def version(self) -> str:
        return str(self._request("GET", "/api/version").get("version") or "unknown")

    def tags(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/tags").get("models") or [])

    def model_info(self, model: str | None = None) -> dict[str, Any]:
        wanted = model or self.model
        for entry in self.tags():
            name = entry.get("name") or ""
            if name == wanted or name == f"{wanted}:latest" or name.rsplit(":", 1)[0] == wanted:
                return {
                    "name": name,
                    "digest": entry.get("digest"),
                    "size_bytes": entry.get("size"),
                    "modified_at": entry.get("modified_at"),
                    "details": entry.get("details") or {},
                }
        raise OllamaResponseError(f"model {wanted!r} is not present in /api/tags")

    def loaded_models(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/ps").get("models") or [])
