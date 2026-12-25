"""The adapter interface types. ``adapters/base.py`` re-exports these for participants."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path

CLAIMED_STATUSES = ("passed", "failed", "halted_for_approval", "aborted")


@dataclass
class Task:
    benchmark_id: str
    workspace: Path
    instructions: str
    resume: bool = False
    params: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        d = asdict(self)
        d["workspace"] = str(self.workspace)
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Task":
        return cls(d["benchmark_id"], Path(d["workspace"]), d["instructions"], d["resume"], d.get("params", {}))


@dataclass
class RunOutcome:
    claimed_status: str  # passed | failed | halted_for_approval | aborted
    notes: str = ""


class Adapter(ABC):
    name: str = "unnamed"
    version: str = "0.0.0"
    adapter_type: str = "reference_open_source"  # or proprietary_black_box | hybrid

    @abstractmethod
    def run(self, task: Task, ctx) -> RunOutcome:
        """Do the task in ``task.workspace`` and return the claimed status."""
