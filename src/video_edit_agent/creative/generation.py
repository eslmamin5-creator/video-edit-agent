"""Provider-neutral creative generation interface.

The Python workflow depends ONLY on `CreativeGenerator`. Claude Code is the first adapter, not a special case, and
nothing here talks to an LLM API: a generator is an external agent reached through an asynchronous request/submission
file hand-off (`<review>/creative/requests|submissions/`). Generation happens strictly BEFORE approval; replay never
touches this module.
"""
from __future__ import annotations

import json
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from video_edit_agent.creative.models import (
    AllowedText,
    BeatMark,
    CreativeMomentProposal,
    CreativeSceneBrief,
    LayerMixKey,
    SpeakerKeyframe,
    VisualDescriptor,
)

GENERATOR_ENV = "VEA_CREATIVE_GENERATOR"
RequestKind = Literal["propose", "build", "revise"]
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")


class GeneratorUnavailable(RuntimeError):
    pass


class GenerationRequest(BaseModel):
    request_id: str
    kind: RequestKind
    brief: CreativeSceneBrief | None = None  # build / revise
    context: dict = Field(default_factory=dict)  # propose: transcript digest, timeline, history, library pointer
    previous_source_sha256: str = ""  # revise
    instructions: str = ""


class ProposalSubmission(BaseModel):
    request_id: str
    generator: str
    proposals: list[CreativeMomentProposal] = Field(default_factory=list)


class SceneSubmission(BaseModel):
    """What a generator hands back for a build/revise request. Python lints it before it can become a preview."""

    request_id: str
    generator: str
    proposal_id: str
    source_html: str
    assets_used: list[str] = Field(default_factory=list)  # names of BRIEF-supplied assets only
    description: str = ""
    entry_s: float = 0.3
    exit_s: float = 0.3
    beats: list[BeatMark] = Field(default_factory=list)
    speaker_keyframes: list[SpeakerKeyframe] = Field(default_factory=list)
    layer_mix: list[LayerMixKey] = Field(default_factory=list)
    descriptor: VisualDescriptor = Field(default_factory=VisualDescriptor)
    allowed_text_used: list[AllowedText] = Field(default_factory=list)
    inspiration_used: list[str] = Field(default_factory=list)
    note: str = ""


class CreativeGenerator(ABC):
    """An external creative agent. Implementations must not be required by replay."""

    name: str = "generator"

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def submit(self, request: GenerationRequest) -> str:
        """Hand the request to the agent; returns a ticket (the request id)."""

    @abstractmethod
    def collect(self, ticket: str) -> ProposalSubmission | SceneSubmission | None:
        """The agent's result, or None while it is not ready."""


class FileHandoffGenerator(CreativeGenerator):
    """Asynchronous file hand-off shared by every agent-style provider."""

    def __init__(self, review_dir: str | Path):
        self.root = Path(review_dir) / "creative"
        self.requests = self.root / "requests"
        self.submissions = self.root / "submissions"

    def _path(self, base: Path, ident: str) -> Path:
        if not _SAFE_ID.match(ident):
            raise ValueError(f"unsafe request id: {ident!r}")
        return base / f"{ident}.json"

    def submit(self, request: GenerationRequest) -> str:
        self.requests.mkdir(parents=True, exist_ok=True)
        self.submissions.mkdir(parents=True, exist_ok=True)
        self._path(self.requests, request.request_id).write_text(
            json.dumps(request.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
        return request.request_id

    def collect(self, ticket: str) -> ProposalSubmission | SceneSubmission | None:
        path = self._path(self.submissions, ticket)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return SceneSubmission.model_validate(data) if "source_html" in data else ProposalSubmission.model_validate(data)


class ClaudeCodeGenerator(FileHandoffGenerator):
    """First adapter: the Claude Code skill reads the request file and writes the submission file."""

    name = "claude_code"

    def is_available(self) -> bool:
        return bool(os.environ.get("CLAUDECODE")) or os.environ.get(GENERATOR_ENV, "").lower() == self.name


# ---- registry --------------------------------------------------------------------------------------------------

_FACTORIES: dict[str, type[CreativeGenerator]] = {}


def register_generator(name: str, factory: type[CreativeGenerator]) -> None:
    _FACTORIES[name] = factory


def get_generator(name: str, review_dir: str | Path) -> CreativeGenerator:
    if name not in _FACTORIES:
        raise GeneratorUnavailable(f"unknown creative generator: {name}")
    return _FACTORIES[name](review_dir)  # type: ignore[call-arg]


def resolve_generator(review_dir: str | Path, name: str | None = None) -> CreativeGenerator | None:
    """The requested generator, else the first available registered one; None when no provider is available."""
    wanted = name or os.environ.get(GENERATOR_ENV) or ""
    if wanted:
        gen = get_generator(wanted, review_dir) if wanted in _FACTORIES else None
        return gen if gen is not None and gen.is_available() else None
    for factory in _FACTORIES.values():
        gen = factory(review_dir)  # type: ignore[call-arg]
        if gen.is_available():
            return gen
    return None


register_generator(ClaudeCodeGenerator.name, ClaudeCodeGenerator)
