"""The `AdvancedShotRenderer` adapter: the one seam between an `AdvancedShotSpec` and a drawing backend.

A backend draws the BACKGROUND + EXPLAINER layer (opaque RGB frames, canvas size, one per output frame of the shot
window). The compositor owns the speaker (framing, scale, rounded card, shadow) and the cross-fade between the
full-frame video and the layer, so every backend produces the same speaker motion.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from video_edit_agent.advanced.spec import AdvancedShotSpec


class RendererUnavailable(RuntimeError):
    """An optional backend is not usable here; callers fall back (never crash the pipeline)."""


class AdvancedShotRenderer(ABC):
    name: str = ""
    optional: bool = False  # True for backends that need external tools

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def layer_frames(self, spec: AdvancedShotSpec, workdir: Path) -> Iterator[np.ndarray]:
        """Yield `frame_count(spec)` RGB uint8 arrays of shape (H, W, 3). Must be deterministic for a given spec."""

    def describe(self) -> dict[str, object]:
        return {"name": self.name, "optional": self.optional, "available": self.is_available()}
