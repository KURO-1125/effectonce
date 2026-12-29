import json
import socket
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from effectonce.ollama import (
    OllamaClient,
    OllamaResponseError,
    OllamaTimeout,
    OllamaUnavailable,
)


@contextmanager
def ollama_stub(responder):
    captured = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._handle()

        def do_POST(self):
            self._handle()

        def _handle(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            payload = json.loads(body) if body else None
            captured.append((self.command, self.path, payload))
            status, obj = responder(self.command, self.path, payload)
            data = json.dumps(obj).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionAbortedError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", captured
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_chat_sends_schema_and_parses_reply():
    reply_obj = {
        "model": "qwen3:4b",
        "message": {"role": "assistant", "content": '{"ok": true}', "thinking": "hmm"},
        "done_reason": "stop",
        "prompt_eval_count": 42,
        "eval_count": 7,
        "total_duration": 2_500_000_000,
        "load_duration": 100_000_000,
        "eval_duration": 1_500_000_000,
    }
    with ollama_stub(lambda method, path, payload: (200, reply_obj)) as (host, captured):
        client = OllamaClient(model="qwen3:4b", host=host, think=False, keep_alive="5m")
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
        reply = client.chat(
            [{"role": "user", "content": "hi"}],
            response_schema=schema,
            options={"temperature": 0.1, "seed": 3},
        )
    assert reply.content == '{"ok": true}'
    assert reply.thinking == "hmm"
    assert reply.prompt_tokens == 42
    assert reply.output_tokens == 7
    assert reply.total_duration_ms == pytest.approx(2500.0)
    assert reply.load_duration_ms == pytest.approx(100.0)
    assert reply.eval_duration_ms == pytest.approx(1500.0)

    method, path, payload = captured[0]
    assert (method, path) == ("POST", "/api/chat")
    assert payload["stream"] is False
    assert payload["think"] is False
    assert payload["format"] == schema
    assert payload["options"] == {"temperature": 0.1, "seed": 3}
    assert payload["keep_alive"] == "5m"


def test_model_info_matches_untagged_and_latest_names():
    tags = {"models": [{"name": "qwen3:4b", "digest": "sha256:abc", "size": 123, "details": {"family": "qwen3"}}]}
    with ollama_stub(lambda method, path, payload: (200, tags)) as (host, _):
        client = OllamaClient(model="qwen3:4b", host=host)
        info = client.model_info()
    assert info["digest"] == "sha256:abc"
    assert info["details"] == {"family": "qwen3"}


def test_missing_model_raises_response_error():
    with ollama_stub(lambda method, path, payload: (200, {"models": []})) as (host, _):
        client = OllamaClient(model="qwen3:4b", host=host)
        with pytest.raises(OllamaResponseError):
            client.model_info()


def test_http_error_is_response_error():
    with ollama_stub(lambda method, path, payload: (404, {"error": "model not found"})) as (host, _):
        client = OllamaClient(model="qwen3:4b", host=host)
        with pytest.raises(OllamaResponseError, match="404"):
            client.chat([{"role": "user", "content": "hi"}])


def test_unreachable_host_is_unavailable():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    try:
        client = OllamaClient(host=f"http://127.0.0.1:{port}", timeout=5.0)
        with pytest.raises(OllamaUnavailable):
            client.chat([{"role": "user", "content": "hi"}])
    finally:
        probe.close()


def test_slow_server_is_timeout():
    def slow(method, path, payload):
        time.sleep(1.0)
        return 200, {"message": {"content": "late"}}

    with ollama_stub(slow) as (host, _):
        client = OllamaClient(host=host, timeout=0.2)
        with pytest.raises(OllamaTimeout):
            client.chat([{"role": "user", "content": "hi"}])
