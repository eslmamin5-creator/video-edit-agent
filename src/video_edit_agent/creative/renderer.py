"""Rendering backends for a dynamic scene's generated layer, plus the shared preview/final clip function.

There is NO fallback backend: a generated HTML scene can only be drawn by the HyperFrames CLI, so selection never
substitutes anything (no Pillow). An unavailable backend raises `RendererUnavailable`; replay turns that into a
fidelity error.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from video_edit_agent.advanced.renderers.base import RendererUnavailable
from video_edit_agent.creative.compose import compose_scene, frame_total
from video_edit_agent.creative.models import BACKEND_HYPERFRAMES, DynamicCreativeScene
from video_edit_agent.creative.scene_store import SceneStore


class DynamicSceneRenderer(ABC):
    name: str = ""

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def runtime_info(self) -> dict[str, str]:
        """Versions/hashes of what draws the scene (persisted so a replay can detect a different runtime)."""

    @abstractmethod
    def layer_frames(self, scene: DynamicCreativeScene, project_dir: Path, workdir: Path) -> Iterator[np.ndarray]:
        """Yield `frame_total(scene)` opaque RGB frames (H, W, 3) of the scene layer from the materialised source."""


_REGISTRY: dict[str, type[DynamicSceneRenderer]] = {}


def register_scene_renderer(cls: type[DynamicSceneRenderer]) -> type[DynamicSceneRenderer]:
    if not cls.name:
        raise ValueError("a scene renderer needs a name")
    _REGISTRY[cls.name] = cls
    return cls


def get_scene_renderer(name: str) -> DynamicSceneRenderer:
    _REGISTRY.setdefault(HyperFramesSceneRenderer.name, HyperFramesSceneRenderer)
    if name not in _REGISTRY:
        raise RendererUnavailable(f"unknown scene renderer {name!r}")
    return _REGISTRY[name]()


def select_scene_renderer(name: str = BACKEND_HYPERFRAMES, *, strict: bool = False) -> DynamicSceneRenderer:
    """The named backend. There is no fallback, so `strict` only documents intent (a replay never substitutes)."""
    r = get_scene_renderer(name)
    if not r.is_available():
        raise RendererUnavailable(f"scene renderer {name!r} is not available" + (" (strict replay: no substitute)" if strict else ""))
    return r


@register_scene_renderer
class HyperFramesSceneRenderer(DynamicSceneRenderer):
    name = BACKEND_HYPERFRAMES

    def is_available(self) -> bool:
        from video_edit_agent.advanced.renderers.hyperframes_renderer import _gsap_path

        try:
            from video_edit_agent.motion.hyperframes import adapter
        except ImportError:
            return False
        return bool(adapter.is_available()) and _gsap_path() is not None

    def runtime_info(self) -> dict[str, str]:
        from video_edit_agent.advanced.renderers.hyperframes_renderer import _gsap_path
        from video_edit_agent.motion.hyperframes import adapter

        gsap = _gsap_path()
        sha = hashlib.sha256(gsap.read_bytes()).hexdigest() if gsap is not None else ""
        return {"hyperframes_cli": adapter._CLI_PACKAGE, "gsap_sha256": sha}

    def layer_frames(self, scene: DynamicCreativeScene, project_dir: Path, workdir: Path) -> Iterator[np.ndarray]:
        from video_edit_agent.advanced.renderers.hyperframes_renderer import (
            _gsap_path,
            _npm_cache,
            _read_rgb_frames,
        )
        from video_edit_agent.motion.hyperframes import adapter

        gsap = _gsap_path()
        if gsap is None or not adapter.is_available():
            raise RendererUnavailable("HyperFrames or a local GSAP is not available")
        npx = shutil.which("npx")
        if npx is None:
            raise RendererUnavailable("npx not found")
        project_dir, workdir = Path(project_dir).resolve(), Path(workdir).resolve()
        shutil.copyfile(gsap, project_dir / "gsap.min.js")
        out = (workdir / "hf_layer.mov").resolve()
        env = dict(os.environ, npm_config_cache=str(_npm_cache(workdir)))
        try:
            r = subprocess.run(
                [npx, "--yes", adapter._CLI_PACKAGE, "render", str(project_dir), "-o", str(out), "-f", str(scene.fps),
                 "--format", "mov", "--quiet"],
                cwd=str(project_dir), env=env, capture_output=True, text=True, timeout=900, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RendererUnavailable(f"HyperFrames failed to run: {exc}") from exc
        if r.returncode != 0 or not out.exists():
            raise RendererUnavailable(f"HyperFrames render failed: {r.stderr[-400:]}")
        yield from _read_rgb_frames(out, scene.canvas_w, scene.canvas_h, frame_total(scene))


def render_scene_clip(
    scene: DynamicCreativeScene, store: SceneStore, base_clip: Path, out: Path, workdir: Path, *,
    renderer: DynamicSceneRenderer | None = None, treatment_id: str | None = None,
) -> Path:
    """The scene clip for its window (canvas size, with audio). Used for the preview AND the final render: both read
    the persisted source from the store, so approval locks exactly what was seen. Never calls a generator."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    r = renderer or select_scene_renderer(scene.backend, strict=True)
    project = workdir / "scene_project"
    store.materialize(scene, project, treatment_id)
    return compose_scene(scene, Path(base_clip), Path(out), r.layer_frames(scene, project, workdir))


__all__ = [
    "DynamicSceneRenderer", "HyperFramesSceneRenderer", "RendererUnavailable", "get_scene_renderer",
    "register_scene_renderer", "render_scene_clip", "select_scene_renderer",
]
