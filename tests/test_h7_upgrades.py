"""Comprehensive tests for Commit H7 upgrades:
1. Transcript & Cue Review Gate (chronological captions + Behind-Subject Option A / Option B)
2. Matte Sync & Duration Guard (.meta.json, source_fps default, 10s limit + --allow-long-matte,
   progress flush, and tools.lint() MATTE_SYNC_MISMATCH detection)
3. AI Visual Enrichment via Asset Router (GEMINI_API_KEY + human approval + clean offline fallback)
4. User Local SFX/Fonts libraries (VIDEOEDIT_USER_SFX_DIR & VIDEOEDIT_USER_FONTS_DIR with Arabic
   Unicode paths + subfolders) alongside shipped 5x CC0-1.0 WAV defaults and Google Fonts OFL fallback
5. .env.example & .gitignore verification
"""
from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest
from typer.testing import CliRunner

from video_edit_agent.cli import main as cli_main
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.creative_motion import asset_router as ar
from video_edit_agent.creative_motion import production_brief as pb
from video_edit_agent.creative_motion import review as rv
from video_edit_agent.creative_motion import tools, workspace
from video_edit_agent.providers import gemini_client
from video_edit_agent.sound.registry import SFX_DIR_ENV, default_sfx_dir, load_registry

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_MD = REPO_ROOT / ".claude" / "skills" / "adaptive-visual-creative-director" / "SKILL.md"
GUIDANCE_02 = REPO_ROOT / "src" / "video_edit_agent" / "creative_motion" / "guidance" / "02_remotion.md"
GUIDANCE_03 = REPO_ROOT / "src" / "video_edit_agent" / "creative_motion" / "guidance" / "03_brief_and_qa.md"

runner = CliRunner()


def _write_wav(path: Path, *, payload: bytes = b"\x01\x00" * 200) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(payload)
    return path


def _make_minimal_lint_workspace(tmp_path: Path, *, fps: float = 30.0, duration_s: float = 15.0) -> tuple[Path, Path]:
    cdir = tmp_path / "edit" / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "public" / "matte").mkdir(parents=True, exist_ok=True)
    (ws / "package.json").write_text('{"name": "h7-test"}\n', encoding="utf-8")
    (ws / "src" / "index.ts").write_text("export {};\n", encoding="utf-8")
    (ws / "src" / "Root.tsx").write_text("export const Root = () => null;\n", encoding="utf-8")
    (ws / "public" / "clean.mp4").write_bytes(b"fake-clean-mp4")
    (ws / "public" / "meta.json").write_text(
        json.dumps(
            {
                "fps": fps,
                "width": 1080,
                "height": 1920,
                "durationInFrames": round(duration_s * fps),
                "duration_s": duration_s,
            }
        ),
        encoding="utf-8",
    )
    (cdir / "brief.md").write_text("USE: clean motion\nADAPT: layout\nDO NOT USE: clutter\n", encoding="utf-8")
    return cdir, ws


# ---------------------------------------------------------------------------
# 1. Transcript & Cue Review Gate (instructions, skill, guidance)
# ---------------------------------------------------------------------------


def test_transcript_and_cue_review_gate_present_in_all_required_docs():
    required_docs = (
        ("CLAUDE.md", REPO_ROOT / "CLAUDE.md"),
        ("agent/core_instructions.md", REPO_ROOT / "agent" / "core_instructions.md"),
        ("agent/adapters/claude.md", REPO_ROOT / "agent" / "adapters" / "claude.md"),
        ("SKILL.md", SKILL_MD),
        ("03_brief_and_qa.md", GUIDANCE_03),
    )
    for label, path in required_docs:
        text = path.read_text(encoding="utf-8")
        assert "Transcript & Cue Review Gate" in text, f"Missing gate title in {label}"
        assert "Option A" in text and "Option B" in text, f"Missing Option A / Option B in {label}"
        assert "Behind-Subject" in text, f"Missing Behind-Subject cue mention in {label}"
        assert "videoedit studio matte" in text, f"Missing pre-matte gate reference in {label}"
        low = text.lower()
        assert "chronological" in low or "time order" in low, f"Missing chronological caption order in {label}"
        assert "wait" in low and "approval" in low, f"Missing user approval wait in {label}"


# ---------------------------------------------------------------------------
# 2. Matte Sync & Duration Guard
# ---------------------------------------------------------------------------


