"""Transcription provider router (spec sections 5, 6, 24).

Auto priority: Gemini -> ElevenLabs -> Local Faster-Whisper. If no keys are
available, Local Faster-Whisper is used automatically without asking for a
key. In strict offline mode, only local providers are ever attempted.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from video_edit_agent.core.config import TranscriptionConfig
from video_edit_agent.core.schemas import Transcript
from video_edit_agent.transcription.base import TranscriptionProvider, TranscriptionUnavailable
from video_edit_agent.transcription.providers.elevenlabs import ElevenLabsProvider
from video_edit_agent.transcription.providers.faster_whisper import FasterWhisperProvider
from video_edit_agent.transcription.providers.gemini import GeminiTranscriptionProvider
from video_edit_agent.transcription.providers.openai_whisper import OpenAIWhisperProvider
from video_edit_agent.transcription.providers.whisper_cpp import WhisperCppProvider

logger = logging.getLogger(__name__)

OFFLINE_SAFE_PROVIDERS = {"faster-whisper", "openai-whisper", "whisper.cpp"}


def build_providers(cfg: TranscriptionConfig, gemini_model: str) -> dict[str, TranscriptionProvider]:
    return {
        "gemini": GeminiTranscriptionProvider(model=gemini_model),
        "elevenlabs": ElevenLabsProvider(),
        "faster-whisper": FasterWhisperProvider(
            model=cfg.local.model, device=cfg.local.device, compute_type=cfg.local.compute_type
        ),
        "openai-whisper": OpenAIWhisperProvider(),
        "whisper.cpp": WhisperCppProvider(),
    }


class TranscriptionRouter:
    def __init__(
        self, cfg: TranscriptionConfig, *, offline: bool, gemini_model: str = "gemini-3.5-flash",
        prefer_local: bool = False,
    ):
        self.cfg = cfg
        self.offline = offline
        # prefer_local: private, minimum-capability runs (surgical edits) try the on-device providers first and only
        # reach a cloud provider when no local one can run. A key being present never promotes a cloud provider.
        self.prefer_local = prefer_local
        self.providers = build_providers(cfg, gemini_model)

    def _candidate_order(self) -> list[str]:
        if self.cfg.provider != "auto":
            return [self.cfg.provider]
        order = list(self.cfg.priority)
        if "faster-whisper" not in order:
            order.append("faster-whisper")
        if self.prefer_local:
            local = [n for n in order if n in OFFLINE_SAFE_PROVIDERS]
            local += [n for n in sorted(OFFLINE_SAFE_PROVIDERS) if n not in local]
            return local + [n for n in order if n not in OFFLINE_SAFE_PROVIDERS]
        return order

    def transcribe(self, audio_path: Path, *, on_attempt=None) -> Transcript:
        errors: list[str] = []
        for name in self._candidate_order():
            provider = self.providers.get(name)
            if provider is None:
                continue
            if self.offline and name not in OFFLINE_SAFE_PROVIDERS:
                errors.append(f"{name}: skipped (offline mode)")
                continue
            available, reason = provider.is_available(offline=self.offline)
            if on_attempt:
                on_attempt(name, available, reason)
            if not available:
                errors.append(f"{name}: {reason}")
                continue
            try:
                transcript = provider.transcribe(audio_path, language=self.cfg.language, locale=self._locale(self.cfg))
                if transcript.model is None:
                    transcript.model = provider.resolved_model  # provenance: the model that actually ran
                return transcript
            except TranscriptionUnavailable as e:
                errors.append(f"{name}: {e}")
                continue

        raise TranscriptionUnavailable(
            "No transcription provider could run. Attempts:\n  " + "\n  ".join(errors)
        )

    def expected_identity(self) -> tuple[str, str | None] | None:
        """(provider, resolved model) of the provider a transcription run would use now, or None when none could
        run. Resolved before deciding whether a cached transcript is still valid."""
        for name in self._candidate_order():
            provider = self.providers.get(name)
            if provider is None or (self.offline and name not in OFFLINE_SAFE_PROVIDERS):
                continue
            if provider.is_available(offline=self.offline)[0]:
                return name, provider.resolved_model
        return None

    def cache_is_valid(self, cached: Transcript, *, accept_any: bool = False) -> bool:
        """A cached transcript is reusable only if it came from the provider AND model this run would use.
        Legacy transcripts without model provenance are stale (refreshed once), not an error.

        `accept_any` is for private, minimum-capability runs: an existing transcript of the unchanged audio is
        reused whatever produced it, so such a run never spends a (cloud) transcription just to re-validate."""
        if accept_any:
            return True
        expected = self.expected_identity()
        if expected is None:
            return True  # nothing could re-transcribe; resuming from the cache is the only option
        return (cached.provider, cached.model) == expected

    @staticmethod
    def _locale(cfg: TranscriptionConfig) -> str | None:
        return None if cfg.locale in ("auto", None) else cfg.locale


def save_transcript(transcript: Transcript, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(transcript.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")


def load_transcript(path: Path) -> Transcript:
    return Transcript.model_validate(json.loads(path.read_text(encoding="utf-8")))
