"""Is the creative layer usable here? Detection only: nothing is installed or generated."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.creative.generation import resolve_generator
from video_edit_agent.creative.renderer import HyperFramesSceneRenderer


@dataclass
class CreativeCapability:
    generator: str = ""
    renderer_available: bool = False
    reasons: list[str] = field(default_factory=list)

    @property
    def can_propose(self) -> bool:
        return bool(self.generator)

    @property
    def can_preview(self) -> bool:
        return self.renderer_available


def detect(review_dir: Path, generator_name: str | None = None) -> CreativeCapability:
    cap = CreativeCapability()
    gen = resolve_generator(review_dir, generator_name)
    if gen is None:
        cap.reasons.append("no creative generator available")
    else:
        cap.generator = gen.name
    try:
        cap.renderer_available = HyperFramesSceneRenderer().is_available()
    except Exception:  # noqa: BLE001 - detection must never break an edit
        cap.renderer_available = False
    if not cap.renderer_available:
        cap.reasons.append("HyperFrames runtime is not available (previews cannot be rendered)")
    return cap
