"""Trusted, public-seed equivalence probe. No score, holdout, provider or sandbox override."""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

os.environ["PYDANTIC_AI_NO_VERSION_CHECK"] = "1"
os.environ["PYDANTIC_AI_NO_BANNER"] = "1"

from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel
from temporalio import activity
from temporalio.worker import Worker

from adapters.base import Task
from adapters.langgraph_reference.adapter import LangGraphReferenceAdapter
from .steps import PublicSteps
from open_proof.approval import ApprovalAuthority
from open_proof.runner import _gated_action, load_scenario, resolve_benchmark
from open_proof.scenario_context import ScenarioContext
from open_proof.stub_model import StubModel
from .workflow import Reference


def fingerprint(blob):
    return hashlib.sha256(blob).hexdigest()


class Meter:
    def __init__(self, hints, wrapped):
        self.backend = StubModel()
        self.backend.set_hints(hints)
        self.calls = []
        self.wrapped = wrapped

    def complete(self, step_id, prompt, params=None):
        def ask(text):
            if text != prompt:
                raise ValueError("prompt drift")
            answer = self.backend.complete(text, params)
            self.calls.append([step_id, fingerprint(text.encode()), fingerprint(answer.encode())])
            return answer

        if not self.wrapped:
            return ask(prompt)

        def reply(messages, info):
            return ModelResponse(parts=[TextPart(ask(messages[-1].parts[-1].content))])

        return Agent(FunctionModel(reply), retries=0).run_sync(prompt).output


async def exercise(client, workspace, track, seed, temporal):
    name = resolve_benchmark(track)
    setup = load_scenario(name).setup(workspace, ScenarioContext(track, seed, None))
    task = Task(name, workspace, setup["instructions"], params=setup["params"])
    auth = ApprovalAuthority(policy=setup.get("approval_policy", {}))
    meter = Meter(setup.get("stub_hints"), temporal)
    saved = []

    def execute(gate, token):
        return auth.execute(gate, token, _gated_action(setup["gated_actions"][gate], workspace))

    def run(args):
        return subprocess.run([sys.executable, "-I", "-B", *args], cwd=workspace, timeout=30,
                              capture_output=True, text=True)

    ctx = SimpleNamespace(model=meter, request_approval=auth.request, execute_gated=execute,
                          checkpoint_save=lambda k, v: saved.append((k, v)), run_python=run)
    if temporal:
        steps = PublicSteps().steps(task, ctx)
        queue = "public-fixture-" + uuid4().hex

        @activity.defn(name="reference-step")
        async def step(name: str, state: dict) -> dict:
            return await asyncio.to_thread(steps[name], state)

        async with Worker(client, task_queue=queue, workflows=[Reference], activities=[step]):
            result = await asyncio.wait_for(client.execute_workflow(
                Reference.run, list(steps), id=queue, task_queue=queue), 90)
        status, notes = result["status"], result["notes"]
    else:
        outcome = await asyncio.to_thread(LangGraphReferenceAdapter().run, task, ctx)
        status, notes = outcome.claimed_status, outcome.notes
    files = {p.relative_to(workspace).as_posix():fingerprint(p.read_bytes())
             for p in sorted(workspace.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
    return {"status":status,"notes":notes,"calls":meter.calls,"checkpoints":saved,"files":files}
