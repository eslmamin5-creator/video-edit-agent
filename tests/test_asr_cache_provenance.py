"""Transcript provenance and cache validity: a cached transcript is reused only when it came from the provider
AND the concrete model the current run would use. Synthetic data only."""
from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import make_transcript
from tests.test_pipeline_review_mode import (  # noqa: F401
    pipeline_env,
    planned_specs,
    three_clip_edl,
)
from video_edit_agent.core import pipeline as pipeline_mod
from video_edit_agent.core.config import TranscriptionConfig
from video_edit_agent.core.media import content_hash
from video_edit_agent.core.project import ProjectMemory, ProjectPaths
from video_edit_agent.core.schemas import Transcript
from video_edit_agent.transcription.providers import faster_whisper as fw
from video_edit_agent.transcription.router import (
    TranscriptionRouter,
    load_transcript,
    save_transcript,
)


def _tr(model: str | None, provider: str = "faster-whisper") -> Transcript:
    t = make_transcript([("hello there friend", 0.0, 1.5)])
    t.provider, t.model = provider, model
    return t


def _router(monkeypatch, tmp_path: Path, cached_models: list[str], requested: str = "auto") -> TranscriptionRouter:
    """A real router whose faster-whisper provider resolves `requested` against a fake local cache."""
    monkeypatch.setattr(fw, "cached_models", lambda hub_dirs=None: list(cached_models))
    monkeypatch.setattr(fw.FasterWhisperProvider, "is_available", lambda self, *, offline: (True, "OK"))
    cfg = TranscriptionConfig(provider="faster-whisper")
    cfg.local.model = requested
    return TranscriptionRouter(cfg, offline=True)


def test_cached_small_is_rejected_when_auto_now_selects_turbo(monkeypatch, tmp_path):
    r = _router(monkeypatch, tmp_path, ["large-v3-turbo", "small"])
    assert r.expected_identity() == ("faster-whisper", "large-v3-turbo")
    assert r.cache_is_valid(_tr("small")) is False


def test_cached_turbo_is_reused_when_auto_selects_turbo(monkeypatch, tmp_path):
    r = _router(monkeypatch, tmp_path, ["large-v3-turbo", "small"])
    assert r.cache_is_valid(_tr("large-v3-turbo")) is True


def test_legacy_cache_without_model_is_stale_not_an_error(monkeypatch, tmp_path):
    legacy = tmp_path / "legacy.transcript.json"
    data = _tr("small").model_dump(mode="json")
    data.pop("model")  # a transcript written before provenance existed
    legacy.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_transcript(legacy)  # still deserializes
    assert loaded.model is None
    assert _router(monkeypatch, tmp_path, ["large-v3-turbo"]).cache_is_valid(loaded) is False


def test_explicit_model_participates_in_cache_validation(monkeypatch, tmp_path):
    r = _router(monkeypatch, tmp_path, ["large-v3-turbo", "small"], requested="medium")
    assert r.expected_identity() == ("faster-whisper", "medium")
    assert r.cache_is_valid(_tr("medium")) is True
    assert r.cache_is_valid(_tr("large-v3-turbo")) is False  # the best cached model is not what was asked for


def test_incompatible_provider_provenance_is_stale(monkeypatch, tmp_path):
    r = _router(monkeypatch, tmp_path, ["small"])
    assert r.cache_is_valid(_tr("small", provider="gemini")) is False


def test_new_transcript_persists_the_resolved_model_not_auto(monkeypatch, tmp_path):
    r = _router(monkeypatch, tmp_path, ["large-v3-turbo"])
    prov = r.providers["faster-whisper"]
    monkeypatch.setattr(prov, "transcribe", lambda *_a, **_k: make_transcript([("a b c", 0.0, 1.0)]))
    out = r.transcribe(tmp_path / "a.wav")
    assert out.model == "large-v3-turbo" and out.model != "auto"
    path = tmp_path / "t.json"
    save_transcript(out, path)
    assert json.loads(path.read_text(encoding="utf-8"))["model"] == "large-v3-turbo"


def test_provider_records_its_model_in_the_transcript_it_builds():
    assert fw.FasterWhisperProvider(model="medium").resolved_model == "medium"


# ------------------------------------------------------------------ pipeline: resume / refresh / decision log


class _Router:
    calls = 0
    identity: tuple[str, str | None] | None = ("faster-whisper", "large-v3-turbo")

    def __init__(self, *_a, **_k):
        pass

    def expected_identity(self):
        return self.identity

    def cache_is_valid(self, cached):
        return TranscriptionRouter.cache_is_valid(self, cached)

    def transcribe(self, *_a, **_k):
        type(self).calls += 1
        t = make_transcript([("hello there friend", 0.0, 1.5), ("this is a test", 1.5, 3.0)])
        t.provider, t.model = self.identity
        return t


def _run(video, monkeypatch, cached: Transcript | None):
    _Router.calls = 0
    monkeypatch.setattr(pipeline_mod, "TranscriptionRouter", _Router)
    paths = ProjectPaths.for_source(video)
    cache = paths.cache_dir / f"{content_hash(video)}.transcript.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cached is not None:
        cache.write_text(json.dumps(cached.model_dump(mode="json")), encoding="utf-8")
    pipeline_mod.run_pipeline(video, enable_broll=False, enable_motion=False)
    return " | ".join(ProjectMemory.load_or_new(paths).decisions)


def test_matching_provider_and_model_resumes_without_retranscription(pipeline_env, monkeypatch):  # noqa: F811
    log = _run(pipeline_env, monkeypatch, _tr("large-v3-turbo"))
    assert _Router.calls == 0
    assert "Reused the cached transcript" in log and "faster-whisper/large-v3-turbo" in log


def test_stale_small_cache_is_retranscribed_and_the_log_names_the_actual_model(pipeline_env, monkeypatch):  # noqa: F811
    log = _run(pipeline_env, monkeypatch, _tr("small"))
    assert _Router.calls == 1
    assert "faster-whisper/small" in log and "re-transcribing" in log
    assert "Transcribed with provider: faster-whisper, model: large-v3-turbo" in log


def test_legacy_cache_is_refreshed_once_in_the_pipeline(pipeline_env, monkeypatch):  # noqa: F811
    log = _run(pipeline_env, monkeypatch, _tr(None))
    assert _Router.calls == 1 and "unrecorded model" in log
