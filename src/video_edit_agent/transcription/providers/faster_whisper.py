"""Local Faster-Whisper provider — the default, always-available transcriber
(spec sections 5, 24). Works fully offline once a model is downloaded."""
from __future__ import annotations

import logging
import os
from pathlib import Path

from video_edit_agent.core.schemas import Segment, Transcript, Word
from video_edit_agent.transcription.base import TranscriptionProvider, TranscriptionUnavailable

_model_cache: dict[tuple[str, str, str], object] = {}
_log = logging.getLogger(__name__)

# Best first. "auto" picks the highest-quality model that is ALREADY on this computer, so the normal flow uses a
# stronger model whenever one was prepared, and never triggers a surprise multi-GB download. When none is cached
# it falls back to "small" (the documented default, fetched by `videoedit setup`). An explicit config value
# always wins over this policy.
MODEL_PREFERENCE = ("large-v3", "large-v2", "large-v3-turbo", "medium", "small")
DEFAULT_MODEL = "small"
# The Hugging Face repository of each known model (the same ones faster-whisper downloads from). The owner is NOT
# the same for every model, so it is stated per model rather than assumed.
MODEL_REPOS = {
    "large-v3": "Systran/faster-whisper-large-v3",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "medium": "Systran/faster-whisper-medium",
    "small": "Systran/faster-whisper-small",
}


def model_repo(name: str) -> str:
    """The Hugging Face repo id for a model size (a bare size defaults to the Systran conversion)."""
    return MODEL_REPOS.get(name, f"Systran/faster-whisper-{name}")


def _hub_dirs() -> list[Path]:
    """The Hugging Face hub cache(s), as huggingface_hub itself resolves them (HF_HUB_CACHE / HF_HOME / default)."""
    from video_edit_agent.core import data_root

    dirs: list[Path] = [data_root.resolve().cache("models") / "whisper"]  # the product's shared model cache
    try:
        from huggingface_hub import constants

        dirs.append(Path(constants.HF_HUB_CACHE))
    except ImportError:
        for var, sub in (("HUGGINGFACE_HUB_CACHE", ""), ("HF_HOME", "hub")):
            if os.environ.get(var):
                dirs.append(Path(os.environ[var]) / sub)
        dirs.append(Path.home() / ".cache" / "huggingface" / "hub")
    return dirs


def _cached(hub: Path, name: str) -> bool:
    snaps = hub / ("models--" + model_repo(name).replace("/", "--")) / "snapshots"
    return snaps.is_dir() and any((d / "model.bin").exists() for d in snaps.iterdir() if d.is_dir())


def cached_models(hub_dirs: list[Path] | None = None) -> list[str]:
    """Model sizes whose weights are already in the local cache, best first. Reads the filesystem only: discovery
    never contacts the network and never downloads anything."""
    hubs = hub_dirs if hub_dirs is not None else _hub_dirs()
    return [name for name in MODEL_PREFERENCE if any(_cached(h, name) for h in hubs)]


def select_model(requested: str = "auto", hub_dirs: list[Path] | None = None) -> str:
    """The model to load: the requested one, or (for "auto") the best locally cached one."""
    if requested and requested != "auto":
        return requested
    cached = cached_models(hub_dirs)
    return cached[0] if cached else DEFAULT_MODEL


class FasterWhisperProvider(TranscriptionProvider):
    name = "faster-whisper"

    def __init__(self, model: str = "auto", device: str = "auto", compute_type: str = "auto"):
        self.model_size = select_model(model)
        _log.info("faster-whisper model: %s (requested: %s)", self.model_size, model)
        self.device = device
        self.compute_type = compute_type

    @property
    def resolved_model(self) -> str:
        return self.model_size

    def is_available(self, *, offline: bool) -> tuple[bool, str]:
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return False, "faster-whisper not installed (pip install video-edit-agent[local])"
        return True, "OK"

    def _load_model(self):
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise TranscriptionUnavailable("faster-whisper not installed") from e

        device = self.device if self.device != "auto" else "cpu"
        compute_type = self.compute_type if self.compute_type != "auto" else "int8"
        key = (self.model_size, device, compute_type)
        if key not in _model_cache:
            from video_edit_agent.core import data_root

            root = str(data_root.whisper_root())
            attempts = (  # shared models first, then a copy already in the old default cache, then fetch to shared
                {"download_root": root, "local_files_only": True}, {"local_files_only": True},
                {"download_root": root},
            )
            try:
                last: Exception | None = None
                for extra in attempts:
                    try:
                        _model_cache[key] = WhisperModel(
                            self.model_size, device=device, compute_type=compute_type, **extra,
                        )
                        break
                    except Exception as inner:  # noqa: BLE001 - try the next source
                        last = inner
                else:
                    raise last  # type: ignore[misc]
            except Exception as e:
                raise TranscriptionUnavailable(
                    f"Local Whisper model '{self.model_size}' is not available locally and could not be "
                    f"prepared ({e}). Run `videoedit setup` first, or prepare it explicitly before going "
                    f"offline."
                ) from e
        return _model_cache[key]

    def transcribe(self, audio_path: Path, *, language: str = "auto", locale: str | None = None) -> Transcript:
        model = self._load_model()
        lang = None if language in ("auto", None) else language.split("-")[0]
        segments_iter, info = model.transcribe(
            str(audio_path),
            language=lang,
            word_timestamps=True,
            vad_filter=False,  # keep fillers/false starts — verbatim is an editing signal
        )

        segments: list[Segment] = []
        for idx, seg in enumerate(segments_iter):
            words = [
                Word(word=w.word.strip(), start=w.start, end=w.end, confidence=float(w.probability))
                for w in (seg.words or [])
            ]
            segments.append(
                Segment(id=f"s{idx}", speaker=None, start=seg.start, end=seg.end, text=seg.text.strip(), words=words)
            )

        return Transcript(
            provider=self.name,
            language=info.language or (lang or "auto"),
            locale=locale,
            duration=info.duration or (segments[-1].end if segments else 0.0),
            speakers=[],
            segments=segments,
            verbatim=True,
        )