def test_make_matte_writes_meta_json_defaults_to_source_fps_and_flushes_progress(
    tmp_path: Path, monkeypatch, capsys
):
    import video_edit_agent.core.media as media_mod
    import video_edit_agent.subject.compositor as compositor_mod
    import video_edit_agent.subject.detect as detect_mod

    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=25.0, duration_s=20.0)
    clean_video = ws / "public" / "clean.mp4"
    cache_dir = tmp_path / "cache"
    fake_cut = tmp_path / "cutout.mov"
    fake_cut.write_bytes(b"fake-qtrle-mov")

    monkeypatch.setattr(detect_mod, "is_available", lambda: True)
    recorded_calls: list[dict] = []

    def fake_render_cutout(src, start, end, cdir_arg, **kwargs):
        recorded_calls.append({"start": start, "end": end, **kwargs})
        return fake_cut

    def fake_ffmpeg_run(cmd, **kwargs):
        out_file = Path(cmd[-1])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(b"fake-vp9-webm")
        return type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(compositor_mod, "render_subject_cutout", fake_render_cutout)
    monkeypatch.setattr(media_mod, "run", fake_ffmpeg_run)

    res = tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=2.0,
        end=5.5,
        name="hook_beat",
        generate_qa=False,
    )

    # Default sample_fps matches source_fps (25.0), NOT arbitrary 6.0
    assert res.sample_fps == 25.0
    assert len(recorded_calls) == 1
    assert recorded_calls[0]["sample_fps"] == 25.0
    assert recorded_calls[0]["output_fps"] == 25.0

    # Sidecar .meta.json exists beside .webm with required fields
    meta_file = ws / "public" / "matte" / "hook_beat.meta.json"
    assert res.meta_path == meta_file
    assert meta_file.is_file()
    meta_data = json.loads(meta_file.read_text(encoding="utf-8"))
    assert meta_data["start_sec"] == 2.0
    assert meta_data["end_sec"] == 5.5
    assert meta_data["source_fps"] == 25.0
    assert meta_data["sample_fps"] == 25.0
    assert meta_data["start_frame"] == 50
    assert meta_data["end_frame"] == 138

    # Progress lines printed
    out_text = capsys.readouterr().out
    assert "[matte]" in out_text
    assert "hook_beat" in out_text
    del cdir


def test_make_matte_rejects_clips_over_10s_unless_allow_long_matte(tmp_path: Path, monkeypatch):
    import video_edit_agent.core.media as media_mod
    import video_edit_agent.subject.compositor as compositor_mod
    import video_edit_agent.subject.detect as detect_mod

    _cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=25.0)
    clean_video = ws / "public" / "clean.mp4"
    cache_dir = tmp_path / "cache"
    fake_cut = tmp_path / "cut.mov"
    fake_cut.write_bytes(b"mov")

    monkeypatch.setattr(detect_mod, "is_available", lambda: True)
    monkeypatch.setattr(compositor_mod, "render_subject_cutout", lambda *a, **k: fake_cut)
    monkeypatch.setattr(
        media_mod,
        "run",
        lambda cmd, **kw: (
            Path(cmd[-1]).write_bytes(b"webm"),
            type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})(),
        )[1],
    )

    with pytest.raises(ValueError, match=r"10\.0s.*--allow-long-matte"):
        tools.make_matte(ws, clean_video, cache_dir, start=0.0, end=12.5, name="too_long", generate_qa=False)

    # Allowed when allow_long_matte=True
    res = tools.make_matte(
        ws,
        clean_video,
        cache_dir,
        start=0.0,
        end=12.5,
        name="long_ok",
        generate_qa=False,
        allow_long_matte=True,
    )
    assert res.path.is_file()
    assert res.meta_path is not None and res.meta_path.is_file()


def test_cli_studio_matte_passes_allow_long_matte_flag(tmp_path: Path, monkeypatch):
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"stub")
    cdir, _ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=20.0)
    edit_dir = cdir.parent
    (cdir / "manifest.json").write_text(json.dumps({"version": 1}), encoding="utf-8")
    monkeypatch.setattr(studio_cli, "_edit_dir", lambda _v: edit_dir)

    seen_kwargs: list[dict] = []

    def fake_make_matte(ws_arg, clean_arg, cache_arg, **kwargs):
        seen_kwargs.append(kwargs)
        if kwargs["end"] - kwargs["start"] > 10.0 and not kwargs.get("allow_long_matte"):
            raise ValueError("Matte clip duration exceeds 10.0s limit; pass --allow-long-matte")
        p = ws_arg / "public" / "matte" / f"{kwargs['name']}.webm"
        mp = p.with_suffix(".meta.json")
        return tools.MatteResult(path=p, public_name=f"matte/{p.name}", sample_fps=30.0, meta_path=mp)

    monkeypatch.setattr(studio_cli.tools, "make_matte", fake_make_matte)

    blocked = runner.invoke(cli_main.app, ["studio", "matte", str(video), "--start", "0", "--end", "12"])
    assert blocked.exit_code == 1
    assert "--allow-long-matte" in blocked.output

    allowed = runner.invoke(
        cli_main.app,
        ["studio", "matte", str(video), "--start", "0", "--end", "12", "--allow-long-matte"],
    )
    assert allowed.exit_code == 0, allowed.output
    assert seen_kwargs[-1]["allow_long_matte"] is True


