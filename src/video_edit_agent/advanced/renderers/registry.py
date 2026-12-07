"""Backend registry. Selection never raises for an optional backend: it falls back to the always-available one."""
from __future__ import annotations

from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer, RendererUnavailable

FALLBACK = "pillow"
_REGISTRY: dict[str, type[AdvancedShotRenderer]] = {}


def register(cls: type[AdvancedShotRenderer]) -> type[AdvancedShotRenderer]:
    if not cls.name:
        raise ValueError("a renderer needs a name")
    _REGISTRY[cls.name] = cls
    return cls


def _load_builtin() -> None:
    from video_edit_agent.advanced.renderers.hyperframes_renderer import HyperFramesRenderer
    from video_edit_agent.advanced.renderers.pillow_renderer import PillowRenderer

    for c in (PillowRenderer, HyperFramesRenderer):
        _REGISTRY.setdefault(c.name, c)


def names() -> list[str]:
    _load_builtin()
    return sorted(_REGISTRY)


def get(name: str) -> AdvancedShotRenderer:
    _load_builtin()
    if name not in _REGISTRY:
        raise RendererUnavailable(f"unknown renderer {name!r}")
    return _REGISTRY[name]()


def select(preferred: str | None = None, *, strict: bool = False) -> AdvancedShotRenderer:
    """The preferred backend if usable, else the deterministic fallback. `strict` (used when replaying a LOCKED
    shot) never substitutes: a locked backend that is gone is a fidelity problem, reported by the caller."""
    _load_builtin()
    if preferred:
        r = get(preferred)
        if r.is_available():
            return r
        if strict:
            raise RendererUnavailable(f"renderer {preferred!r} is not available")
    return get(FALLBACK)
