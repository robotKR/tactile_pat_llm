# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for LLMClient, TriggerGate, and mock HTTP backends."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading

from tactile_pat_llm.llm_client import (
    LLMClient,
    LLMConfig,
    resolve_backend,
    TriggerGate,
)


def _start_mock_server(handler_fn):
    """Start a localhost HTTP server on an ephemeral port."""
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        """Minimal HTTP handler capturing POST JSON requests."""

        def do_POST(self) -> None:
            """Handle POST requests with mock JSON responses."""
            length = int(self.headers.get('Content-Length', '0'))
            body = self.rfile.read(length).decode('utf-8')
            payload = json.loads(body) if body else {}
            received.append({
                'path': self.path,
                'headers': dict(self.headers.items()),
                'payload': payload,
            })
            status, response_body = handler_fn(self.path, payload)
            encoded = json.dumps(response_body).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            """Silence HTTP server stderr logs during tests."""
            return

    server = HTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f'http://127.0.0.1:{port}', received


def test_resolve_backend_priority() -> None:
    """Resolve explicit and auto backend selections."""
    import os

    saved = {
        k: os.environ.get(k)
        for k in ('OPENAI_API_KEY', 'GEMINI_API_KEY', 'OLLAMA_HOST')
    }
    try:
        for key in saved:
            os.environ.pop(key, None)
        assert resolve_backend('auto') == 'rule'
        os.environ['OLLAMA_HOST'] = 'http://localhost:11434'
        assert resolve_backend('auto') == 'ollama'
        os.environ['GEMINI_API_KEY'] = 'dummy-gemini'
        assert resolve_backend('auto') == 'gemini'
        os.environ['OPENAI_API_KEY'] = 'dummy-openai'
        assert resolve_backend('auto') == 'openai'
        assert resolve_backend('ollama') == 'ollama'
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_openai_gemini_and_ollama_mock_http() -> None:
    """Verify request payloads and response parsing across all HTTP backends."""
    def handler(path: str, payload: dict):
        if path == '/v1/chat/completions':
            return 200, {
                'choices': [{'message': {'content': 'openai-ok'}}],
            }
        if 'generateContent' in path:
            return 200, {
                'candidates': [{'content': {'parts': [{'text': 'gemini-ok'}]}}],
            }
        if path == '/api/chat':
            return 200, {
                'message': {'content': 'ollama-ok'},
            }
        if path == '/malformed':
            return 200, {'choices': None}
        return 500, {'error': 'boom'}

    server, base_url, received = _start_mock_server(handler)
    try:
        client_o = LLMClient(
            LLMConfig(
                backend='openai',
                api_url=f'{base_url}/v1/chat/completions',
                model='mock-model',
            )
        )
        reply, backend, warn = client_o.generate('頭をやさしくなでられています。')
        assert (reply, backend, warn) == ('openai-ok', 'openai', None)
        assert received[-1]['payload']['model'] == 'mock-model'

        client_g = LLMClient(
            LLMConfig(
                backend='gemini',
                api_url=f'{base_url}/v1beta/models/mock:generateContent',
                language='en',
            )
        )
        reply, backend, warn = client_g.generate('The head is being stroked gently.')
        assert (reply, backend, warn) == ('gemini-ok', 'gemini', None)
        assert 'systemInstruction' in received[-1]['payload']

        client_l = LLMClient(
            LLMConfig(
                backend='ollama',
                api_url=f'{base_url}/api/chat',
                model='llama3.2',
            )
        )
        reply, backend, warn = client_l.generate('頭頂部をポンポンとたたかれています。')
        assert (reply, backend, warn) == ('ollama-ok', 'ollama', None)
        assert received[-1]['payload']['stream'] is False

        # HTTP 500 should fall back to rule responder without raising.
        client_err = LLMClient(
            LLMConfig(
                backend='openai',
                api_url=f'{base_url}/fail',
                fallback_to_rule=True,
            )
        )
        reply, backend, warn = client_err.generate('頭をやさしくなでられています。')
        assert backend == 'rule'
        assert warn is not None
        assert len(reply) > 0

        # Malformed JSON payload (e.g. choices: null) must also fall back cleanly.
        client_bad = LLMClient(
            LLMConfig(
                backend='openai',
                api_url=f'{base_url}/malformed',
                fallback_to_rule=True,
            )
        )
        reply, backend, warn = client_bad.generate('頭をやさしくなでられています。')
        assert backend == 'rule'
        assert warn is not None
        assert len(reply) > 0
    finally:
        server.shutdown()
        server.server_close()


def test_rule_responder_arbitrary_and_empty_inputs() -> None:
    """Handle standard, arbitrary, and empty inputs in Japanese and English."""
    ja_client = LLMClient(LLMConfig(backend='rule', language='ja'))
    reply, backend, warn = ja_client.generate('未知のセンサ入力テスト123')
    assert backend == 'rule'
    assert warn is None
    assert '未知のセンサ入力テスト123' in reply

    empty_reply, _, _ = ja_client.generate('   ')
    assert len(empty_reply) > 0

    en_client = LLMClient(LLMConfig(backend='rule', language='en'))
    en_reply, _, _ = en_client.generate('The hand left the head.')
    assert 'pat' in en_reply.lower() or 'leaving' in en_reply.lower()


def test_trigger_gate_policy() -> None:
    """Trigger on onset, change, surprise, and keepalive, but skip idle repeats."""
    gate = TriggerGate(
        surprise_threshold=0.22,
        cooldown_sec=0.3,
        keepalive_interval_sec=4.0,
    )
    assert gate.should_trigger('', 0.0, 0.0) == (False, 'empty')
    assert gate.should_trigger('なでられています。', 0.0, 0.5) == (True, 'initial')
    # Same steady state within cooldown -> suppressed.
    assert gate.should_trigger('なでられています。', 0.1, 0.05) == (False, 'cooldown')
    # Same steady state after cooldown but before keepalive -> suppressed.
    assert gate.should_trigger('なでられています。', 1.5, 0.05) == (False, 'suppressed')
    # Surprise spike after cooldown -> triggered immediately.
    assert gate.should_trigger('なでられています。', 2.0, 0.45) == (True, 'surprise')
    # Keepalive interval reached during steady contact -> triggered.
    assert gate.should_trigger('なでられています。', 6.1, 0.05) == (True, 'keepalive')
    # Text changed -> triggered.
    assert gate.should_trigger('頭から手が離れました。', 7.0, 0.5) == (True, 'change')
    # Repeated identical release message -> suppressed.
    assert gate.should_trigger('頭から手が離れました。', 12.0, 0.0) == (
        False,
        'release_repeat',
    )