def _stage_matte_pair(ws: Path, name: str, start_sec: float, end_sec: float, source_fps: float = 30.0) -> None:
    matte_dir = ws / "public" / "matte"
    matte_dir.mkdir(parents=True, exist_ok=True)
    (matte_dir / f"{name}.webm").write_bytes(b"fake-webm")
    (matte_dir / f"{name}.meta.json").write_text(
        json.dumps({"start_sec": start_sec, "end_sec": end_sec, "source_fps": source_fps}),
        encoding="utf-8",
    )


def test_lint_matte_sync_mismatch_detects_offset_and_overlap_and_accepts_synced(tmp_path: Path):
    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=15.0)
    _stage_matte_pair(ws, "beat1", start_sec=3.0, end_sec=6.0, source_fps=30.0)
    _stage_matte_pair(ws, "beat2", start_sec=6.0, end_sec=9.0, source_fps=30.0)
    _stage_matte_pair(ws, "overlap", start_sec=5.0, end_sec=8.0, source_fps=30.0)

    main_tsx = ws / "src" / "Main.tsx"

    # 1. Properly synced non-overlapping mattes -> zero MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} transparent muted />
            </Sequence>
            <Sequence from={195} durationInFrames={75}>
              <OffthreadVideo src={staticFile("matte/beat2.webm")} startFrom={15} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    findings = tools.lint(cdir)
    assert not any(f.code == "MATTE_SYNC_MISMATCH" for f in findings), findings

    # 2. Mismatched startFrom (double offset: Sequence from=90 AND startFrom=90) -> MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} startFrom={90} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    codes = [f.code for f in tools.lint(cdir)]
    assert "MATTE_SYNC_MISMATCH" in codes

    # 3. Missing Sequence offset on <Video> when start_sec=3.0 -> MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, Video, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <Video src={staticFile("clean.mp4")} />
            <Video src={staticFile("matte/beat1.webm")} transparent muted />
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    codes = [f.code for f in tools.lint(cdir)]
    assert "MATTE_SYNC_MISMATCH" in codes

    # 4. Overlapping mattes (beat1: 90..180 and overlap: 150..240) -> MATTE_SYNC_MISMATCH
    main_tsx.write_text(
        """
        import {AbsoluteFill, OffthreadVideo, Sequence, staticFile} from "remotion";
        export const Main = () => (
          <AbsoluteFill>
            <OffthreadVideo src={staticFile("clean.mp4")} />
            <Sequence from={90} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/beat1.webm")} transparent muted />
            </Sequence>
            <Sequence from={150} durationInFrames={90}>
              <OffthreadVideo src={staticFile("matte/overlap.webm")} transparent muted />
            </Sequence>
          </AbsoluteFill>
        );
        """,
        encoding="utf-8",
    )
    overlap_findings = [f for f in tools.lint(cdir) if f.code == "MATTE_SYNC_MISMATCH"]
    assert overlap_findings and any("overlaps" in f.message.lower() for f in overlap_findings)


# ---------------------------------------------------------------------------
# 3. AI Visual Enrichment via Asset Router
# ---------------------------------------------------------------------------


