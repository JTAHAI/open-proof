"""Model backends. The backend lives in the harness process; the system under
test reaches it only through ``ctx.model.complete``, so every call is metered.

A backend has ``model_id``, ``provider``, ``execution_mode`` ("local" or
"cloud_api"), optionally ``weight_sha256()``, and ``complete(prompt, params)``
returning either text or ``(text, usage)`` where usage may hold
``input_tokens``, ``output_tokens`` and ``response_model``.

Choose one on the command line with ``--backend``:
  stub                                   offline deterministic stub (default)
  openai-compatible:MODEL@BASE_URL       any server speaking the OpenAI chat API, such as
                                         a local Ollama, llama.cpp or vLLM server, or a
                                         hosted provider. The key, if any, is read from the
                                         environment variable OPEN_PROOF_API_KEY.
  package.module:ClassName               your own backend class (constructed with no arguments)

Real-model runs can cost money with hosted providers. The suite never makes them
unless you choose such a backend.
"""

from __future__ import annotations

import importlib
import ipaddress
import json
import os
import urllib.parse
import urllib.request

from .stub_model import StubModel


class OpenAICompatibleBackend:
    provider = "openai-compatible"

    def __init__(self, base_url: str, model: str, api_key_env: str = "OPEN_PROOF_API_KEY", timeout: float = 120.0):
        self.base_url = base_url.rstrip("/")
        self.model_id = model
        self._key = os.environ.get(api_key_env, "")
        self.timeout = timeout
        host = urllib.parse.urlsplit(self.base_url).hostname or ""
        self.execution_mode = "local" if _is_local(host) else "cloud_api"

    def weight_sha256(self):  # a server does not prove which weights it loaded
        return None

    def complete(self, prompt: str, params: dict | None = None):
        body = {"model": self.model_id, "messages": [{"role": "user", "content": prompt}]}
        for k in ("temperature", "max_tokens", "top_p", "seed"):
            if params and k in params:
                body[k] = params[k]
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {self._key}"} if self._key else {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read())
        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        return text, {"input_tokens": usage.get("prompt_tokens", 0), "output_tokens": usage.get("completion_tokens", 0),
                      "response_model": data.get("model")}


def _is_local(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def make_backend(spec: str | None):
    if not spec or spec == "stub":
        return StubModel()
    if spec.startswith("openai-compatible:"):
        rest = spec[len("openai-compatible:"):]
        model, _, base_url = rest.partition("@")
        if not base_url or not model:
            raise ValueError("use openai-compatible:MODEL@BASE_URL, e.g. openai-compatible:llama3.1:8b@http://127.0.0.1:11434/v1")
        return OpenAICompatibleBackend(base_url, model)
    module_name, _, attr = spec.partition(":")
    return getattr(importlib.import_module(module_name), attr)()
