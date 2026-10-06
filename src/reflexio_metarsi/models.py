"""Typed write surfaces; proposals cannot contain evaluator or runtime fields."""

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def digest(value: Any) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Harness(Record):
    system_prompt: str = Field(default="Solve the task carefully.", min_length=1, max_length=8000)
    memory: tuple[Annotated[str, Field(min_length=1, max_length=1000)], ...] = Field(
        default=(), max_length=12
    )
    skills: tuple[Annotated[str, Field(min_length=1, max_length=1000)], ...] = Field(
        default=(), max_length=12
    )


class Policies(Record):
    data: str = Field(
        default="Select successful evidence relevant to recurring failures.", max_length=4000
    )
    harness: str = Field(
        default="Address recurring failures with the smallest reusable instruction.",
        max_length=4000,
    )
    scheduler: str = Field(
        default="Collect verified experience, then improve the harness.", max_length=4000
    )


class Example(Record):
    evidence_id: str
    task_id: str
    input: Any
    output: Any
    lesson: str = Field(max_length=1000)


class State(Record):
    harness: Harness = Field(default_factory=Harness)
    examples: tuple[Example, ...] = Field(default=(), max_length=24)
    policies: Policies = Field(default_factory=Policies)


class Case(Record):
    input: Any
    expected: Any


class Task(Record):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    instruction: str
    source: str
    probe: tuple[Case, ...] = Field(min_length=1)
    selection: tuple[Case, ...] = Field(min_length=1)
    sealed: tuple[Case, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def disjoint(self) -> "Task":
        sets = [
            {digest(c.input) for c in getattr(self, split)}
            for split in ("probe", "selection", "sealed")
        ]
        if any(sets[a] & sets[b] for a, b in ((0, 1), (0, 2), (1, 2))):
            raise ValueError("Probe, selection, and sealed inputs must be disjoint")
        return self


class Attempt(Record):
    task_id: str
    harness_id: str
    split: Literal["probe", "selection", "sealed"]
    passed: int
    total: int
    evidence: tuple[dict[str, Any], ...]
    trajectory: dict[str, Any]
    calls: int


class Signal(Record):
    state_id: str
    attempts: tuple[Attempt, ...]


class DataProposal(Record):
    evidence_ids: tuple[str, ...] = Field(max_length=12)
    lesson: str = Field(max_length=1000)


class HarnessProposal(Record):
    harness: Harness
    reason: str = Field(max_length=1000)


class Decision(Record):
    action: Literal["data", "harness", "rewrite_data", "rewrite_harness", "stop"]
    reason: str = Field(max_length=1000)


class PolicyProposal(Record):
    instruction: str = Field(min_length=1, max_length=4000)
    reason: str = Field(max_length=1000)


class Settings(Record):
    model: str = "offline"
    image: str = "python:3.12-slim"
    calls: int = Field(default=120, ge=1, le=10000)
    steps: int = Field(default=4, ge=1, le=20)
    agent_steps: int = Field(default=6, ge=1, le=100)
    max_tokens: int = Field(default=2048, ge=128, le=32768)
    request_timeout: int = Field(default=60, ge=1, le=300)
    command_timeout: int = Field(default=10, ge=1, le=60)
    pilot_calls: int = Field(default=24, ge=1, le=1000)
    pilot_steps: int = Field(default=2, ge=1, le=10)