def test_ai_visual_enrichment_docs_and_asset_router_behavior(tmp_path: Path, monkeypatch):
    # Verify docs mention AI Visual Enrichment + GEMINI_API_KEY + fallback
    for label, path in (("SKILL.md", SKILL_MD), ("02_remotion.md", GUIDANCE_02)):
        text = path.read_text(encoding="utf-8")
        assert "GEMINI_API_KEY" in text, label
        assert "Asset Router" in text, label
        assert "SVG" in text, label

    cdir, ws = _make_minimal_lint_workspace(tmp_path, fps=30.0, duration_s=10.0)
    beat = {
        "beat_id": "beat-hero",
        "timing": {
            "start_s": 0.0,
            "end_s": 4.0,
            "start_frame": 0,
            "end_frame": 120,
            "transcript_sync": "دي الفكرة الأساسية",
        },
        "meaning": "Introduce the core visual metaphor.",
        "visual_purpose": "Custom artistic background behind key message.",
        "medium": "Custom illustrated backdrop behind subject",
        "composition": "Full-bleed editorial background with clean depth.",
        "speaker_treatment": "Matted speaker over bespoke scene.",
        "assets": [
            {
                "name": "hero-art-background",
                "required": True,
                "usage": "Custom artistic background scene for key moment",
                "candidate_source": "remotion_vector",
            }
        ],
        "layering_depth_opacity": "BG generated art -> subject matte.",
        "color_treatment": "Warm studio grade.",
        "motion_choreography": {
            "entrance": "Soft fade-in",
            "build": "Subtle scale",
            "hold": "Steady hold",
            "exit": "Dissolve",
            "easing_dynamics": "Smooth ease-out",
        },
        "sound_cues": "Voice primary.",
        "transitions": "Clean cut.",
        "remotion_constraints": "Local staticFile assets only.",
        "rejected_shortcuts": ["Do not replace with simple linear SVG icons."],
        "scene_acceptance_criteria": ["Matches brief."],
        "on_screen_text": [],
        "reference_links": [],
    }
    pb.save_production_brief(
        cdir,
        {
            "version": pb.SCHEMA_VERSION,
            "status": pb.STATUS_COMPLETE,
            "created_at": "2026-12-08T00:00:00+00:00",
            "beats": [beat],
        },
    )

    # Case A: GEMINI_API_KEY absent -> clean offline fallback, never silently degrades to SVG vector
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gemini_client, "is_available", lambda: False)
    status_off = ar.ai_enrichment_status(cdir)
    assert status_off["enabled"] is False
    assert status_off["fallback_mode"] == "local_clean"

    doc_off = ar.route_assets(cdir, allow_gemini=True, materialize=True)
    entry_off = doc_off["assets"][0]
    assert entry_off["selected_tier"] != ar.TIER_REMOTION_VECTOR
    assert entry_off["silent_degradation_blocked"] is True
    assert entry_off["status"] == ar.STATUS_UNRESOLVED
    assert entry_off["fallback_plan"]

    # Case B: GEMINI_API_KEY present in project .env + available -> requires human approval, then generates
    (tmp_path / ".env").write_text("GEMINI_API_KEY=AIzaSyTestFakeKey1234567890\n", encoding="utf-8")
    monkeypatch.setattr(gemini_client, "is_available", lambda: True)
    status_on = ar.ai_enrichment_status(cdir)
    assert status_on["enabled"] is True
    assert status_on["key_present"] is True
    assert status_on["requires_user_approval"] is True

    doc_pending = ar.route_assets(cdir, allow_gemini=True, materialize=True, overwrite=True)
    assert doc_pending["assets"][0]["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert doc_pending["assets"][0]["status"] == ar.STATUS_PENDING_APPROVAL

    def fake_gen(prompt: str, output_path: Path, model: str = "gemini-2.5-flash-image") -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"\x89PNG\r\n\x1a\nfake-art")
        return output_path

    monkeypatch.setattr(gemini_client, "generate_image", fake_gen)
    aid = doc_pending["assets"][0]["asset_id"]
    rv.present_asset_generation(cdir, aid, prompt="Custom artistic background")
    rv.approve_asset_generation(cdir, aid, user_quote="موافق ولّد الخلفية الفنية")

    doc_gen = ar.route_assets(cdir, allow_gemini=True, materialize=True, overwrite=True)
    entry_gen = doc_gen["assets"][0]
    assert entry_gen["selected_tier"] == ar.TIER_GEMINI_GENERATED
    assert entry_gen["status"] == ar.STATUS_GENERATED
    assert entry_gen["public_path"] and (ws / "public" / entry_gen["public_path"]).is_file()


# ---------------------------------------------------------------------------
# 4. User Local SFX Library (VIDEOEDIT_USER_SFX_DIR) & Shipped CC0-1.0 Pack
# ---------------------------------------------------------------------------


