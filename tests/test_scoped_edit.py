"""PASS 1: EditScope, the surgical minimum path, local-first ASR, runtime identity and the legacy escape hatch."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.conftest import make_transcript, requires_ffmpeg
from video_edit_agent.cli import main as cli
from video_edit_agent.core import runtime_identity, scoped_edit
from video_edit_agent.core import scope as scope_mod
from video_edit_agent.core.config import AppConfig
from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.core.scope import EditScope
from video_edit_agent.editorial.planner import build_edl
from video_edit_agent.transcription.router import TranscriptionRouter

runner = CliRunner()


# ---- EditScope ----------------------------------------------------------------------------------------------


def test_default_scope_is_surgical_and_names_the_minimum_cleanup():
    s = EditScope.from_request()
    assert s.mode == "surgical" and s.cut_pauses and s.remove_retakes and not s.captions and not s.trims
    assert s.needs_asr and not s.runs_full_pipeline
    assert "captions" in s.skipped() and "b-roll" in s.skipped() and "creative director" in s.skipped()


def test_only_pauses_does_not_remove_retakes():
    s = EditScope.from_request("surgical", ["cut-pauses"])
    assert s.cut_pauses and not s.remove_retakes and not s.captions


def test_trim_only_needs_no_asr():
    s = EditScope.from_request("surgical", cut_first=5.0)
    assert s.trims and s.cut_first == 5.0 and not s.cut_pauses and not s.remove_retakes and not s.needs_asr
    assert "local speech timing" not in s.active()


def test_pauses_plus_captions_is_content_and_only_that():
    s = EditScope.from_request("surgical", ["cut-pauses", "captions"])
    assert s.mode == "content" and s.captions and s.cut_pauses
    assert "captions" in s.active() and "captions" not in s.skipped()
    assert "b-roll" in s.skipped()


def test_only_legacy_runs_the_old_full_pipeline():
    # Pass 2: `creative` is the direct-Remotion path (clean cut + workspace), not the old pipeline.
    assert EditScope.from_request("creative").is_creative
    assert not EditScope.from_request("creative").runs_full_pipeline
    assert EditScope.from_request("legacy").runs_full_pipeline
    assert EditScope.from_request("legacy").skipped() == []


def test_bad_scope_and_operation_are_rejected():
    with pytest.raises(ValueError):
        EditScope.from_request("everything")
    with pytest.raises(ValueError):
        EditScope.from_request("surgical", ["add-motion"])
    with pytest.raises(ValueError):
        EditScope.from_request("surgical", cut_first=-1)


# ---- planner / trim math ------------------------------------------------------------------------------------


def _video(tmp_path: Path) -> Path:
    v = tmp_path / "talk.mp4"
    v.write_bytes(b"x")
    return v


def test_build_edl_without_retake_removal_keeps_every_phrase(tmp_path):
    t = make_transcript([("hello there friend", 0.0, 1.0), ("hello there friend", 1.2, 2.2), ("different line", 2.4, 3.4)])
    edl, verdicts = build_edl(t, _video(tmp_path), remove_retakes=False)
    assert all(v.keep for v in verdicts)
    assert len(edl.clips) >= 1


def test_apply_trim_relays_timeline_and_reports_removed_head_and_tail():
    edl = EDL(clips=[EDLClip(source_file="a.mp4", source_in=0.0, source_out=10.0, timeline_in=0.0, timeline_out=10.0)])
    out = scoped_edit.apply_trim(edl, lo=5.0, hi=9.0)
    assert [(c.source_in, c.source_out, c.timeline_in, c.timeline_out) for c in out.clips] == [(5.0, 9.0, 0.0, 4.0)]
    cuts = scoped_edit.removed_ranges(out, 10.0)
    assert [(c["source_start"], c["source_end"]) for c in cuts] == [(0.0, 5.0), (9.0, 10.0)]


# ---- ASR routing --------------------------------------------------------------------------------------------


def test_surgical_asr_is_local_first_even_when_a_cloud_key_exists(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    cfg = AppConfig.load()
    local = TranscriptionRouter(cfg.transcription, offline=False, prefer_local=True)
    order = local._candidate_order()
    assert order[0] in {"faster-whisper", "openai-whisper", "whisper.cpp"}
    default = TranscriptionRouter(cfg.transcription, offline=False)
    assert default._candidate_order() == list(cfg.transcription.priority) or default._candidate_order()[0] == "gemini"


def test_accept_any_reuses_a_cached_transcript_without_retranscribing():
    cfg = AppConfig.load()
    r = TranscriptionRouter(cfg.transcription, offline=True, prefer_local=True)
    cached = make_transcript([("a b", 0.0, 1.0)], provider="gemini")
    assert r.cache_is_valid(cached, accept_any=True)


# ---- runtime identity ---------------------------------------------------------------------------------------


def test_runtime_identity_reports_package_and_flags_a_checkout_mismatch(tmp_path, monkeypatch):
    ident = runtime_identity.collect_identity(Path.cwd(), offline=True)
    assert ident.version and ident.package_path and "videoedit" in ident.header()
    elsewhere = tmp_path / "other-repo"
    (elsewhere / "src" / "video_edit_agent").mkdir(parents=True)  # another videoedit checkout
    (elsewhere / "src" / "video_edit_agent" / "__init__.py").write_text("", encoding="utf-8")
    if shutil.which("git"):
        subprocess.run(["git", "init", "-q", str(elsewhere)], check=True, capture_output=True)
        mismatched = runtime_identity.collect_identity(elsewhere, offline=True)
        if mismatched.checkout_root:  # a source checkout (not a wheel): another repo's cwd must be flagged
            assert mismatched.mismatch and str(mismatched.checkout_root) in mismatched.mismatch
    plain = tmp_path / "not-a-repo"
    plain.mkdir()
    assert runtime_identity.collect_identity(plain, offline=True).mismatch is None


def test_runtime_command_prints_identity():
    out = runner.invoke(cli.app, ["runtime"])
    assert "version" in out.output and "ASR" in out.output


# ---- the surgical run (needs ffmpeg) ------------------------------------------------------------------------


class _FakeRouter:
    def __init__(self, transcript):
        self.transcript = transcript
        self.calls = 0

    def transcribe(self, audio_path, **kw):
        self.calls += 1
        return self.transcript

    def cache_is_valid(self, cached, *, accept_any=False):
        return accept_any


class _Forbidden:
    """Replaces an unrelated system; touching it fails the test."""

    def __init__(self, name):
        self.name = name

    def __call__(self, *a, **k):
        raise AssertionError(f"{self.name} must not run for a surgical edit")


def _forbid_unrelated_systems(monkeypatch):
    import video_edit_agent.core.project_context as ctx
    from video_edit_agent.advanced import refs
    from video_edit_agent.core import pipeline
    from video_edit_agent.qa import visual

    monkeypatch.setattr(pipeline, "run_pipeline", _Forbidden("run_pipeline"))
    monkeypatch.setattr(cli, "run_pipeline", _Forbidden("run_pipeline"))
    monkeypatch.setattr(cli, "run_creative_for", _Forbidden("creative director"))
    monkeypatch.setattr(refs, "discover_refs", _Forbidden("reference analysis"))
    monkeypatch.setattr(ctx, "resolve_project_context", _Forbidden("project context / references"))
    monkeypatch.setattr(visual, "run_visual_qa", _Forbidden("gemini visual qa"))


def _transcribing_router(monkeypatch):
    t = make_transcript([("hello world", 0.0, 0.7), ("and more words", 1.3, 1.9)], provider="faster-whisper")
    fake = _FakeRouter(t)
    import video_edit_agent.transcription.router as router_mod

    monkeypatch.setattr(router_mod, "TranscriptionRouter", lambda *a, **k: fake)
    return fake


@requires_ffmpeg
def test_surgical_pause_cut_runs_only_its_own_capabilities(sample_video, monkeypatch):
    _forbid_unrelated_systems(monkeypatch)
    fake = _transcribing_router(monkeypatch)
    before = sample_video.read_bytes()
    out = runner.invoke(cli.app, ["edit", str(sample_video), "--do", "cut-pauses", "--offline"])
    assert out.exit_code == 0, out.output
    assert fake.calls == 1
    assert sample_video.read_bytes() == before  # original untouched
    paths = ProjectPaths.for_source(sample_video)
    hist = scoped_edit.load_history(paths.edit_dir)
    assert len(hist["versions"]) == 1
    summary = json.loads(Path(hist["versions"][0]["summary"]).read_text(encoding="utf-8"))
    assert summary["original_untouched"] is True and not summary["scope"]["captions"]
    assert Path(summary["output"]).is_file() and Path(summary["edl"]).is_file()
    low = out.output.lower()
    for banned in ("b-roll", "broll", "motion", "creative director", "remotion", "gemini", "caption", "reference"):
        assert banned not in low, banned
    # nothing of the legacy pipeline's artifacts was produced
    for legacy in ("broll_plan.json", "motion_plan.json", "visual_plan.json", "final.mp4", "preview.mp4"):
        assert not (paths.edit_dir / legacy).exists()
    assert not (paths.edit_dir / "review").exists()


@requires_ffmpeg
def test_trim_only_never_transcribes_and_can_be_undone(sample_video, monkeypatch):
    _forbid_unrelated_systems(monkeypatch)
    import video_edit_agent.transcription.router as router_mod

    monkeypatch.setattr(router_mod, "TranscriptionRouter", _Forbidden("ASR"))
    out = runner.invoke(cli.app, ["edit", str(sample_video), "--cut-first", "0.5"])
    assert out.exit_code == 0, out.output
    assert "No transcription needed" in out.output
    paths = ProjectPaths.for_source(sample_video)
    cur = scoped_edit.current_version(paths.edit_dir)
    summary = json.loads(Path(cur["summary"]).read_text(encoding="utf-8"))
    assert summary["asr"] == {"used": False}
    assert summary["removed_seconds"] == pytest.approx(0.5, abs=0.05)
    assert summary["cuts"][0]["source_start"] == 0.0

    # a second, different edit becomes v002; undo returns to v001 and keeps both files
    assert runner.invoke(cli.app, ["edit", str(sample_video), "--cut-first", "1.0"]).exit_code == 0
    assert scoped_edit.current_version(paths.edit_dir)["n"] == 2
    assert runner.invoke(cli.app, ["undo", str(sample_video)]).exit_code == 0
    assert scoped_edit.current_version(paths.edit_dir)["n"] == 1
    assert all(Path(v["output"]).is_file() for v in scoped_edit.load_history(paths.edit_dir)["versions"])


@requires_ffmpeg
def test_repeating_the_same_request_does_not_render_again(sample_video, monkeypatch):
    _forbid_unrelated_systems(monkeypatch)
    assert runner.invoke(cli.app, ["edit", str(sample_video), "--cut-last", "0.5"]).exit_code == 0
    assert runner.invoke(cli.app, ["edit", str(sample_video), "--cut-last", "0.5"]).exit_code == 0
    assert len(scoped_edit.load_history(ProjectPaths.for_source(sample_video).edit_dir)["versions"]) == 1


@requires_ffmpeg
def test_content_scope_adds_captions_and_nothing_else(sample_video, monkeypatch):
    _forbid_unrelated_systems(monkeypatch)
    _transcribing_router(monkeypatch)
    out = runner.invoke(cli.app, ["edit", str(sample_video), "--do", "cut-pauses,captions", "--offline"])
    assert out.exit_code == 0, out.output
    paths = ProjectPaths.for_source(sample_video)
    cur = scoped_edit.current_version(paths.edit_dir)
    assert cur["scope"]["captions"] is True
    assert list((paths.edit_dir / "surgical").glob("v001.captions.*"))
    assert not (paths.edit_dir / "broll_plan.json").exists() and not (paths.edit_dir / "motion_plan.json").exists()


@requires_ffmpeg
def test_surgical_edit_ignores_approved_legacy_locks(sample_video, monkeypatch):
    """A previously approved creative/advanced lock must not be replayed into a surgical output."""
    paths = ProjectPaths.for_source(sample_video)
    review = paths.edit_dir / "review"
    review.mkdir(parents=True)
    lock = review / "advanced_locks.json"
    lock.write_text(json.dumps({"locks": [{"id": "x", "status": "approved"}]}), encoding="utf-8")
    import video_edit_agent.review.locked_treatments as locks
    from video_edit_agent.creative import replay

    monkeypatch.setattr(locks, "locks_for_render", _Forbidden("locked treatment replay"))
    monkeypatch.setattr(replay, "dynamic_scene_overlays", _Forbidden("dynamic scene replay"))
    out = runner.invoke(cli.app, ["edit", str(sample_video), "--cut-first", "0.3"])
    assert out.exit_code == 0, out.output
    assert lock.read_text(encoding="utf-8") == json.dumps({"locks": [{"id": "x", "status": "approved"}]})


# ---- legacy escape hatch ------------------------------------------------------------------------------------


def test_legacy_scope_still_runs_the_full_pipeline(tmp_path, monkeypatch):
    from types import SimpleNamespace

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    seen = {"pipeline": 0}

    def fake_pipeline(*a, **kw):
        seen["pipeline"] += 1
        return SimpleNamespace(
            ready_for_final_render=True, review_dir=None, warnings=[], final_output=tmp_path / "f.mp4",
            draft_output=None, qa_report=None,
        )

    monkeypatch.setattr(cli, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(cli, "run_creative_for", lambda *a, **k: None)
    out = runner.invoke(cli.app, ["edit", str(video), "--scope", "legacy", "--yes"])
    assert out.exit_code == 0, out.output
    assert seen["pipeline"] == 1


def test_scope_module_constants_are_stable():
    assert scope_mod.MODES == ("surgical", "content", "creative", "legacy") and scope_mod.DEFAULT_MODE == "surgical"
