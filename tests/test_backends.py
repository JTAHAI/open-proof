"""The OpenAI-compatible backend, tested against a fake local server (no real model, no cost)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from open_proof.backends import OpenAICompatibleBackend, make_backend
from open_proof.gateway import ModelGateway
from open_proof.stub_model import StubModel


@pytest.fixture
def fake_server():
    seen = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            seen["path"] = self.path
            seen["auth"] = self.headers.get("Authorization")
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps({"model": "fake-model-2", "choices": [{"message": {"content": "hi there"}}],
                              "usage": {"prompt_tokens": 7, "completion_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1", seen
    srv.shutdown()
    srv.server_close()


def test_openai_compatible_backend_round_trip(fake_server, monkeypatch):
    url, seen = fake_server
    monkeypatch.setenv("OPEN_PROOF_API_KEY", "test-key-not-real")
    gw = ModelGateway(backend=make_backend(f"openai-compatible:fake-model:7b@{url}"))
    assert gw.complete("s1", "hello", {"temperature": 0}) == "hi there"
    assert seen["path"] == "/v1/chat/completions"
    assert seen["body"]["model"] == "fake-model:7b" and seen["body"]["temperature"] == 0
    assert seen["auth"] == "Bearer test-key-not-real"
    entry = gw.ledger[0]
    assert entry["execution_mode"] == "local"
    assert entry["model_provenance"]["attestation_tier"] == "provider_asserted_only"
    assert entry["model_provenance"]["response_header_model_id"] == "fake-model-2"
    assert (entry["input_tokens"], entry["output_tokens"]) == (7, 2)


def test_hosted_url_is_cloud_api():
    assert OpenAICompatibleBackend("https://api.example.com/v1", "m").execution_mode == "cloud_api"


def test_backend_spec_parsing():
    assert isinstance(make_backend("stub"), StubModel)
    with pytest.raises(ValueError):
        make_backend("openai-compatible:no-url")