def test_shipped_cc0_default_sfx_pack_has_5_wavs_and_stages_cleanly(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(SFX_DIR_ENV, raising=False)
    monkeypatch.delenv(tools.USER_SFX_DIR_ENV, raising=False)

    sfx_root = default_sfx_dir()
    reg = load_registry(sfx_root)
    assert len(reg.assets) == 5
    for asset in reg.assets:
        assert asset.license == "CC0-1.0"
        resolved = reg.path(asset.id)
        assert resolved is not None and resolved.is_file()
        assert resolved.suffix.lower() == ".wav"

    cdir, ws = _make_minimal_lint_workspace(tmp_path)
    entries = tools.stage_audio_assets(ws, creative_dir=cdir)
    assert len(entries) == 5
    assert all(e["license"] == "CC0-1.0" for e in entries)
    assert all(e["source"] == "licensed_sfx_pack" for e in entries)
    assert all((ws / "public" / e["public"]).is_file() for e in entries)


def test_stage_audio_assets_reads_user_sfx_dir_arabic_path_and_prefers_clean_sfx(tmp_path: Path, monkeypatch):
    arabic_sfx_dir = (
        tmp_path
        / "ملفاتي كتابة المحتوى والتسويق الالكتروني"
        / "07 - البراند الشخصي LinkedIn"
        / "06 - الأصول والتصميم"
        / "sound effect"
    )
    _write_wav(arabic_sfx_dir / "Swooshes" / "Swoosh Clean 01.wav", payload=b"\x01\x00" * 150)
    _write_wav(arabic_sfx_dir / "Icon Button Pop.wav", payload=b"\x02\x00" * 150)
    _write_wav(arabic_sfx_dir / "Tech_Appear_Soft.wav", payload=b"\x03\x00" * 150)
    _write_wav(arabic_sfx_dir / "Zoom In Fast.wav", payload=b"\x04\x00" * 150)
    _write_wav(arabic_sfx_dir / "Ting Correct.wav", payload=b"\x05\x00" * 150)
    _write_wav(arabic_sfx_dir / "Wrong Answer Buzzer.wav", payload=b"\x06\x00" * 150)
    _write_wav(arabic_sfx_dir / "Paper Slide.wav", payload=b"\x07\x00" * 150)
    _write_wav(arabic_sfx_dir / "Digital Next Page Transition.wav", payload=b"\x08\x00" * 150)
    # Noisy unrelated file should be skipped when clean preferred matches exist
    _write_wav(arabic_sfx_dir / "Random Meme Airhorn.wav", payload=b"\x09\x00" * 150)

    monkeypatch.setenv(tools.USER_SFX_DIR_ENV, str(arabic_sfx_dir))
    empty_reg = tmp_path / "empty_reg"
    empty_reg.mkdir()
    cdir, ws = _make_minimal_lint_workspace(tmp_path)

    entries = tools.stage_audio_assets(ws, creative_dir=cdir, sfx_dir=empty_reg)
    staged_names = {e["name"] for e in entries}
    assert len(entries) == 8
    assert "Swoosh Clean 01.wav" in staged_names
    assert "Icon Button Pop.wav" in staged_names
    assert "Tech_Appear_Soft.wav" in staged_names
    assert "Zoom In Fast.wav" in staged_names
    assert "Ting Correct.wav" in staged_names
    assert "Wrong Answer Buzzer.wav" in staged_names
    assert "Paper Slide.wav" in staged_names
    assert "Digital Next Page Transition.wav" in staged_names
    assert "Random Meme Airhorn.wav" not in staged_names
    assert all(e["source"] == "user_sfx_library" for e in entries)
    assert all((ws / "public" / e["public"]).is_file() for e in entries)

    # Path hygiene: private Arabic directory path must never leak into returned entries
    serialized = json.dumps(entries, ensure_ascii=False)
    assert "ملفاتي كتابة المحتوى" not in serialized
    assert str(tmp_path) not in serialized


# ---------------------------------------------------------------------------
# 5. User Local Fonts Library (VIDEOEDIT_USER_FONTS_DIR) + Google Fonts OFL Fallback
# ---------------------------------------------------------------------------


def test_stage_fonts_copies_from_user_fonts_dir_direct_and_subfolders(tmp_path: Path, monkeypatch):
    arabic_fonts_dir = (
        tmp_path
        / "ملفاتي كتابة المحتوى والتسويق الالكتروني"
        / "07 - البراند الشخصي LinkedIn"
        / "06 - الأصول والتصميم"
        / "fonts"
    )
    arabic_fonts_dir.mkdir(parents=True)
    # Direct font files
    (arabic_fonts_dir / "Lalezar-Regular.ttf").write_bytes(b"TTF-LALEZAR-DATA")
    (arabic_fonts_dir / "Cairo-Bold.ttf").write_bytes(b"TTF-CAIRO-DATA")
    (arabic_fonts_dir / "Tajawal-Regular.ttf").write_bytes(b"TTF-TAJAWAL-DATA")
    # Subfolder (like IBM/)
    ibm_dir = arabic_fonts_dir / "IBM"
    ibm_dir.mkdir()
    (ibm_dir / "IBMPlexSansArabic-Regular.ttf").write_bytes(b"TTF-IBM-REG")
    (ibm_dir / "IBMPlexSansArabic-Bold.ttf").write_bytes(b"TTF-IBM-BOLD")
    # Unrelated font should NOT be copied
    (arabic_fonts_dir / "UnrelatedFont.ttf").write_bytes(b"TTF-OTHER")

    monkeypatch.setenv(workspace.USER_FONTS_DIR_ENV, str(arabic_fonts_dir))
    cdir, ws = _make_minimal_lint_workspace(tmp_path)

    download_called: list[str] = []

    def fail_if_downloaded(url: str, dest: Path) -> Path | None:
        download_called.append(url)
        return None

    entries = workspace.stage_fonts(
        ws,
        ["Lalezar", "IBM Plex Sans Arabic", "Cairo", "Tajawal"],
        downloader=fail_if_downloaded,
        creative_dir=cdir,
    )

    assert download_called == [], "Local fonts must be copied without hitting Google Fonts"
    staged = [e for e in entries if e["status"] == "staged"]
    staged_names = {e["name"] for e in staged}
    assert staged_names == {
        "Lalezar-Regular.ttf",
        "IBMPlexSansArabic-Regular.ttf",
        "IBMPlexSansArabic-Bold.ttf",
        "Cairo-Bold.ttf",
        "Tajawal-Regular.ttf",
    }
    assert all(e["source"] == "user_fonts_library" for e in staged)
    assert all((ws / "public" / e["public"]).is_file() for e in staged)
    assert not (ws / "public" / "brand" / "fonts" / "UnrelatedFont.ttf").exists()

    # Path hygiene: private directory must never appear in entries
    serialized = json.dumps(entries, ensure_ascii=False)
    assert "ملفاتي كتابة المحتوى" not in serialized
    assert str(tmp_path) not in serialized


def test_stage_fonts_falls_back_to_google_fonts_ofl_and_handles_offline_cleanly(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(workspace.USER_FONTS_DIR_ENV, raising=False)
    cdir, ws = _make_minimal_lint_workspace(tmp_path)

    downloaded_urls: list[str] = []

    def mock_ofl_downloader(url: str, dest: Path) -> Path:
        downloaded_urls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"OFL-TTF-BYTES")
        return dest

    entries = tools.stage_fonts(
        ws,
        ["Lalezar", "IBM Plex Sans Arabic", "Cairo"],
        downloader=mock_ofl_downloader,
        creative_dir=cdir,
    )

    assert len(downloaded_urls) >= 3
    assert all("raw.githubusercontent.com/google/fonts/main/ofl/" in u for u in downloaded_urls)
    assert all(e["status"] == "staged" for e in entries)
    assert all(e["source"] == "google_fonts_ofl" for e in entries)
    assert all(e["license"] == "OFL-1.1" for e in entries)
    assert all((ws / "public" / e["public"]).is_file() for e in entries)

    # Offline / failed download degrades cleanly without raising
    cdir2, ws2 = _make_minimal_lint_workspace(tmp_path / "offline_case")
    offline_entries = tools.stage_fonts(
        ws2,
        ["Tajawal"],
        downloader=lambda _u, _d: None,
        creative_dir=cdir2,
    )
    assert len(offline_entries) == 1
    assert offline_entries[0]["status"] == "fallback_unavailable"
    assert offline_entries[0]["fallback_reason"] == "download_failed"
    assert offline_entries[0]["fallback_urls"]


# ---------------------------------------------------------------------------
# 6. .env.example & .gitignore
# ---------------------------------------------------------------------------


def test_env_example_and_gitignore_cover_h7_variables():
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for var in ("GEMINI_API_KEY", "VIDEOEDIT_USER_SFX_DIR", "VIDEOEDIT_USER_FONTS_DIR"):
        assert var in env_example, f"{var} missing from .env.example"

    gitignore_lines = [
        line.strip() for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    ]
    assert ".env" in gitignore_lines
    assert "!.env.example" in gitignore_lines
